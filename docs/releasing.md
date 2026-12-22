# Releasing

Releases are cut by hand by the maintainer. There is no release workflow, and
nothing is published to PyPI: users install with Homebrew
(`brew install luizpereiradev/tap/flib`, built from the release's source
archive) or from the repository with `./scripts/install.sh`; both install
exactly the versions in `uv.lock`. A release is a tag on `main`, a GitHub
release with notes from the CHANGELOG, and one commit to the Homebrew tap
(whose CI builds the bottle Homebrew installs).

A pre-release is tagged `vX.Y.Z-rcN`, and the commit it points to has `version = "X.Y.ZrcN"` in `pyproject.toml` (PEP 440),
so `flib --version` says `X.Y.ZrcN`; the final release then sets
`version = "X.Y.Z"`. Follow the checklist below for both, with `--prerelease`
for the GitHub release of an rc.

## Checklist

Replace `X.Y.Z` with the new version ([Semantic Versioning](https://semver.org/);
before 1.0, a minor bump may break things and must say so).

1. **`main` is green.** The latest commit on `main` passed CI (the `CI passed`
   check, which on `main` covers Python 3.11 through 3.15) and the Security
   workflow. Do not release from a commit whose checks are still running.
2. **Try it.** On a clean clone of that commit: `./scripts/install.sh`, then
   `flib --version`, `flib check-config` and `flib simulate` on your own
   configuration. For a release that changes classification or moving, run
   the [acceptance check](acceptance.md).
3. **Prepare the release pull request** (branch `chore/release-vX.Y.Z`):
   - In `CHANGELOG.md`, rename `## [Unreleased]` to `## [X.Y.Z] - YYYY-MM-DD`
     (today's date), add a new empty `## [Unreleased]` above it, and update
     the link references at the bottom:

     ```markdown
     [Unreleased]: https://github.com/luizpereiradev/file-librarian/compare/vX.Y.Z...HEAD
     [X.Y.Z]: https://github.com/luizpereiradev/file-librarian/releases/tag/vX.Y.Z
     ```

     (for a later release, `[X.Y.Z]` compares the previous tag with `vX.Y.Z`).
   - Set `version = "X.Y.Z"` in `pyproject.toml` if it is not already, then
     `uv lock` so `uv.lock` records it (only the `file-librarian` entry may
     change; `uv lock --check` must pass).
   - Set the same version in `packaging/mcpb/manifest.json`, written as in the
     tag (`X.Y.Z`, or `X.Y.Z-rcN`): the tests fail until the two agree.
   - If the release ends a "Development Status" stage, update that classifier.
   - Title the pull request `chore: release vX.Y.Z`, wait for `CI passed`,
     and squash-merge it.
4. **Tag the merge commit** on `main`, not the branch:

   ```sh
   git switch main && git pull --ff-only
   uv run flib --version          # must print flib X.Y.Z
   git tag -s vX.Y.Z -m "vX.Y.Z"  # signed (needs git signing set up)
   git push origin vX.Y.Z
   ```

   Without signing set up, use an annotated tag instead:
   `git tag -a vX.Y.Z -m "vX.Y.Z"`. Never a lightweight tag.

5. **Publish the GitHub release** from the tag, with the version's CHANGELOG
   section as the notes:

   ```sh
   gh release create vX.Y.Z --title "vX.Y.Z" --notes-file notes.md --verify-tag
   ```

   where `notes.md` is the `## [X.Y.Z]` section without its heading. Add
   `--prerelease` while the version is below 1.0 if you want GitHub to flag
   it.

   Then build the [Claude Desktop extension](mcp.md#2-add-it-to-claude-desktop)
   from the tag and attach it:

   ```sh
   git switch --detach vX.Y.Z
   uv run python -m scripts.mcpb   # prints the sha256 of dist/flib.mcpb
   gh release upload vX.Y.Z dist/flib.mcpb
   git switch main
   ```

   The same sources give the same bytes, so anyone can build it from the tag
   and compare.
6. **Move the Homebrew formula** to the tag: in
   [luizpereiradev/homebrew-tap](https://github.com/luizpereiradev/homebrew-tap),
   a pull request changing `url` and `sha256` in `Formula/flib.rb`, as its
   README shows. Homebrew trusts that sha256, not the tag's signature:
   compute it from the archive of the tag you just pushed. The pinned
   versions and hashes come from the tag's `uv.lock` and
   `build-constraints.txt` at build time, so nothing else is regenerated.
   When the pull request's Tests pass (test-bot builds and checks the
   bottles), run the tap's **Publish bottles** workflow with its number: it
   uploads the bottles to a release of the tap and pushes the bottle block. For v0.1.0, the first release,
   also update the "Status:" line of the first screen, in the README and on
   both home pages
   (`docs/index.md`, `docs/pt-BR/index.md`).
7. **Afterwards:** check the release page renders, that `brew update && brew
   upgrade flib` (or `brew install luizpereiradev/tap/flib`) installs
   `flib X.Y.Z`, and that a fresh `git clone` + `git checkout vX.Y.Z` +
   `./scripts/install.sh` works.

## Do not

- **Do not publish to PyPI**, from a laptop or otherwise. PyPI publishing is
  planned for v1.0, through a dedicated workflow with Trusted Publishing
  ([ADR 0003](decisions/0003-supply-chain.md)). Until then the install paths
  are the Homebrew tap, built from the release's source archive, and the
  repository with `scripts/install.sh`.
- **Do not add a release workflow** or upload build artifacts to the release,
  except `flib.mcpb`: it holds no copy of flib, only a launcher, a manifest,
  the icon and the license, all from the repository. For flib itself the
  source archive GitHub attaches is enough; its only built artifacts are the
  Homebrew bottles, which the tap's own CI builds from that archive and
  attaches to the tap's releases, never to this repository's.
- **Do not move or delete a pushed tag.** If a release is broken, fix it on
  `main` and release `X.Y.Z+1`.
- **Do not bump dependencies in the release pull request.** It changes the
  CHANGELOG, the version (in `pyproject.toml` and the extension's manifest) and
  the lock's own entry, nothing else.
- **Do not release with the quarantine bypassed.** An `exclude-newer-package`
  exception from [Urgent security fixes](https://github.com/luizpereiradev/file-librarian/blob/main/SECURITY.md#urgent-security-fixes)
  may ship if the advisory needs it, but say so in the release notes.
