from __future__ import annotations

import errno
import hashlib
import math
import os
import random
import threading
import time
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - unavailable on Windows
    fcntl = None

from .store import AgentDirConfigError, AgentDirStateError, paths_for


LOCK_TIMEOUT_ENV = "AGENTDIR_LOCK_TIMEOUT"
DEFAULT_LOCK_TIMEOUT = 10.0
_INITIAL_BACKOFF_SECONDS = 0.005
_MAX_BACKOFF_SECONDS = 0.05

_LOCK_STATE = threading.local()


def resolve_lock_timeout(timeout: float | None = None) -> float:
    """Resolve the lock acquisition timeout in seconds."""
    if timeout is not None:
        try:
            resolved = float(timeout)
        except (TypeError, ValueError) as exc:
            raise AgentDirConfigError(
                f"Invalid lock timeout {timeout!r}; expected a non-negative number of seconds"
            ) from exc
        if not math.isfinite(resolved) or resolved < 0:
            raise AgentDirConfigError(
                f"Invalid lock timeout {timeout!r}; expected a non-negative number of seconds"
            )
        return resolved

    raw = os.environ.get(LOCK_TIMEOUT_ENV)
    if raw is None or not raw.strip():
        return DEFAULT_LOCK_TIMEOUT
    try:
        resolved = float(raw.strip())
    except ValueError as exc:
        raise AgentDirConfigError(
            f"Invalid {LOCK_TIMEOUT_ENV}={raw!r}; expected a non-negative number of seconds"
        ) from exc
    if not math.isfinite(resolved) or resolved < 0:
        raise AgentDirConfigError(
            f"Invalid {LOCK_TIMEOUT_ENV}={raw!r}; expected a non-negative number of seconds"
        )
    return resolved


def _acquire_flock(fd: int, *, key: str, timeout: float) -> None:
    if fcntl is None:
        return
    deadline = time.monotonic() + timeout
    delay = _INITIAL_BACKOFF_SECONDS
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except OSError as exc:
            if exc.errno == errno.EINTR:
                continue
            if not isinstance(exc, BlockingIOError) and exc.errno not in (
                errno.EAGAIN,
                errno.EWOULDBLOCK,
            ):
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AgentDirStateError(
                    f"Timed out after {timeout:g}s waiting for AgentDir lock {key!r}"
                ) from exc
            jittered = delay * random.uniform(0.5, 1.5)
            time.sleep(min(jittered, remaining))
            delay = min(delay * 1.5, _MAX_BACKOFF_SECONDS)


@contextmanager
def lifecycle_lock(root: str | Path, key: str, timeout: float | None = None):
    """Serialize one lifecycle transition, including re-entrant callers."""
    resolved_timeout = resolve_lock_timeout(timeout)
    paths = paths_for(root)
    paths.state.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
    identity = (str(paths.root.resolve()), digest)
    held = getattr(_LOCK_STATE, "held", None)
    if held is None:
        held = {}
        _LOCK_STATE.held = held
    if identity in held:
        held[identity] += 1
        try:
            yield
        finally:
            held[identity] -= 1
        return

    lock_path = paths.state / f".lifecycle-{digest}.lock"
    with lock_path.open("a+", encoding="utf-8") as lock:
        _acquire_flock(lock.fileno(), key=key, timeout=resolved_timeout)
        held[identity] = 1
        try:
            yield
        finally:
            held.pop(identity, None)
            if fcntl is not None:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
