"""Cross-volume moves onto real file systems, in disk images (RF-33). Opt-in.

Each test creates a small disk image in its temporary folder with
``hdiutil``, attaches it there (``-nobrowse``: Finder does not show it) and
detaches it afterwards, so only that image is ever written to, and only that
image's devices are ever detached. They run only with ``FLIB_TEST_VOLUMES=1``
(``FLIB_TEST_VOLUMES=1 uv run pytest -m volumes``), since creating images
takes seconds and needs ``hdiutil``.

Detaching (#162). A volume is detached once nothing is mounted on its mount
point and its device is gone, whatever ``hdiutil`` answers or goes on listing:
from the device recorded when it was attached, then by ``diskutil``, never
again on a device that no longer exists. ``hdiutil create`` attaches the image
to format it; a try that fails after that, retried with ``-ov``, leaves that
attachment listed under the same path as the one the test then attaches. That
leftover once passed for the test's volume: detached at once, it was "still
attached" for 15 seconds of "No such file or directory". Leftovers of the path
are now detached as soon as they are seen, and are never the test's volume.
Each image also carries ``.metadata_never_index`` and ``.fseventsd/no_log``
from the start, so Spotlight and ``fseventsd`` keep off the volume, and a
detach that still fails says who held it and what was tried
(``tests/_diagnostics.py``).

Waiting. ``hdiutil`` answers before the disk image framework has caught up:
``create`` returns while the attachment it formatted the image on is still
listed, and a ``detach`` of a leftover returns while it is. So nothing counts
the attachments of an image right after a command: ``settled`` waits, for at
most ``SETTLE_TIMEOUT`` seconds, until the count is the expected one, and
``create`` waits until its own attachment is gone. A leftover is detached with
the same patience as a volume (``release`` tries again for 15 seconds): right
after the command that failed it can be busy. What the tests do to a volume
behind the fixture's back (``by_another_program``) is retried like any other
command on a busy runner: a fresh volume can be "Resource busy" for a moment.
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
from collections.abc import Callable, Collection, Iterator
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
DISKUTIL = "diskutil"
RETRY_DELAYS = (1.0, 2.0, 4.0, 8.0)
"""Seconds to wait before each further try: five tries over 15 seconds. A busy
volume on a loaded runner needs seconds to be let go of, not fractions."""
SETTLE_TIMEOUT = 30.0
"""Seconds ``hdiutil info`` is given to list what the last command left."""
POLL = 0.25
NEVER_INDEX = (".metadata_never_index", ".fseventsd/no_log")
"""Put in each image when it is created: Spotlight never indexes the volume and
``fseventsd`` keeps no log on it, so neither holds it when it is detached."""
GUID = "GUID_partition_scheme"
"""The content of an image's own device, as ``hdiutil`` creates it."""
SUSPECTS = re.compile(r"/(mds\w*|mdworker\w*|fseventsd|fsck\w*|diskimages\w*|diskarbitrationd)$")
"""Processes that may hold a fresh volume, listed when a detach fails."""

Entities = list[dict[str, Any]]
"""The devices of one attachment of an image (``system-entities`` in ``hdiutil info``)."""


class DetachError(RuntimeError):
    """The volume was still mounted, or its device still there, after every try;
    the message says who held it and what was tried."""


class VolumeLeftAttachedWarning(UserWarning):
    """A volume that would not detach once its test was over."""


def _run(*args: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed tools with fixed arguments
        list(args), capture_output=True, text=True, check=False, timeout=timeout
    )


def present(device: str) -> bool:
    """``device`` has a node in ``/dev``."""
    return Path(device).exists()


def attachments(image: Path) -> list[Entities] | None:
    """Every attachment of ``image`` that ``hdiutil info`` lists, by its path, each
    as its devices; ``None`` when ``hdiutil info`` fails. Never another image's.

    One path can have more than one: an attachment of a file that was replaced
    since (``hdiutil create -ov``) stays listed under the same path (#162)."""
    result = _run(HDIUTIL, "info", "-plist", timeout=30)
    if result.returncode != 0:
        return None
    mine = image.resolve()
    images: list[dict[str, Any]] = plistlib.loads(result.stdout.encode()).get("images", [])
    return [
        list(i.get("system-entities", []))
        for i in images
        if Path(i.get("image-path", "")).resolve() == mine
    ]


def whole_disk(entities: Entities) -> str:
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


def devices(image: Path) -> set[str] | None:
    """The own device of each attachment of ``image`` that still has a node in
    ``/dev``; ``None`` when ``hdiutil info`` fails."""
    listed = attachments(image)
    if listed is None:
        return None
    return {disk for entities in listed if entities and present(disk := whole_disk(entities))}


def wait_until(condition: Callable[[], bool], timeout: float = SETTLE_TIMEOUT) -> bool:
    """Whether ``condition`` held within ``timeout`` seconds, asked every ``POLL``."""
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL)
    return True


def describe(listed: list[Entities] | None) -> str:
    """The attachments ``hdiutil info`` listed, each device with whether it has a node."""
    if listed is None:
        return "hdiutil info failed"

    def node(device: str) -> str:
        return device if present(device) else f"{device} (no node)"

    each = [", ".join(node(e["dev-entry"]) for e in es) or "(no devices)" for es in listed]
    return "; ".join(each) or "(none)"


def settled(image: Path, count: int) -> list[Entities]:
    """The attachments of ``image`` once ``count`` of them are listed, waiting at most
    ``SETTLE_TIMEOUT`` seconds: ``hdiutil`` answers before ``hdiutil info`` lists
    what it did. One still listed whose device is gone is not attached (``gone``),
    so if the listing has not caught up by then, the ones with a device are what
    is left. Fails the test when that is not ``count`` either."""
    last: list[Entities] | None = None

    def listed() -> bool:
        nonlocal last
        last = attachments(image)
        return last is not None and len(last) == count

    if wait_until(listed):
        assert last is not None
        return last
    alive = [e for e in last or [] if e and present(whole_disk(e))]
    assert len(alive) == count, (
        f"{count} attachment(s) of {image} expected, "
        f"{len(alive)} after {SETTLE_TIMEOUT:.0f}s: {describe(last)}"
    )
    return alive


def by_another_program(*command: str, done: Callable[[], bool]) -> None:
    """Run ``command`` as another program would on a test's volume, until ``done``.

    Tried again as any command on a busy runner is (a volume just attached can be
    "Resource busy" for a moment), then given ``SETTLE_TIMEOUT`` seconds to have
    taken effect. Fails the test, with every answer, when it never does."""
    tried = []
    for delay in (*RETRY_DELAYS, None):
        result = _run(*command, timeout=60)
        said = (result.stderr or result.stdout).strip().replace("\n", " / ")
        tried.append(f"exit {result.returncode} {said}")
        if result.returncode == 0 or done():
            break
        if delay is not None:
            time.sleep(delay)
    assert wait_until(done), f"{' '.join(command)} never took effect:\n" + "\n".join(tried)


def release(image: Path, keep: Collection[str] = ()) -> list[str]:
    """Detach every attachment of ``image`` but the ones whose device is in ``keep``;
    what was found, for the diagnostics (empty: nothing was).

    Never an error: such an attachment is a leftover (of a ``create`` or an
    ``attach`` that failed after it attached the image), mounted nowhere, and says
    nothing about the volume a test uses. Tried again, waiting longer each time, as
    long as its device is there: right after the failed command it can be "Resource
    busy", and one try left it attached for good."""
    found = []
    for entities in attachments(image) or []:
        if not entities:
            continue
        disk = whole_disk(entities)
        if disk in keep:
            continue
        mounts = [str(e["mount-point"]) for e in entities if "mount-point" in e]
        if not present(disk):  # only listed: nothing left to detach
            found.append(f"{disk} (mounted on {', '.join(mounts) or 'nothing'}): no device node")
            continue
        for delay in (*RETRY_DELAYS, None):
            for command in ((HDIUTIL, "detach", "-force", disk), (DISKUTIL, "eject", disk)):
                if not present(disk):
                    break
                _run(*command, timeout=60)
            if not present(disk) or delay is None:
                break
            time.sleep(delay)
        state = "still there" if present(disk) else "detached"
        found.append(f"{disk} (mounted on {', '.join(mounts) or 'nothing'}): {state}")
    return found


def hdiutil(*args: str, image: Path, keep: Collection[str] = ()) -> str:
    """Run ``hdiutil`` (``create``, ``attach``) on ``image``, trying again when it
    fails; its output. What a failed try left attached is detached, but never the
    attachments on ``keep`` (they were there before it).

    On a loaded machine (CI runners) a ``create`` or ``attach`` right after
    another image can fail once. Waiting a little fixes it, once what the failed
    try left attached is detached: ``create`` attaches the image to format it,
    and the next try (``-ov``) replaces the file, so a leftover would stay listed
    under the same path, a second attachment nobody detaches (#162).
    """
    result = None
    for delay in (*RETRY_DELAYS, None):
        result = _run(HDIUTIL, *args)
        if result.returncode == 0:
            return result.stdout
        left = release(image, keep=keep)
        _diagnostics.note(
            f"hdiutil {args[0]} {image} failed (exit {result.returncode})",
            f"{result.stderr.strip()}\nleft attached by it: {'; '.join(left) or '(none)'}",
        )
        if delay is not None:
            time.sleep(delay)
    assert result is not None
    raise RuntimeError(
        f"hdiutil {args[0]} failed {len(RETRY_DELAYS) + 1} times "
        f"(exit {result.returncode}): {result.stderr.strip()}"
    )


class Volume:
    def __init__(self, fs: str, image: Path, mountpoint: Path) -> None:
        self.fs = fs
        self.image = image
        self.mountpoint = mountpoint
        self.device: str | None = None
        self.tried: list[str] = []
        """What the last ``detach`` ran, and what each command answered."""

    def attach(self) -> None:
        out = hdiutil(
            "attach", "-plist", "-nobrowse", "-noautoopen", "-noverify", "-noautofsck",
            "-mountpoint", str(self.mountpoint), str(self.image), image=self.image,
        )  # fmt: skip
        self.device = whole_disk(plistlib.loads(out.encode())["system-entities"])
        # Only this attachment is the test's. Any other one of this path is a
        # leftover: detached now, so that it never passes for this volume.
        if found := release(self.image, keep={self.device}):
            _diagnostics.note(f"leftover attachments of {self.image}", "\n".join(found))

    def mounted(self) -> bool:
        """The mount point is a mount (another device than its parent folder's)."""
        return os.path.ismount(self.mountpoint)

    def ours(self, device: str) -> bool:
        """``device`` exists and is still this image's: never act on a device number
        that another image got since. When ``hdiutil info`` fails, its node is all
        there is to go by."""
        if not present(device):
            return False
        listed = attachments(self.image)
        return listed is None or any(e and device == whole_disk(e) for e in listed)

    def gone(self) -> bool:
        """Detached, as far as a test can tell: nothing is mounted on the mount
        point any more, and the image's device is either gone from ``/dev`` or no
        longer this image's in ``hdiutil info``. (The disk image framework can go
        on listing an attachment whose device is gone; that is not a volume.)"""
        return not self.mounted() and (self.device is None or not self.ours(self.device))

    def attached(self) -> bool:
        return self.device is not None and not self.gone()

    def current(self) -> str | None:
        """The device of this image now mounted on the mount point (``hdiutil info``):
        a re-attached image can be on another device than the one recorded."""
        here = self.mountpoint.resolve()
        for entities in attachments(self.image) or []:
            if entities and any(
                Path(e.get("mount-point", "/")).resolve() == here for e in entities
            ):
                return whole_disk(entities)
        return None

    def _commands(self) -> Iterator[tuple[str, ...] | None]:
        """Each way to let go of the volume, the gentlest first, decided only once
        the previous one has run (``None``: nothing to do that way now)."""
        assert self.device is not None
        yield (HDIUTIL, "detach", "-force", self.device) if self.ours(self.device) else None
        yield (DISKUTIL, "unmount", "force", str(self.mountpoint)) if self.mounted() else None
        yield (DISKUTIL, "eject", self.device) if self.ours(self.device) else None
        now = self.current()
        yield (HDIUTIL, "detach", "-force", now) if now and now != self.device else None

    def detach(self) -> None:
        """Unmount the volume and detach the image, waiting longer between tries.

        Done as soon as ``gone``, whatever the commands answered: a try can fail
        after it unmounted the volume, or detach it and still report an error, and
        none is run on a device that is no longer there ("No such file or
        directory"). ``DetachError``, with who held the volume, after the last.
        """
        assert self.device is not None, "not attached"
        self.tried = []
        for delay in (*RETRY_DELAYS, None):
            for command in self._commands():
                if self.gone():
                    break
                if command is not None:
                    result = _run(*command, timeout=60)
                    answer = (result.stderr or result.stdout).strip().replace("\n", " / ")
                    self.tried.append(f"{' '.join(command)}: exit {result.returncode} {answer}")
            if self.gone():
                self.device = None
                # Leftovers of the same path, if any: not this volume, never an error.
                if found := release(self.image):
                    _diagnostics.note(f"leftover attachments of {self.image}", "\n".join(found))
                return
            if delay is not None:
                time.sleep(delay)
        report = holders(self)
        kept = _diagnostics.note(f"detach {self.fs} {self.mountpoint}", report)
        raise DetachError(
            f"{self.fs} volume on {self.mountpoint} still attached after "
            f"{len(RETRY_DELAYS) + 1} tries\n{report}" + (f"\n(kept in {kept})" if kept else "")
        )

    def last_try(self) -> None:
        """At exit, for a volume left attached: one more detach, its result ignored."""
        if self.device is not None and self.ours(self.device):
            _run(HDIUTIL, "detach", "-force", self.device, timeout=60)
        release(self.image)


def holders(volume: Volume) -> str:
    """What is left of ``volume`` and who may hold it: every attachment of its image,
    the mount table, the processes with files on it (every user's with ``sudo`` on
    CI) and the ones that hold fresh volumes, and what ``detach`` tried."""
    listed = attachments(volume.image)
    lines = [f"recorded device: {volume.device}"]
    if listed is None:
        lines.append("hdiutil info failed")
    for entities in listed or []:
        nodes = [f"{e['dev-entry']}{'' if present(e['dev-entry']) else ' (no node)'}"
                 for e in entities]  # fmt: skip
        lines.append(f"attachment of the image: {', '.join(nodes) or '(no devices)'}")
        lines += [f"  {e['dev-entry']} mounted on {e['mount-point']}" for e in entities
                  if "mount-point" in e]  # fmt: skip
    mounted = volume.mounted()
    lines.append(f"mount point still mounted: {mounted}")
    here = str(volume.mountpoint.resolve())
    table = _run("mount", timeout=30).stdout.splitlines()
    lines += [f"mount: {m}" for m in table if f" on {here} (" in m]
    devices = [str(e["dev-entry"]) for entities in listed or [] for e in entities]
    if volume.device is not None and volume.device not in devices:
        devices.append(volume.device)
    sudo = ["sudo", "-n"] if os.environ.get("CI") == "true" else []
    targets = [d for d in devices if present(d)] + ([here] if mounted else [])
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
    lines.append("tried:\n" + ("\n".join(volume.tried) or "(nothing)"))
    return "\n".join(lines)


def create(fs: str, image: Path) -> None:
    """A new image of ``fs`` at ``image`` (replacing any), with ``NEVER_INDEX`` in it,
    once the attachment ``hdiutil create`` formatted it on is gone.

    ``create`` returns while that attachment can still be listed, and still have
    its device: counted, or attached over, it passed for another one. The ones
    that were there before (a leftover a test made on purpose) are left alone."""
    seed = image.parent / "seed"
    for name in NEVER_INDEX:
        (seed / name).parent.mkdir(parents=True, exist_ok=True)
        (seed / name).touch()
    before = devices(image) or set()
    hdiutil(
        "create", "-quiet", "-ov", "-size", "32m", "-fs", fs, "-volname", "flibtest",
        "-format", "UDRW", "-srcfolder", str(seed), str(image), image=image, keep=before,
    )  # fmt: skip
    if not wait_until(lambda: (now := devices(image)) is not None and now <= before):
        # Still attached: a leftover of this create, detached like any other.
        found = release(image, keep=before)
        _diagnostics.note(f"hdiutil create {image} left it attached", "\n".join(found))


@pytest.fixture(params=["APFS", "Case-sensitive APFS", "HFS+", "ExFAT"])
def volume(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Volume]:
    image = tmp_path / "volume.dmg"
    image.unlink(missing_ok=True)  # a failed earlier attempt may have left a partial image
    create(request.param, image)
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
        release(image)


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


# --- detaching itself (#162): it ends cleanly whatever state the volume was left in ----

FAILED_ON_CI = ["APFS", "HFS+"]
"""The file systems whose detach failed on CI: the forced states are tried on them."""


def leftover(fs: str, image: Path) -> None:
    """What a ``create`` that failed after it attached the image left on CI (#162):
    the image attached once more, mounted nowhere, then replaced (``-ov``)."""
    settled(image, 0)
    hdiutil("attach", "-nomount", "-noverify", "-noautofsck", str(image), image=image)
    settled(image, 1)
    create(fs, image)
    settled(image, 1)  # the leftover alone: create's own attachment is gone


@pytest.mark.parametrize("fs", FAILED_ON_CI)
def test_a_leftover_attachment_of_the_image_is_never_its_volume(
    fs: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    image = tmp_path / "volume.dmg"
    create(fs, image)
    leftover(fs, image)
    (tmp_path / "mnt").mkdir()
    disk = Volume(fs, image, tmp_path / "mnt")
    try:
        with monkeypatch.context() as patch:
            patch.setitem(globals(), "release", lambda image, keep=None: [])
            disk.attach()  # as on CI: the leftover still there once the test's volume is
        assert len(settled(image, 2)) == 2
        disk.detach()  # was: "No such file or directory" five times, the leftover listed
        assert not disk.mounted()
        assert len(disk.tried) == 1  # once, on the volume's own device
        assert settled(image, 0) == []  # and the leftover detached after it
    finally:
        disk.last_try()


@pytest.mark.parametrize("fs", FAILED_ON_CI)
def test_attaching_detaches_a_leftover_of_the_image(fs: str, tmp_path: Path) -> None:
    image = tmp_path / "volume.dmg"
    create(fs, image)
    leftover(fs, image)
    (tmp_path / "mnt").mkdir()
    disk = Volume(fs, image, tmp_path / "mnt")
    try:
        disk.attach()
        [mine] = settled(image, 1)
        assert whole_disk(mine) == disk.device
        disk.detach()
        assert settled(image, 0) == []
    finally:
        disk.last_try()


@pytest.mark.parametrize("volume", FAILED_ON_CI, indirect=True)
def test_detach_after_the_volume_was_unmounted_behind_its_back(volume: Volume) -> None:
    by_another_program(
        DISKUTIL, "unmount", "force", str(volume.mountpoint), done=lambda: not volume.mounted()
    )
    volume.detach()
    assert not volume.attached()
    assert settled(volume.image, 0) == []


def unplugged(volume: Volume, device: str) -> Callable[[], bool]:
    """Whether ``device`` is gone from ``/dev`` and nothing is mounted for ``volume``."""
    return lambda: not present(device) and not volume.mounted()


@pytest.mark.parametrize("volume", FAILED_ON_CI, indirect=True)
def test_detach_after_the_device_was_ejected_behind_its_back(volume: Volume) -> None:
    assert volume.device is not None
    by_another_program(DISKUTIL, "eject", volume.device, done=unplugged(volume, volume.device))
    volume.detach()
    assert volume.tried == []  # nothing run on a device that is no longer there
    assert not volume.attached()


@pytest.mark.parametrize("volume", FAILED_ON_CI, indirect=True)
def test_detach_after_the_image_was_attached_again_behind_its_back(volume: Volume) -> None:
    assert volume.device is not None
    # A plain detach, as another program would: "Resource busy" at first on CI.
    by_another_program(HDIUTIL, "detach", volume.device, done=unplugged(volume, volume.device))
    settled(volume.image, 0)
    hdiutil(
        "attach", "-nobrowse", "-noautoopen", "-noverify", "-noautofsck",
        "-mountpoint", str(volume.mountpoint), str(volume.image), image=volume.image,
    )  # fmt: skip
    assert volume.mounted()
    volume.detach()
    assert not volume.mounted()
    assert settled(volume.image, 0) == []


@pytest.mark.parametrize("volume", FAILED_ON_CI, indirect=True)
def test_a_volume_that_stays_mounted_still_fails_the_detach(
    volume: Volume, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Never a detach that passes for one: the volume still mounted after every try
    is a ``DetachError``, with what is left of it and what was tried."""
    real = _run

    def refused(*args: str, timeout: float = 120) -> subprocess.CompletedProcess[str]:
        if args[0] == DISKUTIL or args[:2] == (HDIUTIL, "detach"):
            return subprocess.CompletedProcess(list(args), 1, "", "Resource busy")
        return real(*args, timeout=timeout)

    with monkeypatch.context() as patch:
        patch.setitem(globals(), "_run", refused)
        patch.setitem(globals(), "RETRY_DELAYS", (0.0, 0.0))
        with pytest.raises(DetachError) as caught:
            volume.detach()
    assert volume.mounted() and volume.attached()
    message = str(caught.value)
    assert "still attached after 3 tries" in message
    assert "mount point still mounted: True" in message
    assert f"hdiutil detach -force {volume.device}: exit 1 Resource busy" in message
    assert f"diskutil unmount force {volume.mountpoint}: exit 1 Resource busy" in message
