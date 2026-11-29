"""Cross-volume moves onto real file systems, in disk images (RF-33). Opt-in.

Each test creates a small disk image in its temporary folder with
``hdiutil``, attaches it there (``-nobrowse``: Finder does not show it) and
detaches it afterwards, so only that image is ever written to; nothing
under ``/Volumes`` is touched. They run only with ``FLIB_TEST_VOLUMES=1``
(``FLIB_TEST_VOLUMES=1 uv run pytest -m volumes``), since creating images
takes seconds and needs ``hdiutil``.

Detaching (#162): by the image's own device, never by its mount point. A try
that unmounts the volume but fails to detach the device leaves the mount point
an empty folder, and every later ``hdiutil detach <mount point>`` then fails at
once ("No such file or directory", exit 1), however long it waits. Each image
also carries ``.metadata_never_index`` and ``.fseventsd/no_log`` from the
start, so Spotlight and ``fseventsd`` keep off the volume, and a detach that
still fails says who held it (``tests/_diagnostics.py``).
"""

from __future__ import annotations

import atexit
import os
import plistlib
import re
import shutil
import subprocess
import time
import warnings
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from file_librarian import fsops, pipeline
from file_librarian.config import Config
from file_librarian.db.store import Store
from file_librarian.executor import recover
from file_librarian.fsops import remove_tree
from file_librarian.models import FileStatus, OperationStatus
from file_librarian.providers.fake import FakeProvider
from file_librarian.undo import undo_run
from tests import _diagnostics
from tests._helpers import Crash, answer, fake_config, make_old, put

pytestmark = [
    pytest.mark.integration,
    pytest.mark.volumes,
    pytest.mark.skipif(
        os.environ.get("FLIB_TEST_VOLUMES") != "1" or shutil.which("hdiutil") is None,
        reason="disk image tests are opt-in: FLIB_TEST_VOLUMES=1 and hdiutil",
    ),
]

HDIUTIL = "hdiutil"
RETRY_DELAYS = (1.0, 2.0, 4.0, 8.0)
"""Seconds to wait before each further try: five tries over 15 seconds. A busy
volume on a loaded runner needs seconds to be let go of, not fractions."""
NEVER_INDEX = (".metadata_never_index", ".fseventsd/no_log")
"""Put in each image when it is created: Spotlight never indexes the volume and
``fseventsd`` keeps no log on it, so neither holds it when it is detached."""
GUID = "GUID_partition_scheme"
"""The content of an image's own device, as ``hdiutil`` creates it."""
SUSPECTS = re.compile(r"/(mds\w*|mdworker\w*|fseventsd|fsck\w*|diskimages\w*|diskarbitrationd)$")
"""Processes that may hold a fresh volume, listed when a detach fails."""


class DetachError(RuntimeError):
    """``hdiutil detach`` failed every try; the message says who held the volume."""


class VolumeLeftAttachedWarning(UserWarning):
    """A volume that would not detach once its test was over."""


def _run(*args: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed tools with fixed arguments
        list(args), capture_output=True, text=True, check=False, timeout=timeout
    )


def hdiutil(*args: str) -> str:
    """Run ``hdiutil`` (``create``, ``attach``), trying again when it fails; its output.

    On a loaded machine (CI runners) a ``create`` or ``attach`` right after
    another image can fail once. Waiting a little fixes it.
    """
    for delay in RETRY_DELAYS:
        result = _run(HDIUTIL, *args)
        if result.returncode == 0:
            return result.stdout
        time.sleep(delay)
    result = _run(HDIUTIL, *args)
    if result.returncode == 0:
        return result.stdout
    raise RuntimeError(
        f"hdiutil {args[0]} failed {len(RETRY_DELAYS) + 1} times "
        f"(exit {result.returncode}): {result.stderr.strip()}"
    )


def whole_disk(entities: list[dict[str, Any]]) -> str:
    """The device of the image itself (``/dev/diskN``), which ``hdiutil detach``
    takes with everything on it. An APFS image also has a synthesized container
    disk; the image's own one holds the partition map."""
    devices: list[str] = [str(e["dev-entry"]) for e in entities]
    mapped = [str(e["dev-entry"]) for e in entities if e.get("content-hint") == GUID]
    disks = sorted(
        (d for d in devices if re.fullmatch(r"/dev/disk\d+", d)),
        key=lambda d: int(d.removeprefix("/dev/disk")),
    )
    return (mapped or disks)[0]


class Volume:
    def __init__(self, fs: str, image: Path, mountpoint: Path) -> None:
        self.fs = fs
        self.image = image
        self.mountpoint = mountpoint
        self.device: str | None = None

    def attach(self) -> None:
        out = hdiutil(
            "attach", "-plist", "-nobrowse", "-noautoopen", "-noverify", "-noautofsck",
            "-mountpoint", str(self.mountpoint), str(self.image),
        )  # fmt: skip
        self.device = whole_disk(plistlib.loads(out.encode())["system-entities"])

    def entities(self) -> list[dict[str, Any]] | None:
        """This image's devices while it is attached (``hdiutil info``), else ``None``.
        Only this image's: never another one attached on the machine."""
        result = _run(HDIUTIL, "info", "-plist", timeout=30)
        if result.returncode != 0:  # cannot tell: as last known
            return [] if self.device is not None else None
        mine = self.image.resolve()
        for image in plistlib.loads(result.stdout.encode()).get("images", []):
            if Path(image.get("image-path", "")).resolve() == mine:
                entities: list[dict[str, Any]] = image.get("system-entities", [])
                return entities
        return None

    def attached(self) -> bool:
        return self.device is not None and self.entities() is not None

    def detach(self) -> None:
        """Unmount the volume and detach the image, waiting longer between tries.

        Done once the image is no longer attached, whatever ``hdiutil`` answered:
        a try can fail after it unmounted the volume, or detach it and still
        report an error. ``DetachError``, with who held the volume, after the last.
        """
        assert self.device is not None, "not attached"
        result = None
        for delay in (*RETRY_DELAYS, None):
            result = _run(HDIUTIL, "detach", "-force", self.device)
            if not self.attached():
                self.device = None
                return
            if delay is not None:
                time.sleep(delay)
        assert result is not None
        report = holders(self)
        kept = _diagnostics.note(f"hdiutil detach {self.fs} {self.mountpoint}", report)
        raise DetachError(
            f"hdiutil detach {self.device} failed {len(RETRY_DELAYS) + 1} times "
            f"(exit {result.returncode}): {result.stderr.strip()}\n{report}"
            + (f"\n(kept in {kept})" if kept else "")
        )

    def last_try(self) -> None:
        """At exit, for a volume left attached: one more detach, its result ignored."""
        if self.device is not None:
            _run(HDIUTIL, "detach", "-force", self.device, timeout=60)


def holders(volume: Volume) -> str:
    """Who may hold ``volume``: its devices and mount, the processes with files on it
    (every user's with ``sudo`` on CI) and the ones that hold fresh volumes."""
    entities = volume.entities() or []
    devices = [e["dev-entry"] for e in entities]
    lines = [f"devices: {', '.join(devices) or '(none)'}"]
    lines += [
        f"mounted: {e['dev-entry']} on {e['mount-point']}" for e in entities if "mount-point" in e
    ]
    mounted = os.path.ismount(volume.mountpoint)
    lines.append(f"mount point still mounted: {mounted}")
    sudo = ["sudo", "-n"] if os.environ.get("CI") == "true" else []
    targets = devices + ([str(volume.mountpoint)] if mounted else [])
    try:
        if targets:
            found = _run(*sudo, "lsof", "-n", "-P", "--", *targets, timeout=30).stdout.strip()
            whose = "every user's" if sudo else "this user's"
            lines.append(f"open files ({whose}, lsof):\n{found or '(none)'}")
        ps = _run("ps", "-axo", "pid=,etime=,comm=", timeout=30).stdout.splitlines()
        suspects = [p.strip() for p in ps if SUSPECTS.search(p.strip())]
        lines.append("suspects (ps):\n" + ("\n".join(suspects) or "(none)"))
    except (OSError, subprocess.TimeoutExpired) as exc:
        lines.append(f"could not look further: {exc}")
    return "\n".join(lines)


@pytest.fixture(params=["APFS", "Case-sensitive APFS", "HFS+", "ExFAT"])
def volume(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Volume]:
    image = tmp_path / "volume.dmg"
    image.unlink(missing_ok=True)  # a failed earlier attempt may have left a partial image
    seed = tmp_path / "seed"
    for name in NEVER_INDEX:
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        (seed / name).touch()
    hdiutil(
        "create", "-quiet", "-ov", "-size", "32m", "-fs", request.param, "-volname",
        "flibtest", "-format", "UDRW", "-srcfolder", str(seed), str(image),
    )  # fmt: skip
    mountpoint = tmp_path / "mnt"
    mountpoint.mkdir()
    disk = Volume(request.param, image, mountpoint)
    disk.attach()
    try:
        yield disk
    finally:
        # The test is over: a volume that does not let go says nothing about flib
        # any more. Said, with who held it, and left for the end of the run.
        if disk.attached():
            try:
                disk.detach()
            except DetachError as exc:
                warnings.warn(VolumeLeftAttachedWarning(str(exc)), stacklevel=1)
                atexit.register(disk.last_try)


def library_on(volume: Volume, downloads: Path) -> Config:
    return fake_config(downloads, output_root=str(volume.mountpoint / "Library"))


def leftovers(*folders: Path) -> list[str]:
    return sorted(p.name for f in folders for p in f.rglob(".flib-*"))


def add_items(downloads: Path) -> None:
    put(downloads, "a.pdf", b"mine")
    put(downloads, "Project/a.txt", b"one", mtime=1_700_000_000.123456)
    put(downloads, "Project/sub/b.txt", b"two")
    (downloads / "Project" / "sub" / "link").symlink_to("b.txt")
    os.utime(downloads / "Project" / "sub" / "link", (1e9, 1e9), follow_symlinks=False)
    (downloads / "Project" / "sub").chmod(0o555)
    for folder in ("Project/sub", "Project"):
        make_old(downloads / folder)


def test_moves_and_undo_onto_a_real_volume(volume: Volume, downloads: Path) -> None:
    add_items(downloads)
    config = library_on(volume, downloads)
    outcome = pipeline.run(config, FakeProvider(default=answer()), simulate=False)
    assert outcome.report is not None
    library = volume.mountpoint / "Library"
    try:
        if volume.fs == "ExFAT":
            # No RENAME_EXCL there: refused before anything is copied.
            assert all(i.status is FileStatus.FAILED for i in outcome.report.items)
            assert all("cannot rename without replacing" in i.note for i in outcome.report.items)
            assert (downloads / "a.pdf").read_bytes() == b"mine"
            assert (downloads / "Project" / "sub" / "b.txt").exists()
            assert not library.exists()  # refused before any folder was created there
            assert leftovers(downloads, volume.mountpoint) == []
            return
        assert outcome.report.moved == 2
        assert [i.warning for i in outcome.report.items] == [None, None]
        assert not (downloads / "a.pdf").exists() and not (downloads / "Project").exists()
        moved = library / "Finance" / "Project"
        assert (moved / "sub" / "link").readlink() == Path("b.txt")
        assert leftovers(downloads, library) == []
        with Store.open(config.database) as store:
            report = undo_run(store, config=config)
        assert sorted(src.name for _, src in report.restored) == ["Project", "a.pdf"]
        assert report.skipped == []
        assert (downloads / "a.pdf").read_bytes() == b"mine"
        assert (downloads / "Project" / "sub" / "b.txt").read_bytes() == b"two"
        assert leftovers(downloads, library) == []
    finally:
        remove_tree(downloads / "Project")


def test_recovery_waits_for_an_unmounted_volume(
    volume: Volume, downloads: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if volume.fs == "ExFAT":
        pytest.skip("nothing is copied to exFAT")
    put(downloads, "Project/a.txt", b"one")
    put(downloads, "Project/b.txt", b"two")
    make_old(downloads / "Project")
    config = library_on(volume, downloads)
    real = fsops.remove_tree

    def half_delete(path: Path, expected: tuple[int, int] | None = None) -> None:
        if path.name.endswith(".delete"):
            (path / "a.txt").unlink()
            raise Crash
        real(path, expected)

    with monkeypatch.context() as patch, pytest.raises(Crash):
        patch.setattr(fsops, "remove_tree", half_delete)
        pipeline.run(config, FakeProvider(default=answer()), simulate=False)

    # Unmounting is what this test is about: a detach that fails here fails it,
    # with who held the volume (never the warning the fixture gives at the end).
    volume.detach()
    assert not os.path.ismount(volume.mountpoint)
    with Store.open(config.database) as store:
        assert recover(store, config) == 0
    assert not (downloads / "Project").exists()  # the half-deleted source is not put back
    volume.attach()
    with Store.open(config.database) as store:
        assert recover(store, config) == 1
        [op] = store.operations()
    assert op.status is OperationStatus.DONE
    moved = volume.mountpoint / "Library" / "Finance" / "Project"
    assert sorted(p.name for p in moved.iterdir()) == ["a.txt", "b.txt"]
    assert leftovers(downloads, volume.mountpoint / "Library") == []


def test_a_layout_on_another_volume_is_created_moved_into_and_undone(
    volume: Volume, downloads: Path
) -> None:
    """Category layouts (#86): nested folders made on the other volume, files copied in."""
    if volume.fs == "ExFAT":
        pytest.skip("nothing is copied to exFAT")
    put(downloads, "a.pdf", b"one")
    put(downloads, "b.pdf", b"two")
    categories = [{"name": "Finance", "layout": "{year}/{issuer}"}, {"name": "Other"}]
    config = fake_config(
        downloads, output_root=str(volume.mountpoint / "Library"), categories=categories
    )
    one = answer().model_copy(update={"issuer": "Acme", "document_date": date(2024, 5, 1)})
    two = answer().model_copy(update={"issuer": "ACME Inc.", "document_date": date(2024, 6, 1)})
    pipeline.run(config, FakeProvider({"a.pdf": one, "b.pdf": two}), simulate=False)
    folder = volume.mountpoint / "Library" / "Finance" / "2024" / "Acme"
    assert sorted(p.name for p in folder.iterdir()) == ["a.pdf", "b.pdf"]
    assert leftovers(downloads, volume.mountpoint / "Library") == []
    with Store.open(config.database) as store:
        report = undo_run(store, config=config)
    assert report.skipped == []
    assert (downloads / "a.pdf").read_bytes() == b"one"
    assert (downloads / "b.pdf").read_bytes() == b"two"
