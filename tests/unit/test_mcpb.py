"""The Claude Desktop bundle: ``scripts/mcpb.py`` and ``packaging/mcpb/``.

The launcher runs in the real Node, with a fake ``flib``. A copy of it is used whose
Homebrew prefixes point into the temporary folder, so a flib installed on the Mac that
runs the tests is never found, nor started. Its two grace periods are shortened too.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import jsonschema  # type: ignore[import-untyped]
import pytest
from scripts import mcpb

from tests._helpers import REPO_ROOT

SCHEMA = REPO_ROOT / "tests" / "fixtures" / "mcpb-manifest" / "mcpb-manifest-v0.3.schema.json"
LAUNCHER = REPO_ROOT / "packaging" / "mcpb" / "server" / "index.mjs"
PREFIXES = 'const PREFIXES = ["/opt/homebrew", "/usr/local"];'
GRACE = ("const FINISH_MS = 5000;", "const STOP_MS = 2000;")
SIGNALS = [signal.SIGINT, signal.SIGTERM, signal.SIGHUP]
UNSET = {"--flib": "${user_config.flib_path}", "--config": "${user_config.config_path}"}
"""What an option left empty may arrive as."""

FAKE_FLIB = """\
#!/bin/sh
echo "log line" >&2
for arg in "$0" "$@"; do printf '%s\\n' "$arg"; done
while IFS= read -r line; do printf 'echo %s\\n' "$line"; done
exit 7
"""
"""Prints how it was called, then every line it is sent, until its input closes."""


@pytest.fixture
def manifest() -> dict[str, Any]:
    data = json.loads(mcpb.FILES["manifest.json"].read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


# The manifest and the build


def test_the_manifest_follows_the_published_schema(manifest: dict[str, Any]) -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(manifest, schema)
    with pytest.raises(jsonschema.ValidationError):  # the schema refuses unknown keys
        jsonschema.validate(manifest | {"unknown": 1}, schema)


def test_the_manifest_has_the_project_version(manifest: dict[str, Any]) -> None:
    mcpb.check(manifest, mcpb.project_version())
    with pytest.raises(mcpb.BundleError, match=r"set it to '99\.0\.0-rc1'"):
        mcpb.check(manifest, "99.0.0rc1")


@pytest.mark.parametrize(
    ("project", "bundle"), [("0.1.0rc4", "0.1.0-rc4"), ("1.2.3", "1.2.3"), ("1.0.0b1", "1.0.0-b1")]
)
def test_versions_as_the_manifest_writes_them(project: str, bundle: str) -> None:
    assert mcpb.semver(project) == bundle


def test_a_version_with_no_form_for_the_manifest_is_refused() -> None:
    with pytest.raises(mcpb.BundleError):
        mcpb.semver("1.0.dev3")


def test_a_manifest_that_names_a_missing_file_is_refused(manifest: dict[str, Any]) -> None:
    with pytest.raises(mcpb.BundleError, match=r"other\.png"):
        mcpb.check(manifest | {"icon": "other.png"}, mcpb.project_version())


def test_the_manifest_runs_the_launcher_on_macos_only(manifest: dict[str, Any]) -> None:
    server = manifest["server"]
    assert manifest["compatibility"]["platforms"] == ["darwin"]
    assert server["mcp_config"]["command"] == "node"
    assert server["mcp_config"]["args"][0] == "${__dirname}/" + server["entry_point"]
    used = {a for a in server["mcp_config"]["args"] if a.startswith("${user_config.")}
    assert used == {f"${{user_config.{key}}}" for key in manifest["user_config"]}
    assert used == set(UNSET.values())
    # Nothing to fill in to install it, and no switch that looks like flib's read_only.
    assert not any(option["required"] for option in manifest["user_config"].values())


def test_the_same_sources_give_the_same_bundle(tmp_path: Path) -> None:
    first, second = tmp_path / "a" / "flib.mcpb", tmp_path / "b" / "flib.mcpb"
    assert mcpb.build(first) == mcpb.build(second)
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as bundle:
        assert bundle.testzip() is None
        assert bundle.namelist() == ["manifest.json", "server/index.mjs", "icon.png", "LICENSE"]
        for name, source in mcpb.FILES.items():
            assert bundle.read(name) == source.read_bytes()


def test_the_build_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "flib.mcpb"
    assert mcpb.main(["--out", str(out)]) == 0
    assert str(out) in capsys.readouterr().out
    assert out.is_file()


# The launcher


@pytest.fixture
def node() -> str:
    found = shutil.which("node")
    if found is None:
        assert "GITHUB_ACTIONS" not in os.environ, "the CI image has no node"
        pytest.skip("needs node")
    return found


class Launcher:
    """The launcher with two Homebrew prefixes and a home folder of its own."""

    def __init__(self, node: str, folder: Path) -> None:
        self.apple, self.intel = folder / "opt homebrew", folder / "usr local"
        self.home = folder / "home of someone"
        self.home.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin"}
        self.started: list[subprocess.Popen[str]] = []
        source = LAUNCHER.read_text(encoding="utf-8")
        prefixes = json.dumps([str(self.apple), str(self.intel)])
        changes = {PREFIXES: f"const PREFIXES = {prefixes};"}
        changes |= {line: line.partition("=")[0] + "= 300;" for line in GRACE}
        for line, changed in changes.items():
            assert source.count(line) == 1
            source = source.replace(line, changed)
        self.script = folder / "extension folder" / "index.mjs"
        self.script.parent.mkdir()
        self.script.write_text(source, encoding="utf-8")
        self.node = node

    def start(self, flib: str | None = None, config: str | None = None) -> subprocess.Popen[str]:
        """The launcher running, its input open, as while the app runs."""
        chosen = {"--flib": flib, "--config": config}
        args = [x for k, v in chosen.items() for x in (k, UNSET[k] if v is None else v)]
        process = subprocess.Popen(  # noqa: S603 - our launcher
            [self.node, str(self.script), *args],
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.started.append(process)
        return process

    def run(self, send: str = "", **options: str | None) -> tuple[int, list[str], str]:
        process = self.start(**options)
        out, err = process.communicate(send, timeout=30)
        return process.returncode, out.splitlines(), err


@pytest.fixture
def launcher(node: str, tmp_path: Path) -> Iterator[Launcher]:
    made = Launcher(node, tmp_path)
    yield made
    for process in made.started:
        process.kill()
        process.wait()
        for stream in (process.stdin, process.stdout, process.stderr):
            assert stream is not None
            with contextlib.suppress(BrokenPipeError):  # input never read
                stream.close()


def fake_flib(path: Path, script: str = FAKE_FLIB) -> Path:
    path.parent.mkdir(parents=True)
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


def test_it_connects_the_app_to_flib(launcher: Launcher) -> None:
    flib = fake_flib(launcher.apple / "bin" / "flib")
    code, out, err = launcher.run(send="one\ntwo\n")
    # Input, output, log and exit status all pass through; the path has a space.
    assert out == [str(flib), "mcp", "echo one", "echo two"]
    assert err == "log line\n"
    assert code == 7


def test_homebrew_comes_before_the_install_script(launcher: Launcher) -> None:
    local = fake_flib(launcher.home / ".local" / "bin" / "flib")
    assert launcher.run()[1][0] == str(local)
    intel = fake_flib(launcher.intel / "bin" / "flib")
    assert launcher.run()[1][0] == str(intel)
    apple = fake_flib(launcher.apple / "bin" / "flib")
    assert launcher.run()[1][0] == str(apple)


def test_the_paths_from_the_settings_are_used_as_they_are(
    launcher: Launcher, tmp_path: Path
) -> None:
    fake_flib(launcher.apple / "bin" / "flib")
    chosen = fake_flib(tmp_path / "my tools; echo $HOME" / "flib")
    config = "/some where/$(id) `id`; config.yaml"
    _, out, _ = launcher.run(flib=str(chosen), config=config)
    assert out == [str(chosen), "mcp", "--config", config]


@pytest.mark.parametrize("empty", ["", "null", "undefined"])
def test_empty_settings_are_no_settings(launcher: Launcher, empty: str) -> None:
    flib = fake_flib(launcher.apple / "bin" / "flib")
    assert launcher.run(flib=empty, config=empty)[1] == [str(flib), "mcp"]


def test_flib_gets_the_environment_without_what_loads_other_code(launcher: Launcher) -> None:
    # Python itself, not a shell script: macOS drops DYLD_* before /bin/sh starts.
    show = f"#!{sys.executable}\nimport json, os\nprint(json.dumps(dict(os.environ)))\n"
    fake_flib(launcher.apple / "bin" / "flib", show)
    kept = {"FLIB_CONFIG": "/c.yaml", "ANTHROPIC_API_KEY": "fake", "MY_PYTHONPATH": "x"}
    dropped = {
        "PYTHONPATH": "/nowhere",
        "PYTHONSTARTUP": "/nowhere.py",
        "DYLD_FLIB_TEST": "1",
        "NODE_OPTIONS": "--no-warnings",
    }
    launcher.env |= kept | dropped
    seen = json.loads(launcher.run()[1][0])
    assert seen.items() >= (kept | {"HOME": str(launcher.home)}).items()
    assert not dropped.keys() & seen.keys()


INITIALIZE = json.dumps({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}}) + "\n"


def failure(launcher: Launcher, **options: str | None) -> str:
    """The message of a start that fails: in the log, and answering the first request."""
    code, out, err = launcher.run(send=INITIALIZE, **options)
    assert code == 1
    answer = json.loads(out[0])
    assert len(out) == 1
    assert answer["id"] == 0
    message = answer["error"]["message"]
    assert isinstance(message, str)
    assert err == f"file-librarian: {message}\n"
    return message


def test_without_flib_it_says_how_to_install_it(launcher: Launcher) -> None:
    message = failure(launcher)
    assert "flib is not installed" in message
    assert "brew install luizpereiradev/tap/flib" in message
    for folder in (launcher.apple, launcher.intel, launcher.home / ".local"):
        assert str(folder / "bin" / "flib") in message
    assert launcher.run()[0] == 1  # and it ends when the app sends nothing


def test_a_file_that_cannot_run_is_not_flib(launcher: Launcher) -> None:
    fake_flib(launcher.apple / "bin" / "flib").chmod(0o644)
    (launcher.intel / "bin" / "flib").mkdir(parents=True)
    assert "flib is not installed" in failure(launcher)


NOT_PROGRAMS = {
    "no interpreter": b"#!/no/such/interpreter\n",
    "empty": b"",
    "another processor": bytes.fromhex("cffaedfe 12000001 00000000 02000000") + bytes(4096),
}


@pytest.mark.parametrize("content", NOT_PROGRAMS.values(), ids=list(NOT_PROGRAMS))
def test_a_flib_that_does_not_start_is_reported(launcher: Launcher, content: bytes) -> None:
    broken = fake_flib(launcher.apple / "bin" / "flib")
    broken.write_bytes(content)
    assert f"{broken} could not be started" in failure(launcher)


def test_only_a_request_is_answered(launcher: Launcher) -> None:
    notification = '{"jsonrpc": "2.0", "method": "notifications/initialized"}'
    other = ["not json", "", "null", "[]", "5", '{"id": 5}', '{"id": null, "method": "x"}']
    code, out, _ = launcher.run(send="\n".join([*other, notification, INITIALIZE]))
    assert code == 1
    assert [json.loads(line)["id"] for line in out] == [0]
    assert launcher.run(send="not json\n")[:2] == (1, [])


def test_after_a_failed_start_it_reads_little(launcher: Launcher) -> None:
    process = launcher.start()
    assert process.stdin is not None
    with pytest.raises(BrokenPipeError):  # it ended with its input still open
        for _ in range(64):
            process.stdin.write("x" * 65536)
            process.stdin.flush()
    assert process.wait(timeout=30) == 1


@pytest.mark.parametrize("number", SIGNALS)
@pytest.mark.parametrize("installed", [True, False])
def test_a_signal_ends_it_after_a_failed_start(
    launcher: Launcher, number: signal.Signals, installed: bool
) -> None:
    if installed:
        fake_flib(launcher.apple / "bin" / "flib", "#!/no/such/interpreter\n")
    process = launcher.start()
    assert process.stderr is not None
    assert process.stderr.readline().startswith("file-librarian: ")
    process.send_signal(number)
    assert process.wait(timeout=30) == -number


def test_a_wrong_path_in_the_settings_is_never_replaced_by_another(launcher: Launcher) -> None:
    fake_flib(launcher.apple / "bin" / "flib")
    assert "there is no flib program at /nowhere/flib" in failure(launcher, flib="/nowhere/flib")
    assert "must be a full path: flib" in failure(launcher, flib="flib")
    assert "must be a full path: ~/c.yaml" in failure(launcher, config="~/c.yaml")


def test_it_ends_when_flib_does_with_the_app_still_connected(launcher: Launcher) -> None:
    fake_flib(launcher.apple / "bin" / "flib", "#!/bin/sh\necho last words\nexit 3\n")
    process = launcher.start()  # its input stays open
    assert process.wait(timeout=30) == 3
    assert process.stdout is not None
    assert process.stdout.read() == "last words\n"


def test_a_flib_ended_by_a_signal_is_a_failure(launcher: Launcher) -> None:
    fake_flib(launcher.apple / "bin" / "flib", "#!/bin/sh\nkill -KILL $$\n")
    assert launcher.run()[0] == 1


@pytest.mark.parametrize("number", SIGNALS)
def test_a_signal_is_passed_on_to_flib(launcher: Launcher, number: signal.Signals) -> None:
    name = number.name.removeprefix("SIG")
    fake_flib(
        launcher.apple / "bin" / "flib",
        f"#!/bin/sh\ntrap 'echo got {name}; exit 5' {name}\necho ready\n"
        "while :; do /bin/sleep 0.02; done\n",
    )
    process = launcher.start()
    assert process.stdout is not None
    assert process.stdout.readline() == "ready\n"
    process.send_signal(number)
    assert process.wait(timeout=30) == 5
    assert process.stdout.read() == f"got {name}\n"


@pytest.mark.parametrize("how", ["signal", "end of input"])
def test_a_flib_that_will_not_end_is_killed(launcher: Launcher, how: str) -> None:
    # Ignores its input and, as ignored signals stay ignored after exec, every signal.
    fake_flib(
        launcher.apple / "bin" / "flib",
        "#!/bin/sh\ntrap '' INT TERM HUP\necho $$\nexec /bin/sleep 60\n",
    )
    process = launcher.start()
    assert process.stdin is not None
    assert process.stdout is not None
    pid = int(process.stdout.readline())
    if how == "signal":
        process.send_signal(signal.SIGTERM)
    else:
        process.stdin.close()
    try:
        assert process.wait(timeout=30) == 1
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)


def test_the_launcher_uses_no_network_and_no_shell() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")
    imported = {line.split('"')[1] for line in source.splitlines() if line.startswith("import ")}
    assert imported == {
        "node:child_process", "node:fs", "node:os", "node:path",
    }  # fmt: skip
    for word in ("fetch(", "shell: true", "exec(", "execSync", "import(", "require("):
        assert word not in source
