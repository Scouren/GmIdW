"""Port of the table/query tests of src/lut.rs and src/lib.rs (registry/arity/text-argument
tests are Schemify plugin glue and not ported)."""
import _src  # noqa: F401  (makes `gmidw` importable from a checkout)
import math
import unittest
from array import array
from pathlib import Path

import ekv
from gmidw import Lut, Miss, Point

FIX = Path(__file__).resolve().parent / "fixtures/schemify/ota/gmid"


def rel(a, b):
    return abs(a - b) / abs(b)


def f32(x):
    return array("f", [x])[0]


def table(name, polarity, gm_w, id_w, vgs, l=(1e-6,)):
    n = len(gm_w)
    return Lut.from_arrays(name, polarity, 1.0, 0.5, "", list(l), [0.5], vgs,
                           id_w, gm_w, [1.0] * n, [1.0] * n)


def row_lut(id_w, gm_id):
    """One-row table on VGS 0..1 V in 0.1 V with the given Id/W and gm/Id per VGS point."""
    n = len(id_w)
    return table("row", "n", [f32(i * g) for i, g in zip(id_w, gm_id)], id_w, [0.1 * k for k in range(n)])


def derived(p, id):
    """The sized quantities of one point, as lib.rs eval derives them (id in A)."""
    return dict(vgs=p.vgs, w=id / p.jd, gm=p.gm_id * id, gds=p.gm_id * id / p.gain,
                gain=p.gain, ft=p.ft)


class Base(unittest.TestCase):
    def miss(self, kind, **kw):
        with self.assertRaises(Miss) as c:
            self.lut.point(**kw)
        self.assertEqual(c.exception.kind, kind, kw)


class Format(Base):
    def setUp(self):
        self.lut = ekv.lut(ekv.Ekv(), "nsynth")

    def test_round_trips_and_rejects_every_truncation(self):
        b = self.lut.to_bytes()
        self.assertEqual(Lut.from_bytes(b), self.lut)
        # ponytail: every length in the header/axes, then a stride through the body; all 196k
        # lengths copy ~20 GB. Raise the stride resolution if the format gains new fields.
        for n in [*range(400), *range(400, len(b), 997), *range(len(b) - 400, len(b))]:
            with self.assertRaises(ValueError, msg=f"truncated at {n} parsed"):
                Lut.from_bytes(b[:n])
        with self.assertRaises(ValueError):
            Lut.from_bytes(b + b"\0")

    def test_vdsat_makes_a_version_3_table(self):
        import copy
        import struct
        from array import array
        v2 = self.lut
        # A Vdsat linear in VGS and VDS, and in log L: what vdsat_at interpolates exactly.
        f = lambda l, d, g: 0.1 * g + 0.01 * d + 0.02 * math.log(l / v2.l[0])
        v3 = copy.copy(v2)
        v3.vdsat = array("f", (f(l, d, g) for l in v2.l for d in v2.vds for g in v2.vgs))
        b = v3.to_bytes()
        self.assertEqual(struct.unpack("<I", b[4:8])[0], 3)
        self.assertEqual(struct.unpack("<I", v2.to_bytes()[4:8])[0], 2)
        self.assertEqual(Lut.from_bytes(b), v3)
        for n in [*range(0, len(b), 4999), len(b) - 4 * v2.cells(), len(b) - 1]:
            with self.assertRaises(ValueError, msg=f"truncated at {n}"):
                Lut.from_bytes(b[:n])
        self.assertIsNone(v2.vdsat_at(0.5, l=v2.l[0]))
        for l in (v2.l[0], (v2.l[0] * v2.l[1]) ** 0.5, v2.l[-1]):
            for d in (v2.vds[0], 0.51 * (v2.vds[0] + v2.vds[-1]), v2.vds[-1]):
                for g in (v2.vgs[1], 0.4321, v2.vgs[-1]):
                    self.assertAlmostEqual(v3.vdsat_at(g, l=l, vds=d), f(l, d, g), delta=1e-6)
        # The answers of the other columns do not know it is there.
        self.assertEqual(v3.point(gm_id=15, l=v2.l[1]), v2.point(gm_id=15, l=v2.l[1]))

    def test_malformed_bytes_only_raise_value_error(self):
        good = self.lut.to_bytes()
        s = 0x9E3779B97F4A7C15
        m64 = (1 << 64) - 1
        for _ in range(600):  # Rust runs 4000; each decode here parses ~50k floats
            s ^= (s << 13) & m64
            s ^= s >> 7
            s ^= (s << 17) & m64
            b = bytearray(good)
            at = (s >> 8) % min(96, len(b)) if s & 1 == 0 else (s >> 8) % len(b)
            b[at] ^= 1 << ((s >> 40) % 8)
            try:
                l = Lut.from_bytes(bytes(b))
            except ValueError:
                continue
            l.check()
            try:
                l.point(gm_id=15.0, l=l.l[0])
            except Miss:
                pass
        huge = bytearray(good)
        at = 4 + 4 + 1 + 16 + 2 + len(self.lut.name) + 2 + len(self.lut.provenance)
        huge[at:at + 6] = b"\xff" * 6
        for bad in (bytes(huge), b"GLUT", b""):
            with self.assertRaises(ValueError):
                Lut.from_bytes(bad)

    def test_check_messages(self):
        with self.assertRaisesRegex(ValueError, "axis"):
            Lut.from_arrays("x", "n", 1.0, 0.5, "", [1e-6], [0.5], [0.0], [1.0], [1.0], [1.0], [1.0])
        with self.assertRaisesRegex(ValueError, "nominal VDS"):
            Lut.from_arrays("x", "n", 1.0, 0.9, "", [1e-6], [0.5], [0.0, 1.0], [1] * 2, [1] * 2, [1] * 2, [1] * 2)
        with self.assertRaisesRegex(ValueError, "data block"):
            Lut.from_arrays("x", "n", 1.0, 0.5, "", [1e-6], [0.5], [0.0, 1.0], [1] * 2, [1] * 2, [1] * 2, [1])
        with self.assertRaisesRegex(ValueError, "name"):
            Lut.from_arrays("", "n", 1.0, 0.5, "", [1e-6], [0.5], [0.0, 1.0], [1] * 2, [1] * 2, [1] * 2, [1] * 2)

    def test_load_save(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            self.lut.save(Path(d) / "t.glut")
            self.assertEqual(Lut.load(Path(d) / "t.glut"), self.lut)


class Rows(Base):
    PROFILE = [9.0, 10.0, 11.0, 12.0, 9.0, 6.0, 7.0, 8.0, 6.0, 4.0, 2.0]

    def test_a_dip_in_gm_id_is_crossed(self):
        n = len(self.PROFILE)
        self.lut = lut = table("dip", "n", self.PROFILE, [1.0] * n, [0.1 * k for k in range(n)])
        vgs = lambda g: lut.point(gm_id=g, l=1e-6).vgs
        self.assertAlmostEqual(vgs(7.5), 0.725, delta=1e-12)
        self.assertAlmostEqual(vgs(8.0), 0.7, delta=1e-12)
        self.assertAlmostEqual(vgs(10.0), 0.4 - 0.1 / 3.0, delta=1e-12)
        self.assertAlmostEqual(vgs(12.0), 0.3, delta=1e-12)
        self.miss("gm_id", gm_id=12.5, l=1e-6)
        self.miss("gm_id", gm_id=1.5, l=1e-6)
        self.assertEqual(lut.gm_id_range(0), (2.0, 12.0))
        ts = [2.0 + 0.1 * k for k in range(101)]
        for a, b in zip(ts, ts[1:]):
            self.assertLessEqual(vgs(b), vgs(a))

    def test_jd_keys_answer_once_across_a_gm_id_dip(self):
        id = [f32(10.0 ** (k - 10)) for k in range(11)]
        self.lut = lut = row_lut(id, self.PROFILE)
        p = lut.point(jd=10 ** -4.5, l=1e-6)
        self.assertAlmostEqual(p.vgs, 0.55, delta=1e-6)
        self.assertAlmostEqual(p.gm_id, 6.5, delta=1e-6)
        for g in (3.0, 5.0, 7.5, 8.0, 10.0, 11.5):
            fwd = lut.point(gm_id=g, l=1e-6)
            back = lut.point(jd=fwd.jd, l=1e-6)
            self.assertLess(abs(back.gm_id - g), 1e-9 * g, g)
            self.assertLess(abs(back.vgs - fwd.vgs), 1e-12, g)
        self.assertEqual(lut.point(jd=1.0, l=1e-6).vgs, 1.0)
        self.assertEqual(lut.point(jd=id[0], l=1e-6).vgs, 0.0)
        self.miss("jd", jd=1.01, l=1e-6)
        self.miss("jd", jd=0.99 * id[0], l=1e-6)

    def test_jd_branch_ends_where_the_current_turns(self):
        id = [3e-9, 2e-9, 1e-9, 1e-8, 1e-7, 1e-6, 1e-5, 1e-4, 1e-3, 1e-2, 1e-1]
        id = [f32(x) for x in id]
        self.lut = lut = row_lut(id, [20.0] * 11)
        lut.point(jd=1e-8, l=1e-6)
        self.assertEqual(lut.point(jd=id[2], l=1e-6).vgs, 0.2, "the turn itself")
        self.miss("jd", jd=0.5 * id[2], l=1e-6)
        v = lut.point(jd=id[1], l=1e-6).vgs
        self.assertTrue(0.2 < v < 0.3, v)
        self.lut = row_lut([1.0] * 11, [5.0] * 11)
        self.miss("jd", jd=0.5, l=1e-6)

    def test_gmw_keys_answer_once_on_the_rising_side_of_the_peak(self):
        gm = [f32(10.0 ** (k - 8)) for k in range(9)] + [0.5, 0.3]
        gm_id = [25.0, 25.0, 25.0, 24.0, 22.0, 20.0, 15.0, 10.0, 6.0, 2.0, 1.0]
        id = [f32(g / r) for g, r in zip(gm, gm_id)]
        self.lut = lut = row_lut(id, gm_id)
        vgs = lambda x: lut.point(gm_w=x, l=1e-6).vgs
        self.assertAlmostEqual(vgs(10 ** -4.5), 0.35, delta=1e-6)
        self.assertEqual(vgs(gm[8]), 0.8, "the peak")
        self.assertTrue(0.7 < vgs(0.4) < 0.8)
        ts = [1e-8 * 10.0 ** (k / 10) for k in range(81)]
        for a, b in zip(ts, ts[1:]):
            self.assertGreater(vgs(b), vgs(a))
        for g in (6.0, 6.5, 12.0, 21.0, 24.5):
            fwd = lut.point(gm_id=g, l=1e-6)
            back = lut.point(gm_w=fwd.gm_w, l=1e-6)
            self.assertLess(abs(back.gm_id - g), 1e-9 * g, g)
            self.assertLess(abs(back.vgs - fwd.vgs), 1e-12, g)
        past = lut.point(gm_id=1.5, l=1e-6)
        twin = lut.point(gm_w=past.gm_w, l=1e-6)
        self.assertTrue(twin.vgs < 0.8 and twin.gm_id > 6.0, twin)
        self.miss("gm_w", gm_w=1.01, l=1e-6)
        self.assertEqual(vgs(gm[0]), 0.0, "the branch's end")
        self.miss("gm_w", gm_w=0.99 * gm[0], l=1e-6)
        leak = [f32(x) for x in (3e-9, 2e-9, 1e-9, 1e-8, 1e-7, 1e-6, 1e-5, 1e-4, 1e-3, 1e-2, 1e-1)]
        self.lut = leaky = row_lut(leak, [20.0] * 11)
        turn = leaky.gm_w[2]
        self.assertEqual(leaky.point(gm_w=turn, l=1e-6).vgs, 0.2)
        self.miss("gm_w", gm_w=0.5 * turn, l=1e-6)
        self.lut = row_lut([1.0] * 11, [5.0] * 11)
        self.miss("gm_w", gm_w=5.0, l=1e-6)


class Synth(Base):
    @classmethod
    def setUpClass(cls):
        cls.m = ekv.Ekv()
        cls.lut = ekv.lut(cls.m, "nsynth")
        ls = cls.lut.l
        cls.grid = list(ls)
        cls.off = [(a * b) ** 0.5 for a, b in zip(ls, ls[1:])]
        cls.off2 = [0.8 * a + 0.2 * b for a, b in zip(ls, ls[1:])]
        cls.vgs_for = {g: cls.m.vgs_for(g) for g in (3.0, 5.0, 8.0, 10.0, 12.0, 15.0, 18.0, 20.0,
                                                      22.0, 25.0, 27.0)}

    def test_out_of_range_queries_miss(self):
        lut, (lo, hi) = self.lut, (self.lut.l[0], self.lut.l[-1])
        self.miss("l", gm_id=15.0, l=lo * 0.9)
        self.miss("l", gm_id=15.0, l=hi * 1.1)
        self.miss("l", gm_id=15.0, l=math.nan)
        self.miss("gm_id", gm_id=100.0, l=lo)
        self.miss("gm_id", gm_id=0.5, l=lo)
        self.miss("gm_id", gm_id=-3.0, l=lo)
        lut.point(gm_id=15.0, l=lo * (1 + 1e-12))
        low, peak = lut.gm_id_range(0)
        self.assertTrue(20 < peak < 1 / (self.m.n * self.m.ut), peak)
        self.assertTrue(1 < low < 5, low)
        lut.point(gm_id=peak * 0.999, l=lo)
        lut.point(gm_id=low * 1.001, l=lo)

    def test_out_of_range_jd_and_gmw_queries_miss(self):
        lut, lo, hi = self.lut, self.lut.l[0], self.lut.l[-1]
        for key, x, bad in (("jd", 1.0, (0.0, -1.0, math.nan, math.inf, 1e5, 1e-12)),
                            ("gm_w", 40.0, (0.0, -1.0, math.nan, math.inf, 1e7, 1e-12))):
            self.miss("l", **{key: x}, l=lo * 0.9)
            self.miss("l", **{key: x}, l=hi * 1.1)
            self.miss("l", **{key: x}, l=math.nan)
            self.miss("vds", **{key: x}, l=lo, vds=1.9)
            for v in bad:
                self.miss(key, **{key: v}, l=lo)
            lut.point(**{key: x}, l=lo * (1 + 1e-12))
        for l in (lo, (lut.l[0] * lut.l[1]) ** 0.5):  # the key comes back bit for bit
            self.assertEqual(lut.point(jd=2.6, l=l).jd, 2.6)
            self.assertEqual(lut.point(gm_id=15.0, l=l).gm_id, 15.0)
            self.assertEqual(lut.point(gm_w=40.0, l=l).gm_w, 40.0)

    def test_queries_at_any_vds_on_the_axis(self):
        lut, m, l = self.lut, self.m, self.lut.l[3]
        for vds in (0.15, 0.3, 0.5, 0.9, 1.0, 1.35, 1.7, 1.8):
            for g in (5.0, 10.0, 15.0, 20.0):
                p = lut.point(gm_id=g, l=l, vds=vds)
                vgs = m.vgs_for(g)
                q = m.quantities(vgs, vds, l)
                self.assertLess(abs(p.vgs - vgs), 2e-3)
                self.assertLess(rel(p.jd, q[0]), 0.02)
                self.assertLess(rel(p.gain, q[1] / q[2]), 0.02)
        self.assertEqual(lut.point(gm_id=15.0, l=l, vds=lut.vds_nom), lut.point(gm_id=15.0, l=l))
        for v in (0.1, 1.9, math.nan):
            self.miss("vds", gm_id=15.0, l=l, vds=v)
        lut.point(gm_id=15.0, l=l, vds=1.8 + 1e-12)

    def test_lut_matches_the_analytic_model(self):
        worst = 0.0
        for l in self.grid + self.off + self.off2:
            for g, vgs in self.vgs_for.items():
                q = self.m.quantities(vgs, 0.9, l)
                gain, ft = q[1] / q[2], q[1] / (2.0 * math.pi * q[3])
                p = self.lut.point(gm_id=g, l=l)
                self.assertLess(abs(p.vgs - vgs), 2e-3)
                for got, want in ((p.jd, q[0]), (p.gain, gain), (p.ft, ft),
                                   (self.lut.w(gm_id=g, l=l, id=2e-5), 2e-5 / q[0]),
                                   (p.gm_id * 2e-5 / p.gain, 2e-5 * g / gain)):
                    worst = max(worst, rel(got, want))
                    self.assertLess(rel(got, want), 0.02, (g, l, got, want))
        print(f"\nworst relative error vs the analytic model: {worst:.5f}")

    def test_monotone_in_gm_id_and_length(self):
        lut = self.lut
        gs = [3.0 + 0.6 * k for k in range(40)]
        for l in self.grid:
            ps = [lut.point(gm_id=g, l=l) for g in gs]
            ws = [lut.w(gm_id=g, l=l, id=1e-5) for g in gs]
            for a, b in zip(ps, ps[1:]):
                self.assertLess(b.jd, a.jd)
                self.assertLess(b.ft, a.ft)
                self.assertLess(b.vgs, a.vgs)
            self.assertTrue(all(b > a for a, b in zip(ws, ws[1:])), "w grows with gm/Id")
        ls, fine = self.grid, [self.grid[0] * (self.grid[-1] / self.grid[0]) ** (k / 59) for k in range(60)]
        for g in gs:
            ps = [lut.point(gm_id=g, l=l) for l in fine]
            for a, b in zip(ps, ps[1:]):
                self.assertGreater(b.gain, a.gain)
                self.assertLess(b.ft, a.ft)

    def test_jd_lookup_matches_the_analytic_model(self):
        worst = 0.0
        for l in self.grid + self.off:
            for k in range(27):
                vgs = 0.15 + 0.05 * k
                q = self.m.quantities(vgs, 0.9, l)
                p = self.lut.point(jd=q[0], l=l)
                self.assertLess(abs(p.vgs - vgs), 2e-3, (l, vgs))
                for got, want in ((p.gm_id, q[1] / q[0]), (p.gain, q[1] / q[2]),
                                  (p.ft, q[1] / (2.0 * math.pi * q[3]))):
                    worst = max(worst, rel(got, want))
                    self.assertLess(rel(got, want), 0.02, (l, vgs, got, want))
                self.assertLess(rel(self.lut.w(jd=q[0], l=l, id=2e-5), 2e-5 / q[0]), 1e-12)
        print(f"\nworst relative error of the Id/W lookup vs the analytic model: {worst:.5f}")

    def _twins(self, key, name):
        """gm/Id flow vs a twin flow on every (L, gm/Id, VDS): same point, same sized values."""
        lut, id = self.lut, 2e-5
        for lengths, tol in ((self.grid, 1e-9), (self.off + self.off2, 2e-3)):
            for l in lengths:
                for g in (3.0, 6.0, 10.0, 15.0, 20.0, 25.0, 28.0):
                    for vds in (None, 0.3, 0.9, 1.35):
                        p = lut.point(gm_id=g, l=l, vds=vds)
                        q = lut.point(**{key: getattr(p, key)}, l=l, vds=vds)
                        self.assertLess(rel(q.gm_id, g), tol, (name, l, g, vds))
                        a, b = derived(p, id), derived(q, id)
                        for f in a:
                            self.assertLess(rel(b[f], a[f]), tol, (name, f, l, g, vds))

    def test_jd_functions_invert_the_gm_id_functions(self):
        self._twins("jd", "jd")

    def test_gmw_functions_invert_the_gm_id_functions(self):
        self._twins("gm_w", "gm_w")
        # sized by gm: W = gm / (gm/W), and Id = gm / (gm/Id) comes back
        l, g = self.grid[4], 12.0
        p = self.lut.point(gm_id=g, l=l)
        self.assertEqual(self.lut.w(gm_w=p.gm_w, l=l, gm=g * 2e-5), g * 2e-5 / p.gm_w)

    def test_bad_calls(self):
        lut, lo = self.lut, self.lut.l[0]
        peak = max(lut.gm_w)
        for key, x, l in (("gm_id", 15, 1e-9), ("gm_id", 15, 1e-3), ("gm_id", 99, 1e-6),
                          ("gm_id", 0, 1e-6), ("gm_id", math.nan, 1e-6),
                          ("jd", 1, 1e-9), ("jd", 1, 1e-3), ("jd", -1, 1e-6), ("jd", 1e5, 1e-6),
                          ("jd", 1e-12, 1e-6), ("jd", math.nan, 1e-6),
                          ("gm_w", 10, 1e-9), ("gm_w", 10, 1e-3), ("gm_w", 2 * peak, lo),
                          ("gm_w", 1e-12, 1e-6), ("gm_w", -1, 1e-6), ("gm_w", math.nan, 1e-6)):
            with self.assertRaises(Miss):
                lut.point(**{key: x}, l=l)
        for kw in ({}, {"gm_id": 1.0, "jd": 1.0}, {"gm_id": 1.0, "gm_w": 1.0, "jd": 1.0}):
            with self.assertRaises(TypeError):
                lut.point(l=1e-6, **kw)
        for bad in (-2e-5, 0.0, math.inf, math.nan):
            with self.assertRaises(ValueError):
                lut.w(gm_id=15, l=1e-6, id=bad)
            with self.assertRaises(ValueError):
                lut.w(gm_w=10.0, l=1e-6, gm=bad)
        with self.assertRaises(TypeError):
            lut.w(gm_id=15, l=1e-6)
        with self.assertRaises(Miss):
            lut.w(gm_id=15, l=1e-6, id=2e-5, vds=1.9)
        lut.w(gm_w=10.0, l=1e-6, gm=3e-4, vds=0.9)

    def test_l_clamps_into_the_table_and_refuses_bad_input(self):
        lut = self.lut
        lo, hi = lut.l[0], lut.l[-1]
        mid = (lo * hi) ** 0.5
        self.assertEqual(lut.clamp_l(mid), mid)
        self.assertEqual(lut.clamp_l(lo / 10), lo)
        self.assertEqual(lut.clamp_l(hi * 10), hi)
        for bad in (0.0, -1e-6, math.nan, math.inf):
            with self.assertRaises(ValueError):
                lut.clamp_l(bad)


class Sky130(Base):
    @classmethod
    def setUpClass(cls):
        cls.t = {d: Lut.load(FIX / f"{d}.glut") for d in ("nfet_01v8", "pfet_01v8")}

    def pt(self, dev, l, **key):
        return self.t[dev].point(l=l, **key)

    def test_samples_are_plausible(self):
        for d, lut in self.t.items():
            self.assertTrue("sky130" in lut.provenance and len(lut.l) == 8, d)
        p = self.pt("nfet_01v8", 0.5e-6, gm_id=15.0)
        self.assertTrue(1.0 < p.jd < 10.0, p.jd)
        self.assertTrue(1e9 < p.ft < 1e10, p.ft)
        self.assertGreater(p.gain, 30.0)
        # The pfet's short and long bins dip in moderate inversion; the scan crosses the dip.
        p0 = self.t["pfet_01v8"].l[0]
        self.assertLess(self.pt("pfet_01v8", p0, gm_id=20.0).vgs, self.pt("pfet_01v8", p0, gm_id=14.0).vgs)
        for dev, lut in self.t.items():
            for li, l in enumerate(lut.l):
                lo, hi = lut.gm_id_range(li)
                self.assertTrue(lo < 3.0 and 20.0 < hi < 40.0, (dev, l, lo, hi))
                for g in (4.0, 6.0, 8.0, 10.0, 12.0):
                    a, b = self.pt(dev, l, gm_id=g), self.pt(dev, l, gm_id=g + 2.0)
                    self.assertLess(b.jd, a.jd, dev)
                    self.assertLess(b.ft, a.ft, dev)
            for l0, l1 in zip(lut.l, lut.l[1:]):
                a, b = self.pt(dev, l0, gm_id=10.0), self.pt(dev, l1, gm_id=10.0)
                self.assertLess(b.ft, a.ft, dev)
                self.assertGreater(b.gain, a.gain, dev)

    def test_flows_agree(self):
        for dev, off_tol, off_mv in (("nfet_01v8", 0.03, 2e-3), ("pfet_01v8", 0.07, 7e-3)):
            lut = self.t[dev]
            on_worst = off_worst = 0.0
            for li, l in enumerate(lut.l):
                lo, hi = lut.gm_id_range(li)
                mid = (l * lut.l[li + 1]) ** 0.5 if li + 1 < len(lut.l) else None
                for L, tol, mv, on in ((l, 1e-9, 1e-9, True), (mid, off_tol, off_mv, False)):
                    if L is None:
                        continue
                    for k in range(1, 20):
                        g = lo + (hi - lo) * k / 20
                        try:
                            p = lut.point(gm_id=g, l=L)
                        except Miss:  # off the grid g may be out of one row's range
                            continue
                        q = lut.point(jd=p.jd, l=L)
                        err = rel(q.gm_id, g)
                        if on:
                            on_worst = max(on_worst, err)
                        else:
                            off_worst = max(off_worst, err)
                        self.assertLess(err, tol, (dev, L, g))
                        self.assertLess(abs(q.vgs - p.vgs), mv, (dev, L, g))
                        self.assertLess(rel(lut.w(jd=p.jd, l=L, id=2e-5), lut.w(gm_id=g, l=L, id=2e-5)), 1e-12)
            print(f"\n{dev} gm/Id -> Id/W -> gm/Id: worst {on_worst:.1e} on the L grid, {off_worst:.1e} off it")
        for dev, lut in self.t.items():
            worst, twins = 0.0, 0
            for li, l in enumerate(lut.l):
                lo, hi = lut.gm_id_range(li)
                for k in range(21):
                    f = k / 20
                    g = lo * (1 - f) + hi * f
                    p = lut.point(gm_id=g, l=l)
                    back = lut.point(gm_w=p.gm_w, l=l)
                    if back.vgs < p.vgs - 1e-12:
                        twins += 1
                        self.assertGreater(back.gm_id, g, (dev, l, g))
                        continue
                    worst = max(worst, rel(back.gm_id, g))
                    self.assertLess(rel(back.gm_id, g), 1e-9, (dev, l, g))
                    self.assertLess(abs(back.vgs - p.vgs), 1e-12, (dev, l, g))
            print(f"\n{dev} gm/Id -> gm/W -> gm/Id: worst {worst:.1e}, {twins} past the peak")
        # pfet at its shortest L: gm/Id peaks locally, dips, rises again; Id/W answers across it
        p0 = self.t["pfet_01v8"].l[0]
        j_strong, j_weak = (self.pt("pfet_01v8", p0, gm_id=g).jd for g in (12.0, 20.0))
        js = [j_strong * (j_weak / j_strong) ** (k / 40) for k in range(41)]
        ps = [self.pt("pfet_01v8", p0, jd=j) for j in js]
        for a, b in zip(ps, ps[1:]):
            self.assertLess(b.vgs, a.vgs, "VGS falls with Id/W")
        self.assertLess(min(p.gm_id for p in ps), 15.0, "a gm/Id inside the dip")

    def test_ota_example_from_the_readme(self):
        lut, l, id = self.t["nfet_01v8"], 0.5e-6, 10e-6
        p = lut.point(gm_id=15.0, l=l)
        self.assertAlmostEqual(p.jd, 2.5764, places=3)
        self.assertAlmostEqual(lut.w(gm_id=15.0, l=l, id=id) * 1e6, 3.8814, places=4)
        self.assertAlmostEqual(15.0 * id * 1e6, 150.00)
        self.assertAlmostEqual(p.gain, 112.21, places=2)
        self.assertAlmostEqual(p.ft / 1e9, 2.4146, places=4)
        # Id/W flow with the four typed digits
        q = lut.point(jd=2.576, l=l)
        self.assertAlmostEqual(q.gm_id, 15.0006, places=4)
        self.assertAlmostEqual(lut.w(jd=2.576, l=l, id=id) * 1e6, 3.8820, places=4)
        self.assertAlmostEqual(q.gm_id * id * 1e6, 150.01, places=2)
        self.assertAlmostEqual(q.gain, 112.21, places=2)
        self.assertAlmostEqual(q.ft / 1e9, 2.4143, places=4)
        # with the exact gm/Id-flow jd: gm/Id = 15 and the same W "bit for bit"
        self.assertEqual(p.jd, 2.5763959056726686)
        self.assertEqual(lut.w(jd=p.jd, l=l, id=id), 3.8813910462992726e-6)
        self.assertEqual(lut.point(jd=p.jd, l=l).gm_id, 15.0)


if __name__ == "__main__":
    unittest.main()
