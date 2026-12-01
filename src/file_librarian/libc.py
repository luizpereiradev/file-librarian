"""The system C library, loaded by its full path.

``ctypes.util.find_library("c")`` answers the relative name ``libc.dylib``,
which dyld then looks for in the current folder first (and, on Homebrew's
Python, in Homebrew's own ``lib`` folders before the system's): a
``libc.dylib`` in the folder flib was started from would be loaded and run.
So nothing in flib loads a library by name; this is the one way to the C
library (``tests/unit/test_libc.py`` holds every module to it).

On current macOS ``/usr/lib/libc.dylib`` has no file on disk: dyld serves it
from its shared cache, which only the system can change.

Imports nothing from flib, so any module can use it.
"""

from __future__ import annotations

import ctypes

PATH = "/usr/lib/libc.dylib"


def load() -> ctypes.CDLL:
    """A new handle on the system C library, with ``use_errno``.

    A new handle each call, not one shared: function prototypes
    (``argtypes``, ``restype``) live on the handle, so the modules that set
    their own cannot change each other's. Each caller keeps its handle
    (``functools.cache``); the library itself is loaded once by dyld.
    """
    return ctypes.CDLL(PATH, use_errno=True)
