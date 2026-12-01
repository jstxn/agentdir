from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import agentdir.cli as cli
from agentdir import skills
from agentdir.store import AgentDirError, init_root

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PROJECT_ROOT / "src"

_HEAVY_MODULES = {
    "agentdir.audit",
    "agentdir.context",
    "agentdir.control",
    "agentdir.daemon",
    "agentdir.doctor",
    "agentdir.federation",
    "agentdir.memory",
    "agentdir.retention",
    "agentdir.upgrade",
}


def _run_cli_and_list_loaded_modules(
    argv: list[str],
    *,
    cwd: Path,
    stdin_text: str | None = None,
) -> tuple[int, set[str]]:
    probe = (
        "import json, sys\n"
        "from agentdir import cli\n"
        f"argv = {argv!r}\n"
        "try:\n"
        "    rc = cli.main(argv)\n"
        "except SystemExit as exc:\n"
        "    rc = exc.code if isinstance(exc.code, int) else 0\n"
        "loaded = sorted(name for name in sys.modules if name.startswith('agentdir'))\n"
        "sys.stderr.write('__LOADED__=' + json.dumps({'rc': rc, 'modules': loaded}) + '\\n')\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC_ROOT)
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=cwd,
        env=env,
        input=stdin_text,
        text=True,
        capture_output=True,
        check=True,
    )
    marker = "__LOADED__="
    lines = [line for line in proc.stderr.splitlines() if line.startswith(marker)]
    assert lines, f"missing probe output:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    payload = json.loads(lines[-1][len(marker) :])
    return int(payload["rc"]), set(payload["modules"])


def test_fast_cli_commands_lazy_load_dependencies(tmp_path: Path) -> None:
    store = tmp_path / ".agentdir"
    init_root(store)

    rc, loaded = _run_cli_and_list_loaded_modules(["--version"], cwd=tmp_path)
    assert rc == 0
    assert loaded.isdisjoint(_HEAVY_MODULES | {"agentdir.index", "agentdir.query", "agentdir.skills", "agentdir.hooks"})

    rc, loaded = _run_cli_and_list_loaded_modules(
        ["root", "--require", "--quiet", "--root", str(store)],
        cwd=tmp_path,
    )
    assert rc == 0
    assert loaded.isdisjoint(_HEAVY_MODULES | {"agentdir.index", "agentdir.query", "agentdir.skills", "agentdir.hooks"})

    rc, loaded = _run_cli_and_list_loaded_modules(
        ["emit", "--root", str(store), "--type", "note", "--body", "-"],
        cwd=tmp_path,
        stdin_text="lazy emit test\n",
    )
    assert rc == 0
    assert loaded.isdisjoint(_HEAVY_MODULES | {"agentdir.index", "agentdir.query"})

    rc, loaded = _run_cli_and_list_loaded_modules(
        ["hooks", "record", "--root", str(store), "--hook", "pre-commit", "--original-exit-code", "0"],
        cwd=tmp_path,
    )
    assert rc == 0
    assert loaded.isdisjoint(_HEAVY_MODULES | {"agentdir.index", "agentdir.query"})

    rc, loaded = _run_cli_and_list_loaded_modules(
        ["run", "--root", str(store), "--quiet", "--", sys.executable, "-c", "pass"],
        cwd=tmp_path,
    )
    assert rc == 0
    assert loaded.isdisjoint(_HEAVY_MODULES | {"agentdir.index", "agentdir.query"})

    rc, loaded = _run_cli_and_list_loaded_modules(
        ["run", "--root", str(store), "--", sys.executable, "-c", "pass"],
        cwd=tmp_path,
    )
    assert rc == 0
    assert loaded.isdisjoint(_HEAVY_MODULES - {"agentdir.memory"})


def test_cli_lazy_getattr_and_parser_constants_stay_in_sync(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentdir import capture, claims, context, federation, gitignore, memory, review

    assert cli._VISIBILITY_CHOICES == federation.VISIBILITY_CHOICES
    assert cli._DEFAULT_MIN_SCORE == memory.DEFAULT_MIN_SCORE
    assert cli._RETRIEVAL_AUTO == memory.RETRIEVAL_AUTO
    assert cli._RETRIEVAL_MODES == memory.RETRIEVAL_MODES
    assert cli._RETRIEVAL_EXECUTION_MODES == memory.RETRIEVAL_EXECUTION_MODES
    assert cli._DEFAULT_MAX_CAPTURE_BYTES == capture.DEFAULT_MAX_CAPTURE_BYTES
    assert cli._GITIGNORE_CHOICES == gitignore.GITIGNORE_CHOICES
    assert cli._INTEGRATION_NAMES == skills.INTEGRATION_NAMES
    assert cli._CONSUMPTION_PURPOSES == context.CONSUMPTION_PURPOSES
    assert cli._EVIDENCE_FAMILIES == review.EVIDENCE_FAMILIES
    assert cli._CLAIM_FAMILIES == claims.CLAIM_FAMILIES

    # Attribute lookup through module __getattr__ and monkeypatch on cli.* both work.
    assert cli.INTEGRATION_NAMES == skills.INTEGRATION_NAMES
    store = tmp_path / ".agentdir"
    init_root(store)
    seen: dict[str, object] = {}

    def fake_emit_event(root, **kwargs):
        seen["root"] = root
        seen.update(kwargs)
        return SimpleNamespace(path=store / "fake.eml", session_id=kwargs["session_id"], event_type=kwargs["event_type"])

    monkeypatch.setattr(cli, "emit_event", fake_emit_event)
    body_file = tmp_path / "body.txt"
    body_file.write_text("patched emit", encoding="utf-8")
    rc = cli.main(["emit", "--root", str(store), "--session", "sess-1", "--type", "note", "--body", str(body_file)])
    assert rc == 0
    assert seen["session_id"] == "sess-1"
    assert seen["body"] == "patched emit"


def test_cli_run_forwards_scrub_env_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    assert parser.parse_args(["run", "--", "echo", "hi"]).scrub_env is False
    assert parser.parse_args(["run", "--scrub-env", "--", "echo", "hi"]).scrub_env is True

    store = tmp_path / ".agentdir"
    init_root(store)
    calls: list[dict[str, object]] = []

    def fake_run_tool(
        root,
        *,
        argv,
        session_id=None,
        tool_name=None,
        cwd=None,
        max_capture_bytes=0,
        redact=True,
        timeout=None,
        scrub_env=False,
    ):
        calls.append({"root": root, "argv": argv, "scrub_env": scrub_env})
        return SimpleNamespace(
            exit_code=0,
            session_id="sess-1",
            tool=tool_name or argv[0],
            duration_ms=5,
            truncated_streams=(),
            timed_out=False,
            event_path=str(store / "event.eml"),
            stderr_needs_newline=False,
            scrubbed_env_keys=("API_TOKEN",) if scrub_env else (),
        )

    monkeypatch.setattr(cli, "run_tool", fake_run_tool)

    rc_default = cli.main(["run", "--root", str(store), "--json", "--", "pytest", "-q"])
    assert rc_default == 0
    default_payload = json.loads(capsys.readouterr().out)
    assert calls[-1]["scrub_env"] is False
    assert default_payload["scrubbed_env_keys"] == []

    rc_scrub = cli.main(["run", "--root", str(store), "--scrub-env", "--json", "--", "pytest", "-q"])
    assert rc_scrub == 0
    scrub_payload = json.loads(capsys.readouterr().out)
    assert calls[-1]["scrub_env"] is True
    assert scrub_payload["scrubbed_env_keys"] == ["API_TOKEN"]


def test_integration_specs_registry_parity() -> None:
    assert tuple(skills.INTEGRATION_SPECS) == skills.INTEGRATION_NAMES
    assert skills.INTEGRATION_NAMES == (
        "generic",
        "codex",
        "claude",
        "copilot",
        "cursor",
        "windsurf",
        "rulesync",
    )
    assert skills.DEFAULT_INTEGRATION_EXPANSION == (
        "generic",
        "codex",
        "claude",
        "copilot",
        "cursor",
        "windsurf",
    )
    assert skills.BROAD_PROJECT_INTEGRATIONS == (
        "generic",
        "claude",
        "copilot",
        "cursor",
        "windsurf",
    )

    expected_paths = {
        "generic": Path("AGENTS.md"),
        "codex": Path(".agents/skills/agentdir/SKILL.md"),
        "claude": Path("CLAUDE.md"),
        "copilot": Path(".github/copilot-instructions.md"),
        "cursor": Path(".cursor/rules/agentdir.mdc"),
        "windsurf": Path(".windsurf/rules/agentdir.md"),
        "rulesync": Path(".rulesync/rules/agentdir.md"),
    }
    expected_merge = {"generic", "claude", "copilot"}

    for name, rel_path in expected_paths.items():
        spec = skills.get_integration_spec(name)
        assert isinstance(spec, skills.IntegrationSpec)
        assert spec.project_rel_path == rel_path
        assert skills._can_merge_guidance(name, "project") is (name in expected_merge)
        assert skills._can_merge_guidance(name, "store") is False
        expected_text = skills.integration_expected_text(name)
        assert skills._integration_managed(name, expected_text) is True
        assert skills._integration_managed(name, "unmanaged text\n") is False
        if name != "codex":
            start, end = skills._integration_markers(name)
            assert start in expected_text and end in expected_text

    assert skills.integration_expected_text("cursor").startswith("---\ndescription:")
    assert skills.integration_expected_text("windsurf").startswith("---\ntrigger: always_on\n---\n\n")
    rulesync_text = skills.integration_expected_text("rulesync")
    assert rulesync_text.startswith(skills.RULESYNC_FRONTMATTER)
    assert "\n# AgentDir\n" in rulesync_text
    assert "rulesync generate" in rulesync_text

    with pytest.raises(AgentDirError):
        skills.get_integration_spec("unknown-tool")
    with pytest.raises(AgentDirError):
        skills._project_integration_relative_path("codex")
