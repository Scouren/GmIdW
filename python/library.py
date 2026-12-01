"""A project's gm/Id tables as a library of named devices, and what Schemify asks of them.

Schemify holds no gm/Id logic: its plugin (`schemify/plugin.py`) only speaks the process-plugin
protocol and calls this module. A project names its devices in `gmid.chars`:

    device nmos
      lut gmid/nmos.glut          # optional; default .schemify/gmid/<device>.glut
      pdk sky130A                 # characterize: the SpiceRack kit ...
      cell nfet_01v8              # ... and the key of its device
      corner tt                   # optional (the kit's default corner), temp 27 (C),
      sim ngspice                 # optional (a SpiceRack dialect), l 0.15 0.5 2 (um)

Expression functions (`gmid.w("nmos", 12, 0.5u, 10u)`), all in SI units, arguments
`(dev, key, l[, id or gm][, vds])`, answer from `Library.call`:

    keyed by gm/Id (1/V):  vgs jd gain ft w gm gds        (w = id/jd, gm = gm/Id*id)
    keyed by Id/W (A/m):   vgs_jd gm_id_jd gain_jd ft_jd w_jd gm_jd gds_jd
    keyed by gm/W (S/m):   vgs_gmw gm_id_gmw jd_gmw gain_gmw ft_gmw w_gmw id_gmw gds_gmw
                           (the extra argument is a gm in S: w = gm/(gm/W), id = gm/(gm/Id))
    every one of those also as `<name>_at`, with |VDS| last; and `l(dev, l)`: L clamped into
    the table's range.

Tools (`Library.tool`): `gmid.point` gives operating points, and widths for a current, over a
grid of targets and lengths; `gmid.characterize` builds the tables of the records that name a
kit. `gmid.lookup`, `idw.lookup`, `gmw.lookup` and `gmid.size` answer as before `gmid.point`.

Failures are `Bad(code, msg)` with Schemify's expression codes: X003 a wrong type, X008 a wrong
argument count, X010 anything the tables cannot answer (no device, L or VDS off the table, a
target out of reach).
"""
from __future__ import annotations

import math
import os
import re
from decimal import Decimal, InvalidOperation

from .lut import Lut, Miss

PREFIX = "gmid"
CHARS = "gmid.chars"
TABLES = ".schemify/gmid"

_WHY = {"l": "L is outside the table (clamp it with gmid.l)",
        "vds": "VDS is outside the table",
        "gm_id": "gm/Id is not reachable at this L and VDS",
        "jd": "Id/W is not reachable at this L and VDS",
        "gm_w": "gm/W is not reachable at this L and VDS"}

_COLS = {"vgs": lambda p: p.vgs, "gm_id": lambda p: p.gm_id, "jd": lambda p: p.jd,
         "gm_w": lambda p: p.gm_w, "gds_w": lambda p: p.gds_w, "cgg_w": lambda p: p.cgg_w,
         "gain": lambda p: p.gain, "ft": lambda p: p.ft}

# name -> (key, output expression of the columns, how the extra argument joins it)
_BASE = (("vgs", "vgs", None), ("jd", "jd", None), ("gain", "gain", None), ("ft", "ft", None),
         ("w", "jd", "div"), ("gm", "gm_id", "mul"), ("gds", "gm_id*gds_w/gm_w", "mul"))
_JD = (("vgs", "vgs", None), ("gm_id", "gm_id", None), ("gain", "gain", None),
       ("ft", "ft", None), ("w", "jd", "div"), ("gm", "gm_id", "mul"),
       ("gds", "gm_id*gds_w/gm_w", "mul"))
_GMW = (("vgs", "vgs", None), ("gm_id", "gm_id", None), ("jd", "jd", None),
        ("gain", "gain", None), ("ft", "ft", None), ("w", "gm_w", "div"),
        ("id", "gm_id", "div"), ("gds", "gds_w/gm_w", "mul"))
FUNCS = {}
for _suffix, _key, _rows in (("", "gm_id", _BASE), ("_jd", "jd", _JD), ("_gmw", "gm_w", _GMW)):
    for _name, _out, _scale in _rows:
        for _at in (False, True):
            FUNCS[_name + _suffix + ("_at" if _at else "")] = (_key, _out, _scale, _at)

_ARGS = {"gm_id": "gm_id and l are positive (gm/Id in 1/V, L in metres, e.g. 5e-7)",
         "jd": "jd and l are positive (Id/W in A/m, L in metres, e.g. 5e-7)",
         "gm_w": "gm_w and l are positive (gm/W in S/m, L in metres, e.g. 5e-7)"}
_LOOKUPS = {"gmid.lookup": ("gm_id", ("vgs", "jd", "gain", "ft")),
            "idw.lookup": ("jd", ("vgs", "gm_id", "gain", "ft")),
            "gmw.lookup": ("gm_w", ("vgs", "gm_id", "jd", "gain", "ft"))}
TOOLS = ("gmid.point", *_LOOKUPS, "gmid.size", "gmid.characterize")

POINTS_MAX = 64          # rows one gmid.point answers
_BY = ("gm_id", "jd", "gm_w", "width")
_SUFFIX = {"": "1", "f": "1e-15", "p": "1e-12", "n": "1e-9", "u": "1e-6", "m": "1e-3", "k": "1e3",
           "meg": "1e6", "g": "1e9", "t": "1e12"}
_UNITS = {"gm_id": "1/V", "jd": "A/m", "gm_w": "S/m", "w": "m", "l": "m", "id": "A", "gm": "S",
          "gds": "S", "vgs": "V", "vdsat": "V", "vds": "V", "gain": "V/V", "ft": "Hz",
          "cgg_w": "F/m"}


class Bad(Exception):
    """A request that fails, with Schemify's code (X003, X008, X010) and what to tell."""

    def __init__(self, code: str, msg: str, reads=()):
        super().__init__(msg)
        self.code, self.msg, self.reads = code, msg, list(reads)


def records(text: str) -> list[dict]:
    """The `device` records of a chars file: [{"name": ..., attribute: value, ...}]."""
    out = []
    for raw in text.splitlines():
        word, _, rest = raw.strip().partition(" ")
        rest = rest.strip().strip('"')
        if word == "device" and rest:
            out.append({"name": rest.split()[0].strip('"')})
        elif out and word and not word.startswith("#"):
            out[-1][word] = rest
    return out


def evaluate(expr: str, p) -> float:
    """`expr`, columns of a Point joined by `*` and `/`, left to right."""
    names, ops, token = [], [], ""
    for c in expr:
        if c in "*/":
            names.append(token)
            ops.append(c)
            token = ""
        else:
            token += c
    names.append(token)
    v = _COLS[names[0]](p)
    for op, name in zip(ops, names[1:]):
        v = v * _COLS[name](p) if op == "*" else v / _COLS[name](p)
    return v


def _si(x, what: str) -> float:
    """A positive number, or text of one with a SPICE suffix (`0.5u`); an upper-case `M` is refused:
    SPICE reads it as milli, a person as mega."""
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        v = float(x)
    else:
        m = re.fullmatch(r"\s*([0-9.]+(?:[eE][+-]?[0-9]+)?)([a-zA-Z]*)\s*", x) if isinstance(x, str) else None
        if m is None or m[2] == "M" or m[2].lower() not in _SUFFIX:
            raise Bad("X010", f"{what}: {x!r} is not a number such as 5e-7, 0.5u or 12 (f p n u m k meg g)")
        try:                                     # through text, so 0.5u is the 5e-07 of a deck
            v = float(Decimal(m[1]) * Decimal(_SUFFIX[m[2].lower()]))
        except InvalidOperation:
            raise Bad("X010", f"{what}: {x!r} is not a number such as 5e-7, 0.5u or 12") from None
    if not (math.isfinite(v) and v > 0):
        raise Bad("X010", f"{what}: {x!r} is not positive")
    return v


def _short(x):
    """Six digits: the table's own accuracy is below that, and a row is read by a model."""
    return None if x is None else float(f"{x:.6g}")


def _number(x, what: str) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise Bad("X003", f"{PREFIX}: {what} is not a number")
    return float(x)


class Library:
    """The devices of the project at `root`, their tables loaded."""

    def __init__(self, root: str):
        self.root = root
        self.tables: dict[str, Lut] = {}
        self.reload()

    # ------------------------------------------------------------------ tables

    def records(self) -> list[dict]:
        try:
            with open(os.path.join(self.root, CHARS), encoding="utf-8") as f:
                return records(f.read())
        except OSError:
            return []

    def lut_path(self, rec: dict) -> str:
        return os.path.join(self.root, rec.get("lut", f"{TABLES}/{rec['name']}.glut"))

    def reload(self) -> int:
        """Reads every device's table; one that no longer reads keeps the table already loaded.
        Returns how many devices are served."""
        fresh = {}
        for rec in self.records():
            try:
                fresh[rec["name"]] = Lut.load(self.lut_path(rec))
            except (OSError, ValueError):
                if rec["name"] in self.tables:
                    fresh[rec["name"]] = self.tables[rec["name"]]
        self.tables = fresh                      # one assignment: a call in flight sees one set
        return len(fresh)

    def table(self, dev, what: str) -> Lut:
        lut = self.tables.get(dev) if isinstance(dev, str) else None
        if lut is None:
            raise Bad("X010", f"{what}: no table for device `{dev}`")
        return lut

    # ------------------------------------------------------------------ functions

    def declared(self) -> list[dict]:
        """The functions for the handshake: {"name", "arity": [min, max]}, prefix not included."""
        out = []
        for name, (_, _, scale, at) in FUNCS.items():
            n = 3 + (1 if scale else 0) + (1 if at else 0)
            out.append({"name": name, "arity": [n, n]})
        out.append({"name": "l", "arity": [2, 2]})
        return out

    def call(self, name: str, args: list):
        """The value of function `name` (no prefix) at `args`."""
        full = f"{PREFIX}.{name}"
        if name != "l" and name not in FUNCS:
            raise Bad("X010", f"{full}: no such function")
        if name == "l":
            if len(args) != 2:
                raise Bad("X008", f"{full} takes 2 arguments, got {len(args)}")
            lut = self.table(args[0], full)
            try:
                return lut.clamp_l(_number(args[1], "argument 2"))
            except ValueError:
                raise Bad("X010", f"{full}: L must be positive") from None
        key, out, scale, at = FUNCS[name]
        want = 3 + (1 if scale else 0) + (1 if at else 0)
        if len(args) != want:
            raise Bad("X008", f"{full} takes {want} arguments, got {len(args)}")
        if not isinstance(args[0], str):
            raise Bad("X003", f"{full}: the device is a string")
        nums = [_number(a, f"argument {i + 2}") for i, a in enumerate(args[1:])]
        lut = self.table(args[0], full)
        s = nums[2] if scale else None
        if scale and not (math.isfinite(s) and s > 0):
            raise Bad("X010", f"{full}: the scale argument must be positive")
        try:
            p = lut.at(key, nums[0], l=nums[1], vds=nums[-1] if at else None)
        except Miss as e:
            raise Bad("X010", f"{full}: {_WHY[e.kind]}") from None
        v = evaluate(out, p)
        v = s * v if scale == "mul" else s / v if scale == "div" else v
        if not math.isfinite(v):
            raise Bad("X010", f"{full}: the table gives no finite value")
        return v

    # ------------------------------------------------------------------ tools

    def hint(self, device) -> str:
        names = [r["name"] for r in self.records()]
        if not names:
            return f"no {CHARS} device records in the project: add them, then gmid.characterize"
        if device in names:
            return (f"`{device}` is characterised ({CHARS}): "
                    "check the key, l and vds against its table")
        return (f"`{device}` is not a characterised device; the devices are {', '.join(names)} "
                f"(the `device` records of {CHARS}, not kit device names)")

    def _point(self, tool: str, key: str, args: dict):
        device, x, l = args.get("device"), args.get(key), args.get("l")
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
                   for v in (x, l)):
            raise Bad("X010", _ARGS[key])
        vds = args.get("vds")
        if vds is not None and (isinstance(vds, bool) or not isinstance(vds, (int, float))):
            raise Bad("X010", "vds is a |VDS| in volts, or null for the table's nominal one")
        try:
            return self.table(device, tool).at(key, x, l=l, vds=vds)
        except Miss as e:
            raise Bad("X010", f"{tool}: {_WHY[e.kind]}; {self.hint(device)}") from None
        except Bad as e:
            raise Bad(e.code, f"{e.msg}; {self.hint(device)}") from None

    def lookup(self, tool: str, args: dict) -> dict:
        """`gmid.lookup`, `idw.lookup` or `gmw.lookup`: the operating point at the key's value."""
        return self._row(tool, self._point(tool, _LOOKUPS[tool][0], args), args)

    @staticmethod
    def _row(tool: str, p, args: dict) -> dict:
        key, cols = _LOOKUPS[tool]
        out = {"device": args["device"], key: args[key], "l": args["l"]}
        out.update({c: _COLS[c](p) for c in cols})
        return out

    def size(self, args: dict) -> dict:
        """`gmid.size`: the lookup at a gm/Id and the width, gm and gds of a drain current."""
        i = args.get("id")
        if not (isinstance(i, (int, float)) and not isinstance(i, bool) and i > 0):
            raise Bad("X010", "id is a positive drain current in amperes, e.g. 1e-5")
        p = self._point("gmid.size", "gm_id", args)
        out = self._row("gmid.lookup", p, args)
        out.update({"w": i / p.jd, "gm": p.gm_id * i,
                    "gds": p.gm_id * p.gds_w / p.gm_w * i, "id": i})
        return out

    def points(self, args: dict) -> dict:
        """`gmid.point`: one row per length and target, at most `POINTS_MAX`. `at` fixes gm/Id
        ("gm_id"), Id/W ("jd"), gm/W ("gm_w") or, for the current `id`, W ("width"). A row the
        table cannot answer has `extrapolated` true, no values and why: nothing is extrapolated."""
        by = args.get("by")
        if by not in _BY:
            raise Bad("X010", f"gmid.point: by is one of {', '.join(_BY)}")
        ats, ls = (v if isinstance(v, (list, tuple)) else [v]
                   for v in (args.get("at"), args.get("l")))
        if not 1 <= len(ats) * len(ls) <= POINTS_MAX:
            raise Bad("X010", f"gmid.point: at and l give {len(ats)} x {len(ls)} rows: "
                              f"1 to {POINTS_MAX} in one call")
        ats = [_si(x, f"at ({by})") for x in ats]
        ls = [_si(x, "l (m)") for x in ls]
        id_ = args.get("id")
        id_ = None if id_ is None else _si(id_, "id (A)")
        if by == "width" and id_ is None:
            raise Bad("X010", "gmid.point: by width needs id, the drain current the width carries")
        vds = args.get("vds")
        try:
            lut = self.table(args.get("device"), "gmid.point")
        except Bad as e:
            raise Bad(e.code, f"{e.msg}; {self.hint(args.get('device'))}") from None
        vds = lut.vds_nom if vds is None else _si(vds, "vds (|VDS|, V)")
        shown = "w" if by == "width" else by
        rows, spans, between = [], [], []
        for l in ls:
            span = self._span(lut, by, l, vds, id_)
            spans.append({"l": l, "min": _short(span[0]), "max": _short(span[1])})
            if span[0] is not None and len(lut._l_rows(l)[1]) > 1:
                between.append(l)
            rows += [self._point_row(lut, by, shown, x, l, vds, id_, span) for x in ats]
        out = {"device": args["device"], "by": by, "vds": _short(vds), "rows": rows,
               "l_grid": [_short(v) for v in lut.l[:POINTS_MAX]],
               "range": {"l": [_short(lut.l[0]), _short(lut.l[-1])],
                         "vds": [_short(lut.vds[0]), _short(lut.vds[-1])], shown: spans},
               "units": {k: u for k, u in _UNITS.items() if k in ("vds", "l", shown) or any(k in r for r in rows)},
               "extrapolated": sum(r["extrapolated"] for r in rows)}
        notes = []
        if between:
            notes.append("l " + ", ".join(f"{l:g}" for l in between) + " is between the characterized "
                         "lengths (l_grid): those rows are interpolated over L, so take an l of l_grid, or "
                         "simulate the sized device")
        if lut.vdsat is None:
            notes.append("the table has no vdsat: run gmid.characterize again to record it")
        if notes:
            out["notes"] = notes
        return out

    @staticmethod
    def _span(lut: Lut, by: str, l: float, vds: float, id_) -> tuple:
        """What `at` the table answers at `l` and `vds`, as (min, max); (None, None) for nothing."""
        try:
            r = lut.key_range("jd" if by == "width" else by, l=l, vds=vds)
        except Miss:
            r = None
        if r is None:
            return (None, None)
        return (id_ / r[1], id_ / r[0]) if by == "width" else r

    @staticmethod
    def _point_row(lut: Lut, by, shown, x, l, vds, id_, span) -> dict:
        row = {"l": l, shown: x, "extrapolated": False}
        try:
            p = lut.at("jd" if by == "width" else by, id_ / x if by == "width" else x, l=l, vds=vds)
        except Miss as e:
            why = _WHY[e.kind]
            if by == "width" and e.kind == "jd":
                why = "this W does not carry id at this L and VDS"
            if span[0] is not None:
                why += f": {shown} {span[0]:.4g} to {span[1]:.4g} {_UNITS[shown]} answers"
            elif e.kind in ("l", "vds"):
                axis = lut.l if e.kind == "l" else lut.vds
                why += f": {axis[0]:.4g} to {axis[-1]:.4g} {_UNITS[e.kind]}"
            return {**row, "extrapolated": True, "why": why}
        cols = {"gm_id": p.gm_id, "jd": p.jd, "gm_w": p.gm_w}
        if id_ is not None:
            cols["w"] = x if by == "width" else id_ / p.jd
            cols.update(gm=p.gm_id * id_, gds=p.gm_id * p.gds_w / p.gm_w * id_)
        cols.update(vgs=p.vgs, vdsat=lut.vdsat_at(p.vgs, l=l, vds=vds), ft=p.ft, gain=p.gain,
                    cgg_w=p.cgg_w)
        row.update({k: _short(v) for k, v in cols.items() if k != shown})
        return row

    def characterize(self, progress=lambda text: None, run=None) -> tuple[dict, list[str]]:
        """Builds the table of every record that names a kit (`pdk` and `cell`), writes it to
        its `lut` path, reloads. Returns the answer and the kit files read (absolute paths);
        a failure is a `Bad` that carries the files it read. `run` replaces
        `gmidw.characterize` (tests)."""
        reads: list[str] = []
        log = []
        try:
            for rec in self.records():
                if "pdk" in rec and "cell" in rec:
                    log.append(self._characterize(rec, progress, run, reads))
        except Bad:
            raise
        except Exception as e:                   # a failed run is an answer, not a crash
            raise Bad("X010", f"{type(e).__name__}: {e}", reads) from e
        if not log:
            raise Bad("X010", f"no device record of {CHARS} names a `pdk` and a `cell`")
        return {"devices": self.reload(), "log": log}, reads

    def _characterize(self, rec: dict, progress, run, reads: list) -> str:
        import sprack
        from .characterize import characterize
        sim = rec.get("sim", "ngspice")
        pdk = sprack.PDK(rec["pdk"])
        try:                                     # the kit files this run opens
            reads.extend(os.path.abspath(p) for p, _ in pdk.sources(sim))
        except Exception:                        # a kit that cannot say reads what it reads
            pass
        dev = pdk.devices[rec["cell"]]
        kw = {"temp": float(rec.get("temp", 27)), "sim": sim, "cache_dir": False}
        if "corner" in rec:
            kw["corner"] = rec["corner"]
        if "l" in rec:
            kw["lengths"] = [float(v) * 1e-6 for v in rec["l"].split()]
        progress(f"characterizing {rec['name']}")
        lut = (run or characterize)(pdk, [dev], **kw)[dev.short]
        path = self.lut_path(rec)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        lut.save(path + ".tmp")
        os.replace(path + ".tmp", path)
        return f"{rec['name']}: {len(lut.l)} lengths, {len(lut.vgs)} VGS points -> {path}"

    def tool(self, name: str, args: dict, progress=lambda text: None):
        """Runs tool `name`; returns (result, kit files read). Raises `Bad`."""
        if name == "gmid.point":
            return self.points(args), []
        if name in _LOOKUPS:
            return self.lookup(name, args), []
        if name == "gmid.size":
            return self.size(args), []
        if name == "gmid.characterize":
            return self.characterize(progress)
        raise Bad("X010", f"unknown tool {name}")
