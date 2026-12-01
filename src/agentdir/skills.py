from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .environment import generated_file_marker
from .git import git_root
from .store import AgentDirDependencyError, AgentDirError, init_root, paths_for

MANAGED_SKILL_MARKER = "<!-- agentdir-managed-skill -->"
GENERIC_GUIDANCE_START = "<!-- agentdir-managed-generic:start -->"
GENERIC_GUIDANCE_END = "<!-- agentdir-managed-generic:end -->"

CODEX_SKILL = f"""---
name: agentdir
description: Automatically record coding-agent sessions with AgentDir when working in a software repository.
---
{MANAGED_SKILL_MARKER}

# AgentDir

Use AgentDir as the local flight recorder for coding-agent work.

The user should not have to run AgentDir commands during normal coding work.
Treat AgentDir as agent-owned background instrumentation once it is installed.
Run the commands yourself when they are useful, and only mention AgentDir to the
user when reporting evidence, blockers, or setup problems.

## Start

- Before starting work in an unfamiliar checkout, run
  `agentdir root --require --quiet`. Exit 0 means AgentDir found an initialized
  project store, including a store shared from the main checkout of a linked
  worktree. Do not decide whether AgentDir is set up from the presence of
  `.agentdir` in this checkout.
- If the probe exits 3 with `Not an AgentDir root`, run
  `agentdir adopt --if-needed --gitignore user`. If hook installation is blocked
  in a restricted linked worktree, rerun it with `--no-hooks`.
- Then run `agentdir work start "<subsystem: distinctive behavior or constraint>"` yourself.
  Keep the title concise but retrieval-specific: name the subsystem plus a
  distinctive behavior or constraint, preserving request terms likely to match
  prior work.
- Retrieval is automatic. A configured and available FastEmbed backend uses
  fused semantic and lexical matching; otherwise AgentDir keeps the built-in
  hybrid path. Use the default invocation without a retrieval flag during normal work.
- Read the compact context briefing it prints. Briefing excerpts are previews.
  Prefer the printed `agentdir work context --pack <pack-id> --expand <number>`
  command before marking a source used when
  implementation details, prior patterns, or exact evidence matter. Continue
  bounded sources with `--page <number>`; expansion itself is not a decision.
- After reading and any useful expansion, close the review once. Repeat `--use`
  in that command for every useful source:
  `agentdir work context --use <number> [--use <number> ...] --reason "<how they help>"`, or
  `agentdir work context --none-relevant --reason "<why>"` when none help. If
  review is impossible, use `--skip --reason "<why>"` so the final handoff keeps
  the gap visible. No decision is needed when no sources are presented.
- If the original output is unavailable, re-open the persisted briefing with
  `agentdir work context --show` before deciding.
- Prefer the default project store. It writes to the nearest repo `.agentdir`.
- Do not record secrets, private keys, raw environment dumps, or credential-bearing command output.
- If `doctor` reports secret-like persisted bodies, do not print the bodies.
  Use `agentdir secrets scan` for path-only triage and
  `agentdir secrets redact --apply` when cleanup is approved.
- Use `agentdir status` when you need one health view for the active session,
  evidence, context pack, memory index, doctor result, and registered roots.
- Use `agentdir evidence --brief` and `agentdir timeline` when you need a
  compact skim of what has been recorded.

## Tool Calls

- Run evidence-bearing commands through `agentdir run -- <command>`.
- Evidence-bearing commands include tests, lint, typecheck, build, release checks, reproduced failures, and diagnostics that support a final claim.
- Do not wrap routine exploration commands such as `rg`, `sed`, `nl`, `cat`, `ls`, `find`, or quick read-only `git status` checks.
- Use plain shell commands while reading files, mapping code, or gathering low-level context.
- `agentdir run` records both the tool call and the tool result, while still streaming command output to the terminal.
- Do not wrap command chains unless the whole chain is evidence worth preserving.
- If a command must not be wrapped, emit the evidence afterward with `agentdir emit`.

## Claims

- Record every verification the final response relies on with `agentdir claim <family> --passed|--failed`.
- Families are test, lint, typecheck, build, doctor, and release. Add `--note` for detail worth keeping.
- Re-recording a family replaces its earlier claim, so record again after re-running a check. Withdraw a claim you should not have made with `agentdir claim <family> --retract`.
- Record failures as failures. `agentdir audit claims` reports an honest failure claim as acknowledged, and a claim that overstates a result as contradicted.
- Use `agentdir audit claims` to compare recorded claims against evidence, and `agentdir claim list` to see what is on record.

## During Work

- `agentdir work start "<task>"` is the normal entry point. It retrieves and
  records a bounded context briefing by default. Use
  lower-level context commands only when you need finer control.
- `agentdir work context` is the normal read-and-decide path. Numbered briefing
  sources are valid `--use` selectors, and every non-empty briefing must end in
  a used, no-relevant, or skipped decision before `work finish`.
- `agentdir work context --expand <number>` is the normal deep-read path for a
  promising preview. Prefer expanding before use when the task depends on more
  than the preview; integrity and read-before-use metrics remain visible in the handoff.
- Use `agentdir context build "<task>" --emit` when the retrieved context should become an auditable context pack.
- Use `agentdir context consume --pack <pack-id> --source <source-id> --purpose plan|tool|answer|handoff` only for lower-level explicit pack handling.
- Cite only sources actually used. Use `agentdir context cite --pack <pack-id>` or `agentdir audit context --pack <pack-id>` when reporting source lineage.
- Use `agentdir memory search "<task, error, or subsystem>"` and `agentdir memory explain "<same query>"` when you need to inspect retrieval.
- `memory explain` follows the same resolved retrieval mode and reports the
  actual mode plus component scores. Force `--retrieval` only for diagnostics.
- Use `agentdir roots suggest` and `agentdir roots doctor` to inspect available
  cross-repo memory without mutating registrations.
- Use `agentdir roots register <root-or-repo>` only when cross-repo memory has
  been explicitly requested or is clearly part of the task.
- Prefer root groups for repeated cross-repo work, then use
  `agentdir memory search --group <name> "<query>"` or
  `agentdir work start "<task>" --group <name>`.
- Emit important plans, blockers, diffs, review decisions, and final handoffs as immutable events.
- Use `agentdir memory daemon status` to inspect warm indexing when repeated
  large-store or cross-repo work depends on fresh memory.
- Use `agentdir memory embeddings configure fastembed` only when the optional
  `semantic` extra is intentionally installed for this environment.
- Use `agentdir index rebuild` if query, replay, memory, summarize, or evidence output looks stale.
- Use `agentdir evidence --brief` before claiming tests or checks passed.

## Finish

- Before the final response, run `agentdir work finish --json --brief` when practical.
  It emits a final report, checks evidence and context lineage, runs doctor, and
  ends the active session.
- Use `agentdir report final --format json` to preview the same agent handoff
  without ending the session.
- Read the `agent_handoff` object before making final verification claims.
- Use `agentdir evidence --brief` when the final response claims tests, builds,
  hooks, or release checks passed.
- Use lower-level `agentdir summarize`, `agentdir evidence`, `agentdir doctor`,
  and `agentdir session end` only when the workbench command is not appropriate.
"""

GENERIC_GUIDANCE_BLOCK = f"""{GENERIC_GUIDANCE_START}
# AgentDir

Use AgentDir as the local flight recorder for coding-agent work in this repository.

The engineer should not have to run AgentDir commands during normal coding work.
The agent owns the background recording flow:

- Before starting work in an unfamiliar checkout, run
  `agentdir root --require --quiet`. Exit 0 means an initialized local or shared
  worktree store is ready; do not decide whether AgentDir is set up from the
  presence of `.agentdir` in this checkout.
- If the probe exits 3, run `agentdir adopt --if-needed --gitignore user`.
  If hook installation is blocked in a restricted linked worktree, rerun it
  with `--no-hooks`.
- Then start non-trivial coding work yourself with
  `agentdir work start "<subsystem: distinctive behavior or constraint>"`.
  Keep the title concise but retrieval-specific: name the subsystem plus a
  distinctive behavior or constraint, preserving request terms likely to match
  prior work.
- Retrieval is automatic. Configured FastEmbed stores use fused semantic and
  lexical matching; other stores keep the built-in hybrid path. Use the default
  invocation without a retrieval flag during normal work.
- Read the printed context briefing, re-opening it with
  `agentdir work context --show` when the original output is unavailable. Treat briefing excerpts as
  previews. Prefer the printed
  `agentdir work context --pack <pack-id> --expand <number>` command before marking a source
  used when implementation details, prior patterns, or exact evidence matter.
  Expansion is optional and does not replace the terminal review decision.
- After reading and any useful expansion, close the review once. Repeat `--use`
  in that command for every useful numbered source:
  `agentdir work context --use <number> [--use <number> ...] --reason "<how they help>"`, or record a
  reasoned `agentdir work context --none-relevant --reason "<why>"` decision.
  Use `--skip --reason "<why>"` only when review is impossible; no decision is
  needed when the briefing presents no sources.
- Run evidence-bearing commands through `agentdir run -- <command>`.
- Evidence-bearing commands include tests, lint, typecheck, build, release checks,
  reproduced failures, and diagnostics that support final claims.
- Do not wrap routine exploration commands such as `rg`, `sed`, `nl`, `cat`, `ls`,
  `find`, or quick read-only `git status` checks.
- Use `agentdir status` for a single view of session, evidence, memory, context,
  registered roots, and doctor health.
- Use `agentdir evidence --brief` and `agentdir timeline` to skim recorded work.
- Record each verification the final response relies on with
  `agentdir claim <family> --passed|--failed`, e.g. `agentdir claim test --passed`.
  Families: test, lint, typecheck, build, doctor, release.
- Record failures as failures. A claim that overstates a result is reported as
  contradicted; an honest failure claim is acknowledged.
- Re-recording a family replaces its earlier claim; withdraw one made in error
  with `agentdir claim <family> --retract`.
- Use `agentdir audit session` and `agentdir audit claims` before
  final claims when evidence support matters.
- Before the final response, run `agentdir work finish --json --brief` when practical.
  Use `agentdir report final --format json` to preview the same agent handoff
  without ending the session.
- Read the `agent_handoff` object before making final verification claims.
- Do not record secrets, private keys, raw environment dumps, or credential-bearing
  command output.
{GENERIC_GUIDANCE_END}
"""

GUIDANCE_BODY = """AgentDir is agent-owned background instrumentation for this repository.
The engineer installs or adopts it once; agents operate it during normal work.

- Before starting work in an unfamiliar checkout, run `agentdir root --require --quiet`. Exit 0 means an initialized local or shared worktree store is ready; do not decide whether AgentDir is set up from the presence of `.agentdir` in this checkout.
- If the probe exits 3, run `agentdir adopt --if-needed --gitignore user`. If hook installation is blocked in a restricted linked worktree, rerun it with `--no-hooks`.
- Then start non-trivial coding work yourself with `agentdir work start "<subsystem: distinctive behavior or constraint>"`. Keep the title concise but retrieval-specific: name the subsystem plus a distinctive behavior or constraint, preserving request terms likely to match prior work.
- Read the printed context briefing, treat excerpts as previews, and prefer the printed `agentdir work context --pack <pack-id> --expand <number>` command before using a source when implementation details, prior patterns, or exact evidence matter. Then close the review once: repeat `--use` in that command for every useful numbered source (`agentdir work context --use <number> [--use <number> ...] --reason "<how they help>"`), or run `agentdir work context --none-relevant --reason "<why>"`. Use `--skip --reason "<why>"` only when review is impossible; no decision is needed when no sources are presented. Re-open lost output with `agentdir work context --show`.
- Wrap evidence-bearing commands with `agentdir run -- <command>`.
- Evidence includes tests, lint, typecheck, builds, doctor checks, release checks, reproduced failures, and diagnostics used in final claims.
- Do not wrap routine exploration such as `rg`, `sed`, `nl`, `cat`, `ls`, `find`, or quick read-only `git status`.
- Use `agentdir evidence --brief` and `agentdir timeline` to skim what happened.
- Record each verification you will rely on with `agentdir claim <family> --passed|--failed`, e.g. `agentdir claim test --passed`. Families: test, lint, typecheck, build, doctor, release.
- Claim what the evidence shows, including failures. `agentdir audit claims` compares recorded claims against evidence, so a claim that overstates a result is reported as contradicted.
- Re-recording a family replaces its earlier claim; withdraw one made in error with `agentdir claim <family> --retract`.
- Use `agentdir report final --format json` or `agentdir work finish --json --brief` for the agent handoff object before final claims when practical.
- Do not record secrets, private keys, raw environment dumps, or credential-bearing command output."""

RULESYNC_FRONTMATTER = """---
root: false
targets: ["*"]
description: "AgentDir agent-owned background instrumentation for coding agents."
globs: ["**/*"]
cursor:
  alwaysApply: true
---

"""


@dataclass(frozen=True)
class IntegrationSpec:
    name: str
    project_rel_path: Path
    store_rel_path: Path
    merge_in_project: bool = False
    include_in_all: bool = True
    include_in_broad_project: bool = True
    markers: tuple[str, str] | None = None
    heading: str | None = None
    frontmatter: str = ""
    footer: str = ""
    static_content: str | None = None
    kind: str = "guidance"


INTEGRATION_SPECS: dict[str, IntegrationSpec] = {
    spec.name: spec
    for spec in (
        IntegrationSpec(
            name="generic",
            project_rel_path=Path("AGENTS.md"),
            store_rel_path=Path("generic") / "AGENTS.md",
            merge_in_project=True,
            include_in_all=True,
            include_in_broad_project=True,
            markers=(GENERIC_GUIDANCE_START, GENERIC_GUIDANCE_END),
            static_content=GENERIC_GUIDANCE_BLOCK,
            kind="generic",
        ),
        IntegrationSpec(
            name="codex",
            project_rel_path=Path(".agents") / "skills" / "agentdir" / "SKILL.md",
            store_rel_path=Path("codex") / "skills" / "agentdir" / "SKILL.md",
            merge_in_project=False,
            include_in_all=True,
            include_in_broad_project=False,
            markers=None,
            static_content=CODEX_SKILL,
            kind="codex",
        ),
        IntegrationSpec(
            name="claude",
            project_rel_path=Path("CLAUDE.md"),
            store_rel_path=Path("claude") / "CLAUDE.md",
            merge_in_project=True,
            include_in_all=True,
            include_in_broad_project=True,
            markers=(
                "<!-- agentdir-managed-claude:start -->",
                "<!-- agentdir-managed-claude:end -->",
            ),
            heading="# AgentDir for Claude Code",
        ),
        IntegrationSpec(
            name="copilot",
            project_rel_path=Path(".github") / "copilot-instructions.md",
            store_rel_path=Path("copilot") / "copilot-instructions.md",
            merge_in_project=True,
            include_in_all=True,
            include_in_broad_project=True,
            markers=(
                "<!-- agentdir-managed-copilot:start -->",
                "<!-- agentdir-managed-copilot:end -->",
            ),
            heading="# AgentDir for GitHub Copilot",
        ),
        IntegrationSpec(
            name="cursor",
            project_rel_path=Path(".cursor") / "rules" / "agentdir.mdc",
            store_rel_path=Path("cursor") / "agentdir.mdc",
            merge_in_project=False,
            include_in_all=True,
            include_in_broad_project=True,
            markers=(
                "<!-- agentdir-managed-cursor:start -->",
                "<!-- agentdir-managed-cursor:end -->",
            ),
            heading="# AgentDir for Cursor",
            frontmatter=(
                "---\n"
                "description: Use AgentDir as invisible evidence capture for agentic engineering.\n"
                "alwaysApply: true\n"
                "---\n\n"
            ),
        ),
        IntegrationSpec(
            name="windsurf",
            project_rel_path=Path(".windsurf") / "rules" / "agentdir.md",
            store_rel_path=Path("windsurf") / "agentdir.md",
            merge_in_project=False,
            include_in_all=True,
            include_in_broad_project=True,
            markers=(
                "<!-- agentdir-managed-windsurf:start -->",
                "<!-- agentdir-managed-windsurf:end -->",
            ),
            heading="# AgentDir for Windsurf",
            frontmatter="---\ntrigger: always_on\n---\n\n",
        ),
        # "all" deliberately excludes rulesync: its source rule is only wanted in repos
        # that actually run rulesync, so it is selected by detection or by name.
        IntegrationSpec(
            name="rulesync",
            project_rel_path=Path(".rulesync") / "rules" / "agentdir.md",
            store_rel_path=Path("rulesync") / "agentdir.md",
            merge_in_project=False,
            include_in_all=False,
            include_in_broad_project=False,
            markers=(
                "<!-- agentdir-managed-rulesync:start -->",
                "<!-- agentdir-managed-rulesync:end -->",
            ),
            heading="# AgentDir",
            frontmatter=RULESYNC_FRONTMATTER,
            footer=(
                "This file is the rulesync source for AgentDir guidance. AgentDir manages it in\n"
                "place of the generated tool files; run `rulesync generate` after it changes."
            ),
        ),
    )
}

INTEGRATION_NAMES: tuple[str, ...] = tuple(INTEGRATION_SPECS)
DEFAULT_INTEGRATION_EXPANSION: tuple[str, ...] = tuple(
    spec.name for spec in INTEGRATION_SPECS.values() if spec.include_in_all
)
BROAD_PROJECT_INTEGRATIONS: tuple[str, ...] = tuple(
    spec.name for spec in INTEGRATION_SPECS.values() if spec.include_in_broad_project
)


def get_integration_spec(name: str) -> IntegrationSpec:
    spec = INTEGRATION_SPECS.get(name)
    if spec is None:
        raise AgentDirError(
            f"Unknown integration {name!r}; expected one of {', '.join(INTEGRATION_NAMES)} or all"
        )
    return spec


@dataclass(frozen=True)
class InstalledSkill:
    path: Path
    target: str
    updated: bool = False
    backup_path: Path | None = None
    skipped: str | None = None


def _ensure_within_project(project: Path, destination: Path) -> None:
    resolved_project = project.resolve(strict=False)
    try:
        relative = destination.relative_to(project)
        base = project
    except ValueError:
        try:
            relative = destination.relative_to(resolved_project)
            base = resolved_project
        except ValueError as exc:
            raise AgentDirError(
                f"Refusing to access path outside project root {resolved_project}: {destination}"
            ) from exc

    current = base
    if current.is_symlink():
        raise AgentDirError(f"Refusing to follow symlink at project root: {current}")
    for part in relative.parts:
        if part == "..":
            raise AgentDirError(
                f"Refusing to traverse parent directory outside project root {resolved_project}: {destination}"
            )
        current = current / part
        if current.is_symlink():
            raise AgentDirError(f"Refusing to follow symlink inside project: {current}")

    resolved_destination = destination.resolve(strict=False)
    if not resolved_destination.is_relative_to(resolved_project):
        raise AgentDirError(
            f"Refusing to access path outside project root {resolved_project}: {destination}"
        )


def _require_project_root(cwd: str | Path | None, message: str) -> Path:
    project = git_root(cwd)
    if project is None:
        raise AgentDirDependencyError(message)
    return project


def install_codex_skill(
    root: str | Path,
    *,
    target: str = "user",
    force: bool = False,
    cwd: str | Path | None = None,
) -> InstalledSkill:
    destination = codex_skill_path(root, target=target, cwd=cwd)
    project = (
        _require_project_root(cwd, "Project skill target requires a git repository")
        if target == "project"
        else None
    )
    if project is not None:
        _ensure_within_project(project, destination)
    updated = False
    backup_path: Path | None = None
    if destination.exists() and not force:
        existing = destination.read_text(encoding="utf-8", errors="ignore")
        marker = generated_file_marker(existing)
        if marker:
            return InstalledSkill(path=destination, target=target, skipped=f"generated file ({marker})")
        if existing != CODEX_SKILL:
            if not is_agentdir_managed_skill(existing):
                raise AgentDirError(f"Refusing to overwrite existing Codex skill: {destination}")
            backup_path = destination.with_suffix(destination.suffix + ".bak")
            if project is not None:
                _ensure_within_project(project, backup_path)
            backup_path.write_text(existing, encoding="utf-8")
            updated = True
        else:
            return InstalledSkill(path=destination, target=target)
    elif destination.exists() and force:
        existing = destination.read_text(encoding="utf-8", errors="ignore")
        updated = existing != CODEX_SKILL
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(CODEX_SKILL, encoding="utf-8")
    return InstalledSkill(path=destination, target=target, updated=updated, backup_path=backup_path)


def install_generic_guidance(
    root: str | Path,
    *,
    target: str = "store",
    force: bool = False,
    cwd: str | Path | None = None,
) -> InstalledSkill:
    destination = generic_guidance_path(root, target=target, cwd=cwd)
    updated = False
    backup_path: Path | None = None
    if target == "project":
        project = _require_project_root(cwd, "Project generic guidance target requires a git repository")
        _ensure_within_project(project, destination)
        existing = destination.read_text(encoding="utf-8") if destination.exists() else ""
        if existing and not force:
            marker = generated_file_marker(existing)
            if marker:
                return InstalledSkill(path=destination, target=target, skipped=f"generated file ({marker})")
        updated_text = merge_generic_guidance(existing)
        updated = existing != updated_text
        if destination.exists() and updated and force:
            backup_path = destination.with_suffix(destination.suffix + ".bak")
            _ensure_within_project(project, backup_path)
            backup_path.write_text(existing, encoding="utf-8")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(updated_text, encoding="utf-8")
        return InstalledSkill(path=destination, target=target, updated=updated, backup_path=backup_path)

    if target == "store":
        existing = destination.read_text(encoding="utf-8", errors="ignore") if destination.exists() else ""
        if destination.exists() and existing != GENERIC_GUIDANCE_BLOCK:
            if not force and not is_agentdir_managed_generic(existing):
                raise AgentDirError(f"Refusing to overwrite existing generic guidance: {destination}")
            updated = True
            if force:
                backup_path = destination.with_suffix(destination.suffix + ".bak")
                backup_path.write_text(existing, encoding="utf-8")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(GENERIC_GUIDANCE_BLOCK, encoding="utf-8")
        return InstalledSkill(path=destination, target=target, updated=updated, backup_path=backup_path)

    raise AgentDirError("Unknown generic guidance target; expected project or store")


def is_agentdir_managed_skill(text: str) -> bool:
    if MANAGED_SKILL_MARKER in text:
        return True
    return "name: agentdir" in text and "# AgentDir" in text


def is_agentdir_managed_generic(text: str) -> bool:
    return extract_managed_block(text, GENERIC_GUIDANCE_START, GENERIC_GUIDANCE_END) is not None


def merge_generic_guidance(existing: str) -> str:
    return merge_managed_block(existing, GENERIC_GUIDANCE_BLOCK, GENERIC_GUIDANCE_START, GENERIC_GUIDANCE_END)


def codex_skill_path(root: str | Path, *, target: str, cwd: str | Path | None = None) -> Path:
    return codex_skill_path_no_create(root, target=target, cwd=cwd, create=True)


def generic_guidance_path(root: str | Path, *, target: str, cwd: str | Path | None = None) -> Path:
    return generic_guidance_path_no_create(root, target=target, cwd=cwd, create=True)


def install_integrations(
    root: str | Path,
    names: list[str],
    *,
    target: str,
    force: bool = False,
    cwd: str | Path | None = None,
) -> list[dict[str, Any]]:
    installed: list[dict[str, Any]] = []
    for name in expand_integration_names(names):
        if name == "generic":
            generic = install_generic_guidance(root, target=target, force=force, cwd=cwd)
            installed.append(_skill_result(name, generic))
            continue
        if name == "codex":
            codex_target = "store" if target == "store" else "project"
            skill = install_codex_skill(root, target=codex_target, force=force, cwd=cwd)
            installed.append(_skill_result(name, skill))
            continue
        installed.append(_install_guidance_integration(root, name, target=target, force=force, cwd=cwd))
    return installed


def integration_plan(
    root: str | Path,
    names: list[str],
    *,
    target: str,
    force: bool = False,
    cwd: str | Path | None = None,
) -> list[dict[str, Any]]:
    plan: list[dict[str, Any]] = []
    for name in expand_integration_names(names):
        destination = integration_path(root, name, target=target, cwd=cwd, create=False)
        expected = integration_expected_text(name)
        exists = destination.exists()
        existing = destination.read_text(encoding="utf-8", errors="ignore") if exists else ""
        state = integration_state(root, name, target=target, cwd=cwd)
        action = "none"
        if not exists:
            action = "create"
        elif state["state"] == "installed":
            action = "none"
        elif state["state"] == "stale":
            action = "update"
        elif state["state"] == "generated":
            action = "overwrite" if force else "skip-generated"
        elif state["state"] == "missing" and _can_merge_guidance(name, target):
            action = "update"
        elif state["state"] == "conflict":
            action = "overwrite" if force else "refuse"
        backup = None
        if exists and action in {"update", "overwrite"} and (force or not _can_merge_guidance(name, target)):
            backup = str(destination.with_suffix(destination.suffix + ".bak"))
        plan.append(
            {
                "name": name,
                "target": target,
                "path": str(destination),
                "action": action,
                "state": state["state"],
                "exists": exists,
                "managed": state.get("managed", False),
                "backup_path": backup,
                "would_write": action in {"create", "update", "overwrite"},
                "would_refuse": action == "refuse",
                "expected_bytes": len(expected.encode("utf-8")),
                "existing_bytes": len(existing.encode("utf-8")) if exists else 0,
            }
        )
    return plan


def integration_doctor(
    root: str | Path,
    names: list[str] | None = None,
    *,
    target: str = "project",
    cwd: str | Path | None = None,
) -> dict[str, Any]:
    selected = expand_integration_names(names or ["all"])
    checks = [integration_state(root, name, target=target, cwd=cwd) for name in selected]
    return {
        "target": target,
        "ok": all(item["state"] in {"installed", "missing", "generated"} for item in checks),
        "checks": checks,
    }


def uninstall_integrations(
    root: str | Path,
    names: list[str] | None = None,
    *,
    target: str = "project",
    apply: bool = False,
    cwd: str | Path | None = None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    project = (
        _require_project_root(cwd, "Project integration target requires a git repository")
        if target == "project"
        else None
    )
    for name in expand_integration_names(names or ["all"]):
        destination = integration_path(root, name, target=target, cwd=cwd, create=False)
        if project is not None:
            _ensure_within_project(project, destination)
        exists = destination.exists()
        existing = destination.read_text(encoding="utf-8", errors="ignore") if exists else ""
        managed = _integration_managed(name, existing)
        marker = generated_file_marker(existing) if exists else None
        removed = False
        action = "none"
        skipped: str | None = None
        if exists and marker:
            action = "skip-generated"
            skipped = f"generated file ({marker})"
        elif exists and managed:
            action = "remove"
            if apply:
                if _can_merge_guidance(name, target):
                    updated = remove_managed_block(existing, *_integration_markers(name)).strip()
                    if updated:
                        destination.write_text(updated + "\n", encoding="utf-8")
                    else:
                        destination.unlink()
                    removed = True
                else:
                    destination.unlink()
                    removed = True
        elif exists:
            action = "preserve-unmanaged"
        entry: dict[str, Any] = {
            "name": name,
            "target": target,
            "path": str(destination),
            "action": action,
            "managed": managed,
            "removed": removed,
            "applied": apply,
        }
        if skipped is not None:
            entry["skipped"] = skipped
        results.append(entry)
    return results


def integration_state(
    root: str | Path,
    name: str,
    *,
    target: str = "project",
    cwd: str | Path | None = None,
) -> dict[str, Any]:
    destination = integration_path(root, name, target=target, cwd=cwd, create=False)
    expected = integration_expected_text(name)
    exists = destination.exists()
    existing = destination.read_text(encoding="utf-8", errors="ignore") if exists else ""
    managed = _integration_managed(name, existing)
    if not exists:
        if name == "codex" and target == "project":
            effective = _effective_codex_install(root, cwd=cwd)
            if effective:
                return {
                    "name": name,
                    "target": target,
                    "path": str(destination),
                    "state": effective["state"],
                    "installed": effective["state"] == "installed",
                    "managed": effective["managed"],
                    "effective_target": effective["target"],
                    "effective_path": str(effective["path"]),
                    "message": f"Codex skill is installed at {effective['target']} target",
                }
        state = "missing"
    elif generated_file_marker(existing):
        state = "generated"
    elif name == "codex":
        state = "installed" if existing == CODEX_SKILL else "stale" if managed else "conflict"
    elif _can_merge_guidance(name, target):
        current = extract_managed_block(existing, *_integration_markers(name))
        if current == expected:
            state = "installed"
        elif managed:
            state = "stale"
        else:
            state = "missing"
    elif existing == expected:
        state = "installed"
    elif managed:
        state = "stale"
    else:
        state = "conflict"
    return {
        "name": name,
        "target": target,
        "path": str(destination),
        "state": state,
        "installed": state == "installed",
        "managed": managed,
    }


def _effective_codex_install(
    root: str | Path,
    *,
    cwd: str | Path | None = None,
) -> dict[str, Any] | None:
    for effective_target in ("user", "store"):
        path = codex_skill_path_no_create(root, target=effective_target, cwd=cwd, create=False)
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if text == CODEX_SKILL:
            state = "installed"
        elif is_agentdir_managed_skill(text):
            state = "stale"
        else:
            state = "conflict"
        return {
            "target": effective_target,
            "path": path,
            "state": state,
            "managed": is_agentdir_managed_skill(text),
        }
    return None


def integration_path(
    root: str | Path,
    name: str,
    *,
    target: str,
    cwd: str | Path | None = None,
    create: bool = True,
) -> Path:
    spec = get_integration_spec(normalize_integration_name(name))
    if target not in {"project", "store"}:
        raise AgentDirError("Unknown integration target; expected project or store")
    if spec.kind == "generic":
        return generic_guidance_path_no_create(root, target=target, cwd=cwd, create=create)
    if spec.kind == "codex":
        return codex_skill_path_no_create(root, target="store" if target == "store" else "project", cwd=cwd, create=create)
    if target == "store":
        if create:
            init_root(root)
        return paths_for(root).integrations / spec.store_rel_path
    project = _require_project_root(cwd, "Project integration target requires a git repository")
    destination = project / spec.project_rel_path
    _ensure_within_project(project, destination)
    return destination


def integration_expected_text(name: str) -> str:
    spec = get_integration_spec(normalize_integration_name(name))
    if spec.kind == "generic":
        return GENERIC_GUIDANCE_BLOCK.rstrip() + "\n"
    if spec.static_content is not None:
        return spec.static_content
    return _guidance_block(spec.name)


def expand_integration_names(names: list[str]) -> list[str]:
    expanded: list[str] = []
    for name in names:
        if name == "all":
            expanded.extend(DEFAULT_INTEGRATION_EXPANSION)
        else:
            expanded.append(normalize_integration_name(name))
    deduped: list[str] = []
    for name in expanded:
        if name not in deduped:
            deduped.append(name)
    return deduped


def normalize_integration_name(name: str) -> str:
    if name not in (*INTEGRATION_NAMES, "all"):
        raise AgentDirError(f"Unknown integration {name!r}; expected one of {', '.join(INTEGRATION_NAMES)} or all")
    return name


def merge_managed_block(existing: str, block: str, start: str, end: str) -> str:
    block = block.rstrip() + "\n"
    if not existing.strip():
        return block
    start_index = existing.find(start)
    end_index = existing.find(end, start_index + len(start)) if start_index != -1 else -1
    if start_index != -1 and end_index != -1:
        end_index += len(end)
        return _join_guidance_sections(existing[:start_index], block, existing[end_index:])
    return _join_guidance_sections(existing, block, "")


def _join_guidance_sections(*sections: str) -> str:
    normalized = [section.strip() for section in sections if section.strip()]
    return "\n\n".join(normalized) + "\n"


def remove_managed_block(existing: str, start: str, end: str) -> str:
    start_index = existing.find(start)
    if start_index == -1:
        return existing
    end_index = existing.find(end, start_index + len(start))
    if end_index == -1:
        return existing
    end_index += len(end)
    return existing[:start_index].rstrip() + "\n\n" + existing[end_index:].lstrip()


def extract_managed_block(existing: str, start: str, end: str) -> str | None:
    start_index = existing.find(start)
    if start_index == -1:
        return None
    end_index = existing.find(end, start_index + len(start))
    if end_index == -1:
        return None
    end_index += len(end)
    return existing[start_index:end_index].rstrip() + "\n"


def codex_skill_path_no_create(
    root: str | Path,
    *,
    target: str,
    cwd: str | Path | None = None,
    create: bool = False,
) -> Path:
    spec = INTEGRATION_SPECS["codex"]
    if target == "user":
        return Path.home().expanduser() / ".codex" / "skills" / "agentdir" / "SKILL.md"
    if target == "store":
        if create:
            init_root(root)
        return paths_for(root).integrations / spec.store_rel_path
    if target == "project":
        project = _require_project_root(cwd, "Project skill target requires a git repository")
        destination = project / spec.project_rel_path
        _ensure_within_project(project, destination)
        return destination
    raise AgentDirError("Unknown Codex skill target; expected user, project, or store")


def generic_guidance_path_no_create(
    root: str | Path,
    *,
    target: str,
    cwd: str | Path | None = None,
    create: bool = False,
) -> Path:
    spec = INTEGRATION_SPECS["generic"]
    if target == "store":
        if create:
            init_root(root)
        return paths_for(root).integrations / spec.store_rel_path
    if target == "project":
        project = _require_project_root(cwd, "Project generic guidance target requires a git repository")
        destination = project / spec.project_rel_path
        _ensure_within_project(project, destination)
        return destination
    raise AgentDirError("Unknown generic guidance target; expected project or store")


def _install_guidance_integration(
    root: str | Path,
    name: str,
    *,
    target: str,
    force: bool,
    cwd: str | Path | None,
) -> dict[str, Any]:
    destination = integration_path(root, name, target=target, cwd=cwd)
    project = (
        _require_project_root(cwd, "Project integration target requires a git repository")
        if target == "project"
        else None
    )
    if project is not None:
        _ensure_within_project(project, destination)
    expected = integration_expected_text(name)
    existing = destination.read_text(encoding="utf-8", errors="ignore") if destination.exists() else ""
    updated = existing != expected
    backup_path: Path | None = None
    if existing and not force:
        marker = generated_file_marker(existing)
        if marker:
            return {
                "name": name,
                "target": target,
                "path": str(destination),
                "updated": False,
                "backup_path": None,
                "skipped": f"generated file ({marker})",
            }
    if _can_merge_guidance(name, target):
        merged = merge_managed_block(existing, expected, *_integration_markers(name))
        updated = existing != merged
        if destination.exists() and force and updated:
            backup_path = destination.with_suffix(destination.suffix + ".bak")
            if project is not None:
                _ensure_within_project(project, backup_path)
            backup_path.write_text(existing, encoding="utf-8")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(merged, encoding="utf-8")
        return {
            "name": name,
            "target": target,
            "path": str(destination),
            "updated": updated,
            "backup_path": str(backup_path) if backup_path else None,
        }
    if destination.exists() and existing != expected:
        if not _integration_managed(name, existing) and not force:
            raise AgentDirError(f"Refusing to overwrite existing {name} integration: {destination}")
        backup_path = destination.with_suffix(destination.suffix + ".bak")
        if project is not None:
            _ensure_within_project(project, backup_path)
        backup_path.write_text(existing, encoding="utf-8")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(expected, encoding="utf-8")
    return {
        "name": name,
        "target": target,
        "path": str(destination),
        "updated": updated,
        "backup_path": str(backup_path) if backup_path else None,
    }


def _skill_result(name: str, installed: InstalledSkill) -> dict[str, Any]:
    return {
        "name": name,
        "target": installed.target,
        "path": str(installed.path),
        "updated": installed.updated,
        "backup_path": str(installed.backup_path) if installed.backup_path else None,
        "skipped": installed.skipped,
    }


def _project_integration_relative_path(name: str) -> Path:
    spec = INTEGRATION_SPECS.get(name)
    if spec is None or spec.kind != "guidance":
        raise AgentDirError(f"Integration {name!r} does not have a project guidance path")
    return spec.project_rel_path


def _can_merge_guidance(name: str, target: str) -> bool:
    if target == "store":
        return False
    spec = INTEGRATION_SPECS.get(name)
    return bool(spec and spec.merge_in_project)


def _integration_managed(name: str, text: str) -> bool:
    if not text:
        return False
    spec = get_integration_spec(name)
    if spec.kind == "codex":
        return is_agentdir_managed_skill(text)
    if spec.markers is None:
        return False
    return extract_managed_block(text, *spec.markers) is not None


def _integration_markers(name: str) -> tuple[str, str]:
    spec = get_integration_spec(name)
    if spec.markers is None:
        raise AgentDirError(f"Integration {name!r} does not use managed block markers")
    return spec.markers


def _guidance_block(name: str) -> str:
    spec = get_integration_spec(name)
    if spec.static_content is not None:
        return spec.static_content
    start, end = _integration_markers(name)
    sections = [f"{spec.heading}\n\n{GUIDANCE_BODY}"]
    if spec.footer:
        sections.append(spec.footer)
    body = "\n\n".join(sections)
    return f"{spec.frontmatter}{start}\n{body}\n{end}\n"
