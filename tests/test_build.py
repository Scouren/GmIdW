import _src  # noqa: F401  (makes `gmidw` importable from a checkout)
import os
import unittest
from pathlib import Path

from gmidw import Lut
from gmidw.build import build

GOLD = Path(__file__).parent / "golden" / "sky130"
LENGTHS_UM = [0.15, 0.18, 0.25, 0.5, 1, 2, 4, 8]


def read_wrdata(path):
    """Port of Rust `parse_block`: (scale, [[id, gm, gds, cgg]]) from one wrdata file."""
    scale, q = [], []
    for k, line in enumerate(Path(path).read_text().splitlines()):
        t = line.split()
        if not t:
            continue
        try:
            x = float(t[0])
        except ValueError:
            if k == 0 and len(t) == 5:
                continue
            raise
        assert len(t) == 5
        scale.append(x)
        q.append([float(v) for v in t[1:]])
    return scale, q


def blocks_to_args(dev, vdd, polarity):
    blocks = [read_wrdata(GOLD / ".schemify/gmid/work" / f"{dev}.{n}.data") for n in range(1, 9)]
    scale = blocks[0][0]
    ng = next((i for i in range(1, len(scale)) if abs(scale[i]) <= abs(scale[i - 1])), len(scale))
    nd = len(scale) // ng
    cols = [[r[c] for _, q in blocks for r in q] for c in range(4)]
    return dict(
        name=dev, polarity=polarity, vdd=vdd, lengths=[l * 1e-6 for l in LENGTHS_UM],
        width=1e-6, vgs=scale[:ng], vds=[vdd / 12 * k for k in range(1, nd + 1)],
        id=cols[0], gm=cols[1], gds=cols[2], cgg=cols[3])


class Golden(unittest.TestCase):
    def check(self, dev, pol):
        golden = (GOLD / f"{dev}.glut").read_bytes()
        prov = Lut.from_bytes(golden).provenance
        lut = build(provenance=prov, **blocks_to_args(dev, 1.8, pol))
        self.assertEqual(lut.to_bytes(), golden)

    def test_nfet(self):
        self.check("nfet_01v8", "n")

    def test_pfet(self):
        self.check("pfet_01v8", "p")


class Validation(unittest.TestCase):
    def args(self, **kw):
        a = dict(name="d", polarity="n", vdd=1.0, lengths=[1e-6], width=1e-6, vgs=[0, .5, 1],
                 vds=[.5, 1], id=[1e-6] * 6, gm=[1e-6] * 6, gds=[1e-6] * 6, cgg=[1e-15] * 6,
                 provenance="é" * 3000)
        a.update(kw)
        return a

    def test_ok_and_provenance_boundary(self):
        t = build(**self.args())
        self.assertEqual(t.vds_nom, 0.5)
        self.assertEqual(len(t.provenance.encode()), 4096)  # 2048 whole 2-byte chars
        self.assertEqual(t.id_w[0], 1.0)

    def test_p_axes_are_magnitudes(self):
        t = build(**self.args(polarity="p", vgs=[0, -.5, -1], vds=[-.5, -1], id=[-1e-6] * 6))
        self.assertEqual(list(t.vgs), [0, .5, 1])
        self.assertEqual(t.id_w[0], 1.0)

    def test_rejects(self):
        for kw in (dict(vgs=[0, 1, .5]), dict(vgs=[0, .5, .5]), dict(vds=[]), dict(id=[1] * 5),
                   dict(width=0), dict(lengths=[2e-6, 1e-6], id=[1] * 12, gm=[1] * 12,
                                       gds=[1] * 12, cgg=[1] * 12)):
            with self.assertRaises(ValueError, msg=str(kw)):
                build(**self.args(**kw))


if __name__ == "__main__":
    unittest.main()
