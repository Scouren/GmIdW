"""Test oracle: a synthetic EKV-style transistor with closed-form id, gm, gds, cgg and a LUT
built from it (port of src/synth.rs). Synthetic, not a PDK: interpolation error is measurable."""
import _src  # noqa: F401  (makes `gmidw` importable from a checkout)
import math
from dataclasses import dataclass

from gmidw import Lut


def softplus(u):
    return u if u > 30.0 else math.log1p(math.exp(u))


def sigmoid(u):
    return 1.0 / (1.0 + math.exp(-u))


@dataclass
class Ekv:
    n: float = 1.3          # subthreshold slope factor
    ut: float = 0.02585     # thermal voltage (V)
    vt: float = 0.45        # threshold (V)
    mu_cox: float = 270e-6  # A/V^2
    lambda0: float = 0.1    # channel-length modulation at l0 (1/V)
    l0: float = 0.15e-6     # reference length (m)
    cox: float = 8.8e-3     # F/m^2

    def u(self, vgs):
        return (vgs - self.vt) / (2.0 * self.n * self.ut)

    def quantities(self, vgs, vds, l):
        """[id, gm, gds, cgg] per metre of width."""
        beta = self.mu_cox / l
        lam = self.lambda0 * self.l0 / l
        u = self.u(vgs)
        f = softplus(u)
        id0 = 2.0 * self.n * beta * self.ut * self.ut * f * f
        gm0 = 2.0 * beta * self.ut * f * sigmoid(u)
        return [id0 * (1.0 + lam * vds), gm0 * (1.0 + lam * vds), id0 * lam, self.cox * l]

    def vgs_for(self, target):
        """The VGS where gm/Id equals target (bisection; gm/Id falls monotonically with VGS)."""
        def gmid(v):
            u = self.u(v)
            return sigmoid(u) / (self.n * self.ut * softplus(u))
        lo, hi = -2.0, 3.0
        assert gmid(lo) > target > gmid(hi), f"target {target} outside the model"
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if gmid(mid) > target:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)


def lut(m, name):
    """LUT sampled from m: VGS 0..1.8 V in 25 mV, VDS 0.15..1.8 V in 0.15 V, nominal 0.9 V,
    14 log-spaced L from 0.15 to 8 um."""
    vgs = [1.8 * k / 72.0 for k in range(73)]
    vds = [1.8 * k / 12.0 for k in range(1, 13)]
    ls = [0.15e-6 * (8.0 / 0.15) ** (k / 13.0) for k in range(14)]
    blocks = [[], [], [], []]
    for l in ls:
        for d in vds:
            for g in vgs:
                for b, q in zip(blocks, m.quantities(g, d, l)):
                    b.append(q)
    return Lut.from_arrays(name, "n", 1.8, 0.9, "synthetic EKV model (test oracle), not a PDK",
                           ls, vds, vgs, *blocks)
