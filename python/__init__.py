"""GmIdW: gm/Id, Id/W and gm/W transistor sizing from characterized lookup tables."""
from .lut import Lut, Miss, Point

__version__ = "0.3.0"   # keep equal to pyproject.toml; part of the characterize() cache key

from .characterize import characterize, characterize_iter  # noqa: E402
from .library import Bad, Library  # noqa: E402

__all__ = ["Lut", "Miss", "Point", "Library", "Bad", "characterize", "characterize_iter"]
