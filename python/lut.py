"""gm/Id lookup tables: per-width device quantities on an (L, VDS, VGS) grid, the `.glut`
binary form, and the one query every sizing call is built on, keyed by gm/Id, Id/W or gm/W.

Port of the Rust `gmid-lut` plugin's `src/lut.rs` (git history); its semantics are the README's
"Query semantics" and `tests/golden/queries.tsv` holds its answers.

Units are SI: L in metres, densities per metre of width (A/m, S/m, F/m). A p-channel device is
stored as magnitudes. Cell (l, d, g) is at ((l * nVDS) + d) * nVGS + g: VGS innermost.
"""
from __future__ import annotations

import math
import struct
import sys
from array import array
from bisect import bisect_left
from dataclasses import dataclass
from typing import NamedTuple

MAGIC = b"GLUT"
VERSION = 2          # without Vdsat; 3 has a fifth block, Vdsat (V)
CELLS_MAX = 1 << 22
AXIS_MAX = 4096
NAME_MAX = 256
PROVENANCE_MAX = 4096


class Miss(ValueError):
    """A query with no answer. `kind` says which input: "l", "vds", "gm_id", "jd" or "gm_w"."""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or f"{kind} out of range")
        self.kind = kind


class Point(NamedTuple):
    """One operating point, per metre of width."""
    vgs: float     # |VGS| (V)
    gm_id: float   # 1/V
    jd: float      # |Id|/W (A/m)
    gm_w: float    # S/m
    gds_w: float   # S/m
    cgg_w: float   # F/m

    @property
    def gain(self) -> float:
        """Intrinsic gain gm/gds (V/V)."""
        return self.gm_w / self.gds_w

    @property
    def ft(self) -> float:
        """Transit frequency gm / (2 pi Cgg) (Hz)."""
        return self.gm_w / (2.0 * math.pi * self.cgg_w)


@dataclass
class Lut:
    """One device's table. `check()` holds the invariants; decoding and building run it."""
    name: str
    polarity: str          # "n" | "p"
    vdd: float             # V
    vds_nom: float         # V, where queries without vds answer (normally vdd / 2)
    provenance: str
    l: array               # array('d'), m, strictly ascending
    vds: array             # array('d'), V
    vgs: array             # array('d'), V
    id_w: array            # array('f'), A/m, len = nL * nVDS * nVGS
    gm_w: array            # array('f'), S/m
    gds_w: array           # array('f'), S/m
    cgg_w: array           # array('f'), F/m
    vdsat: array | None = None   # array('f'), V, as the model reports it; None: not recorded

    # ------------------------------------------------------------------ invariants

    def cells(self) -> int:
        return len(self.l) * len(self.vds) * len(self.vgs)

    def check(self) -> None:
        """Raise ValueError (the Rust message) on the first broken invariant."""
        def ascending(a):
            return all(map(math.isfinite, a)) and all(a[i] < a[i + 1] for i in range(len(a) - 1))
        if not self.name or len(self.name.encode()) > NAME_MAX:
            raise ValueError("device name empty or too long")
        if len(self.provenance.encode()) > PROVENANCE_MAX:
            raise ValueError("provenance too long")
        if self.polarity not in ("n", "p"):
            raise ValueError("bad polarity")
        if not (math.isfinite(self.vdd) and self.vdd > 0.0):
            raise ValueError("vdd must be positive")
        for axis, lo in ((self.l, 1), (self.vds, 1), (self.vgs, 2)):
            if not lo <= len(axis) <= AXIS_MAX or not ascending(axis):
                raise ValueError("axis empty, too long, non-finite or not ascending")
        if self.l[0] <= 0.0:
            raise ValueError("L must be positive")
        if not (self.vds[0] <= self.vds_nom <= self.vds[-1]):
            raise ValueError("nominal VDS outside the VDS axis")
        n = self.cells()
        if n > CELLS_MAX:
            raise ValueError("too many cells")
        for block in self._blocks():
            if len(block) != n or not all(map(math.isfinite, block)):
                raise ValueError("data block has the wrong length or a non-finite value")

    def _blocks(self) -> list:
        return [self.id_w, self.gm_w, self.gds_w, self.cgg_w] + (
            [] if self.vdsat is None else [self.vdsat])

    @classmethod
    def from_arrays(cls, name, polarity, vdd, vds_nom, provenance, l, vds, vgs,
                    id_w, gm_w, gds_w, cgg_w, vdsat=None) -> Lut:
        """Build from any sequences (converted to array('d') / array('f')) and check()."""
        d, f = (lambda a: array("d", a)), (lambda a: array("f", a))
        lut = cls(name, polarity, float(vdd), float(vds_nom), provenance, d(l), d(vds), d(vgs),
                  f(id_w), f(gm_w), f(gds_w), f(cgg_w), None if vdsat is None else f(vdsat))
        lut.check()
        return lut

    # ------------------------------------------------------------------ file format

    def to_bytes(self) -> bytes:
        """The `.glut` encoding: v2, byte-identical to Rust `encode`, or v3 with Vdsat."""
        self.check()
        version = VERSION if self.vdsat is None else VERSION + 1
        name, prov = self.name.encode(), self.provenance.encode()
        out = [MAGIC, struct.pack("<IBdd", version, self.polarity == "p", self.vdd, self.vds_nom),
               struct.pack("<H", len(name)), name, struct.pack("<H", len(prov)), prov,
               struct.pack("<HHH", len(self.l), len(self.vds), len(self.vgs))]
        out += [_le_bytes(a) for a in (self.l, self.vds, self.vgs, *self._blocks())]
        return b"".join(out)

    @classmethod
    def from_bytes(cls, b: bytes) -> Lut:
        """Parse `.glut` v2 or v3 bytes; raises only ValueError, sizes checked before allocating."""
        b = bytes(b)
        at = 0

        def take(n):
            nonlocal at
            if at + n > len(b):
                raise ValueError("truncated")
            at += n
            return b[at - n:at]

        def text(mx):
            n = struct.unpack("<H", take(2))[0]
            if n > mx:
                raise ValueError("text field too long")
            try:
                return take(n).decode()
            except UnicodeDecodeError:
                raise ValueError("text field is not UTF-8") from None

        if take(4) != MAGIC:
            raise ValueError("not a .glut file (bad magic)")
        version = struct.unpack("<I", take(4))[0]
        if version not in (VERSION, VERSION + 1):
            raise ValueError("unsupported .glut version")
        pol = take(1)[0]
        if pol > 1:
            raise ValueError("bad polarity")
        vdd, vds_nom = struct.unpack("<dd", take(16))
        name, prov = text(NAME_MAX), text(PROVENANCE_MAX)
        nl, nd, ng = struct.unpack("<HHH", take(6))
        if max(nl, nd, ng) > AXIS_MAX:
            raise ValueError("axis too long")
        n = nl * nd * ng
        if n > CELLS_MAX:
            raise ValueError("too many cells")
        nb = 4 + (version - VERSION)
        if len(b) - at != 8 * (nl + nd + ng) + 4 * nb * n:
            raise ValueError("size does not match the declared axes (truncated or trailing bytes)")
        l, vds, vgs = (_from_le("d", take(8 * k)) for k in (nl, nd, ng))
        blocks = [_from_le("f", take(4 * n)) for _ in range(nb)]
        lut = cls(name, "p" if pol else "n", vdd, vds_nom, prov, l, vds, vgs, *blocks)
        lut.check()
        return lut

    @classmethod
    def load(cls, path) -> Lut:
        with open(path, "rb") as f:
            return cls.from_bytes(f.read())

    def save(self, path) -> None:
        with open(path, "wb") as f:
            f.write(self.to_bytes())

    # ------------------------------------------------------------------ query

    def point(self, *, gm_id=None, jd=None, gm_w=None, l, vds=None) -> Point:
        """The operating point where exactly one of gm_id (1/V), jd (A/m) or gm_w (S/m) equals
        the given value, at length `l` (m) and |VDS| `vds` (default `vds_nom`).

        VGS is found by inverse lookup scanning down from the highest VGS (gm/Id: first crossing,
        dips crossed; Id/W: falling branch; gm/W: rising side of the row's peak). Inside a VGS
        cell positive quantities are geometric; the two bracketing L rows are blended in log L.
        Raises Miss(kind): "l", "vds", or the key's name when it is unreachable.
        """
        keys = [(k, x) for k, x in (("gm_id", gm_id), ("jd", jd), ("gm_w", gm_w)) if x is not None]
        if len(keys) != 1:
            raise TypeError("point() takes exactly one of gm_id, jd, gm_w")
        key, x = keys[0]
        if not (math.isfinite(x) and x > 0.0):
            raise Miss(key)
        if not (math.isfinite(l) and l > 0.0):   # before the VDS check, as ever
            raise Miss("l")
        d = self._vds_bracket(self.vds_nom if vds is None else vds)
        l, rows = self._l_rows(l)
        row = {"gm_id": self._row_gm_id, "jd": self._row_jd, "gm_w": self._row_gm_w}[key]

        # Off the grid an Id/W or gm/W key is carried to each row as x*l/l_row: at fixed gm/Id
        # both are proportional to 1/L, the power law the blend is exact for.
        def at_row(li, scaled):
            return row(li, x * l / self.l[li] if scaled else x, d)

        if len(rows) == 1:
            p = at_row(rows[0][0], False)
        else:
            (i0, _), (i1, t) = rows
            scaled = key != "gm_id"
            p0, p1 = at_row(i0, scaled), at_row(i1, scaled)
            p = Point(_lerp(p0.vgs, p1.vgs, t), *(_geo(a, b, t) for a, b in zip(p0[1:], p1[1:])))
        return p._replace(**{key: x})

    def at(self, key: str, x: float, *, l: float, vds=None) -> Point:
        """`point()` with the key named by a string: "gm_id" (1/V), "jd" (A/m) or "gm_w" (S/m)."""
        if key not in ("gm_id", "jd", "gm_w"):
            raise ValueError(f"unknown key {key!r}: gm_id, jd or gm_w")
        return self.point(**{key: x}, l=l, vds=vds)

    def w(self, *, gm_id=None, jd=None, gm_w=None, l, id=None, gm=None, vds=None) -> float:
        """Width (m): id / Id/W for a gm_id or jd key (needs `id`, A), gm / (gm/W) for a gm_w
        key (needs `gm`, S). ValueError for a non-positive/non-finite id or gm, or result."""
        need = gm if gm_w is not None else id
        if need is None:
            raise TypeError("w() needs id for gm_id/jd keys, gm for a gm_w key")
        if not (math.isfinite(need) and need > 0.0):
            raise ValueError("id/gm must be positive and finite")
        p = self.point(gm_id=gm_id, jd=jd, gm_w=gm_w, l=l, vds=vds)
        x = need / (p.gm_w if gm_w is not None else p.jd)
        if not math.isfinite(x):
            raise ValueError("non-finite result")
        return x

    def clamp_l(self, l: float) -> float:
        """`l` clamped into the L axis."""
        if not (math.isfinite(l) and l > 0.0):
            raise ValueError("L must be positive and finite")
        return min(max(l, self.l[0]), self.l[-1])

    def gm_id_range(self, li: int) -> tuple[float, float]:
        """gm/Id interval point(gm_id=) answers at L row `li`: the value at the highest VGS up
        to the row's highest value above cutoff; (0, 0) when the row has no usable branch."""
        if not 0 <= li < len(self.l):
            raise IndexError("L row out of range")
        return self._row_range("gm_id", li, self._vds_bracket(self.vds_nom)) or (0.0, 0.0)

    def key_range(self, key: str, *, l: float, vds=None) -> tuple[float, float] | None:
        """The interval of `key` ("gm_id", "jd", "gm_w") that `at()` answers at `l` and `vds`, to
        rounding at its ends; None when it answers nothing there. Miss("l" | "vds") off the axes."""
        d = self._vds_bracket(self.vds_nom if vds is None else vds)
        out = None
        l, rows = self._l_rows(l)
        for li, _ in rows:
            r = self._row_range(key, li, d)
            if r is None:
                return None
            # `point` carries an Id/W or gm/W key to row `li` as x*l/l_row between grid lengths.
            k = 1.0 if key == "gm_id" or len(rows) == 1 else self.l[li] / l
            r = (r[0] * k, r[1] * k)
            out = r if out is None else (max(out[0], r[0]), min(out[1], r[1]))
        return out if out is not None and out[0] <= out[1] else None

    def vdsat_at(self, vgs: float, *, l: float, vds=None) -> float | None:
        """The model's own Vdsat (V) at a bias: linear in VGS and VDS, in log L between rows. None
        when the table has none (made before 0.3.0, or a model that reports none)."""
        if self.vdsat is None:
            return None
        d0, d1, td = self._vds_bracket(self.vds_nom if vds is None else vds)
        nd, ng = len(self.vds), len(self.vgs)
        g1 = min(max(bisect_left(self.vgs, vgs), 1), ng - 1)
        tg = (vgs - self.vgs[g1 - 1]) / (self.vgs[g1] - self.vgs[g1 - 1])
        v = self.vdsat
        total = 0.0
        for li, weight in self._l_rows(l)[1]:
            a, b = ((li * nd + d) * ng + g1 for d in (d0, d1))
            total += weight * _lerp(_lerp(v[a - 1], v[a], tg), _lerp(v[b - 1], v[b], tg), td)
        return total

    # ------------------------------------------------------------------ internals

    def _l_rows(self, l):
        """(l clamped into the axis, [(row, weight)]): one row on the grid, else the two that
        bracket `l`, weighted in log L; Miss("l") off the axis."""
        first, last = self.l[0], self.l[-1]
        if not math.isfinite(l) or l < first * (1.0 - 1e-9) or l > last * (1.0 + 1e-9):
            raise Miss("l")
        l = min(max(l, first), last)
        i1 = bisect_left(self.l, l)
        if i1 == 0 or 1.0 - l / self.l[i1] < 1e-9:
            return l, [(i1, 1.0)]
        i0 = i1 - 1
        if l / self.l[i0] - 1.0 < 1e-9:
            return l, [(i0, 1.0)]
        t = math.log(l / self.l[i0]) / math.log(self.l[i1] / self.l[i0])
        return l, [(i0, 1.0 - t), (i1, t)]

    def _row_range(self, key, li, d):
        """The interval of `key` that `_row_<key>` answers at L row `li`; None for an empty one."""
        ng = len(self.vgs)
        col = {"jd": 0, "gm_w": 1}.get(key)
        rows = [self._q(li, d, g) for g in range(ng)]
        top = ng - 1
        if _gm_id_of(rows[top]) <= 0.0:
            return None
        if key == "gm_w":                       # the rising branch ends at the peak
            first = top
            while first > 0 and _gm_id_of(rows[first - 1]) > 0.0:
                first -= 1
            top = max(range(first, ng), key=lambda g: (rows[g][1], -g))
            if top == 0:
                return None
        value = _gm_id_of if col is None else lambda q: q[col]
        lo = hi = value(rows[top])
        for g in range(top - 1, -1, -1):
            if _gm_id_of(rows[g]) <= 0.0 or (col is not None and rows[g][col] >= rows[g + 1][col]):
                break
            v = value(rows[g])
            lo, hi = (lo, max(hi, v)) if col is None else (v, hi)
        return (lo, hi)

    def _vds_bracket(self, vds):
        """(d0, d1, t): the VDS rows bracketing `vds` and the blend factor."""
        first, last = self.vds[0], self.vds[-1]
        if not (math.isfinite(vds) and first - 1e-9 <= vds <= last + 1e-9):
            raise Miss("vds")
        v = min(max(vds, first), last)
        d1 = min(bisect_left(self.vds, v), len(self.vds) - 1)
        if d1 == 0 or self.vds[d1] == v:
            return (d1, d1, 0.0)
        d0 = d1 - 1
        return (d0, d1, (v - self.vds[d0]) / (self.vds[d1] - self.vds[d0]))

    def _q(self, li, d, g):
        """(id, gm, gds, cgg) per width at L row `li`, VDS bracket `d`, VGS point `g`."""
        d0, d1, td = d
        nd, ng = len(self.vds), len(self.vgs)
        i0, i1 = (li * nd + d0) * ng + g, (li * nd + d1) * ng + g
        return tuple(a[i0] + td * (a[i1] - a[i0])
                     for a in (self.id_w, self.gm_w, self.gds_w, self.cgg_w))

    def _row_gm_id(self, li, target, d):
        ng = len(self.vgs)
        # Scan from the strong-inversion end down; every value passed is below `target`, so the
        # first at or above it closes the first upward crossing, after any dip.
        hi = self._q(li, d, ng - 1)
        hi_v = _gm_id_of(hi)
        if hi_v <= 0.0 or target < hi_v:
            raise Miss("gm_id")
        for g in range(ng - 2, -1, -1):
            lo = self._q(li, d, g)
            lo_v = _gm_id_of(lo)
            if lo_v <= 0.0:
                break
            if target <= lo_v:
                t = (target - hi_v) / (lo_v - hi_v) if lo_v > hi_v else 0.0
                return self._cell_point(g, hi, lo, t)
            hi, hi_v = lo, lo_v
        raise Miss("gm_id")

    def _row_jd(self, li, target, d):
        ng = len(self.vgs)
        hi = self._q(li, d, ng - 1)
        if _gm_id_of(hi) <= 0.0 or target > hi[0]:
            raise Miss("jd")
        for g in range(ng - 2, -1, -1):
            lo = self._q(li, d, g)
            if _gm_id_of(lo) <= 0.0 or lo[0] >= hi[0]:
                break
            if target >= lo[0]:
                return self._cell_point(g, hi, lo, math.log(target / hi[0]) / math.log(lo[0] / hi[0]))
            hi = lo
        raise Miss("jd")

    def _row_gm_w(self, li, target, d):
        ng = len(self.vgs)
        # The peak: the lowest VGS with the highest gm/W above cutoff (cutoff ends the row).
        peak, peak_v = ng, 0.0
        for g in range(ng - 1, -1, -1):
            q = self._q(li, d, g)
            if _gm_id_of(q) <= 0.0:
                break
            if q[1] >= peak_v:
                peak, peak_v = g, q[1]
        if peak == ng or peak == 0 or target > peak_v:
            raise Miss("gm_w")
        hi = self._q(li, d, peak)
        for g in range(peak - 1, -1, -1):
            lo = self._q(li, d, g)
            if _gm_id_of(lo) <= 0.0 or lo[1] >= hi[1]:
                break
            if target >= lo[1]:
                return self._cell_point(g, hi, lo, math.log(target / hi[1]) / math.log(lo[1] / hi[1]))
            hi = lo
        raise Miss("gm_w")

    def _cell_point(self, g, hi, lo, t):
        """The point a fraction t of the way from VGS point g+1 (hi) down to g (lo)."""
        return Point(_lerp(self.vgs[g + 1], self.vgs[g], t),
                     _lerp(_gm_id_of(hi), _gm_id_of(lo), t),
                     *(_geo(hi[k], lo[k], t) for k in range(4)))


def _le_bytes(a: array) -> bytes:
    if sys.byteorder == "big":
        a = array(a.typecode, a)
        a.byteswap()
    return a.tobytes()


def _from_le(code: str, raw: bytes) -> array:
    a = array(code)
    a.frombytes(raw)
    if sys.byteorder == "big":
        a.byteswap()
    return a


def _gm_id_of(q) -> float:
    """gm/Id of (id, gm, gds, cgg); 0 off the usable branch (cutoff noise, a sign flip)."""
    return q[1] / q[0] if all(x > 0.0 for x in q) else 0.0


def _lerp(a, b, t):
    return a + t * (b - a)


def _geo(a, b, t):
    """Geometric interpolation of positives; linear when a sign is off. t = 1 gives b exactly."""
    if t == 1.0:
        return b
    if a > 0.0 and b > 0.0:
        return a * (b / a) ** t
    return _lerp(a, b, t)
