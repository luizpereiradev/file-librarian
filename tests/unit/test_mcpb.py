"""The Claude Desktop bundle: ``scripts/mcpb.py`` and ``packaging/mcpb/``.

The launcher runs in the real Node, with a fake ``flib``. A copy of it is used whose
Homebrew prefixes point into the temporary folder, so a flib installed on the Mac that
runs the tests is never found, nor started.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import jsonschema  # type: ignore[import-untyped]
import pytest
from scripts import mcpb

from tests._helpers import REPO_ROOT

SCHEMA = REPO_ROOT / "tests" / "fixtures" / "mcpb-manifest" / "mcpb-manifest-v0.3.schema.json"
LAUNCHER = REPO_ROOT / "packaging" / "mcpb" / "server" / "index.mjs"
PREFIXES = 'const PREFIXES = ["/opt/homebrew", "/usr/local"];'
UNSET = {"--flib": "${user_config.flib_path}", "--config": "${user_config.config_path}"}
"""What Claude Desktop passes for an option left empty."""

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
        source = LAUNCHER.read_text(encoding="utf-8")
        assert source.count(PREFIXES) == 1
        prefixes = json.dumps([str(self.apple), str(self.intel)])
        self.script = folder / "extension folder" / "index.mjs"
        self.script.parent.mkdir()
        self.script.write_text(
            source.replace(PREFIXES, f"const PREFIXES = {prefixes};"), encoding="utf-8"
        )
        self.node = node

    def start(self, flib: str | None = None, config: str | None = None) -> subprocess.Popen[str]:
        chosen = {"--flib": flib, "--config": config}
        args = [x for k, v in chosen.items() for x in (k, UNSET[k] if v is None else v)]
        return subprocess.Popen(  # noqa: S603 - our launcher
            [self.node, str(self.script), *args],
            env={"HOME": str(self.home), "PATH": "/usr/bin:/bin"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

    def run(self, send: str = "", **options: str | None) -> tuple[int, list[str], str]:
        process = self.start(**options)
        out, err = process.communicate(send, timeout=30)
        return process.returncode, out.splitlines(), err


@pytest.fixture
def launcher(node: str, tmp_path: Path) -> Launcher:
    return Launcher(node, tmp_path)


def fake_flib(path: Path) -> Path:
    path.parent.mkdir(parents=True)
    path.write_text(FAKE_FLIB, encoding="utf-8")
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


def test_empty_settings_are_no_settings(launcher: Launcher) -> None:
    flib = fake_flib(launcher.apple / "bin" / "flib")
    assert launcher.run(flib="", config="")[1] == [str(flib), "mcp"]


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


def test_a_flib_that_does_not_start_is_reported(launcher: Launcher) -> None:
    broken = fake_flib(launcher.apple / "bin" / "flib")
    broken.write_text("#!/no/such/interpreter\n", encoding="utf-8")
    assert f"{broken} could not be started" in failure(launcher)


def test_a_wrong_path_in_the_settings_is_never_replaced_by_another(launcher: Launcher) -> None:
    fake_flib(launcher.apple / "bin" / "flib")
    assert "there is no flib program at /nowhere/flib" in failure(launcher, flib="/nowhere/flib")
    assert "must be a full path: flib" in failure(launcher, flib="flib")
    assert "must be a full path: ~/c.yaml" in failure(launcher, config="~/c.yaml")


def test_stopping_the_launcher_stops_flib(launcher: Launcher) -> None:
    flib = fake_flib(launcher.apple / "bin" / "flib")
    flib.write_text('#!/bin/sh\necho "$$"\nexec /bin/sleep 60\n', encoding="utf-8")
    process = launcher.start()
    assert process.stdout is not None
    pid = int(process.stdout.readline())
    process.send_signal(signal.SIGTERM)
    process.communicate(timeout=30)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_the_launcher_uses_no_network_and_no_shell() -> None:
    source = LAUNCHER.read_text(encoding="utf-8")
    imported = {line.split('"')[1] for line in source.splitlines() if line.startswith("import ")}
    assert imported == {
        "node:child_process", "node:fs", "node:os", "node:path", "node:readline",
    }  # fmt: skip
    for word in ("fetch(", "shell: true", "exec(", "execSync", "import(", "require("):
        assert word not in source
