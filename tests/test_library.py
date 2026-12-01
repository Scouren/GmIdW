"""The Schemify-facing library: expression functions and tools over a project's `gmid.chars`,
checked against `Lut` itself (the oracle), the 90 calls of golden/schemify_calls.tsv, and the
failures Schemify shows its users."""
import _src  # noqa: F401  (makes `gmidw` importable from a checkout)
import json
import math
import shutil
import tempfile
import unittest
from pathlib import Path

from gmidw import Bad, Library, Lut

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures/schemify/ota/gmid"
CHARS = "device nfet_01v8\n  lut nfet_01v8.glut\n\ndevice pfet_01v8\n  lut pfet_01v8.glut\n"


def project(chars=CHARS, tables=("nfet_01v8", "pfet_01v8")) -> str:
    """A project directory with the sample tables and a chars file; the caller removes it."""
    root = tempfile.mkdtemp(prefix="gmidw_lib_")
    for t in tables:
        shutil.copy(FIX / f"{t}.glut", root)
    Path(root, "gmid.chars").write_text(chars)
    return root


def close(a, b):
    return a == b or abs(a - b) <= 1e-9 * abs(b)


class LibraryCase(unittest.TestCase):
    def setUp(self):
        self.root = project()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.lib = Library(self.root)
        self.nfet = Lut.load(FIX / "nfet_01v8.glut")

    def code(self, f, *a):
        with self.assertRaises(Bad) as c:
            f(*a)
        return c.exception.code, c.exception.msg

    def test_golden_calls(self):
        rows = [r.split("\t") for r in (HERE / "golden/schemify_calls.tsv").read_text().splitlines()
                if r and not r.startswith("#")]
        self.assertEqual(len(rows), 90)
        for name, dev, key, l, extra, vds, want in rows:
            args = [dev, float(key), float(l)] + [float(v) for v in (extra, vds) if v != "-"]
            got = self.lib.call(name.removeprefix("gmid."), args)
            self.assertTrue(close(got, float(want)), (name, args, got, want))

    def test_functions_match_the_lut(self):
        p = self.nfet.point(gm_id=15, l=0.5e-6)
        c = self.lib.call
        self.assertEqual(c("w", ["nfet_01v8", 15, 0.5e-6, 10e-6]), self.nfet.w(gm_id=15, l=0.5e-6, id=10e-6))
        self.assertEqual(c("vgs", ["nfet_01v8", 15, 0.5e-6]), p.vgs)
        self.assertEqual(c("ft", ["nfet_01v8", 15, 0.5e-6]), p.ft)
        self.assertTrue(close(c("gds", ["nfet_01v8", 15, 0.5e-6, 1e-5]), 15 * 1e-5 / p.gain))
        q = self.nfet.point(jd=p.jd, l=0.5e-6)
        self.assertEqual(c("gm_id_jd", ["nfet_01v8", p.jd, 0.5e-6]), q.gm_id)
        r = self.nfet.point(gm_w=p.gm_w, l=0.5e-6)
        self.assertEqual(c("id_gmw", ["nfet_01v8", p.gm_w, 0.5e-6, 1e-4]), 1e-4 / r.gm_id)
        self.assertEqual(c("l", ["nfet_01v8", 1e-9]), self.nfet.l[0])
        self.assertEqual(c("gain_at", ["nfet_01v8", 15, 0.5e-6, 0.6]),
                         self.nfet.point(gm_id=15, l=0.5e-6, vds=0.6).gain)

    def test_at_names_the_key(self):
        self.assertEqual(self.nfet.at("jd", 2.5, l=5e-7), self.nfet.point(jd=2.5, l=5e-7))
        with self.assertRaises(ValueError):
            self.nfet.at("gm", 1, l=5e-7)

    def test_the_three_lookups(self):
        for tool, key, x, cols in (("gmid.lookup", "gm_id", 15, ("vgs", "jd", "gain", "ft")),
                                   ("idw.lookup", "jd", 2.5, ("vgs", "gm_id", "gain", "ft")),
                                   ("gmw.lookup", "gm_w", 40, ("vgs", "gm_id", "jd", "gain", "ft"))):
            got, reads = self.lib.tool(tool, {"device": "nfet_01v8", key: x, "l": 5e-7, "vds": None})
            p = self.nfet.at(key, x, l=5e-7)
            self.assertEqual(list(got), ["device", key, "l", *cols])
            for c in cols:
                self.assertEqual(got[c], getattr(p, c), (tool, c))
            self.assertEqual(reads, [])
            at, _ = self.lib.tool(tool, {"device": "nfet_01v8", key: x, "l": 5e-7, "vds": 0.6})
            self.assertEqual(at["vgs"], self.nfet.at(key, x, l=5e-7, vds=0.6).vgs)
            json.dumps(got)                    # an answer is JSON

    def test_size(self):
        got, _ = self.lib.tool("gmid.size", {"device": "nfet_01v8", "gm_id": 15, "l": 5e-7, "id": 1e-5})
        self.assertEqual(list(got), ["device", "gm_id", "l", "vgs", "jd", "gain", "ft", "w", "gm", "gds", "id"])
        self.assertEqual(got["w"], self.nfet.w(gm_id=15, l=5e-7, id=1e-5))
        self.assertTrue(close(got["gm"], 15e-5))
        self.assertAlmostEqual(got["w"], 3.8814e-6, delta=1e-10)

    def points(self, **kw):
        return self.lib.tool("gmid.point", {"device": "nfet_01v8", "by": "gm_id", "at": ["8", "15"],
                                            "l": ["0.5u"], "id": None, "vds": None, **kw})[0]

    def test_point_rows_are_the_table_s(self):
        got = self.points(l=["0.5u", "1u"], id="10u")
        self.assertEqual([(r["l"], r["gm_id"]) for r in got["rows"]],
                         [(l, g) for l in (5e-7, 1e-6) for g in (8, 15)])
        for r in got["rows"]:
            p = self.nfet.point(gm_id=r["gm_id"], l=r["l"])
            for q, v in (("jd", p.jd), ("gm_w", p.gm_w), ("vgs", p.vgs), ("ft", p.ft), ("gain", p.gain),
                         ("cgg_w", p.cgg_w), ("w", 1e-5 / p.jd), ("gm", p.gm_id * 1e-5)):
                self.assertAlmostEqual(r[q] / v, 1, delta=1e-5, msg=q)
            self.assertIsNone(r["vdsat"])                        # a version 2 table: never an estimate
            self.assertFalse(r["extrapolated"])
            self.assertLessEqual(set(r) - {"extrapolated"}, set(got["units"]))
        self.assertEqual(len(got["notes"]), 1)
        self.assertIn("no vdsat", got["notes"][0])
        self.assertNotIn("w", self.points()["rows"][0])          # no current, no width

    def test_point_by_every_key_finds_the_same_point(self):
        a = self.points(at=[15], id=1e-5)["rows"][0]
        for by, x in (("jd", a["jd"]), ("gm_w", a["gm_w"]), ("width", a["w"])):
            b = self.points(by=by, at=[x], id=1e-5)["rows"][0]
            for q in ("gm_id", "jd", "w", "vgs", "gain", "ft"):
                self.assertAlmostEqual(a[q] / b[q], 1, delta=2e-3, msg=(by, q))

    def test_point_never_extrapolates(self):
        got = self.points(at=["15", "400"], l=["0.5u", "9u", "5n"])
        self.assertEqual(got["extrapolated"], 5)
        for r in got["rows"]:
            outside = r["gm_id"] == 400 or r["l"] != 5e-7
            self.assertEqual(r["extrapolated"], outside)
            if outside:
                self.assertEqual(set(r), {"l", "gm_id", "extrapolated", "why"})
        self.assertIn("gm_id 1.", got["rows"][1]["why"])         # what does answer
        self.assertIn("1.5e-07 to 8e-06 m", got["rows"][2]["why"])
        span = got["range"]["gm_id"]
        self.assertEqual([s["min"] is None for s in span], [False, True, True])
        self.assertEqual(self.points(vds="9")["extrapolated"], 2)
        self.assertEqual(self.points(by="width", at=["1n"], id="1")["extrapolated"], 1)

    def test_the_range_is_what_answers(self):
        for lut in (self.nfet, Lut.load(FIX / "pfet_01v8.glut")):
            for key in ("gm_id", "jd", "gm_w"):
                for l in (1.5e-7, 3.1e-7, 5e-7, 7e-7, 8e-6):
                    for vds in (None, 0.15, 0.4, 1.8):
                        lo, hi = lut.key_range(key, l=l, vds=vds)
                        for x in (lo * (1 + 1e-9), hi * (1 - 1e-9), (lo * hi) ** 0.5):
                            lut.at(key, x, l=l, vds=vds)
                        for x in (lo * (1 - 1e-6), hi * (1 + 1e-6)):
                            with self.assertRaises(ValueError, msg=(key, l, vds, x, lo, hi)):
                                lut.at(key, x, l=l, vds=vds)

    def test_point_notes_a_length_between_the_characterized_ones(self):
        got = self.points(l=["0.5u", "0.7u"])
        self.assertIn("l 7e-07 is between", got["notes"][0])
        self.assertIn(5e-7, got["l_grid"])
        self.assertNotIn("between", self.points()["notes"][0])

    def test_point_numbers(self):
        self.assertEqual(self.points(l=["500n"])["rows"], self.points(l=[5e-7])["rows"])
        self.assertEqual(self.points(id="10u")["rows"], self.points(id=1e-5)["rows"])
        for kw, word in (({"at": ["1M"]}, "'1M'"), ({"at": ["x"]}, "is not a number"), ({"at": ["0"]}, "positive"),
                         ({"l": ["0.5um"]}, "is not a number"), ({"at": []}, "1 to 64"),
                         ({"at": ["15"] * 33, "l": ["1u"] * 2}, "1 to 64"), ({"by": "w"}, "by is one of"),
                         ({"at": ["1..2"]}, "is not a number"), ({"at": [True]}, "is not a number"),
                         ({"by": "width"}, "needs id"), ({"device": "nch"}, "devices are nfet_01v8, pfet_01v8")):
            code, msg = self.code(lambda: self.points(**kw))
            self.assertEqual(code, "X010")
            self.assertIn(word, msg, kw)
        self.assertEqual(len(self.points(at=["15"] * 32, l=["0.5u", "1u"])["rows"]), 64)

    def test_failures(self):
        c = self.lib.call
        self.assertEqual(self.code(c, "w", ["nfet_01v8", 15, 5e-7])[0], "X008")
        self.assertEqual(self.code(c, "vgs", [1, 15, 5e-7])[0], "X003")
        self.assertEqual(self.code(c, "vgs", ["nfet_01v8", "x", 5e-7])[0], "X003")
        self.assertEqual(self.code(c, "vgs", ["nope", 15, 5e-7]), ("X010", "gmid.vgs: no table for device `nope`"))
        self.assertIn("L is outside", self.code(c, "vgs", ["nfet_01v8", 15, 5e-9])[1])
        self.assertIn("not reachable", self.code(c, "vgs", ["nfet_01v8", 400, 5e-7])[1])
        self.assertIn("VDS is outside", self.code(c, "vgs_at", ["nfet_01v8", 15, 5e-7, 9])[1])
        self.assertIn("scale argument", self.code(c, "w", ["nfet_01v8", 15, 5e-7, 0])[1])
        self.assertEqual(self.code(c, "nope", [])[0], "X010")

    def test_tool_failures(self):
        t = self.lib.tool
        _, msg = self.code(t, "gmid.lookup", {"device": "nch", "gm_id": 15, "l": 5e-7})
        self.assertIn("no table for device `nch`", msg)
        self.assertIn("devices are nfet_01v8, pfet_01v8", msg)
        self.assertEqual(self.code(t, "gmid.lookup", {"device": "nfet_01v8", "gm_id": 0, "l": 5e-7})[1],
                         "gm_id and l are positive (gm/Id in 1/V, L in metres, e.g. 5e-7)")
        self.assertIn("jd and l", self.code(t, "idw.lookup", {"device": "nfet_01v8", "l": 5e-7})[1])
        self.assertIn("gm_w and l", self.code(t, "gmw.lookup", {"device": "nfet_01v8", "gm_w": -1, "l": 5e-7})[1])
        self.assertIn("id is a positive", self.code(t, "gmid.size", {"device": "nfet_01v8", "gm_id": 15, "l": 5e-7})[1])
        self.assertIn("vds is", self.code(t, "gmid.lookup", {"device": "nfet_01v8", "gm_id": 15, "l": 5e-7, "vds": "x"})[1])
        self.assertIn("L is outside", self.code(t, "gmid.lookup", {"device": "nfet_01v8", "gm_id": 15, "l": 5e-9})[1])
        self.assertIn("is characterised", self.code(t, "gmid.lookup", {"device": "nfet_01v8", "gm_id": 400, "l": 5e-7})[1])
        self.assertEqual(self.code(t, "nope.tool", {})[0], "X010")

    def test_reload_keeps_a_table_that_no_longer_reads(self):
        self.assertEqual(self.lib.reload(), 2)
        Path(self.root, "nfet_01v8.glut").write_bytes(b"GLUT")
        self.assertEqual(self.lib.reload(), 2)               # the loaded table stays
        self.lib.call("vgs", ["nfet_01v8", 15, 5e-7])
        Path(self.root, "gmid.chars").write_text("device pfet_01v8\n  lut pfet_01v8.glut\n")
        self.assertEqual(self.lib.reload(), 1)               # a removed record goes
        self.assertEqual(self.code(self.lib.call, "vgs", ["nfet_01v8", 15, 5e-7])[0], "X010")

    def test_declared_functions(self):
        d = {f["name"]: f["arity"] for f in self.lib.declared()}
        self.assertEqual(len(d), 2 * (7 + 7 + 8) + 1)
        self.assertEqual(d["w"], [4, 4])
        self.assertEqual(d["w_at"], [5, 5])
        self.assertEqual(d["vgs_jd"], [3, 3])
        self.assertEqual(d["l"], [2, 2])


class CharacterizeCase(unittest.TestCase):
    """`characterize` with SpiceRack and the simulator replaced: what it writes, reports and says."""

    def setUp(self):
        import sys
        import types
        self.root = project("device d\n  pdk k\n  cell c\n  lut out/d.glut\n"
                            "device e\n  pdk k\n  cell c\n  sim boom\n", tables=())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.table = Lut.load(FIX / "nfet_01v8.glut")
        sprack = types.ModuleType("sprack")

        class Dev:
            short = name = "d"

        class PDK:
            def __init__(self, name):
                self.devices = {"c": Dev()}

            def sources(self, dialect=None):
                return [("/kit/models/a.lib", "x"), ("/kit/b.inc", "y")]

        sprack.PDK = PDK
        self.saved = sys.modules.get("sprack")
        sys.modules["sprack"] = sprack
        self.addCleanup(lambda: sys.modules.pop("sprack") if self.saved is None
                        else sys.modules.__setitem__("sprack", self.saved))

    def run_(self, pdk, devs, **kw):
        if kw["sim"] == "boom":
            raise RuntimeError("simulator failed")
        return {"d": self.table}

    def test_writes_reloads_and_reports_the_kit_files(self):
        Path(self.root, "gmid.chars").write_text("device d\n  pdk k\n  cell c\n  lut out/d.glut\n")
        lib = Library(self.root)
        seen = []
        got, reads = lib.characterize(seen.append, run=self.run_)
        self.assertEqual(got["devices"], 1)
        self.assertEqual(reads, ["/kit/models/a.lib", "/kit/b.inc"])
        self.assertEqual(seen, ["characterizing d"])
        self.assertTrue(got["log"][0].startswith("d: 8 lengths, 73 VGS points -> "))
        self.assertEqual(Lut.load(Path(self.root, "out/d.glut")).to_bytes(), self.table.to_bytes())
        self.assertIn("vgs", lib.lookup("gmid.lookup", {"device": "d", "gm_id": 15, "l": 5e-7}))

    def test_a_failed_run_still_reports_what_it_read(self):
        lib = Library(self.root)
        with self.assertRaises(Bad) as c:
            lib.characterize(run=self.run_)
        self.assertEqual(c.exception.code, "X010")
        self.assertIn("simulator failed", c.exception.msg)
        self.assertEqual(c.exception.reads[:2], ["/kit/models/a.lib", "/kit/b.inc"])

    def test_no_record_names_a_kit(self):
        Path(self.root, "gmid.chars").write_text("device d\n")
        with self.assertRaises(Bad) as c:
            Library(self.root).characterize()
        self.assertIn("names a `pdk` and a `cell`", c.exception.msg)


if __name__ == "__main__":
    unittest.main()
