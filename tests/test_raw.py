import _src  # noqa: F401  (makes `gmidw` importable from a checkout)
import math
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gmidw import raw

FIX = Path(__file__).parent / "fixtures" / "espice_op_ac.raw"
NGSPICE = shutil.which("ngspice")

DC = """* nested dc
V1 a 0 0
V2 b 0 0
R1 a m 1k
R2 m 0 1k
R3 b m 1k
.control
dc V1 0 2 1 V2 0 3 1
set filetype={ft}
write out.raw v(m) i(V1)
quit
.endc
.end
"""
OP = """* op
V1 a 0 3
R1 a m 1k
R2 m 0 2k
.control
op
set filetype={ft}
write out.raw v(m) i(V1)
quit
.endc
.end
"""
AC = """* rc
V1 in 0 dc 0 ac 1
R1 in out 1k
C1 out 0 1u
.control
ac lin 3 100 1k
set filetype={ft}
write out.raw v(out)
quit
.endc
.end
"""
MULTI = """* op then dc in one file
V1 a 0 3
R1 a m 1k
R2 m 0 2k
.control
op
set filetype=binary
write out.raw v(m)
set appendwrite
dc V1 0 3 1
write out.raw v(m)
quit
.endc
.end
"""


def ngspice(netlist, **fmt):
    with tempfile.TemporaryDirectory() as d:
        Path(d, "t.sp").write_text(netlist.format(**fmt))
        r = subprocess.run([NGSPICE, "-b", "t.sp"], cwd=d, capture_output=True, timeout=60)
        assert Path(d, "out.raw").exists(), r.stdout + r.stderr
        return Path(d, "out.raw").read_bytes()


class Fixture(unittest.TestCase):
    def test_espice_plots(self):
        data = FIX.read_bytes()
        op, ac = raw.read(data)
        self.assertEqual((op.complex, ac.complex, len(op.variables), len(ac.variables)),
                         (False, True, 3, 4))
        self.assertEqual(op.plotname, "Operating Point (vds=0.06666666666666668, vgs=-0)")
        self.assertEqual(op.points, 1)
        self.assertEqual(op.variables[0], ("i(vda1)", "current"))
        self.assertEqual(op.vector("I(VDA1)")[0], 1.2134893759369444e-8)
        self.assertEqual(ac.vector("frequency")[0], 1e6 + 0j)
        self.assertEqual(ac.vector("i(vda1)")[0], complex(3.315537209022122e-7, -2.375947836540056e-9))
        self.assertEqual(ac.vector("i(vga1)")[0].imag, 5.755213641958612e-9)
        self.assertEqual(ac.vector("i(vdb1)")[0].real, 5.401999876081796e-8)
        with self.assertRaises(KeyError):
            ac.vector("i(vda2)")

    def test_every_truncation_fails_cleanly(self):
        data = FIX.read_bytes()
        for cut in range(len(data)):
            try:
                plots = raw.read(data[:cut])
            except ValueError:
                continue
            # only a cut exactly after the first plot is a valid (one-plot) file
            self.assertEqual(len(plots), 1, cut)

    def test_bit_flips_only_value_error(self):
        data = FIX.read_bytes()
        rng = random.Random(1)
        for _ in range(3000):
            b = bytearray(data)
            for _ in range(rng.randint(1, 3)):
                b[rng.randrange(len(b))] ^= 1 << rng.randrange(8)
            try:
                raw.read(bytes(b))
            except ValueError:
                pass


class Synthetic(unittest.TestCase):
    def test_ascii_real_and_complex(self):
        t = (b"Title: t\nPlotname: x\nFlags: complex\nNo. Variables: 2\nNo. Points: 2\n"
             b"Variables:\n\t0\tfrequency\tfrequency\n\t1\tV(OUT)\tvoltage\nValues:\n"
             b" 0\t1,0\n\t0.5,-0.5\n 1\t2,0\n\t0.25,1\n\n"
             b"Plotname: y\nFlags: real\nNo. Variables: 1\nNo. Points: 1\n"
             b"Variables:\n\t0\ta\tvoltage\nValues:\n0\t7\n")
        c, r = raw.read(t)
        self.assertEqual(c.vector("v(out)"), [0.5 - 0.5j, 0.25 + 1j])
        self.assertEqual(list(r.vector("A")), [7.0])

    def test_spectre_header(self):
        """Spectre's -format nutascii (25.1 ISR13): the first variable on the `Variables:` line, one plot per outer sweep point."""
        t = (b"Title: // t\nPlotname: DC Analysis `sweep1-000_dc1': vg:dc = (0 V -> 1 V)\nFlags: real\nNo. Variables: 2\n"
             b"No. Points: 2\nVariables:\t0\tdc\tV\n\t\t1\tx1.m1:gm\tS plot=0 grid=0\nValues:\n 0\t0\t1e-3\n 1\t1\t2e-3\n")
        p, = raw.read(t + t.replace(b"000", b"001"))[:1]
        self.assertEqual(list(p.vector("dc")), [0.0, 1.0])
        self.assertEqual(list(p.vector("X1.M1:GM")), [1e-3, 2e-3])

    def test_bad(self):
        for bad in (b"", b"  \n", b"Plotname: x\n", b"Flags: real\nNo. Variables: x\n",
                    b"No. Variables: 1\nNo. Points: 1\nVariables:\n\t0\ta\nValues:\n0\tz\n",
                    b"No. Variables: 1\nNo. Points: 9999999999\nBinary:\n"):
            with self.assertRaises(ValueError, msg=bad):
                raw.read(bad)


@unittest.skipUnless(NGSPICE, "ngspice not on PATH")
class Ngspice(unittest.TestCase):
    def both(self, netlist):
        return [(ft, raw.read(ngspice(netlist, ft=ft))) for ft in ("binary", "ascii")]

    def test_nested_dc(self):
        for ft, (p,) in self.both(DC):
            self.assertEqual(p.points, 12, ft)
            self.assertTrue(not p.complex)
            # V1 inner (0,1,2), V2 outer (0..3); v(m) = (V1 + V2) / 3
            want = [(a + b) / 3 for b in range(4) for a in range(3)]
            for g, w in zip(p.vector("V(M)"), want):
                self.assertAlmostEqual(g, w, places=9, msg=ft)
            self.assertEqual(list(p.vector(p.variables[0][0])), [a for _ in range(4) for a in range(3)])

    def test_op(self):
        for ft, (p,) in self.both(OP):
            self.assertEqual(p.points, 1)
            self.assertAlmostEqual(p.vector("v(m)")[0], 2.0, places=9)
            self.assertAlmostEqual(p.vector("i(v1)")[0], -1e-3, places=9)

    def test_ac(self):
        for ft, (p,) in self.both(AC):
            self.assertTrue(p.complex)
            self.assertEqual(p.points, 3)
            for f, v in zip(p.vector("frequency"), p.vector("v(out)")):
                want = 1 / (1 + 2j * math.pi * f.real * 1e3 * 1e-6)
                self.assertAlmostEqual(abs(v - want), 0, places=9, msg=ft)

    def test_two_plots_one_file(self):
        op, dc = raw.read(ngspice(MULTI))
        self.assertEqual((op.points, dc.points), (1, 4))
        self.assertAlmostEqual(dc.vector("v(m)")[3], 2.0, places=9)


if __name__ == "__main__":
    unittest.main()
