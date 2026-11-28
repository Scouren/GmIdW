"""SPICE raw-file reader (ngspice, Xyce, ESPice, VACASK): binary and ASCII, real and complex,
several plots per file. `read(bytes)` returns one `Plot` per plot; malformed input raises
ValueError and nothing else.
"""
from __future__ import annotations

import re
import sys
from array import array
from dataclasses import dataclass
from itertools import islice

COUNT_MAX = 1 << 24   # variables, points: caps checked before any allocation
_TOKEN = re.compile(rb"\S+")


@dataclass
class Plot:
    """One plot. `values[i]` belongs to `variables[i] = (name, type)`, `points` entries each:
    an `array('d')` when the plot is real, a `list[complex]` when `flags` says complex (every
    variable then, the scale included, with a zero imaginary part where the file has none)."""
    title: str
    plotname: str
    flags: str
    variables: list[tuple[str, str]]
    points: int
    values: list

    @property
    def complex(self) -> bool:
        return "complex" in self.flags.lower()

    def vector(self, name: str):
        """The values of variable `name`, matched case-insensitively (first match wins)."""
        n = name.lower()
        for (v, _), vals in zip(self.variables, self.values):
            if v.lower() == n:
                return vals
        raise KeyError(f"plot {self.plotname!r} has no variable {name!r}")


def read(data: bytes) -> list[Plot]:
    """Every plot of a raw file, in order.

    Raises ValueError for an empty, truncated or malformed file.
    """
    data = bytes(data)
    plots, at = [], 0
    while _TOKEN.search(data, at):
        plot, at = _plot(data, at, len(plots))
        plots.append(plot)
    if not plots:
        raise ValueError("raw file is empty")
    return plots


def _line(data: bytes, at: int) -> tuple[str, int]:
    end = data.find(b"\n", at)
    if end < 0:
        raise ValueError("raw header truncated")
    return data[at:end].decode("latin-1").strip("\r"), end + 1


def _plot(data: bytes, at: int, k: int) -> tuple[Plot, int]:
    # ponytail: a "padded"/"unpadded" flag and "Dimensions:" are read and ignored; no simulator
    # here writes padded data, and a multi-dimensional sweep stays one flat point list.
    h = {"title": "", "plotname": "", "flags": "real"}
    nvars = points = None
    variables: list[tuple[str, str]] = []
    while True:
        line, at = _line(data, at)
        if not line.strip():
            continue
        key, _, val = line.partition(":")
        key, val = key.strip().lower(), val.strip()
        if key in ("binary", "values"):
            break
        if key in h:
            h[key] = val
        elif key in ("no. variables", "no. points"):
            try:
                n = int(val)
            except ValueError:
                n = -1
            if not 0 <= n <= COUNT_MAX:
                raise ValueError(f"plot {k}: bad {key} {val!r}")
            if key == "no. points":
                points = n
            else:
                nvars = n
        elif key == "variables":
            if nvars is None:
                raise ValueError(f"plot {k}: Variables before No. Variables")
            for n in range(nvars):
                if n == 0 and val:   # Spectre starts the list on the "Variables:" line itself
                    line = val
                else:
                    line, at = _line(data, at)
                f = line.split()
                if len(f) < 2:
                    raise ValueError(f"plot {k}: bad variable line {line!r}")
                variables.append((f[1], f[2] if len(f) > 2 else ""))
    if nvars is None or points is None or len(variables) != nvars:
        raise ValueError(f"plot {k}: header lacks No. Variables, No. Points or Variables")
    cplx = "complex" in h["flags"].lower()
    per = nvars * (2 if cplx else 1)          # doubles per point
    if key == "binary":
        end = at + 8 * per * points
        if end > len(data):
            raise ValueError(f"plot {k}: binary data truncated")
        flat = array("d")
        flat.frombytes(data[at:end])
        if sys.byteorder == "big":
            flat.byteswap()
    else:
        try:
            flat, end = _ascii(data, at, nvars, points, cplx)
        except ValueError as e:
            raise ValueError(f"plot {k}: bad ASCII values: {e}") from None
    if cplx:
        values = [list(map(complex, flat[2 * i::per], flat[2 * i + 1::per])) for i in range(nvars)]
    else:
        values = [flat[i::per] for i in range(nvars)]
    return Plot(h["title"], h["plotname"], h["flags"], variables, points, values), end


def _ascii(data: bytes, at: int, nvars: int, points: int, cplx: bool) -> tuple[array, int]:
    """Flat point-major doubles (re, im pairs when complex) and the end offset."""
    if points * nvars > len(data) - at:
        raise ValueError("truncated")
    toks = list(islice(_TOKEN.finditer(data, at), points * (nvars + 1)))
    if len(toks) < points * (nvars + 1):
        raise ValueError("truncated")
    flat = array("d")
    for p in range(points):
        row = toks[p * (nvars + 1):(p + 1) * (nvars + 1)]
        int(row[0].group())                   # the point index
        for m in row[1:]:
            t = m.group()
            if cplx:
                re_, im = t.split(b",")
                flat.append(float(re_))
                flat.append(float(im))
            else:
                flat.append(float(t))
    return flat, toks[-1].end() if toks else at
