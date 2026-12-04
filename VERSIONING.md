# Versioning and releases

Two components, versioned independently with [SemVer](https://semver.org):

| Component | Version lives in | Tag | Release produces |
|---|---|---|---|
| **Plugin** (`nutcracker-claude-code/`) | both `plugin.json`, `.claude-plugin/marketplace.json`, README header, CHANGELOG | `plugin-vX.Y.Z` | GitHub Release with the installer, plugin zip, and native engine wheels (`plugin-release.yml`) |
| **Engine** (`nutcracker-engine-src/`) | `pyproject.toml` | `engine-vX.Y.Z` | wheels for 5 platforms on PyPI (`engine-release.yml`) |

Never edit versions by hand: `tools/bump_version.py` changes every location at once, and
`tools/check_release.py` (run by CI and `build.sh`) fails when they disagree.

## What changes which number

| Change | Plugin | Engine |
|---|---|---|
| Bug fix, no behaviour change for users | patch | patch |
| New command, setting, or measured improvement | minor | minor |
| Removed/renamed command or setting, changed stored-session format | major | major (and a migration note) |
| Docs, evidence, presentations only | none | none |

Before 1.0.0, a minor bump may still contain breaking changes; say so in the CHANGELOG.

## Release checklist

The public one-command installer requires a completed plugin release, not just a public repository.
`plugin-wheels.yml` builds and tests Windows x64, macOS Intel/Apple Silicon, and Linux x64/ARM64. The plugin
release waits for every target, packages all wheels into the zip, and attaches them separately for marketplace
setup fallback. PyPI publication is independent; a public GitHub plugin release is sufficient for installation.

1. Branch from `main`: `git switch -c release/plugin-vX.Y.Z`.
2. `python tools/bump_version.py plugin X.Y.Z "title"` (or `engine`, or `patch|minor|major`).
3. Fill in the CHANGELOG section. Any claimed improvement needs evidence (next section).
4. Evidence: a pre-registration in `nutcracker-claude-code/ab/PREREG_*.md` **before** the run, the run in
   `ab_results/<run>/`, then `python tools/evidence.py` to regenerate `docs/evidence/EVIDENCE.md`.
5. Deck: `docs/presentations/plugin-vX.Y.Z/deck.md` from `docs/presentations/TEMPLATE.md` (numbers only from EVIDENCE.md).
6. `./build.sh` (Rust + Python tests, release checks, evidence check, manifests, zip).
7. Open a PR; CI must pass; merge.
8. On `main`: `git tag plugin-vX.Y.Z && git push origin plugin-vX.Y.Z`. The workflow re-checks the tag
   against the version and that the CHANGELOG section has no TODO, runs the tests, and publishes.

## Branches and commits

* `main` is always releasable; work happens on `feat/…`, `fix/…`, `docs/…`, `release/…` branches via PRs.
* Commit messages: imperative summary line (`plugin: store outputs over 1 MiB in parts`), prefixed with the
  component (`plugin:`, `engine:`, `repo:`, `docs:`, `evidence:`).
* Release zips and wheels are build outputs: they go to GitHub Releases / PyPI, not into git
  (the only committed wheel is the bundled `engine_patch/` one that `/nutcracker:setup` installs offline).
