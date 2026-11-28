"""The raw-file path builds the same LUT as the wrdata path (real ngspice, sky130 nfet)."""
import _src  # noqa: F401  (makes `gmidw` importable from a checkout)
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gmidw import raw
from gmidw.build import build
from gmidw.lut import Lut
from test_build import GOLD, blocks_to_args

DEV = "nfet_01v8"
WORK = GOLD / ".schemify/gmid/work"
LIB = Path.home() / ".volare/sky130A/libs.tech/ngspice/sky130.lib.spice"


@unittest.skipUnless(shutil.which("ngspice") and LIB.exists(), "needs ngspice and ~/.volare/sky130A")
class RawEqualsWrdata(unittest.TestCase):
    def test_equivalent(self):
        sp = (WORK / f"{DEV}.sp").read_text()
        sp = re.sub(r"^wrdata .*\n", "", sp, flags=re.M)
        sp = sp.replace("quit\n", "set filetype=binary\nwrite out.raw\nquit\n")
        with tempfile.TemporaryDirectory() as d:
            Path(d, f"{DEV}.sp").write_text(sp)
            shutil.copy(GOLD / f"{DEV}.deck.spice", d)
            r = subprocess.run(["ngspice", "-b", f"{DEV}.sp"], cwd=d, capture_output=True, timeout=600)
            self.assertTrue(Path(d, "out.raw").exists(), r.stderr)
            (p,) = raw.read(Path(d, "out.raw").read_bytes())
        ref = blocks_to_args(DEV, 1.8, "n")
        scale = p.vector(p.variables[0][0])
        ng = len(ref["vgs"])
        vgs = list(scale[:ng])
        dev = lambda n, k: f"@m.x{n}.msky130_fd_pr__nfet_01v8[{k}]"
        q = lambda n, k: p.vector(f"i({dev(n, k)})" if k == "id" else dev(n, k))  # ngspice names id i(...)
        cat = lambda k: [v for n in range(1, 9) for v in q(n, k)]
        prov = Lut.from_bytes((GOLD / f"{DEV}.glut").read_bytes()).provenance
        got = build(provenance=prov, **{**ref, "vgs": vgs, "id": cat("id"), "gm": cat("gm"),
                                         "gds": cat("gds"), "cgg": cat("cgg")})
        want = build(provenance=prov, **ref)
        worst = 0.0
        for f in ("id_w", "gm_w", "gds_w", "cgg_w"):
            for a, b in zip(getattr(got, f), getattr(want, f)):
                worst = max(worst, abs(a - b) / max(abs(b), 1e-300))
        print(f"\nraw vs wrdata max relative difference: {worst:.3e}")
        self.assertLess(worst, 1e-6)  # wrdata prints 9 significant digits; f32 is ~6e-8
        for a, b in zip(got.vgs, want.vgs):
            self.assertAlmostEqual(a, b, places=8)


if __name__ == "__main__":
    unittest.main()
