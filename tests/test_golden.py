"""Every row of tests/golden/queries.tsv (Rust answers) against Lut.point, plus byte-exact
round trips of the golden and fixture .glut files."""
import _src  # noqa: F401  (makes `gmidw` importable from a checkout)
import math
import unittest
from pathlib import Path

import ekv
from gmidw import Lut, Miss

ROOT = Path(__file__).resolve().parent
GLUT = {"nsynth": ROOT / "golden/nsynth.glut",
        "nfet_01v8": ROOT / "fixtures/schemify/ota/gmid/nfet_01v8.glut",
        "pfet_01v8": ROOT / "fixtures/schemify/ota/gmid/pfet_01v8.glut"}
KIND = {"L": "l", "GmId": "gm_id", "Vds": "vds", "Jd": "jd", "GmW": "gm_w"}


class Golden(unittest.TestCase):
    def test_bytes_round_trip(self):
        for name, path in GLUT.items():
            b = path.read_bytes()
            self.assertEqual(Lut.from_bytes(b).to_bytes(), b, name)

    def test_ekv_encodes_to_nsynth_glut(self):
        self.assertEqual(ekv.lut(ekv.Ekv(), "nsynth").to_bytes(), GLUT["nsynth"].read_bytes())

    def test_queries(self):
        luts = {k: Lut.load(p) for k, p in GLUT.items()}
        rows = exact = fields = 0
        worst = 0.0
        for line in (ROOT / "golden/queries.tsv").read_text().splitlines():
            if line.startswith("#"):
                continue
            f = line.split("\t")
            table, key, x, l, vds, status = f[0], f[1], float(f[2]), float(f[3]), float(f[4]), f[5]
            rows += 1
            try:
                got = luts[table].point(**{key: x}, l=l, vds=vds)
            except Miss as m:
                self.assertEqual((status, KIND[f[6]]), ("miss", m.kind), line)
                continue
            self.assertEqual(status, "ok", line)
            for a, b in zip(got, map(float, f[6:12])):
                fields += 1
                exact += a == b
                rel = abs(a - b) / abs(b) if b else abs(a)
                worst = max(worst, rel)
                self.assertLessEqual(rel, 1e-12, line)
        print(f"\ngolden: {rows} rows, {fields} ok fields, {exact} bit-exact "
              f"({100 * exact / fields:.4f}%), worst relative error {worst:.2e}")


if __name__ == "__main__":
    unittest.main()
