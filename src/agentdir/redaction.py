from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable


# Private keys are masked as a whole block, not just the BEGIN line. When the
# END line is missing (truncated output), the base64 lines that follow the
# BEGIN line are masked instead without swallowing trailing non-key text.
# Line breaks may be real or JSON-escaped.
_PEM_BEGIN = r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
_PEM_END = r"-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
_PEM_BREAK = r"(?:[ \t]*(?:\r?\n|\\[nr])[ \t]*)"
_PEM_LINE = rf"(?:{_PEM_BREAK}+[A-Za-z0-9+/=]{{16,}})"
_PEM_TAIL = rf"(?:{_PEM_BREAK}+(?:[A-Za-z0-9+/]+={{1,2}}|[A-Za-z0-9+/=]+(?=$)))"
# Legacy leftovers written by versions that masked only the BEGIN line:
# match either up to an END footer, or mixed-case base64 key lines (excluding
# lowercase hex commit/SHA hashes and leading-'/' filesystem paths).
_LEGACY_PEM_HEAD = (
    r"(?![/])(?=[A-Za-z0-9+/=]*[A-Z])(?=[A-Za-z0-9+/=]*[a-z])[A-Za-z0-9+/=]{40,}"
)
_PRIVATE_KEY = (
    rf"{_PEM_BEGIN}[A-Za-z0-9+/=_\s\\:,-]*?{_PEM_END}"
    rf"|{_PEM_BEGIN}{_PEM_LINE}*{_PEM_TAIL}?"
    rf"|<redacted:private-key>{_PEM_BREAK}+[A-Za-z0-9+/=_\s\\:,-]*?{_PEM_END}"
    rf"|<redacted:private-key>{_PEM_BREAK}+{_LEGACY_PEM_HEAD}{_PEM_LINE}*{_PEM_TAIL}?"
)

SECRET_PATTERNS = [
    ("github-token", re.compile(r"gh[opsu]_[A-Za-z0-9_]{20,}")),
    ("aws-access-key", re.compile(r"AKIA[0-9A-Z]{16}")),
    (
        "key-value-secret",
        # Covers JSON-quoted and escaped-JSON keys as well as names ending in
        # SECRET_KEY or SECRET_ACCESS_KEY, while leaving words like
        # "tokenizer:" or "secret_name=" untouched.
        re.compile(
            r"(?i)(api[_-]?key|secret(?:[_-]?access)?[_-]?key|secret|token|password)"
            r"(?:\\?['\"])?\s*[:=]\s*(?:\\?['\"])?[A-Za-z0-9_./+=-]{12,}"
        ),
    ),
    # The length floor keeps prose such as "the bearer of bad news" intact.
    ("bearer-token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9_.~+/-]{20,}=*")),
    # Standalone keys such as sk-proj-... or sk-ant-...; requiring a digit
    # keeps kebab-case words like sk-learn-tutorial-for-beginners intact.
    ("api-key", re.compile(r"\bsk-(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{20,}")),
    ("private-key", re.compile(_PRIVATE_KEY)),
]

NON_REDACTABLE_HEADERS = frozenset(
    {
        "message-id",
        "date",
        "from",
        "to",
        "in-reply-to",
        "references",
        "mime-version",
        "content-type",
        "content-transfer-encoding",
        "x-agentdir-version",
        "x-agentdir-event-type",
        "x-agentdir-created-ns",
        "x-agentdir-session",
        "x-agentdir-task",
        "x-agentdir-workspace",
        "x-agentdir-git-head",
        "x-agentdir-tool",
        "x-agentdir-tool-exit-code",
        "x-agentdir-blob-sha256",
        "x-agentdir-blob-bytes",
        "x-agentdir-blob-mime",
        "x-agentdir-protocol",
        "x-agentdir-pack-id",
        "x-agentdir-context-scope",
        "x-agentdir-source-id",
        "x-agentdir-reviewed-source-id",
        "x-agentdir-used-source-id",
        "x-agentdir-dismissed-source-id",
        "x-agentdir-context-disposition",
        "x-agentdir-context-decision-id",
        "x-agentdir-context-decision-revision",
        "x-agentdir-consumption-purpose",
        "x-agentdir-enforcement-mode",
        "x-agentdir-claim-family",
        "x-agentdir-claim-outcome",
        "x-agentdir-duration-ms",
        "x-agentdir-truncated",
        "x-agentdir-timed-out",
        "x-agentdir-redactions",
        "x-agentdir-redaction-labels",
        "x-agentdir-secret-redacted",
        "x-agentdir-secret-redacted-at",
        "x-agentdir-secret-redaction-labels",
        "x-agentdir-secret-redaction-replacements",
    }
)


@dataclass(frozen=True)
class RedactionResult:
    text: str
    replacements: int
    labels: tuple[str, ...] = ()


def redact_text(text: str) -> RedactionResult:
    replacements = 0
    redacted = text
    labels: list[str] = []
    for label, pattern in SECRET_PATTERNS:
        redacted, count = pattern.subn(f"<redacted:{label}>", redacted)
        replacements += count
        if count:
            labels.append(label)
    return RedactionResult(text=redacted, replacements=replacements, labels=tuple(labels))


def looks_secret_bearing(text: str) -> bool:
    return any(pattern.search(text) for _label, pattern in SECRET_PATTERNS)


def secret_labels(text: str) -> tuple[str, ...]:
    return tuple(label for label, pattern in SECRET_PATTERNS if pattern.search(text))


def is_redactable_header(name: str) -> bool:
    lower = name.strip().lower()
    if (
        lower in NON_REDACTABLE_HEADERS
        or lower.startswith("x-agentdir-context-view-")
        or lower.endswith("-sha256")
    ):
        return False
    return True


def parse_redaction_count(value: object) -> int:
    if value is None:
        return 0
    if isinstance(value, (str, int)):
        try:
            return int(str(value).strip() or "0")
        except ValueError:
            return 0
    if isinstance(value, Iterable):
        total = 0
        for item in value:
            total += parse_redaction_count(item)
        return total
    return 0


def parse_redaction_labels(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, Iterable):
        labels: list[str] = []
        for item in value:
            labels.extend(parse_redaction_labels(item))
        return labels
    return []


def merge_redaction_headers(
    headers: dict[str, Any],
    replacements: int,
    labels: Iterable[str],
) -> None:
    if replacements <= 0:
        return
    existing_count = 0
    existing_labels: list[str] = []
    for key in list(headers):
        lower = key.lower()
        if lower == "x-agentdir-redactions":
            existing_count += parse_redaction_count(headers.pop(key))
        elif lower == "x-agentdir-redaction-labels":
            existing_labels.extend(parse_redaction_labels(headers.pop(key)))
    merged_labels = list(dict.fromkeys([*existing_labels, *(label for label in labels if label)]))
    headers["X-AgentDir-Redactions"] = str(existing_count + replacements)
    if merged_labels:
        headers["X-AgentDir-Redaction-Labels"] = ",".join(merged_labels)


def redact_envelope_fields(
    body: str,
    subject: str | None,
    headers: dict[str, Any],
) -> tuple[str, str | None]:
    total_replacements = 0
    labels: list[str] = []

    redacted_body = redact_text(body)
    total_replacements += redacted_body.replacements
    labels.extend(redacted_body.labels)

    subject_text = subject
    if subject is not None:
        redacted_subject = redact_text(subject)
        subject_text = redacted_subject.text
        total_replacements += redacted_subject.replacements
        labels.extend(redacted_subject.labels)

    for name, value in list(headers.items()):
        if value is None or not is_redactable_header(name):
            continue
        if isinstance(value, str):
            redacted_value = redact_text(value)
            if redacted_value.replacements:
                headers[name] = redacted_value.text
                total_replacements += redacted_value.replacements
                labels.extend(redacted_value.labels)
            continue
        updated_items: list[str | None] = []
        for item in value:
            if item is None:
                updated_items.append(None)
                continue
            redacted_item = redact_text(str(item))
            total_replacements += redacted_item.replacements
            labels.extend(redacted_item.labels)
            updated_items.append(redacted_item.text)
        headers[name] = updated_items

    merge_redaction_headers(headers, total_replacements, labels)
    return redacted_body.text, subject_text
