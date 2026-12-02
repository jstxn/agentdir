# Releasing AgentDir

AgentDir releases go to GitHub Releases, PyPI, and npm. The PyPI distribution
is `agentdir-cli` (the plain `agentdir` name is held by an unrelated project);
the importable package and CLI remain `agentdir`. Both PyPI (`agentdir-cli`)
and npm (`@jstxn/agentdir-pi`) publishing happen automatically via OIDC trusted
publishing in `.github/workflows/publish.yml` whenever a GitHub Release is
published.

## Bump The Version

The version appears in several shipped files. CI fails when `pyproject.toml`,
`package.json`, `src/agentdir/__init__.py`, and `scripts/install.sh` disagree,
but the rest are not checked automatically:

- `pyproject.toml` and `src/agentdir/__init__.py`
- `package.json` (both `version` and the `pi.image` tag URL)
- `scripts/install.sh` — the release the public `curl | bash` installer
  downloads. A stale value here keeps shipping the previous version.
- `scripts/rollback.sh` — set to the *previous* release
- `README.md` and `docs/PI_PACKAGE.md` Pi install lines
- `tests/test_pi_package.py` and `tests/test_agent_first.py`

## Preflight

```bash
git status --short --branch
python3 -m compileall src tests
uv run --with pytest pytest -q
bash -n examples/dogfood-session.sh
AGENTDIR_FORCE_SOURCE=1 KEEP_WORKDIR=1 bash examples/dogfood-session.sh
```

## Build

```bash
rm -rf dist
uv run --with build python -m build
npm pack --pack-destination dist
cp scripts/install.sh dist/install-agentdir.sh
cp scripts/rollback.sh dist/rollback-agentdir.sh
chmod +x dist/install-agentdir.sh
chmod +x dist/rollback-agentdir.sh
```

Expected assets (substitute the release version):

```text
dist/agentdir_cli-0.11.0-py3-none-any.whl
dist/agentdir_cli-0.11.0.tar.gz
dist/jstxn-agentdir-pi-0.11.0.tgz
dist/install-agentdir.sh
dist/rollback-agentdir.sh
```

## Tag And Release

```bash
git tag -a v0.11.0 -m "Release AgentDir v0.11.0"
git push origin main
git push origin v0.11.0

gh release create v0.11.0 \
  dist/agentdir_cli-0.11.0-py3-none-any.whl \
  dist/agentdir_cli-0.11.0.tar.gz \
  dist/jstxn-agentdir-pi-0.11.0.tgz \
  dist/install-agentdir.sh \
  dist/rollback-agentdir.sh \
  --repo jstxn/agentdir \
  --title "AgentDir v0.11.0" \
  --notes-file docs/releases/v0.11.0.md
```

Publishing the release triggers `publish.yml`, which verifies the release tag,
runs the test suite, publishes `agentdir-cli` to PyPI, and publishes
`@jstxn/agentdir-pi` to npm with provenance via OIDC trusted publishing.

## Verify The Pi Package On npm

One-time setup on npmjs.com (under `@jstxn/agentdir-pi` → Settings → Trusted
Publisher → GitHub Actions):

- **Organization or user:** `jstxn`
- **Repository:** `agentdir`
- **Workflow filename:** `publish.yml`
- **Environment name:** `npm`

After the `Publish Release` workflow finishes, confirm `@jstxn/agentdir-pi`
landed:

```bash
npm view @jstxn/agentdir-pi version
```

If you ever need to publish manually from a local checkout instead:

```bash
npm publish --access public
```

## Release Verification

Use a disposable environment:

```bash
tmp="$(mktemp -d)"
gh release download v0.11.0 --repo jstxn/agentdir --pattern install-agentdir.sh --dir "$tmp"
AGENTDIR_PREFIX="$tmp/prefix" AGENTDIR_HOME="$tmp/home" AGENTDIR_FORCE_VENV=1 bash "$tmp/install-agentdir.sh"
"$tmp/prefix/bin/agentdir" --help
"$tmp/prefix/bin/agentdir" --version
```

Then run a real local session:

```bash
repo="$tmp/repo"
mkdir -p "$repo"
git -C "$repo" init
printf 'release smoke\n' > "$tmp/body.txt"
cd "$repo"
"$tmp/prefix/bin/agentdir" adopt --install-skill store --gitignore user
"$tmp/prefix/bin/agentdir" work start "release smoke" --emit-context
"$tmp/prefix/bin/agentdir" run -- python3 -c "print('release smoke')"
"$tmp/prefix/bin/agentdir" context build "release smoke"
"$tmp/prefix/bin/agentdir" memory search "release smoke"
"$tmp/prefix/bin/agentdir" status
"$tmp/prefix/bin/agentdir" evidence --brief
"$tmp/prefix/bin/agentdir" timeline
"$tmp/prefix/bin/agentdir" report final --format json
"$tmp/prefix/bin/agentdir" work finish --json
```

## Rollback Verification

Before publishing a major behavior change, verify rollback from the new build
back to the previous stable release in a disposable environment:

```bash
tmp="$(mktemp -d)"
AGENTDIR_PREFIX="$tmp/prefix" \
AGENTDIR_HOME="$tmp/home" \
AGENTDIR_FORCE_VENV=1 \
AGENTDIR_WHEEL="$PWD/dist/agentdir_cli-0.11.0-py3-none-any.whl" \
  bash dist/install-agentdir.sh

AGENTDIR_PREFIX="$tmp/prefix" \
AGENTDIR_HOME="$tmp/home" \
AGENTDIR_FORCE_VENV=1 \
  bash dist/rollback-agentdir.sh v0.10.0

"$tmp/prefix/bin/agentdir" --help
```
