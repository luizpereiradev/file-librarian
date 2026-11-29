"""A stand-in for /usr/bin/qlmanage used by every test (see conftest.py).

Supports the one call ``ui/thumbnails.py`` makes:
``-x -t -s SIZE -c TYPE -o FOLDER SOURCE``. It "draws" a real PNG of one colour, its
longer side ``SIZE`` (the source's size from a PNG header, a ``FAKEIMG <w> <h>`` line of
``tests._helpers.make_image``, or a letter page for a PDF), at ``FOLDER/<name>.png``,
with a text chunk and an EXIF chunk that the server must leave out. Anything else it
cannot read: like the real tool, it says so and writes nothing, exit 0.

``FAKE_QL_MODE`` changes what it does: ``silent`` writes nothing, ``hang`` sleeps until
it is killed, ``huge`` draws a picture larger than asked, ``garbage`` writes an SVG in
place of the PNG, ``fail`` exits 1. Every call is appended as a JSON line to
FAKE_QL_LOG.
"""

from __future__ import annotations

import json
import os
import sys


def _size(path: str) -> tuple[int, int] | None:
    try:
        with open(path, "rb") as source:
            head = source.read(64)
    except OSError:
        return None
    if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
        return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    if head.startswith(b"%PDF-"):
        return 612, 792
    parts = head.split(b"\n", 1)[0].split()
    if len(parts) == 3 and parts[0] == b"FAKEIMG":
        return int(parts[1]), int(parts[2])
    return None


def _png(width: int, height: int) -> bytes:
    import struct
    import zlib

    def chunk(kind: bytes, body: bytes) -> bytes:
        crc = struct.pack(">I", zlib.crc32(kind + body))
        return struct.pack(">I", len(body)) + kind + body + crc

    rows = b"".join(b"\0" + b"\x30\x60\x90" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"tEXt", b"Comment\0drawn from a private file")
        + chunk(b"eXIf", b"MM\0*GPS 48.8584,2.2945")
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def main(argv: list[str]) -> int:
    with open(os.environ["FAKE_QL_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps(argv) + "\n")
    mode = os.environ.get("FAKE_QL_MODE", "")
    if mode == "hang":
        import time

        time.sleep(600)
        return 0
    if mode == "fail":
        return 1
    limit = int(argv[argv.index("-s") + 1])
    folder = argv[argv.index("-o") + 1]
    source = argv[-1]
    size = _size(source)
    if size is None or mode == "silent":
        print(f"* No thumbnail created for {source}")
        return 0
    width, height = size
    scale = limit / max(width, height)
    if mode == "huge":
        scale *= 4
    width, height = max(1, round(width * scale)), max(1, round(height * scale))
    data = _png(width, height)
    if mode == "garbage":
        data = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    with open(os.path.join(folder, os.path.basename(source) + ".png"), "wb") as out:
        out.write(data)
    print(f"* {source} produced one thumbnail")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
