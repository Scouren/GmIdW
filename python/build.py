"""Build a `Lut` from per-instance simulator values (port of Rust `chars::build`)."""
from __future__ import annotations

from array import array
from collections.abc import Sequence

from .lut import AXIS_MAX, PROVENANCE_MAX, Lut


def _axis(name: str, v: Sequence[float]) -> array:
    a = array("d", (abs(x) for x in v))
    if not 1 <= len(a) <= AXIS_MAX:
        raise ValueError(f"{name} axis needs 1..{AXIS_MAX} points, got {len(a)}")
    if any(not y > x for x, y in zip(a, a[1:])):
        raise ValueError(f"{name} axis is not strictly ascending (as magnitudes)")
    return a


def build(name: str, polarity: str, vdd: float, lengths: Sequence[float], width: float,
          vgs: Sequence[float], vds: Sequence[float], id: Sequence[float], gm: Sequence[float],
          gds: Sequence[float], cgg: Sequence[float], provenance: str,
          vds_nom: float | None = None, vdsat: Sequence[float] | None = None) -> Lut:
    """A `Lut` from values laid out [length][vds][vgs] (VGS innermost).

    `lengths` and `width` in m; `vgs`/`vds` as the simulator applied them (negative for p);
    id, gm, gds, cgg per instance in A, S, S, F, any sign. Each is stored as |q| / width in f32.
    `vdsat` (V, laid out alike, |v| stored) is optional: without it the table answers none.
    `vds_nom` defaults to vdd / 2, snapped onto the VDS grid when within 1e-9 vdd of a point.

    Raises ValueError for non-ascending axes, a wrong value count, width <= 0 or a table
    failing `Lut.check`.
    """
    if not width > 0:
        raise ValueError("width must be positive")
    L, G, D = _axis("L", lengths), _axis("VGS", vgs), _axis("VDS", vds)
    n = len(L) * len(D) * len(G)
    cols = {"id": id, "gm": gm, "gds": gds, "cgg": cgg}
    if vdsat is not None:
        cols["vdsat"] = vdsat
    for k, v in cols.items():
        if len(v) != n:
            raise ValueError(f"{k}: {len(v)} values for {len(L)} x {len(D)} x {len(G)} = {n} cells")
    nom = vdd / 2 if vds_nom is None else vds_nom
    nom = next((v for v in D if abs(v - nom) < 1e-9 * vdd), nom)
    p = provenance.encode()[:PROVENANCE_MAX].decode("utf-8", "ignore")
    f = lambda v: array("f", (abs(x) / width for x in v))
    t = Lut(name, polarity, vdd, nom, p, L, D, G, f(id), f(gm), f(gds), f(cgg),
            None if vdsat is None else array("f", map(abs, vdsat)))
    if hasattr(t, "check"):
        t.check()
    return t
