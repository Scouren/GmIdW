"""Characterize a PDK's MOSFETs with any simulator SPRack can run into `Lut`s, with an on-disk cache.

    luts = characterize(pdk, [d for d in pdk.devices.values() if d.cls in ("nmos", "pmos")])

`pdk` is a `sprack.PDK` and `devices` are `sprack.Device` records (only the attributes read
here are used). One deck per device holds one instance per length on shared nodes; a nested DC
sweep (VGS inner, VDS outer) records id, gm, gds, cgg of each instance as the model reports them.
SPRack writes the deck for the simulator's dialect and names the saved vectors (`sprack.vector_name`).
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from array import array
from collections.abc import Iterable, Iterator
from dataclasses import replace
from pathlib import Path

from . import raw
from .build import build
from .lut import Lut

_SI = {"": 1.0, "f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3}
_QS = ("id", "gm", "gds", "cgg")


# Drain current: `id` (BSIM4), `ids` (PSP103, BSIM-CMG) or `i_d` (level 1): saved together where the simulator
# allows, and the one the model fills is used (`_drain`). The same list for every simulator.
_DRAIN = ("id", "ids", "i_d")
# Vdsat, where the model reports one: `vdsat` (BSIM4, BSIM-CMG, level 1) or `vdss` (PSP103). A table without it
# answers none: it is never computed from the other columns.
_VDSAT = ("vdsat", "vdss")
_NAMES = (*_DRAIN, "gm", "gds", "cgg", *_VDSAT)


def _scale(pdk) -> float:
    s = pdk.scale
    if not s:
        return 1.0
    m = re.fullmatch(r"([0-9.eE+-]+?)([fpnum]?)", s.strip())
    if not m:
        raise ValueError(f"{pdk.name}: cannot read scale {s!r}")
    return float(m[1]) * _SI[m[2]]


def _lengths(dev, lengths) -> list[float]:
    if lengths is not None:
        return sorted(float(x) for x in lengths)
    p = dev.params.get("l")
    if p is not None and p.min is None and p.max is None and isinstance(p.default, str):
        try:
            return [float(p.default)]   # a card that sets l and no bin range (ASAP7): that length
        except ValueError:
            pass
    if p is None or p.min is None:
        raise ValueError(f"{dev.name}: the model has no length range; pass lengths= (metres)")
    if p.min == p.max:
        return [p.min]
    # No upper bound known (an open-ended manifest range): the same 50 x lmin span every kit gets.
    hi = 50 * p.min if p.max is None else min(p.max, 50 * p.min)
    return [p.min * (hi / p.min) ** (k / 7) for k in range(8)]


def _plan(pdk, dev, lengths, width, nfin, temp, vgs_steps, vds_steps) -> dict:
    """What a device's deck sweeps and how its table is normalised; raises for what it cannot do."""
    vdd = dev.vdd
    if vdd is None:
        raise ValueError(f"{dev.name}: the PDK gives no VDD for this device")
    if dev.polarity not in ("n", "p"):
        raise ValueError(f"{dev.name}: polarity {dev.polarity!r} is not n or p")
    fw = dev.fin_width
    if fw:
        nfin = 14 if nfin is None else nfin
        size, norm = {"nfin": nfin}, nfin * fw
    else:
        if width is None:   # 1 um, or the narrowest width the model's bins cover when that is wider (GF180's 10 V asym: 4 um)
            wp = dev.params.get("w")
            width = max(1e-6, wp.min) if wp is not None and wp.min else 1e-6
        size, norm = {"w": width}, width
    return {"dev": dev, "vdd": vdd, "sign": 1 if dev.polarity == "n" else -1, "lengths": _lengths(dev, lengths),
            "size": size, "norm": norm, "fin_width": fw, "temp": temp, "vgs_steps": vgs_steps,
            "vds_steps": vds_steps, "scale": _scale(pdk)}


def _units(x: float) -> float:
    return float(f"{x:.10g}")   # 0.15e-6 / 1e-6 would otherwise print as 0.15000000000000002


def _filled(plot, name: str) -> list[float]:
    """A saved OP vector, refusing one the model left empty (all zeros): never a silently zero table."""
    try:
        v = list(plot.vector(name))
    except KeyError:
        raise RuntimeError(f"the simulator saved no {name}") from None
    if not any(v):
        raise RuntimeError(f"{name} is all zeros: the model does not report this quantity under that name")
    return v


def _drain(plot, names) -> list[float]:
    """The drain current under whichever of the candidate vector names the model fills."""
    for n in names:
        try:
            return _filled(plot, n)
        except RuntimeError:
            pass
    raise RuntimeError(f"none of {', '.join(names)} has a drain current: the model reports it under another name")


def _vdsat(plot, names, so_far):
    """`so_far` (the lengths before) with this instance's Vdsat added; None once one reports none."""
    try:
        return None if so_far is None else so_far + _drain(plot, names)
    except RuntimeError:
        return None


class _NoOutput(RuntimeError):
    """The run wrote no raw file (a deck it rejected, or a quantity name the model lacks)."""


def _paths(c, dev, sim: str, nl: int) -> list[str]:
    """Each instance's path as `sprack.p` takes it, from the name the simulator's netlist gives it."""
    first = c.device_name(sim, "1")
    out = [first[:-1] + str(n) for n in range(1, nl + 1)]
    if getattr(dev, "inline", False) and c.pdk.dialect == sim:   # Spectre's inline subckt: the instance is the primitive
        return out
    if dev.inner:   # a wrapper subcircuit: the primitive inside it
        return [f"{x}.{dev.inner.lower()}" for x in out]
    if dev.kind == "model":
        return out
    raise ValueError(f"{dev.name}: no primitive inside the subcircuit to read OP values from")


def _deck(pdk, plan: dict, sim: str, work, names=_NAMES, ops: bool = False):
    """The `sprack.Job` that runs the device's sweep in `work` and saves `names` of every instance."""
    import sprack
    dev, vdd, sg = plan["dev"], plan["vdd"], plan["sign"]
    c = sprack.Circuit(f"gmidw {dev.name}", pdk)
    add = getattr(c, dev.name)
    u = plan["scale"]
    for n, l in enumerate(plan["lengths"], 1):
        kw = {k: _units(v / u) if k == "w" else v for k, v in plan["size"].items()}
        if "nf" in dev.params and "w" in kw:
            kw["nf"] = 1
        add(str(n), "d", "g", "0", "0", l=_units(l / u), **kw)
    c.V("g", "g", "0", 0)
    c.V("d", "d", "0", 0)
    if pdk.scale:
        c.options(scale=pdk.scale)
    c.temp(plan["temp"])
    if not ops:
        c.dc("Vg", 0, sg * vdd, sg * vdd / plan["vgs_steps"],
             src2="Vd", start2=sg * vdd / plan["vds_steps"], stop2=sg * vdd, step2=sg * vdd / plan["vds_steps"])
    paths = _paths(c, dev, sim, len(plan["lengths"]))
    plan["paths"], plan["circuit"] = paths, c
    if not ops:
        c.save(*(sprack.p(x, q) for x in paths for q in names))
    return c.job(sim, work), c, paths


def _cgg_by_op(plan: dict, work: Path) -> list[float]:
    """cgg per instance as [length][vds][vgs] from `.op` runs at every bias point, for a model whose cgg is zero in
    a DC sweep (ngspice's BSIM4 4.6; 4.5 is fine). Written in ngspice's control language, so any other simulator
    fails here and the zeros are reported instead. Slow (one operating point per grid point): only used then."""
    import sprack
    nl, nd, ng = len(plan["lengths"]), plan["vds_steps"], plan["vgs_steps"] + 1
    vdd, sg, sim = plan["vdd"], plan["sign"], plan["sim"]
    job, c, paths = _deck(plan["pdk_obj"], plan, sim, work / "ops", ops=True)
    vg = " ".join(repr(sg * vdd * k / plan["vgs_steps"]) for k in range(ng))
    vd = " ".join(repr(sg * vdd * k / nd) for k in range(1, nd + 1))
    pr = " ".join(sprack.vector_name(sprack.p(x, "cgg"), sim) for x in paths)
    ctl = f".control\nforeach vdv {vd}\nalter Vd = $vdv\nforeach vgv {vg}\nalter Vg = $vgv\nop\nprint {pr}\nend\nend\n.endc\n"
    deck = Path(job.inputs["netlist"])
    deck.write_text(deck.read_text().replace(".end\n", ctl + ".end\n"))
    sprack.run(job)
    v = [float(x) for x in re.findall(r"^@\S+\[cgg\] = (\S+)", Path(job.outputs["log"]).read_text(), re.M)]
    if len(v) != nl * nd * ng or not any(v):
        raise RuntimeError(f"the .op fallback for cgg gave {len(v)} of {nl * nd * ng} values (log {job.outputs['log']})")
    return [v[(j * ng + k) * nl + n] for n in range(nl) for j in range(nd) for k in range(ng)]


# The reported gm / gds must agree with the slope of the same table's id. A model build whose gm opvar is wrong
# (VACASK's BSIM4: about half) would otherwise become a plausible-looking table. Compared in strong inversion
# only (id >= _STRONG of its row's maximum), where the central difference on the grid is accurate; the median
# over all such points, so a few kinks do not matter. Measured on sky130, IHP, ASAP7, gf180 and FreePDK45 under
# ngspice (README): gm / slope 1.000..1.075, gds / slope 0.93..1.08 with 7 or more VDS steps, so the bands leave
# room both ways while VACASK's BSIM4 (0.51) is far outside. A grid of 4 VDS steps is too coarse for the central
# difference (ratios fall to 0.43 on good kits): the gds check needs _GDS_MIN_STEPS.
_STRONG = 0.3
_GM_BAND = (0.8, 1.25)
_GDS_BAND = (0.7, 1.4)
_GDS_MIN_STEPS = 6


def _ratios(cols: dict, vgs, vds, nl: int) -> tuple[float, float]:
    """Median (gm / dId/dVGS, gds / dId/dVDS) over strong-inversion interior points; nan where the grid has no such point.
    `cols` laid out [length][vds][vgs]; axes in magnitude."""
    nd, ng = len(vds), len(vgs)
    i, gm, gds = ([abs(x) for x in cols[q]] for q in ("id", "gm", "gds"))
    gv, dv = [abs(x) for x in vgs], [abs(x) for x in vds]
    rg, rd = [], []
    for l in range(nl):
        for j in range(nd):
            row = (l * nd + j) * ng
            top = max(i[row:row + ng])
            for k in range(1, ng - 1):
                fd = (i[row + k + 1] - i[row + k - 1]) / (gv[k + 1] - gv[k - 1])
                if i[row + k] >= _STRONG * top and fd > 0:
                    rg.append(gm[row + k] / fd)
        top = max(i[l * nd * ng:(l + 1) * nd * ng])
        for k in range(ng):
            col = [i[(l * nd + j) * ng + k] for j in range(nd)]
            for j in range(1, nd - 1):
                fd = (col[j + 1] - col[j - 1]) / (dv[j + 1] - dv[j - 1])
                if col[j] >= _STRONG * top and fd > 0:
                    rd.append(gds[(l * nd + j) * ng + k] / fd)
    med = lambda v: sorted(v)[len(v) // 2] if v else math.nan
    return med(rg), med(rd)


def _consistent(cols: dict, vgs, vds, nl: int, sim: str) -> tuple[float, float]:
    """Refuse a table whose gm or gds disagrees with its own id slope beyond the bands above."""
    g, d = _ratios(cols, vgs, vds, nl)
    if len(vds) < _GDS_MIN_STEPS:
        d = math.nan
    for name, r, (lo, hi) in (("gm", g, _GM_BAND), ("gds", d, _GDS_BAND)):
        if r == r and not lo <= r <= hi:   # nan (no strong-inversion point on the grid) is not a verdict
            raise RuntimeError(f"{sim} reports {name} = {r:.3g} x the slope of its own id (accepted {lo}..{hi}): "
                               f"that model build's {name} is wrong; use another simulator")
    return g, d


def _joined(plots):
    """One plot from a raw file's plots: Spectre writes one plot per point of an outer sweep, in sweep order."""
    first = plots[0]
    if len(plots) == 1:
        return first
    if any([v[0] for v in p.variables] != [v[0] for v in first.variables] for p in plots):
        raise RuntimeError("the raw file's plots hold different variables")
    cols = [array("d") for _ in first.variables]
    for p in plots:
        for c, v in zip(cols, p.values):
            c.extend(v)
    return replace(first, points=sum(p.points for p in plots), values=cols)


def _run(job, plan: dict, version: str) -> Lut:
    import sprack
    dev, vdd, sg, sim = plan["dev"], plan["vdd"], plan["sign"], plan["sim"]
    work = Path(job.cwd)
    p = sprack.run(job)
    log, out = job.outputs["log"], Path(job.outputs["raw"])
    nl, nd, ng = len(plan["lengths"]), plan["vds_steps"], plan["vgs_steps"] + 1
    vgs = [sg * vdd * k / plan["vgs_steps"] for k in range(ng)]
    vds = [sg * vdd * k / nd for k in range(1, nd + 1)]
    try:
        if p.returncode or not out.exists():
            raise _NoOutput(f"{sim} failed")
        plot = _joined(raw.read(out.read_bytes()))
        cols = {q: [] for q in _QS}
        vdsat = []
        for path in plan["paths"]:
            name = lambda q: plan["circuit"].vector_name(sprack.p(path, q), sim)
            cols["id"] += _drain(plot, [name(q) for q in _DRAIN if q in plan["names"]])
            for q in _QS[1:]:
                if cols["cgg"] is None and q == "cgg":
                    continue
                try:
                    cols[q] += _filled(plot, name(q))
                except RuntimeError:
                    if q != "cgg":
                        raise
                    cols["cgg"] = None   # filled below, for every length at once
            # ngspice writes a saved voltage as v(@m...[vdsat]).
            vdsat = _vdsat(plot, [f.format(name(q)) for q in _VDSAT if q in plan["names"] for f in ("{}", "v({})")], vdsat)
        if cols["cgg"] is None:
            try:
                cols["cgg"] = _cgg_by_op(plan, work)
            except Exception:
                raise RuntimeError("cgg is all zeros in the sweep and the .op fallback is not available") from None
        if vdsat is not None and len(vdsat) != nl * nd * ng:
            vdsat = None
        if any(len(v) != nl * nd * ng for v in cols.values()):
            raise RuntimeError(f"{sim} returned a different number of points than the sweep has")
        axis = list(plot.vector(sprack.sweep_name(sim, "Vg")))   # the inner sweep, repeated for every VDS
        if any(abs(axis[r * ng + k] - vgs[k]) > 1e-6 * vdd for r in range(nd) for k in range(ng)):
            raise RuntimeError(f"{sim}'s sweep axis is not VGS innermost over the grid asked for")
        _consistent(cols, vgs, vds, nl, sim)
    except Exception as e:
        raise (_NoOutput if isinstance(e, _NoOutput) else RuntimeError)(
            f"{dev.name}: {e}; {sim} log in {log} (netlist {job.inputs['netlist']})") from None
    size = (f"{plan['size']['nfin']} fins x {plan['fin_width']:g} m" if "nfin" in plan["size"]
            else f"W={plan['size']['w']:g} m")
    prov = f"{plan['pdk']} {plan['corner']}, {plan['temp']:g} C, {version}, OP values, {size}, {dev.name}"
    lut = build(dev.short, dev.polarity, vdd, plan["lengths"], plan["norm"], vgs, vds,
                cols["id"], cols["gm"], cols["gds"], cols["cgg"], provenance=prov, vdsat=vdsat)
    shutil.rmtree(work, ignore_errors=True)
    return lut


def _reported(pdk, plan: dict, sim: str, work: Path) -> tuple:
    """After a run that wrote nothing: which quantity names the simulator knows, one tiny run each. A deck that fails
    for every name is broken as a whole (returns None); a missing gm, gds or cgg is refused by name, never estimated;
    otherwise the first drain-current name that runs is the one to save."""
    import sprack
    small = {**plan, "lengths": plan["lengths"][:1], "vgs_steps": 2, "vds_steps": 1}
    ok = {}
    for k, q in enumerate(_NAMES):
        job = _deck(pdk, small, sim, work / f"probe{k}", (q,))[0]
        ok[q] = (p := sprack.run(job)).returncode == 0 and Path(job.outputs["raw"]).exists()
    if not any(ok.values()):
        return None
    for q in ("gm", "gds", "cgg"):
        if not ok[q]:
            raise RuntimeError(f"{plan['dev'].name}: {sim} does not report {q} for this model (it is never estimated "
                               "from other quantities); use another simulator")
    drain = next((q for q in _DRAIN if ok[q]), None)
    if drain is None:
        raise RuntimeError(f"{plan['dev'].name}: {sim} reports none of {', '.join(_DRAIN)} as a drain current")
    return (drain, "gm", "gds", "cgg", *[q for q in _VDSAT if ok[q]][:1])


def _key(pdk, plan: dict, version: str, sim: str) -> str:
    from . import __version__
    doc = {"gmidw": __version__, "sim": sim, "version": version, "pdk": plan["pdk"], "corner": plan["corner"],
           "files": plan["sources"], "temp": plan["temp"],
           "device": plan["dev"].name, "lengths": plan["lengths"], "size": plan["size"],
           "fin_width": plan["fin_width"], "steps": [plan["vgs_steps"], plan["vds_steps"]], "scale": pdk.scale}
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _one(pdk, dev, kw: dict) -> Lut:
    import sprack
    sim = kw["sim"]
    version = sprack.tool_version(sim)   # raises SprackError for a simulator SPRack cannot run: not caught here
    plan = _plan(pdk, dev, kw["lengths"], kw["width"], kw["nfin"], kw["temp"], kw["vgs_steps"], kw["vds_steps"])
    plan.update(pdk=pdk.name, corner=pdk.corner, sources=pdk.sources(sim), sim=sim, pdk_obj=pdk)
    cache = kw["cache_dir"]
    path = None
    if cache is not False:
        d = Path(cache) if cache else Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "gmidw"
        path = d / f"{_key(pdk, plan, version, sim)}.glut"
        try:
            return Lut.from_bytes(path.read_bytes())
        except (OSError, ValueError):
            pass   # absent or corrupt: recompute
    work = Path(tempfile.mkdtemp(prefix=f"gmidw_{dev.short}_"))
    plan["names"] = _NAMES
    try:
        lut = _run(_deck(pdk, plan, sim, work)[0], plan, version)
    except _NoOutput:
        names = _reported(pdk, plan, sim, work)   # which names the simulator lacks (it may abort on one)
        if names is None:
            raise
        plan["names"] = names
        lut = _run(_deck(pdk, plan, sim, work / "again", names)[0], plan, version)
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(lut.to_bytes())
        os.replace(tmp, path)
    return lut


def characterize_iter(pdk, devices: Iterable, *, corner: str | None = None, temp: float = 27.0, lengths=None,
                      width: float | None = None, nfin: int | None = None, vgs_steps: int = 72,
                      vds_steps: int = 12, sim: str = "ngspice", cache_dir=None,
                      jobs: int | None = None) -> Iterator[tuple[object, Lut | Exception]]:
    """Yield (device, Lut or the Exception that device raised) as each device finishes.

    `lengths` in metres; default is the model's length range (see README). `width` (planar, default
    1 µm) or `nfin` (FinFET, default 14) is the simulated size; the table is normalised by it.
    `sim` is a SPRack dialect; SPRack decides whether it can write, plan and run it and raises SprackError if not.
    `cache_dir=False` turns the cache off; None uses $XDG_CACHE_HOME/gmidw or ~/.cache/gmidw.
    """
    if corner and corner != pdk.corner:
        import sprack
        pdk = sprack.PDK(pdk.name, root=pdk.root, corner=corner)
    kw = dict(lengths=lengths, width=width, nfin=nfin, temp=temp, vgs_steps=vgs_steps, vds_steps=vds_steps,
              cache_dir=cache_dir, sim=sim)
    devices = list(devices)

    def go():
        with cf.ThreadPoolExecutor(jobs or os.cpu_count() or 1) as ex:
            futs = {ex.submit(_one, pdk, d, kw): d for d in devices}
            for f in cf.as_completed(futs):
                e = f.exception()
                yield futs[f], (e if e is not None else f.result())
    return go()


def characterize(pdk, devices: Iterable, **kw) -> dict[str, Lut]:
    """`characterize_iter`, collected by `Device.short`; raises the first error."""
    out = {}
    for dev, r in characterize_iter(pdk, devices, **kw):
        if isinstance(r, Exception):
            raise r
        out[dev.short] = r
    return out
