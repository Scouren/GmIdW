"""gmidw.characterize: unit tests need no simulator; the rest skip without ngspice, SPRack or the kit."""
import _src  # noqa: F401  (makes `gmidw` importable from a checkout)
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

# SPRack: installed, $SPRACK_PYTHON (a directory holding sprack/), or a SPRack checkout beside
# this one after `zig build py` (its zig-out/python/; its python/ is the package itself)
_beside = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..")
sys.path += [os.environ["SPRACK_PYTHON"]] if os.environ.get("SPRACK_PYTHON") else [
    os.path.join(_beside, d, "zig-out", "python") for d in ("SpiceRack", "sprack")]
try:
    import sprack
except Exception:  # missing or not built
    sprack = None

from gmidw import Lut, characterize, characterize_iter
_mod = sys.modules["gmidw.characterize"]

ROOT = Path(__file__).resolve().parent
LENGTHS = [x * 1e-6 for x in (0.15, 0.18, 0.25, 0.5, 1, 2, 4, 8)]
SKY = Path(os.environ.get("PDK_ROOT") or Path.home() / ".volare") / "sky130A"
IHP = Path.home() / "pdks/IHP-Open-PDK"
HAVE_SIM = bool(shutil.which("ngspice") and sprack)
def have_sim(sim):
    try:
        sprack.tool_version(sim)
        return True
    except Exception:
        return False


have_sky = HAVE_SIM and SKY.exists()
have_ihp = HAVE_SIM and (IHP / "ihp-sg13g2").exists()


def sky(corner=None):
    return sprack.PDK("sky130A", root=str(SKY.parent), corner=corner)


class Dev:
    """A duck-typed Device for the plan tests."""
    def __init__(self, **kw):
        self.__dict__.update(dict(name="fake_n", short="fake_n", kind="subckt", polarity="n", vdd=0.8,
                                  inner="mfake", family="bsim4", fin_width=None, params={}, cls="nmos"), **kw)


def P(lo=None, hi=None):
    return mock.Mock(min=lo, max=hi)


class Units(unittest.TestCase):
    def test_lengths(self):
        self.assertEqual(_mod._lengths(Dev(params={"l": P(2e-8, 2e-8)}), None), [2e-8])
        ls = _mod._lengths(Dev(params={"l": P(1e-7, 1e-3)}), None)
        self.assertEqual(len(ls), 8)
        self.assertEqual(ls[0], 1e-7)
        self.assertAlmostEqual(ls[-1] / 1e-7, 50)
        self.assertAlmostEqual(_mod._lengths(Dev(params={"l": P(1e-7, 2e-7)}), None)[-1], 2e-7)
        self.assertEqual(_mod._lengths(Dev(), [3e-7, 1e-7]), [1e-7, 3e-7])
        # an open-ended range (a documented lmin, no lmax): the generic 50 x lmin span, no invented bound
        open_ended = _mod._lengths(Dev(params={"l": P(5e-8, None)}), None)
        self.assertEqual((len(open_ended), open_ended[0]), (8, 5e-8))
        self.assertAlmostEqual(open_ended[-1] / 5e-8, 50)
        for d in (Dev(), Dev(params={"l": P()})):
            with self.assertRaisesRegex(ValueError, "lengths="):
                _mod._lengths(d, None)

    def test_finfet_normalisation(self):
        pdk = mock.Mock(scale=None)
        pl = _mod._plan(pdk, Dev(fin_width=5e-8), [1e-8], None, None, 27.0, 72, 12)
        self.assertEqual(pl["size"], {"nfin": 14})
        self.assertAlmostEqual(pl["norm"], 14 * 5e-8)
        pl = _mod._plan(pdk, Dev(fin_width=5e-8), [1e-8], None, 4, 27.0, 72, 12)
        self.assertAlmostEqual(pl["norm"], 4 * 5e-8)
        pl = _mod._plan(pdk, Dev(), [1e-8], None, None, 27.0, 72, 12)
        self.assertEqual((pl["size"], pl["norm"]), ({"w": 1e-6}, 1e-6))

    def test_polarity_and_vdd(self):
        pdk = mock.Mock(scale=None)
        with self.assertRaisesRegex(ValueError, "fake_n"):
            _mod._plan(pdk, Dev(vdd=None), [1e-7], None, None, 27.0, 72, 12)
        with self.assertRaisesRegex(ValueError, "polarity"):
            _mod._plan(pdk, Dev(polarity=""), [1e-7], None, None, 27.0, 72, 12)

    @unittest.skipIf(sprack is None, "needs sprack: the refusal is SPRack's")
    def test_unsupported_sim_is_sprack_error(self):
        """No simulator list here: SPRack's own refusal comes through unchanged, per device."""
        pdk = mock.Mock(scale=None)
        for sim in ("ltspice", "hspice", "nosuch"):
            (dev, err), = characterize_iter(pdk, [Dev(vdd=0.8)], sim=sim, cache_dir=False)
            self.assertIsInstance(err, sprack.SprackError, sim)
            self.assertIn(sim, str(err))

    def test_spectre_plots_are_joined_in_sweep_order(self):
        from gmidw.raw import Plot
        from array import array
        mk = lambda a: Plot("t", "p", "real", [("dc", "V"), ("x:gm", "S")], 2, [array("d", [0, 1]), array("d", a)])
        j = _mod._joined([mk([1, 2]), mk([3, 4])])
        self.assertEqual((j.points, list(j.vector("dc")), list(j.vector("x:gm"))), (4, [0, 1, 0, 1], [1, 2, 3, 4]))

    def test_scale(self):
        self.assertEqual(_mod._scale(mock.Mock(scale="1u")), 1e-6)
        self.assertEqual(_mod._scale(mock.Mock(scale=None)), 1.0)
        self.assertEqual(_mod._units(0.15e-6 / 1e-6), 0.15)

    @unittest.skipUnless(have_sky, "needs sprack and sky130A")
    def test_deck_text(self):
        pdk = sky()
        dev = pdk.devices["sky130_fd_pr__pfet_01v8"]
        pl = _mod._plan(pdk, dev, [1.5e-7, 5e-7], None, None, 40.0, 72, 12)
        with tempfile.TemporaryDirectory() as w:
            txt = Path(_mod._deck(pdk, pl, "ngspice", w)[0].inputs["netlist"]).read_text()
        for line in ("x1 d g 0 0 sky130_fd_pr__pfet_01v8", "l=0.15", "l=0.5", ".options scale=1u", ".temp 40",
                     ".dc Vg 0 -1.8 -0.025 Vd -0.15 -1.8 -0.15", "@m.x2.msky130_fd_pr__pfet_01v8[cgg]",
                     "@m.x1.msky130_fd_pr__pfet_01v8[id]"):
            self.assertIn(line, txt)
        self.assertIn('.lib "', txt)


@unittest.skipUnless(sprack, "needs sprack")
class CacheSources(unittest.TestCase):
    """The key follows every file the libraries read, includes too (no simulator: the run is mocked)."""
    def test_include_edit_misses(self):
        golden = Lut.load(ROOT / "golden/sky130/nfet_01v8.glut")
        manifest = {"name": "tiny", "dialect": "ngspice", "layouts": [{"probe": "m.lib"}], "corners": {"tt": [["m.lib", "tt"]]},
                    "define": {"CELLS": "{root}"}}
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "m.lib").write_text('.lib tt\n.model nch nmos level=54\n.include "$CELLS/cells.inc"\n.endl tt\n')
            (Path(d) / "cells.inc").write_text(".subckt cell a b\nR1 a b 1k\n.ends cell\n")
            cache = Path(d) / "cache"

            def run():
                pdk = sprack.PDK("tiny", root=d, cache_dir=str(Path(d) / "sp"), manifest=manifest)
                with mock.patch("sprack.tool_version", return_value="ngspice-0"), \
                        mock.patch.object(_mod, "_deck", return_value=(None,)), \
                        mock.patch.object(_mod, "_run", return_value=golden) as r:
                    characterize(pdk, [Dev(name="nch", short="nch")], lengths=[1e-6], width=1e-6, cache_dir=cache)
                return r.call_count
            self.assertEqual(run(), 1)
            self.assertEqual(run(), 0)   # hit
            (Path(d) / "cells.inc").write_text(".subckt cell a b\nR1 a b 2k\n.ends cell\n")   # same size, only the include changed
            self.assertEqual(run(), 1)   # miss
            self.assertEqual(run(), 0)


@unittest.skipUnless(have_sky, "needs ngspice, sprack and sky130A")
class Sky130(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.pdk = sky()

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_golden(self):
        for short in ("nfet_01v8", "pfet_01v8"):
            dev = self.pdk.devices[f"sky130_fd_pr__{short}"]
            t0 = time.time()
            got = characterize(self.pdk, [dev], lengths=LENGTHS, width=1e-6, cache_dir=self.tmp)[short]
            dt = time.time() - t0
            want = Lut.load(ROOT / f"golden/sky130/{short}.glut")
            for a in ("l", "vds", "vgs"):   # the golden's VDS axis was built as k * (vdd / 12): equal to rounding
                self.assertEqual(len(getattr(got, a)), len(getattr(want, a)))
                for x, y in zip(getattr(got, a), getattr(want, a)):
                    self.assertAlmostEqual(x, y, delta=1e-12 * max(1, abs(y)), msg=a)
            worst = 0.0
            for a in ("id_w", "gm_w", "gds_w", "cgg_w"):
                for x, y in zip(getattr(got, a), getattr(want, a)):
                    worst = max(worst, abs(x - y) / abs(y) if y else abs(x))
            print(f"\n{short}: max relative difference vs golden {worst:.3e}, {dt:.1f} s")
            self.assertLessEqual(worst, 1e-6)
            if short == "nfet_01v8":
                w = got.w(gm_id=15, l=0.5e-6, id=10e-6)
                print(f"nfet W = {w!r}")
                self.assertEqual(w, 3.8813910462992726e-06)
            self.assertIn("sky130A tt, 27 C, ngspice-", got.provenance)
            self.assertIn("OP values", got.provenance)

    def test_iterate_pdk(self):
        names = ["sky130_fd_pr__nfet_01v8_lvt", "sky130_fd_pr__pfet_01v8", "sky130_fd_pr__nfet_g5v0d10v5"]
        devs = [self.pdk.devices[n] for n in names]
        bad = self.pdk.devices["sky130_fd_pr__nfet_01v8"]._replace(vdd=None)
        out = dict((d.name, r) for d, r in characterize_iter(self.pdk, devs + [bad], cache_dir=self.tmp, vgs_steps=24))
        for d in devs:
            lut = out[d.name]
            self.assertIsInstance(lut, Lut, f"{d.name}: {lut}")
            self.assertEqual(lut.polarity, d.polarity)
            self.assertAlmostEqual(lut.vdd, d.vdd)
            print(f"\n{d.short}: L {lut.l[0]:.3g}..{lut.l[-1]:.3g} m, {len(lut.l)} lengths, vdd {lut.vdd}")
        self.assertIsInstance(out[bad.name], ValueError)
        self.assertIn(bad.name, str(out[bad.name]))
        with self.assertRaises(ValueError):
            characterize(self.pdk, [bad], cache_dir=False)

    def test_cache(self):
        dev = self.pdk.devices["sky130_fd_pr__nfet_01v8"]
        kw = dict(lengths=[5e-7, 1e-6], vgs_steps=12, vds_steps=3)
        d = Path(tempfile.mkdtemp(dir=self.tmp))
        first = characterize(self.pdk, [dev], cache_dir=d, **kw)["nfet_01v8"]
        files = list(d.glob("*.glut"))
        self.assertEqual(len(files), 1)
        with mock.patch("subprocess.run", side_effect=AssertionError("ngspice ran")):
            hit = characterize(self.pdk, [dev], cache_dir=d, **kw)["nfet_01v8"]
        self.assertEqual(hit.to_bytes(), first.to_bytes())
        # temp and corner miss
        characterize(self.pdk, [dev], cache_dir=d, temp=60.0, **kw)
        self.assertEqual(len(list(d.glob("*.glut"))), 2)
        if "ff" in self.pdk.corners:
            characterize(self.pdk, [dev], cache_dir=d, corner="ff", **kw)
            self.assertEqual(len(list(d.glob("*.glut"))), 3)
        # corrupt file is recomputed
        files[0].write_bytes(b"junk")
        again = characterize(self.pdk, [dev], cache_dir=d, **kw)["nfet_01v8"]
        self.assertEqual(again.to_bytes(), first.to_bytes())
        self.assertEqual(files[0].read_bytes(), first.to_bytes())
        # disabled: nothing written
        e = Path(tempfile.mkdtemp(dir=self.tmp)) / "never"
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(e)}):
            characterize(self.pdk, [dev], cache_dir=False, **kw)
        self.assertFalse(e.exists())

    def test_default_cache_dir(self):
        dev = self.pdk.devices["sky130_fd_pr__nfet_01v8"]
        x = Path(tempfile.mkdtemp(dir=self.tmp))
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(x)}):
            characterize(self.pdk, [dev], lengths=[1e-6], vgs_steps=6, vds_steps=2)
        self.assertEqual(len(list((x / "gmidw").glob("*.glut"))), 1)

    def test_failure_names_log(self):
        dev = self.pdk.devices["sky130_fd_pr__nfet_01v8"]
        real = _mod._deck

        def garbage(*a, **k):
            r = real(*a, **k)
            Path(r[0].inputs["netlist"]).write_text("garbage (")
            return r
        with mock.patch.object(_mod, "_deck", garbage):
            with self.assertRaisesRegex(RuntimeError, r"run\.log"):
                characterize(self.pdk, [dev], lengths=[1e-6], cache_dir=False)


def simulate(pdk, dev, lengths, width, biases, vds, sim="ngspice"):
    """{(l, vgs): {quantity: value}} of `.op` runs of one instance per length, W `width`, at each
    (l, vgs) of `biases`: the simulator asked directly, not through a table."""
    plan = _mod._plan(pdk, dev, lengths, width, None, 27.0, 72, 12)
    work = Path(tempfile.mkdtemp(prefix="gmidw_point_"))
    job, _, paths = _mod._deck(pdk, plan, sim, work, ops=True)
    names = ("id", "gm", "gds", "cgg", "vdsat")
    ctl = f".control\nalter Vd = {plan['sign'] * vds!r}\n"
    at = {l: p for l, p in zip(plan["lengths"], paths)}
    for l, vgs in biases:
        ctl += f"alter Vg = {plan['sign'] * vgs!r}\nop\n"
        # `print` takes the bare @m...[id]; a saved vector's name wraps it in i( ).
        ctl += "".join(f"print {sprack.vector_name(sprack.p(at[l], q), sim).removeprefix('i(').removesuffix(')')}\n"
                       for q in names)
    deck = Path(job.inputs["netlist"])
    deck.write_text(deck.read_text().replace(".end\n", ctl + ".endc\n.end\n"))
    sprack.run(job)
    log = Path(job.outputs["log"]).read_text()
    got = [abs(float(v)) for v in re.findall(r"^@\S+\[\w+\] = (\S+)", log, re.M)]
    assert len(got) == len(biases) * len(names), log[-2000:]
    shutil.rmtree(work, ignore_errors=True)
    return {b: dict(zip(names, got[k * len(names):])) for k, b in enumerate(biases)}


@unittest.skipUnless(have_sky, "needs ngspice, sprack and sky130A")
class PointSim(unittest.TestCase):
    """`gmid.point` against ngspice on sky130A: one nmos and one pmos, two lengths of which one is
    between the table's, three inversion levels. The tolerances are what the README states."""

    TOL = {"gm_id": 0.04, "jd": 0.15, "gain": 0.28, "ft": 0.10, "cgg_w": 0.03, "vdsat": 0.05}
    ON_GRID = dict.fromkeys(TOL, 0.01)

    def test_rows_match_the_simulator(self):
        from gmidw import Library
        pdk, ls, levels = sky(), [0.5e-6, 0.7e-6], [8, 14, 20]
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        devs = {s: pdk.devices[f"sky130_fd_pr__{s}"] for s in ("nfet_01v8", "pfet_01v8")}
        for short, lut in characterize(pdk, devs.values(), lengths=LENGTHS, width=1e-6, cache_dir=False).items():
            self.assertIsNotNone(lut.vdsat, short)
            lut.save(root / f"{short}.glut")
        (root / "gmid.chars").write_text("".join(f"device {s}\n  lut {s}.glut\n" for s in devs))
        lib = Library(str(root))
        worst = {}
        for short, dev in devs.items():
            lut = lib.tables[short]
            a = lib.points({"device": short, "by": "gm_id", "at": levels, "l": ls, "id": "10u", "vds": None})
            self.assertEqual(a["extrapolated"], 0)
            biases = {(r["l"], r["gm_id"]): lut.at("gm_id", r["gm_id"], l=r["l"]) for r in a["rows"]}
            sims = simulate(pdk, dev, ls, 1e-6, [(l, p.vgs) for (l, _), p in biases.items()], lut.vds_nom)
            for r in a["rows"]:
                s = sims[(r["l"], biases[(r["l"], r["gm_id"])].vgs)]
                want = {"gm_id": s["gm"] / s["id"], "jd": s["id"] / 1e-6, "gain": s["gm"] / s["gds"],
                        "ft": s["gm"] / (2 * math.pi * s["cgg"]), "cgg_w": s["cgg"] / 1e-6, "vdsat": s["vdsat"]}
                for q, v in want.items():
                    err = abs(r[q] / v - 1)
                    key = (short, "grid" if r["l"] == 0.5e-6 else "between", q)
                    worst[key] = max(worst.get(key, 0), err)
        print()
        for (short, where, q), err in sorted(worst.items()):
            print(f"gmid.point {short} {where:8} {q:6} worst {100 * err:.2f} %")
        for (short, where, q), err in worst.items():
            self.assertLessEqual(err, (self.ON_GRID if where == "grid" else self.TOL)[q], (short, where, q))


@unittest.skipUnless(have_ihp, "needs ngspice, sprack and IHP-Open-PDK in ~/pdks")
class Ihp(unittest.TestCase):
    def test_lv_nmos(self):
        pdk = sprack.PDK("ihp-sg13g2", root=str(IHP))
        dev = pdk.devices["sg13_lv_nmos"]
        with tempfile.TemporaryDirectory() as d:
            lut = characterize(pdk, [dev], lengths=[0.13e-6, 0.5e-6, 2e-6], cache_dir=d)["sg13_lv_nmos"]
        lo, hi = lut.gm_id_range(1)
        pt = lut.point(gm_id=(lo + hi) / 2, l=0.5e-6)
        print(f"\nIHP sg13_lv_nmos: gm/Id range at L=0.5u {lo:.1f}..{hi:.1f}; mid gm/Id {(lo + hi) / 2:.1f}: gain {pt.gain:.1f}, ft {pt.ft:.3g} Hz, vgs {pt.vgs:.3f}")
        self.assertGreater(hi, 15)
        self.assertLess(hi, 45)
        self.assertGreater(pt.gain, 1)
        self.assertGreater(pt.ft, 1e8)


GF180 = Path(os.environ.get("GF180_ROOT") or Path.home() / "pdks/gf180mcu_fd_pr")
FREEPDK45 = Path(os.environ.get("FREEPDK45_ROOT") or Path.home() / "pdks/FreePDK45")


def _mid(lut, l):
    return lut.point(gm_id=10, l=l)


@unittest.skipUnless(HAVE_SIM and (GF180 / "models/ngspice/sm141064.spice").exists(), "needs ngspice, sprack and the gf180mcu_fd_pr checkout ($GF180_ROOT)")
class Gf180(unittest.TestCase):
    """Blind kit: a width bin above 1 um (10 V asym), a subcircuit sharing its model's name (nvt), BSIM4 4.6 cgg."""
    def test_every_mosfet(self):
        pdk = sprack.PDK("gf180mcuD", root=str(GF180))
        devs = [d for d in pdk.devices.values() if d.cls in ("nmos", "pmos")]
        self.assertEqual(len(devs), 13)
        luts = characterize(pdk, devs, lengths=[3e-6, 6e-6], vgs_steps=24, vds_steps=4, cache_dir=False)
        self.assertEqual(len(luts), 13)
        for n in ("nfet_06v0_nvt", "pfet_06v0", "nfet_10v0_asym"):   # 4.6 cards: cgg only from .op
            self.assertGreater(_mid(luts[n], 4e-6).ft, 1e6, n)
        self.assertLess(_mid(luts["nfet_06v0_nvt"], 4e-6).vgs, 0.3)   # native: low threshold
        self.assertGreater(_mid(luts["nfet_10v0_asym"], 4e-6).gain, 100)


@unittest.skipUnless(HAVE_SIM and (FREEPDK45 / "FreePDK45/ncsu_basekit/models/hspice/hspice_nom.include").exists(), "needs ngspice, sprack and the FreePDK45 checkout ($FREEPDK45_ROOT)")
class FreePdk45(unittest.TestCase):
    """Blind kit: unbinned cards (length range from the manifest), threshold flavours, THKOX with no documented VDD."""
    def test_flavours(self):
        pdk = sprack.PDK("FreePDK45", root=str(FREEPDK45))
        devs = [d for d in pdk.devices.values() if d.cls in ("nmos", "pmos")]
        by = {d.short: r for d, r in characterize_iter(pdk, devs, vgs_steps=24, vds_steps=4, cache_dir=False)}
        self.assertEqual({n for n, r in by.items() if isinstance(r, Exception)}, {"NMOS_THKOX", "PMOS_THKOX"})
        for pol in ("NMOS", "PMOS"):
            v = [_mid(by[f"{pol}_{f}"], 2.5e-7).vgs for f in ("VTL", "VTG", "VTH")]
            self.assertLess(v[0], v[1])
            self.assertLess(v[1], v[2])


ASAP7 = Path(os.environ.get("ASAP7_ROOT") or Path.home() / "pdks/asap7_pdk_r1p7")
_OSDI = Path("/nix/store/w0z7nrbnj1f04qkk9kkig8r1s6ibfjaz-bsimcmg-osdi/bsimcmg.osdi")
if not os.environ.get("BSIMCMG_OSDI") and _OSDI.exists():
    os.environ["BSIMCMG_OSDI"] = str(_OSDI)
have_asap7 = HAVE_SIM and (ASAP7 / "models/hspice/7nm_TT.pm").exists() and Path(os.environ.get("BSIMCMG_OSDI", "/nonexistent")).exists()


@unittest.skipUnless(have_asap7, "needs ngspice, sprack, the ASAP7 kit ($ASAP7_ROOT) and the BSIM-CMG OSDI module ($BSIMCMG_OSDI)")
class Asap7(unittest.TestCase):
    """FinFETs through ngspice + OSDI: instance `n1 d g 0 0 <model> l=21n nfin=14`, OP values @n1[ids|gm|gds|cgg]."""
    @classmethod
    def setUpClass(cls):
        cls.pdk = sprack.PDK("asap7", root=str(ASAP7))
        cls.devs = list(cls.pdk.devices.values())
        # VDD 0.7: 70 VGS steps and 7 VDS steps both land on 0.4 V (index 40 and 4)
        cls.luts = characterize(cls.pdk, cls.devs, temp=25.0, vgs_steps=70, vds_steps=7, cache_dir=False)

    def test_all_characterize(self):
        self.assertEqual(len(self.luts), 8)
        for d in self.devs:
            lut = self.luts[d.short]
            self.assertEqual((lut.polarity, list(lut.l)), (d.polarity, [2.1e-8]), d.name)
            self.assertGreater(max(lut.id_w), 0)

    def _terminal_current(self, model, v):
        """ngspice's own drain current on a direct .op deck at VGS = VDS = v (14 fins, 21 nm, 25 C)."""
        c = sprack.Circuit("op", self.pdk)
        getattr(c, model)("1", "d", "g", "0", "0", l=2.1e-8, nfin=14)
        c.V("g", "g", "0", v)
        c.V("d", "d", "0", v)
        c.options(tnom=25)
        c.temp(25.0)
        c.op()
        with tempfile.TemporaryDirectory() as d:
            net = str(c.netlist("ngspice")).replace(".end\n", ".control\nset numdgt=10\nrun\nprint i(vd)\n.endc\n.end\n")
            (Path(d) / "t.sp").write_text(net)
            out = subprocess.run(["ngspice", "-b", "t.sp"], cwd=d, capture_output=True, text=True).stdout
        return abs(float(re.search(r"^i\(vd\) = (\S+)", out, re.M)[1]))

    def test_rvt_current(self):
        # Oracle: ngspice's own terminal current on a direct .op deck. The module/card pair itself is
        # checked against Xyce by SpiceRack's test_pdk_bsimcmg_asap7. The old Rust README's 6.284561e-5 A
        # came from a different card and module (through ESPice), so it is no oracle here.
        for model, v in (("nmos_rvt", 0.4), ("pmos_rvt", -0.4)):
            with self.subTest(model):
                lut = self.luts[model]
                ng = len(lut.vgs)
                self.assertAlmostEqual(lut.vgs[40], 0.4)
                self.assertAlmostEqual(lut.vds[3], 0.4)
                i = lut.id_w[3 * ng + 40] * 14 * self.pdk.devices[model].fin_width
                self.assertAlmostEqual(i / self._terminal_current(model, v), 1, delta=1e-3)

    @unittest.skipUnless(have_sim("xyce") and have_sim("vacask"), "needs Xyce ($SPRACK_XYCE) and VACASK ($SPRACK_VACASK)")
    def test_simulators_agree(self):
        """The same BSIM-CMG card through ngspice, Xyce and VACASK: one table (above the subthreshold floor,
        where Xyce's lead current adds its gmin)."""
        dev = self.pdk.devices["nmos_rvt"]
        ref = self.luts["nmos_rvt"]
        for sim in ("xyce", "vacask"):
            lut = characterize(self.pdk, [dev], temp=25.0, vgs_steps=70, vds_steps=7, cache_dir=False, sim=sim)["nmos_rvt"]
            for q in ("id_w", "gm_w", "gds_w", "cgg_w"):
                a, b = getattr(ref, q), getattr(lut, q)
                worst = max(abs(x - y) / abs(x) for x, y in zip(a, b) if x > 1e-2 * max(a))
                print(f"\nASAP7 nmos_rvt {sim} vs ngspice {q}: worst relative difference {worst:.2e}")
                self.assertLess(worst, 1e-5, (sim, q))

    def test_polarity(self):
        n, p = self.luts["nmos_rvt"], self.luts["pmos_rvt"]
        self.assertEqual((n.polarity, p.polarity), ("n", "p"))
        # axes and values are magnitudes, so a PMOS (negative VGS/VDS/Id in the deck) reads like an NMOS
        self.assertTrue(p.vgs[-1] == n.vgs[-1] == 0.7 and all(x > 0 for x in p.id_w))
        self.assertTrue(0.5 < max(p.id_w) / max(n.id_w) < 1.0)

    def test_fins_and_flavours(self):
        for pol in ("nmos", "pmos"):
            rows = {}
            for flavour in ("rvt", "lvt", "slvt", "sram"):
                dev = self.pdk.devices[f"{pol}_{flavour}"]
                lut = self.luts[dev.short]
                lo, hi = lut.gm_id_range(0)
                pt = lut.point(gm_id=10, l=21e-9)
                nfin = math.ceil(lut.w(gm_id=10, l=21e-9, id=100e-6) / dev.fin_width)
                rows[flavour] = (lo, hi, pt.vgs, pt.gain, pt.ft, nfin)
                print(f"\nASAP7 {pol}_{flavour}: gm/Id {lo:.1f}..{hi:.1f}; at gm/Id 10: vgs {pt.vgs:.3f}, gain {pt.gain:.1f}, ft {pt.ft / 1e9:.0f} GHz, fins for 100 uA {nfin}")
                with self.subTest(f"{pol}_{flavour}"):
                    self.assertTrue(1 <= nfin <= 200 and 15 < hi < 45 and 3 < pt.gain < 100 and 1e10 < pt.ft < 1e13, rows[flavour])
            # a lower threshold needs less |VGS| for the same gm/Id: slvt < lvt < rvt < sram
            vg = {k: v[2] for k, v in rows.items()}
            with self.subTest(f"{pol} threshold order"):
                self.assertLess(vg["slvt"], vg["lvt"])
                self.assertLess(vg["lvt"], vg["rvt"])
                self.assertLess(vg["rvt"], vg["sram"])


@unittest.skipUnless(sprack and have_sim("xyce") and have_sky, "needs Xyce ($SPRACK_XYCE), sprack and sky130A")
class XyceBsim4(unittest.TestCase):
    def test_cgg_refused(self):
        """Xyce's BSIM4 has no cgg (and no cgb to sum with cgs and cgd): refused, never estimated."""
        pdk = sky()
        dev = pdk.devices["sky130_fd_pr__nfet_01v8"]
        with self.assertRaisesRegex(RuntimeError, "xyce does not report cgg.*another simulator"):
            characterize(pdk, [dev], sim="xyce", lengths=[5e-7], vgs_steps=6, vds_steps=2, cache_dir=False)


@unittest.skipUnless(sprack and have_sim("vacask") and shutil.which("ngspice"), "needs VACASK ($SPRACK_VACASK), ngspice and sprack")
class VacaskBsim4(unittest.TestCase):
    def test_gm_oracle_refuses(self):
        """VACASK's BSIM4 gm opvar is about half its own id slope: the consistency check refuses the table."""
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "m.lib").write_text(".lib tt\n.model nch nmos level=54 version=4.5 vth0=0.4 toxe=4e-9 u0=0.03 vsat=1e5\n.endl tt\n")
            man = {"name": "tiny", "dialect": "ngspice", "layouts": [{"probe": "m.lib"}], "corners": {"tt": [["m.lib", "tt"]]}, "define": {}}
            pdk = sprack.PDK("tiny", root=d, cache_dir=str(Path(d) / "sp"), manifest=man)
            dev = Dev(name="nch", short="nch", kind="model", inner=None, vdd=1.8, params={})
            kw = dict(lengths=[1e-6], width=1e-6, vgs_steps=18, vds_steps=3, cache_dir=False)
            characterize(pdk, [dev], **kw)   # ngspice: fine
            with self.assertRaisesRegex(RuntimeError, r"vacask reports gm = 0\.[45]\d* x the slope"):
                characterize(pdk, [dev], sim="vacask", **kw)


class Oracle(unittest.TestCase):
    """The gm / gds consistency check on a made-up table (no simulator)."""
    def table(self, gm_scale=1.0, gds_scale=1.0, nd=12):
        ng, vdd = 40, 1.0
        vgs = [vdd * k / ng for k in range(ng + 1)]
        vds = [vdd * j / nd for j in range(1, nd + 1)]
        f = lambda g, d: max(g - 0.3, 0) ** 2 * (1 + 0.1 * d)
        i = [f(g, d) for d in vds for g in vgs]
        gm = [gm_scale * 2 * max(g - 0.3, 0) * (1 + 0.1 * d) for d in vds for g in vgs]
        gds = [gds_scale * max(g - 0.3, 0) ** 2 * 0.1 for d in vds for g in vgs]
        return {"id": i, "gm": gm, "gds": gds}, vgs, vds

    def test_consistent_passes(self):
        g, d = _mod._consistent(*self.table(), 1, "fake")
        self.assertAlmostEqual(g, 1.0, delta=0.03)
        self.assertAlmostEqual(d, 1.0, delta=0.03)

    def test_half_gm_refused(self):
        with self.assertRaisesRegex(RuntimeError, r"fake reports gm = 0\.5"):
            _mod._consistent(*self.table(gm_scale=0.5), 1, "fake")

    def test_gds_refused_unless_grid_too_coarse(self):
        with self.assertRaisesRegex(RuntimeError, "gds"):
            _mod._consistent(*self.table(gds_scale=2.0), 1, "fake")
        _mod._consistent(*self.table(gds_scale=2.0, nd=4), 1, "fake")   # 4 VDS steps: no verdict on gds


if __name__ == "__main__":
    unittest.main()


class SilentZeros(unittest.TestCase):
    """Oracle: a model that answers zeros (a name it does not have) must fail loudly, never build a zero table."""

    def plot(self, **vectors):
        from array import array
        from gmidw.raw import Plot
        names = list(vectors)
        return Plot("t", "dc", "real", [(n, "x") for n in names], 3, [array("d", vectors[n]) for n in names])

    def test_drain_current_under_either_name(self):
        from gmidw.characterize import _drain
        names = ["i(@n1[id])", "i(@n1[ids])"]
        self.assertEqual(_drain(self.plot(**{names[0]: [0, 0, 0], names[1]: [1, 2, 3]}), names), [1, 2, 3])
        self.assertEqual(_drain(self.plot(**{names[0]: [4, 5, 6], names[1]: [0, 0, 0]}), names), [4, 5, 6])

    def test_all_zero_or_missing_is_an_error(self):
        from gmidw.characterize import _drain, _filled
        with self.assertRaisesRegex(RuntimeError, "none of"):
            _drain(self.plot(**{"i(@m1[id])": [0, 0, 0], "i(@m1[ids])": [0, 0, 0]}), ["i(@m1[id])", "i(@m1[ids])"])
        with self.assertRaisesRegex(RuntimeError, "all zeros"):
            _filled(self.plot(**{"@m1[cgg]": [0, 0, 0]}), "@m1[cgg]")
        with self.assertRaisesRegex(RuntimeError, "no @m1"):
            _filled(self.plot(**{"@m1[gm]": [1, 1, 1]}), "@m1[gds]")
