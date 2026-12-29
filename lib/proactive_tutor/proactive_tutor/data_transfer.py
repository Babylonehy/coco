"""Structured, versioned, schema-validated backend data export and import for Coco.

Produces ``schema_version: 2`` (``coco.backend-export.v2``) bundles covering all
persisted backend user and runtime data while strictly excluding credential files
and raw binary blobs, redacting secret keys/values, and embedding a manifest with
entity counts and SHA-256 integrity checksums.

Covers:
1. ``settings``: profile, model config, wake word, screen history settings, agent
   workspace, MCP config, legacy intervals, and PR #2 timing intervals (with
   secret redaction; credential files are never exported).
2. ``conversations``: ``chat-conversations.json``.
3. ``memory``: ``coco-memory.txt``, ``personalization/evolved-memory.md``, and
   SQLite ``MemoryStore`` tables (observations, propositions, updates, links).
4. ``session_records``: ``coco-records/session_*`` JSONL streams
   (``observations.jsonl``, ``feedback.jsonl``, ``tutor_calls.jsonl``,
   ``decisions.jsonl``, ``episodes.jsonl``, ``progress_judgments.jsonl``),
   ``manifest.json``, structured ``observer_screenshots`` metadata/references
   (no raw binary image data), and ``activity-history.jsonl``.
5. ``personalization``: ``personalization/`` signals, revised labels,
   retrospective trace, checkpoints, ``memory_drafts/``, ``runs/``, extra files,
   and ``custom_prompts/``.
6. ``sensing``: persisted app/window exclusions (``app-exclusions.json`` or
   ``COCO_EXCLUDED_*`` env fallback) and ``gum.py``/``streamer.py`` SQLite
   ``actions.db`` tables.
7. ``screen_history``: StreamEmbed index metadata, display tags, worker status,
   standalone index, config, ``frames.jsonl``, ``seen.jsonl``, ``handled.jsonl``,
   ``captures/`` summary metadata, ``vectors.f16`` metadata (no raw binary blobs),
   and any SQLite tables (excluding BLOBs).
8. ``runtime_data``: ``token-usage.json``, ``workspace-permissions/``,
   ``command-approvals/``, and any other safe persisted user/runtime text/JSON
   files discovered in ``user_data_dir``.

Imports validate bundles against the formal JSON Schema (v2) or v1 structural
rules and verify SHA-256 manifest checksums before mutating any files or
databases. Full backwards compatibility with ``schema_version: 1`` bundles is
preserved, with ``merge`` (default), ``overwrite``, and ``dry_run`` modes.
"""

from __future__ import annotations

import copy
import hashlib
import json
import mimetypes
import os
import re
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from memory.paths import default_memory_db_path
from memory.store import MemoryStore
from proactive_tutor.data_transfer_schema import (
    APP_ID,
    EXPORT_FORMAT_V2,
    SCHEMA_VERSION,
    SUPPORTED_SCHEMA_VERSIONS,
    get_export_schema,
    validate_v2_schema,
)

EXPORT_FORMAT = EXPORT_FORMAT_V2
REDACTED_PLACEHOLDER = "[REDACTED]"

ConflictStrategy = Literal["merge", "overwrite"]

V2_DATA_SECTIONS: tuple[str, ...] = (
    "settings",
    "conversations",
    "memory",
    "session_records",
    "personalization",
    "sensing",
    "screen_history",
    "runtime_data",
)

# Keys that represent token usage metrics rather than authentication tokens.
_NON_SECRET_KEYS = frozenset(
    {
        "prompt_tokens",
        "completion_tokens",
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "max_tokens",
        "token_count",
        "token_usage",
        "tokens",
        "inputtokens",
        "outputtokens",
        "totaltokens",
        "cachereadtokens",
        "cachewritetokens",
    }
)

_SECRET_KEY_RE = re.compile(
    r"(?:^|[_\-.])("
    r"api[_\-]?key|secret|token|password|passwd|pwd|authorization|"
    r"credential|credentials|private[_\-]?key|access[_\-]?key|"
    r"client[_\-]?secret|refresh[_\-]?token|bearer|cookie|session[_\-]?key"
    r")(?:$|[_\-.])",
    re.IGNORECASE,
)

_SECRET_VALUE_PATTERNS = (
    re.compile(r"^sk-[A-Za-z0-9_\-]{12,}$"),
    re.compile(r"^sk-ant-[A-Za-z0-9_\-]{12,}$"),
    re.compile(r"^AIza[0-9A-Za-z_\-]{20,}$"),
    re.compile(r"^gh[pousr]_[A-Za-z0-9]{20,}$"),
    re.compile(r"^xox[baprs]-[A-Za-z0-9\-]{10,}$"),
    re.compile(r"^Bearer\s+\S{8,}$", re.IGNORECASE),
    re.compile(r"^Basic\s+[A-Za-z0-9+/=]{8,}$", re.IGNORECASE),
)

# Settings file mapping: logical key -> relative path inside user_data_dir.
# Credential files (coco-model-credentials.json, .env, pi/mcp-auth.json,
# pi-connection.json) are intentionally excluded and never exported or overwritten.
_SETTINGS_FILES: dict[str, Path] = {
    "profile": Path("coco-profile.json"),
    "model_config": Path("coco-model-config.json"),
    "wake_word": Path("wake-word.json"),
    "screen_history": Path("screen-history-settings.json"),
    "agent_workspace": Path("agent-workspace.json"),
    "mcp_config": Path("pi") / "mcp.json",
    "intervals": Path("coco-intervals.json"),
    "timing_intervals": Path("timing-intervals-settings.json"),
}

_TIMING_INTERVALS_DESKTOP_FILENAME = "timing-intervals-settings.json"
_TIMING_INTERVALS_SENSING_FILENAME = "timing-intervals.json"
_EXCLUSIONS_FILENAME = "app-exclusions.json"

_DEFAULT_INTERVALS: dict[str, int | float] = {
    "observer_interval_seconds": 60,
    "struggle_detection_seconds": 120,
    "personalization_evening_hour": 18,
    "missed_observation_interval": 20,
}

# Files/directories strictly excluded from runtime_data.additional_files discovery.
_EXCLUDED_CREDENTIAL_FILENAMES = frozenset(
    {
        "coco-model-credentials.json",
        ".env",
        "mcp-auth.json",
        "pi-connection.json",
    }
)

_EXCLUDED_CREDENTIAL_PATTERNS = (
    re.compile(r"^\.env(?:\..+)?$", re.IGNORECASE),
    re.compile(r"credential", re.IGNORECASE),
    re.compile(r"secret", re.IGNORECASE),
    re.compile(r"\.(?:pem|key|p12|pfx|jks)$", re.IGNORECASE),
)

_EXCLUDED_TOP_LEVEL_DIRS = frozenset(
    {
        "coco-records",
        "personalization",
        "memory",
        "screen-history",
        "custom_prompts",
        "workspace-permissions",
        "command-approvals",
        "workspace",
        "logs",
        "Cache",
        "Code Cache",
        "GPUCache",
        "DawnCache",
        "DawnGraphiteCache",
        "DawnWebGPUCache",
        "blob_storage",
        "Local Storage",
        "Session Storage",
        "IndexedDB",
        "Network",
        "Crashpad",
        "Dictionaries",
        "Shared Dictionary",
        "WebStorage",
        "Service Worker",
        "wake-word",
    }
)

_EXCLUDED_TOP_LEVEL_FILES = frozenset(
    {
        "coco-profile.json",
        "coco-model-config.json",
        "coco-model-credentials.json",
        "wake-word.json",
        "screen-history-settings.json",
        "agent-workspace.json",
        "coco-intervals.json",
        "timing-intervals-settings.json",
        "timing-intervals.json",
        "app-exclusions.json",
        "chat-conversations.json",
        "coco-memory.txt",
        "activity-history.jsonl",
        "token-usage.json",
        "actions.db",
        "Preferences",
        "Local State",
        "Cookies",
        "Cookies-journal",
        "Network Persistent State",
        "TransportSecurity",
        "Trust Tokens",
        "Trust Tokens-journal",
        "DIPS",
        "DIPS-wal",
        "DIPS-shm",
        "SharedStorage",
        "SharedStorage-wal",
    }
)

_EXCLUDED_REL_PATHS = frozenset(
    {
        "pi/mcp.json",
        "pi/mcp-auth.json",
    }
)

_TRANSIENT_SUFFIXES = frozenset(
    {
        ".tmp",
        ".temp",
        ".lock",
        ".lck",
        ".log",
        ".wal",
        ".shm",
        ".journal",
        ".pid",
    }
)

_ALLOWED_ADDITIONAL_TEXT_SUFFIXES = frozenset(
    {
        ".json",
        ".jsonl",
        ".md",
        ".txt",
        ".toml",
        ".yaml",
        ".yml",
        ".ini",
        ".cfg",
    }
)

_MAX_ADDITIONAL_FILE_BYTES = 2 * 1024 * 1024  # 2 MiB per discovered runtime file

_SESSION_JSONL_STREAMS: tuple[tuple[str, str], ...] = (
    ("observations", "observations.jsonl"),
    ("feedback", "feedback.jsonl"),
    ("tutor_calls", "tutor_calls.jsonl"),
    ("decisions", "decisions.jsonl"),
    ("episodes", "episodes.jsonl"),
    ("progress_judgments", "progress_judgments.jsonl"),
)

_PERSONALIZATION_CHECKPOINT_FILES: tuple[str, ...] = (
    "signals_checkpoint.json",
    "revision_checkpoint.json",
    "evolve_checkpoint.json",
    "retrospective_progress.json",
    "retrospective_resume.json",
)


class BundleValidationError(ValueError):
    """Raised when an import bundle fails schema, structure, or checksum validation."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


def default_user_data_dir() -> Path:
    """Resolve Coco's user-data directory consistently with TutorSystem."""
    configured = os.environ.get("COCO_USER_DATA_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".coco"


def resolve_timing_config_path(
    user_data_dir: Path,
    timing_config_path: Path | None = None,
) -> Path:
    """Resolve PR #2's persisted timing intervals JSON file path.

    Precedence:
    1. Explicit ``timing_config_path`` argument.
    2. ``COCO_TIMING_CONFIG_PATH`` environment variable.
    3. ``<user_data_dir>/timing-intervals-settings.json`` if it exists,
       otherwise ``<user_data_dir>/timing-intervals.json`` if it exists,
       falling back to the desktop filename.
    """
    if timing_config_path is not None:
        return Path(timing_config_path).expanduser()
    override = os.environ.get("COCO_TIMING_CONFIG_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    desktop_path = user_data_dir / _TIMING_INTERVALS_DESKTOP_FILENAME
    if desktop_path.is_file():
        return desktop_path
    sensing_path = user_data_dir / _TIMING_INTERVALS_SENSING_FILENAME
    if sensing_path.is_file():
        return sensing_path
    return desktop_path


def resolve_exclusions_path(
    user_data_dir: Path,
    exclusions_path: Path | None = None,
) -> Path:
    """Resolve persisted app/window exclusions JSON file path."""
    if exclusions_path is not None:
        return Path(exclusions_path).expanduser()
    override = os.environ.get("COCO_EXCLUSIONS_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    return user_data_dir / _EXCLUSIONS_FILENAME


def resolve_screen_history_dir(
    user_data_dir: Path,
    memory_db_path: Path,
    screen_history_dir: Path | None = None,
) -> Path:
    """Resolve the StreamEmbed screen-history index directory."""
    if screen_history_dir is not None:
        return Path(screen_history_dir).expanduser()
    override = os.environ.get("COCO_SCREEN_HISTORY_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    user_candidate = user_data_dir / "screen-history"
    if user_candidate.is_dir():
        return user_candidate
    memory_sibling = memory_db_path.parent.parent / "screen-history"
    if memory_sibling.is_dir():
        return memory_sibling
    return user_candidate


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _mtime_iso(path: Path) -> str | None:
    try:
        return (
            datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
            .isoformat()
            .replace("+00:00", "Z")
        )
    except OSError:
        return None


def _file_sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")


def compute_checksum(value: Any) -> str:
    """Compute a deterministic SHA-256 hex digest of a JSON-serializable value."""
    return hashlib.sha256(_canonical_json_bytes(value)).hexdigest()


def _is_safe_relative_path(rel_path: str, *, allow_dot: bool = False) -> bool:
    if not isinstance(rel_path, str) or not rel_path or "\x00" in rel_path:
        return False
    if allow_dot and rel_path == ".":
        return True
    if rel_path.startswith(("/", "\\")):
        return False
    # Reject Windows drive letters like C:...
    if len(rel_path) >= 2 and rel_path[1] == ":":
        return False
    parts = Path(rel_path).parts
    if not parts:
        return False
    return all(part not in ("..", ".", "") for part in parts)


def _safe_join(root: Path, rel_path: str) -> Path:
    if not _is_safe_relative_path(rel_path):
        raise BundleValidationError([f"Unsafe relative path {rel_path!r}."])
    resolved_root = root.resolve()
    target = (resolved_root / rel_path).resolve()
    try:
        target.relative_to(resolved_root)
    except ValueError as exc:
        raise BundleValidationError(
            [f"Path {rel_path!r} escapes target directory."]
        ) from exc
    return target


def _is_secret_key(key: str) -> bool:
    normalized = key.strip().lower()
    if normalized in _NON_SECRET_KEYS or normalized.endswith("_tokens") or normalized.endswith("tokens"):
        return False
    return bool(_SECRET_KEY_RE.search(normalized))


def _is_secret_value(value: str) -> bool:
    stripped = value.strip()
    if not stripped or stripped == REDACTED_PLACEHOLDER:
        return False
    return any(pattern.match(stripped) for pattern in _SECRET_VALUE_PATTERNS)


def redact_secrets(value: Any) -> tuple[Any, int]:
    """Deep-copy *value*, replacing secret-like keys and values with REDACTED_PLACEHOLDER.

    Returns ``(sanitized_value, redacted_count)``.
    """
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        count = 0
        for key, item in value.items():
            key_str = str(key)
            if _is_secret_key(key_str):
                if isinstance(item, str) and item.strip():
                    if item.strip() != REDACTED_PLACEHOLDER:
                        count += 1
                    out[key_str] = REDACTED_PLACEHOLDER
                elif isinstance(item, (dict, list)) and item:
                    count += 1
                    out[key_str] = REDACTED_PLACEHOLDER
                else:
                    out[key_str] = item
            else:
                sanitized, sub_count = redact_secrets(item)
                out[key_str] = sanitized
                count += sub_count
        return out, count

    if isinstance(value, list):
        out_list: list[Any] = []
        count = 0
        for item in value:
            sanitized, sub_count = redact_secrets(item)
            out_list.append(sanitized)
            count += sub_count
        return out_list, count

    if isinstance(value, str) and _is_secret_value(value):
        return REDACTED_PLACEHOLDER, 1

    return copy.deepcopy(value), 0


def _read_json_file(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _read_jsonl_file(path: Path) -> list[Any]:
    if not path.is_file():
        return []
    rows: list[Any] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            rows.append(json.loads(stripped))
        except json.JSONDecodeError:
            continue
    return rows


def _read_jsonl_dicts(path: Path) -> list[dict[str, Any]]:
    return [row for row in _read_jsonl_file(path) if isinstance(row, dict)]


def _read_text_file(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _atomic_write_json(path: Path, payload: Any) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def _atomic_write_jsonl(path: Path, rows: list[Any]) -> None:
    content = "".join(
        json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in rows
    )
    _atomic_write_text(path, content)


def _row_signature(row: Any) -> str:
    return compute_checksum(row)


def _merge_jsonl_rows(
    existing: list[Any],
    incoming: list[Any],
    *,
    id_keys: tuple[str, ...] = (),
) -> tuple[list[Any], int, int]:
    """Merge JSONL rows deduplicating by explicit ID keys or canonical content."""
    seen_ids: set[tuple[str, str]] = set()
    seen_hashes: set[str] = set()
    merged = list(existing)

    def _register(item: Any) -> None:
        if isinstance(item, dict):
            for key in id_keys:
                val = item.get(key)
                if isinstance(val, str) and val.strip():
                    seen_ids.add((key, val))
        seen_hashes.add(_row_signature(item))

    for item in existing:
        _register(item)

    added = 0
    skipped = 0
    for item in incoming:
        is_dup = False
        if isinstance(item, dict):
            for key in id_keys:
                val = item.get(key)
                if isinstance(val, str) and val.strip() and (key, val) in seen_ids:
                    is_dup = True
                    break
        if not is_dup and _row_signature(item) in seen_hashes:
            is_dup = True

        if is_dup:
            skipped += 1
        else:
            merged.append(item)
            _register(item)
            added += 1

    return merged, added, skipped


# ---------------------------------------------------------------------------
# Exporters
# ---------------------------------------------------------------------------


def _export_intervals(user_data_dir: Path) -> dict[str, Any]:
    saved = _read_json_file(user_data_dir / _SETTINGS_FILES["intervals"])
    intervals: dict[str, Any] = dict(_DEFAULT_INTERVALS)
    if isinstance(saved, dict):
        intervals.update(saved)
    return intervals


def _export_knowledge(memory_db_path: Path) -> dict[str, list[dict[str, Any]]]:
    empty: dict[str, list[dict[str, Any]]] = {
        "observations": [],
        "propositions": [],
        "proposition_updates": [],
    }
    if not memory_db_path.is_file():
        return empty

    conn = sqlite3.connect(memory_db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if not {"observations", "propositions", "proposition_updates"}.issubset(tables):
            return empty

        observations = [
            {
                "id": row["id"],
                "observer_name": row["observer_name"],
                "content": row["content"],
                "content_type": row["content_type"],
                "observation_type": row["observation_type"],
                "session_id": row["session_id"],
                "scenario": row["scenario"],
                "created_at": row["created_at"],
                "processed_at": row["processed_at"],
            }
            for row in conn.execute(
                "SELECT * FROM observations ORDER BY created_at ASC, id ASC"
            ).fetchall()
        ]

        obs_links: dict[int, list[str]] = {}
        if "observation_proposition" in tables:
            for row in conn.execute(
                "SELECT proposition_id, observation_id FROM observation_proposition "
                "ORDER BY proposition_id ASC, observation_id ASC"
            ).fetchall():
                obs_links.setdefault(int(row["proposition_id"]), []).append(
                    str(row["observation_id"])
                )

        propositions = [
            {
                "id": int(row["id"]),
                "text": row["text"],
                "reasoning": row["reasoning"],
                "confidence": row["confidence"],
                "decay": row["decay"],
                "revision_group": row["revision_group"],
                "version": int(row["version"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "observation_ids": obs_links.get(int(row["id"]), []),
            }
            for row in conn.execute(
                "SELECT * FROM propositions ORDER BY id ASC"
            ).fetchall()
        ]

        update_targets: dict[int, list[int]] = {}
        if "proposition_update_target" in tables:
            for row in conn.execute(
                "SELECT update_id, proposition_id FROM proposition_update_target "
                "ORDER BY update_id ASC, proposition_id ASC"
            ).fetchall():
                update_targets.setdefault(int(row["update_id"]), []).append(
                    int(row["proposition_id"])
                )

        update_obs: dict[int, list[str]] = {}
        if "proposition_update_observation" in tables:
            for row in conn.execute(
                "SELECT update_id, observation_id FROM proposition_update_observation "
                "ORDER BY update_id ASC, observation_id ASC"
            ).fetchall():
                update_obs.setdefault(int(row["update_id"]), []).append(
                    str(row["observation_id"])
                )

        proposition_updates = [
            {
                "id": int(row["id"]),
                "relation": row["relation"],
                "summary": row["summary"],
                "reasoning": row["reasoning"],
                "created_at": row["created_at"],
                "target_proposition_ids": update_targets.get(int(row["id"]), []),
                "observation_ids": update_obs.get(int(row["id"]), []),
            }
            for row in conn.execute(
                "SELECT * FROM proposition_updates ORDER BY id ASC"
            ).fetchall()
        ]

        return {
            "observations": observations,
            "propositions": propositions,
            "proposition_updates": proposition_updates,
        }
    finally:
        conn.close()


def _parse_screenshot_observation_id(filename: str) -> str | None:
    stem = Path(filename).stem
    match = re.match(r"^(.+)_(\d+)$", stem)
    if match:
        return match.group(1)
    return None


def _export_screenshot_refs(session_dir: Path) -> list[dict[str, Any]]:
    shot_dir = session_dir / "observer_screenshots"
    if not shot_dir.is_dir():
        return []
    refs: list[dict[str, Any]] = []
    for path in sorted(shot_dir.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        try:
            size_bytes = path.stat().st_size
        except OSError:
            continue
        mime_type, _ = mimetypes.guess_type(path.name)
        refs.append(
            {
                "filename": path.name,
                "relative_path": f"observer_screenshots/{path.name}",
                "observation_id": _parse_screenshot_observation_id(path.name),
                "size_bytes": int(size_bytes),
                "modified_at": _mtime_iso(path),
                "sha256": _file_sha256(path),
                "mime_type": mime_type or "application/octet-stream",
            }
        )
    return refs


def _looks_like_session_record_dir(path: Path) -> bool:
    if any((path / fname).is_file() for _, fname in _SESSION_JSONL_STREAMS):
        return True
    if (path / "manifest.json").is_file():
        return True
    shot_dir = path / "observer_screenshots"
    if shot_dir.is_dir() and any(p.is_file() for p in shot_dir.iterdir()):
        return True
    return False


def _export_single_session_dir(session_dir: Path, rel_name: str) -> dict[str, Any]:
    manifest = _read_json_file(session_dir / "manifest.json")
    record: dict[str, Any] = {
        "session_dir": rel_name,
        "manifest": manifest if isinstance(manifest, dict) else None,
    }
    for stream_key, filename in _SESSION_JSONL_STREAMS:
        record[stream_key] = _read_jsonl_dicts(session_dir / filename)
    record["observer_screenshots"] = _export_screenshot_refs(session_dir)
    return record


def _discover_records_root(user_data_dir: Path, records_dir: Path | None) -> Path:
    if records_dir is not None:
        return Path(records_dir).expanduser()
    return user_data_dir / "coco-records"


def _export_session_records(
    user_data_dir: Path,
    *,
    records_dir: Path | None = None,
) -> dict[str, Any]:
    records_root = _discover_records_root(user_data_dir, records_dir)
    sessions: list[dict[str, Any]] = []
    if records_root.is_dir():
        if _looks_like_session_record_dir(records_root):
            sessions.append(_export_single_session_dir(records_root, "."))
        for child in sorted(records_root.iterdir()):
            if child.is_dir() and child.name.startswith("session_"):
                if _looks_like_session_record_dir(child):
                    sessions.append(_export_single_session_dir(child, child.name))

    activity_history = _read_jsonl_dicts(user_data_dir / "activity-history.jsonl")
    return {
        "sessions": sessions,
        "activity_history": activity_history,
    }


def _export_personalization(
    user_data_dir: Path,
    *,
    redact: bool = True,
) -> tuple[dict[str, Any], int]:
    redacted_count = 0
    pers_dir = user_data_dir / "personalization"

    signals = _read_jsonl_dicts(pers_dir / "signals.jsonl") if pers_dir.is_dir() else []
    revised_labels = (
        _read_jsonl_dicts(pers_dir / "revised_labels.jsonl")
        if pers_dir.is_dir()
        else []
    )
    retrospective_trace = (
        _read_jsonl_dicts(pers_dir / "retrospective_trace.jsonl")
        if pers_dir.is_dir()
        else []
    )

    checkpoints: dict[str, Any] = {}
    if pers_dir.is_dir():
        for fname in _PERSONALIZATION_CHECKPOINT_FILES:
            parsed = _read_json_file(pers_dir / fname)
            if isinstance(parsed, dict):
                checkpoints[fname] = parsed

    memory_drafts: list[dict[str, Any]] = []
    drafts_root = pers_dir / "memory_drafts"
    if drafts_root.is_dir():
        for draft_dir in sorted(drafts_root.iterdir()):
            if not draft_dir.is_dir() or draft_dir.name.startswith("."):
                continue
            draft_json = _read_json_file(draft_dir / "memory_draft.json")
            draft_md_path = draft_dir / "memory_draft.md"
            draft_md = _read_text_file(draft_md_path) if draft_md_path.is_file() else None
            if draft_json is not None or draft_md is not None:
                memory_drafts.append(
                    {
                        "draft_id": draft_dir.name,
                        "draft": draft_json if isinstance(draft_json, dict) else None,
                        "markdown": draft_md,
                    }
                )

    runs: list[dict[str, Any]] = []
    runs_root = pers_dir / "runs"
    if runs_root.is_dir():
        for run_dir in sorted(runs_root.iterdir()):
            if not run_dir.is_dir() or run_dir.name.startswith("."):
                continue
            labeled_moments = _read_jsonl_dicts(run_dir / "labeled_moments.jsonl")
            resume_state = _read_json_file(run_dir / "resume_state.json")
            memory_state = _read_json_file(run_dir / "memory_state.json")
            run_extra: dict[str, Any] = {}
            known_run_files = {
                "labeled_moments.jsonl",
                "resume_state.json",
                "memory_state.json",
            }
            for item in sorted(run_dir.iterdir()):
                if not item.is_file() or item.name in known_run_files or item.name.startswith("."):
                    continue
                if item.suffix.lower() in _TRANSIENT_SUFFIXES:
                    continue
                if item.suffix.lower() == ".json":
                    val = _read_json_file(item)
                    if val is not None:
                        run_extra[item.name] = val
                elif item.suffix.lower() in {".md", ".txt"}:
                    run_extra[item.name] = _read_text_file(item)
            runs.append(
                {
                    "run_id": run_dir.name,
                    "labeled_moments": labeled_moments,
                    "resume_state": resume_state if isinstance(resume_state, dict) else None,
                    "memory_state": memory_state if isinstance(memory_state, dict) else None,
                    "extra_files": run_extra,
                }
            )

    custom_prompts: dict[str, str] = {}
    prompts_dir = user_data_dir / "custom_prompts"
    if prompts_dir.is_dir():
        for path in sorted(prompts_dir.rglob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            if path.suffix.lower() in _TRANSIENT_SUFFIXES:
                continue
            rel = path.relative_to(prompts_dir).as_posix()
            custom_prompts[rel] = _read_text_file(path)

    extra_files: dict[str, Any] = {}
    if pers_dir.is_dir():
        known_top = {
            "evolved-memory.md",
            "signals.jsonl",
            "revised_labels.jsonl",
            "retrospective_trace.jsonl",
            *_PERSONALIZATION_CHECKPOINT_FILES,
        }
        for path in sorted(pers_dir.rglob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            rel = path.relative_to(pers_dir).as_posix()
            top = rel.split("/", 1)[0]
            if top in {"memory_drafts", "runs"} or rel in known_top:
                continue
            if _is_excluded_credential_file(path) or path.suffix.lower() in _TRANSIENT_SUFFIXES:
                continue
            if path.suffix.lower() not in _ALLOWED_ADDITIONAL_TEXT_SUFFIXES:
                continue
            if path.suffix.lower() == ".json":
                parsed = _read_json_file(path)
                if parsed is not None:
                    extra_files[rel] = parsed
            elif path.suffix.lower() == ".jsonl":
                extra_files[rel] = _read_jsonl_file(path)
            else:
                extra_files[rel] = _read_text_file(path)

    if redact:
        checkpoints, c1 = redact_secrets(checkpoints)
        extra_files, c2 = redact_secrets(extra_files)
        redacted_count += c1 + c2

    return (
        {
            "signals": signals,
            "revised_labels": revised_labels,
            "retrospective_trace": retrospective_trace,
            "checkpoints": checkpoints,
            "memory_drafts": memory_drafts,
            "runs": runs,
            "custom_prompts": custom_prompts,
            "extra_files": extra_files,
        },
        redacted_count,
    )


def _normalize_str_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in values:
        text = str(item).strip()
        if not text:
            continue
        key = text.lower()
        if key not in seen:
            seen.add(key)
            out.append(text)
    return out


def _export_sqlite_tables_no_blobs(
    db_path: Path,
    *,
    exclude_tables: set[str] | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Export all regular SQLite tables as row dicts, replacing raw BLOBs with metadata."""
    if not db_path.is_file():
        return {}
    excluded = exclude_tables or set()
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name ASC"
            ).fetchall()
        ]
        result: dict[str, list[dict[str, Any]]] = {}
        for table in tables:
            if table in excluded:
                continue
            # Skip FTS shadow tables
            if any(
                table.endswith(suffix)
                for suffix in ("_data", "_idx", "_docsize", "_config", "_content")
            ):
                continue
            rows: list[dict[str, Any]] = []
            try:
                cursor = conn.execute(f'SELECT * FROM "{table}"')
            except sqlite3.DatabaseError:
                continue
            for row in cursor.fetchall():
                item: dict[str, Any] = {}
                for col in row.keys():
                    val = row[col]
                    if isinstance(val, (bytes, bytearray, memoryview)):
                        item[col] = {
                            "__binary_omitted__": True,
                            "size_bytes": len(val),
                        }
                    else:
                        item[col] = val
                rows.append(item)
            result[table] = rows
        return result
    except sqlite3.DatabaseError:
        return {}
    finally:
        conn.close()


def _export_sensing(
    user_data_dir: Path,
    *,
    records_dir: Path | None = None,
    exclusions_path: Path | None = None,
) -> dict[str, Any]:
    excl_file = resolve_exclusions_path(user_data_dir, exclusions_path)
    saved_excl = _read_json_file(excl_file)
    if isinstance(saved_excl, dict):
        exclusions = {
            "excluded_apps": _normalize_str_list(saved_excl.get("excluded_apps")),
            "excluded_bundle_ids": _normalize_str_list(
                saved_excl.get("excluded_bundle_ids")
            ),
            "excluded_window_titles": _normalize_str_list(
                saved_excl.get("excluded_window_titles")
            ),
        }
    else:
        def _env_csv(name: str) -> list[str]:
            raw = os.environ.get(name, "")
            return _normalize_str_list([item.strip() for item in raw.split(",") if item.strip()])

        exclusions = {
            "excluded_apps": _env_csv("COCO_EXCLUDED_APPS"),
            "excluded_bundle_ids": _env_csv("COCO_EXCLUDED_BUNDLE_IDS"),
            "excluded_window_titles": _env_csv("COCO_EXCLUDED_WINDOW_TITLES"),
        }

    # Discover gum.py / streamer.py actions.db SQLite files.
    candidate_dbs: list[tuple[str, Path]] = []
    records_root = _discover_records_root(user_data_dir, records_dir)
    if (records_root / "actions.db").is_file():
        candidate_dbs.append(("coco-records/actions.db", records_root / "actions.db"))
    if records_root.is_dir():
        for child in sorted(records_root.iterdir()):
            if child.is_dir() and child.name.startswith("session_"):
                db_file = child / "actions.db"
                if db_file.is_file():
                    candidate_dbs.append((f"coco-records/{child.name}/actions.db", db_file))
    if (user_data_dir / "actions.db").is_file():
        candidate_dbs.append(("actions.db", user_data_dir / "actions.db"))

    seen_resolved: set[Path] = set()
    actions_databases: list[dict[str, Any]] = []
    for source_label, db_file in candidate_dbs:
        resolved = db_file.resolve()
        if resolved in seen_resolved:
            continue
        seen_resolved.add(resolved)
        all_tables = _export_sqlite_tables_no_blobs(db_file)
        obs_rows = all_tables.pop("observations", [])
        entry: dict[str, Any] = {
            "source": source_label,
            "observations": obs_rows,
        }
        if all_tables:
            entry["extra_tables"] = all_tables
        actions_databases.append(entry)

    return {
        "exclusions": exclusions,
        "actions_databases": actions_databases,
    }


def _export_screen_history(
    user_data_dir: Path,
    memory_db_path: Path,
    *,
    screen_history_dir: Path | None = None,
) -> dict[str, Any]:
    sh_dir = resolve_screen_history_dir(
        user_data_dir, memory_db_path, screen_history_dir
    )
    empty: dict[str, Any] = {
        "index_metadata": None,
        "display_tags": {},
        "worker_status": None,
        "standalone_index": None,
        "streamembed_config": None,
        "frames": [],
        "seen": [],
        "handled": [],
        "captures_summary": {"count": 0, "total_size_bytes": 0, "files": []},
        "vectors_metadata": {"exists": False, "size_bytes": 0, "modified_at": None},
        "sqlite_tables": {},
    }
    if not sh_dir.is_dir():
        return empty

    index_meta = _read_json_file(sh_dir / "index.json")
    display_tags = _read_json_file(sh_dir / "display-tags.json")
    worker_status = _read_json_file(sh_dir / "worker-status.json")
    standalone_path = sh_dir / "standalone-index.txt"
    standalone_index = (
        _read_text_file(standalone_path) if standalone_path.is_file() else None
    )
    config_path = sh_dir / "streamembed.toml"
    streamembed_config = (
        _read_text_file(config_path) if config_path.is_file() else None
    )

    frames = _read_jsonl_dicts(sh_dir / "frames.jsonl")
    seen = _read_jsonl_file(sh_dir / "seen.jsonl")
    handled = _read_jsonl_file(sh_dir / "handled.jsonl")

    captures_files: list[dict[str, Any]] = []
    total_capture_bytes = 0
    captures_dir = sh_dir / "captures"
    if captures_dir.is_dir():
        for path in sorted(captures_dir.rglob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            try:
                size = int(path.stat().st_size)
            except OSError:
                continue
            total_capture_bytes += size
            mime_type, _ = mimetypes.guess_type(path.name)
            captures_files.append(
                {
                    "relative_path": path.relative_to(captures_dir).as_posix(),
                    "size_bytes": size,
                    "modified_at": _mtime_iso(path),
                    "mime_type": mime_type or "application/octet-stream",
                }
            )

    vectors_path = sh_dir / "vectors.f16"
    if vectors_path.is_file():
        try:
            vec_size = int(vectors_path.stat().st_size)
        except OSError:
            vec_size = 0
        vectors_metadata = {
            "exists": True,
            "size_bytes": vec_size,
            "modified_at": _mtime_iso(vectors_path),
        }
    else:
        vectors_metadata = {"exists": False, "size_bytes": 0, "modified_at": None}

    # Export any SQLite DBs inside screen-history (excluding BLOBs).
    sqlite_tables: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for db_path in sorted(sh_dir.rglob("*")):
        if not db_path.is_file():
            continue
        if db_path.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
            continue
        tables = _export_sqlite_tables_no_blobs(db_path)
        if tables:
            sqlite_tables[db_path.relative_to(sh_dir).as_posix()] = tables

    return {
        "index_metadata": index_meta if isinstance(index_meta, dict) else None,
        "display_tags": display_tags if isinstance(display_tags, dict) else {},
        "worker_status": worker_status if isinstance(worker_status, dict) else None,
        "standalone_index": standalone_index,
        "streamembed_config": streamembed_config,
        "frames": frames,
        "seen": seen,
        "handled": handled,
        "captures_summary": {
            "count": len(captures_files),
            "total_size_bytes": total_capture_bytes,
            "files": captures_files,
        },
        "vectors_metadata": vectors_metadata,
        "sqlite_tables": sqlite_tables,
    }


def _is_excluded_credential_file(path: Path) -> bool:
    name = path.name
    if name in _EXCLUDED_CREDENTIAL_FILENAMES:
        return True
    return any(pattern.search(name) for pattern in _EXCLUDED_CREDENTIAL_PATTERNS)


def _export_runtime_data(
    user_data_dir: Path,
    *,
    redact: bool = True,
) -> tuple[dict[str, Any], int]:
    redacted_count = 0

    token_usage_raw = _read_json_file(user_data_dir / "token-usage.json")
    token_usage = token_usage_raw if isinstance(token_usage_raw, dict) else None

    workspace_permissions: dict[str, list[dict[str, Any]]] = {}
    wp_dir = user_data_dir / "workspace-permissions"
    if wp_dir.is_dir():
        for path in sorted(wp_dir.glob("*.json")):
            if not path.is_file():
                continue
            parsed = _read_json_file(path)
            if isinstance(parsed, list):
                workspace_permissions[path.name] = [
                    item for item in parsed if isinstance(item, dict)
                ]

    command_approvals: dict[str, list[dict[str, Any]]] = {}
    ca_dir = user_data_dir / "command-approvals"
    if ca_dir.is_dir():
        for path in sorted(ca_dir.glob("*.json")):
            if not path.is_file():
                continue
            parsed = _read_json_file(path)
            if isinstance(parsed, list):
                command_approvals[path.name] = [
                    item for item in parsed if isinstance(item, dict)
                ]

    # Discover any other safe persisted user/runtime text/JSON/JSONL files in user_data_dir.
    additional_files: list[dict[str, Any]] = []
    if user_data_dir.is_dir():
        for dirpath, dirnames, filenames in os.walk(user_data_dir):
            current = Path(dirpath)
            rel_dir = current.relative_to(user_data_dir)
            # Prune excluded top-level dirs and hidden dirs (except .config-like? no, skip hidden)
            if rel_dir == Path("."):
                dirnames[:] = sorted(
                    d
                    for d in dirnames
                    if d not in _EXCLUDED_TOP_LEVEL_DIRS and not d.startswith(".")
                )
            else:
                dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))

            for fname in sorted(filenames):
                if fname.startswith("."):
                    continue
                path = current / fname
                rel_posix = path.relative_to(user_data_dir).as_posix()
                if rel_dir == Path(".") and fname in _EXCLUDED_TOP_LEVEL_FILES:
                    continue
                if rel_posix in _EXCLUDED_REL_PATHS:
                    continue
                if _is_excluded_credential_file(path):
                    continue
                suffix = path.suffix.lower()
                if suffix in _TRANSIENT_SUFFIXES:
                    continue
                if suffix not in _ALLOWED_ADDITIONAL_TEXT_SUFFIXES:
                    continue
                try:
                    size_bytes = int(path.stat().st_size)
                except OSError:
                    continue
                if size_bytes > _MAX_ADDITIONAL_FILE_BYTES:
                    continue

                if suffix == ".json":
                    parsed = _read_json_file(path)
                    if parsed is None:
                        continue
                    content_type = "json"
                    content: Any = parsed
                elif suffix == ".jsonl":
                    content_type = "jsonl"
                    content = _read_jsonl_file(path)
                else:
                    content_type = "text"
                    content = _read_text_file(path)

                if redact:
                    content, count = redact_secrets(content)
                    redacted_count += count

                additional_files.append(
                    {
                        "path": rel_posix,
                        "content_type": content_type,
                        "content": content,
                        "size_bytes": size_bytes,
                        "modified_at": _mtime_iso(path),
                    }
                )

    return (
        {
            "token_usage": token_usage,
            "workspace_permissions": workspace_permissions,
            "command_approvals": command_approvals,
            "additional_files": additional_files,
        },
        redacted_count,
    )


# ---------------------------------------------------------------------------
# Manifest & Integrity Checksums
# ---------------------------------------------------------------------------


def build_manifest(
    sections: dict[str, Any],
    *,
    exported_at: str,
) -> dict[str, Any]:
    """Build the standardized v2 manifest with entity counts and SHA-256 checksums."""
    section_names = sorted(sections.keys())

    settings = sections.get("settings") or {}
    conversations = sections.get("conversations") or []
    memory = sections.get("memory") or {}
    knowledge = memory.get("knowledge") or {}
    session_records = sections.get("session_records") or {}
    sessions = session_records.get("sessions") or []
    personalization = sections.get("personalization") or {}
    sensing = sections.get("sensing") or {}
    exclusions = sensing.get("exclusions") or {}
    actions_dbs = sensing.get("actions_databases") or []
    screen_history = sections.get("screen_history") or {}
    runtime_data = sections.get("runtime_data") or {}
    token_usage = runtime_data.get("token_usage") or {}

    counts: dict[str, dict[str, int | bool]] = {
        "settings": {
            "sections": len(settings) if isinstance(settings, dict) else 0,
        },
        "conversations": {
            "conversations": len(conversations),
            "messages": sum(
                len(c.get("messages") or [])
                for c in conversations
                if isinstance(c, dict)
            ),
        },
        "memory": {
            "observations": len(knowledge.get("observations") or []),
            "propositions": len(knowledge.get("propositions") or []),
            "proposition_updates": len(knowledge.get("proposition_updates") or []),
            "has_user_memory": bool(str(memory.get("user_memory") or "").strip()),
            "has_evolved_memory": bool(str(memory.get("evolved_memory") or "").strip()),
        },
        "session_records": {
            "sessions": len(sessions),
            "observations": sum(len(s.get("observations") or []) for s in sessions),
            "feedback": sum(len(s.get("feedback") or []) for s in sessions),
            "tutor_calls": sum(len(s.get("tutor_calls") or []) for s in sessions),
            "decisions": sum(len(s.get("decisions") or []) for s in sessions),
            "episodes": sum(len(s.get("episodes") or []) for s in sessions),
            "progress_judgments": sum(
                len(s.get("progress_judgments") or []) for s in sessions
            ),
            "observer_screenshots": sum(
                len(s.get("observer_screenshots") or []) for s in sessions
            ),
            "activity_history": len(session_records.get("activity_history") or []),
        },
        "personalization": {
            "signals": len(personalization.get("signals") or []),
            "revised_labels": len(personalization.get("revised_labels") or []),
            "retrospective_trace": len(
                personalization.get("retrospective_trace") or []
            ),
            "checkpoints": len(personalization.get("checkpoints") or {}),
            "memory_drafts": len(personalization.get("memory_drafts") or []),
            "runs": len(personalization.get("runs") or []),
            "custom_prompts": len(personalization.get("custom_prompts") or {}),
            "extra_files": len(personalization.get("extra_files") or {}),
        },
        "sensing": {
            "excluded_apps": len(exclusions.get("excluded_apps") or []),
            "excluded_bundle_ids": len(exclusions.get("excluded_bundle_ids") or []),
            "excluded_window_titles": len(
                exclusions.get("excluded_window_titles") or []
            ),
            "actions_databases": len(actions_dbs),
            "actions_observations": sum(
                len(db.get("observations") or []) for db in actions_dbs
            ),
        },
        "screen_history": {
            "frames": len(screen_history.get("frames") or []),
            "seen": len(screen_history.get("seen") or []),
            "handled": len(screen_history.get("handled") or []),
            "captures_count": int(
                (screen_history.get("captures_summary") or {}).get("count") or 0
            ),
            "sqlite_tables": sum(
                len(tables)
                for tables in (screen_history.get("sqlite_tables") or {}).values()
                if isinstance(tables, dict)
            ),
        },
        "runtime_data": {
            "token_usage_requests": len(token_usage.get("requests") or [])
            if isinstance(token_usage, dict)
            else 0,
            "workspace_permission_files": len(
                runtime_data.get("workspace_permissions") or {}
            ),
            "command_approval_files": len(
                runtime_data.get("command_approvals") or {}
            ),
            "additional_files": len(runtime_data.get("additional_files") or []),
        },
    }

    section_checksums = {
        name: compute_checksum(sections[name]) for name in section_names
    }
    bundle_checksum = compute_checksum(
        {name: sections[name] for name in section_names}
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "format": EXPORT_FORMAT,
        "exported_at": exported_at,
        "sections": section_names,
        "counts": counts,
        "checksums": {
            "algorithm": "sha256",
            "sections": section_checksums,
            "bundle": bundle_checksum,
        },
    }


def refresh_bundle_manifest(bundle: dict[str, Any]) -> dict[str, Any]:
    """Recompute and update ``bundle['manifest']`` for a v2 bundle in place."""
    sections = {key: bundle[key] for key in V2_DATA_SECTIONS if key in bundle}
    exported_at = str(bundle.get("exported_at") or _utc_now_iso())
    bundle["manifest"] = build_manifest(sections, exported_at=exported_at)
    return bundle


def verify_manifest_checksums(bundle: dict[str, Any]) -> list[str]:
    """Verify SHA-256 checksums declared in ``bundle['manifest']['checksums']``."""
    errors: list[str] = []
    manifest = bundle.get("manifest")
    if not isinstance(manifest, dict):
        return ["Missing 'manifest' object in v2 bundle."]
    checksums = manifest.get("checksums")
    if not isinstance(checksums, dict):
        return ["Missing 'manifest.checksums' object in v2 bundle."]

    algorithm = checksums.get("algorithm")
    if algorithm != "sha256":
        errors.append(
            f"Unsupported manifest checksum algorithm {algorithm!r}; expected 'sha256'."
        )
        return errors

    declared_sections = checksums.get("sections")
    if not isinstance(declared_sections, dict):
        errors.append("Missing 'manifest.checksums.sections' mapping.")
        return errors

    present_sections: dict[str, Any] = {}
    for section_name, expected_digest in declared_sections.items():
        if section_name not in bundle:
            errors.append(
                f"Manifest declares checksum for missing section {section_name!r}."
            )
            continue
        present_sections[section_name] = bundle[section_name]
        actual_digest = compute_checksum(bundle[section_name])
        if actual_digest != expected_digest:
            errors.append(
                f"Checksum mismatch for section {section_name!r}: "
                f"expected {expected_digest}, got {actual_digest}."
            )

    expected_bundle = checksums.get("bundle")
    if isinstance(expected_bundle, str):
        ordered = {name: present_sections[name] for name in sorted(present_sections)}
        actual_bundle = compute_checksum(ordered)
        if actual_bundle != expected_bundle:
            errors.append(
                f"Bundle checksum mismatch: expected {expected_bundle}, got {actual_bundle}."
            )
    else:
        errors.append("Missing 'manifest.checksums.bundle' digest.")

    return errors


# ---------------------------------------------------------------------------
# Public Export API
# ---------------------------------------------------------------------------


def export_user_data(
    *,
    user_data_dir: Path | None = None,
    memory_db_path: Path | None = None,
    timing_config_path: Path | None = None,
    records_dir: Path | None = None,
    screen_history_dir: Path | None = None,
    exclusions_path: Path | None = None,
    tutor: Any | None = None,
    redact: bool = True,
) -> dict[str, Any]:
    """Export all persisted Coco backend user and runtime data in v2 format.

    Secrets and API keys are excluded/redacted by default (``redact=True``).
    Credential files (``coco-model-credentials.json``, ``.env``,
    ``pi/mcp-auth.json``, ``pi-connection.json``) and raw binary blobs are
    never exported.
    """
    data_dir = Path(user_data_dir or default_user_data_dir()).expanduser()
    db_path = Path(memory_db_path or default_memory_db_path()).expanduser()
    exported_at = _utc_now_iso()

    # 1. Settings
    raw_settings: dict[str, Any] = {}
    for key, rel_path in _SETTINGS_FILES.items():
        if key == "intervals":
            raw_settings["intervals"] = _export_intervals(data_dir)
            continue
        if key == "timing_intervals":
            timing_path = resolve_timing_config_path(data_dir, timing_config_path)
            parsed = _read_json_file(timing_path)
            if isinstance(parsed, dict):
                raw_settings["timing_intervals"] = parsed
            continue
        parsed = _read_json_file(data_dir / rel_path)
        if parsed is not None:
            raw_settings[key] = parsed

    redacted_count = 0
    if redact:
        settings, count = redact_secrets(raw_settings)
        redacted_count += count
    else:
        settings = raw_settings

    # 2. Conversations
    conversations_raw = _read_json_file(data_dir / "chat-conversations.json")
    conversations = conversations_raw if isinstance(conversations_raw, list) else []

    # 3. Memory
    user_memory = _read_text_file(data_dir / "coco-memory.txt")
    if not user_memory and tutor is not None and getattr(tutor, "user_memory", ""):
        user_memory = str(tutor.user_memory)

    evolved_memory = _read_text_file(
        data_dir / "personalization" / "evolved-memory.md"
    )
    if (
        not evolved_memory
        and tutor is not None
        and getattr(tutor, "evolved_memory", "")
    ):
        evolved_memory = str(tutor.evolved_memory)

    knowledge = _export_knowledge(db_path)
    memory = {
        "user_memory": user_memory,
        "evolved_memory": evolved_memory,
        "knowledge": knowledge,
    }

    # 4. Session & activity records
    session_records = _export_session_records(data_dir, records_dir=records_dir)

    # 5. Personalization data
    personalization, pers_redacted = _export_personalization(data_dir, redact=redact)
    redacted_count += pers_redacted

    # 6. Sensing data
    sensing = _export_sensing(
        data_dir, records_dir=records_dir, exclusions_path=exclusions_path
    )

    # 7. Screen history data
    screen_history = _export_screen_history(
        data_dir, db_path, screen_history_dir=screen_history_dir
    )

    # 8. Additional persisted user/runtime files
    runtime_data, runtime_redacted = _export_runtime_data(data_dir, redact=redact)
    redacted_count += runtime_redacted

    sections: dict[str, Any] = {
        "settings": settings,
        "conversations": conversations,
        "memory": memory,
        "session_records": session_records,
        "personalization": personalization,
        "sensing": sensing,
        "screen_history": screen_history,
        "runtime_data": runtime_data,
    }
    manifest = build_manifest(sections, exported_at=exported_at)

    return {
        "schema_version": SCHEMA_VERSION,
        "format": EXPORT_FORMAT,
        "app": APP_ID,
        "exported_at": exported_at,
        "redacted_secrets": redact,
        "redacted_secrets_count": redacted_count,
        "manifest": manifest,
        **sections,
    }


# ---------------------------------------------------------------------------
# Validation (v1 backwards-compatible + v2 JSON Schema & Checksums)
# ---------------------------------------------------------------------------


def validate_import_bundle(
    bundle: Any,
    *,
    verify_checksums: bool = True,
) -> list[str]:
    """Validate an import bundle (v1 or v2) and return a list of human-readable errors."""
    errors: list[str] = []
    if not isinstance(bundle, dict):
        return ["Backup payload must be a JSON object."]

    app_name = bundle.get("app")
    if app_name != APP_ID:
        errors.append(
            f"Unrecognized backup app identifier {app_name!r}; expected {APP_ID!r}."
        )

    schema_version = bundle.get("schema_version")
    if isinstance(schema_version, bool) or not isinstance(schema_version, int):
        errors.append("Missing or invalid integer 'schema_version'.")
        return errors
    if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        supported = ", ".join(str(v) for v in sorted(SUPPORTED_SCHEMA_VERSIONS))
        errors.append(
            f"Unsupported schema_version {schema_version}. Supported versions: {supported}."
        )
        return errors

    # Shared structural checks for v1 and v2
    settings = bundle.get("settings")
    if settings is not None and not isinstance(settings, dict):
        errors.append("'settings' must be an object when present.")
    elif isinstance(settings, dict):
        for key, value in settings.items():
            if key in _SETTINGS_FILES and value is not None and not isinstance(value, dict):
                errors.append(f"'settings.{key}' must be an object.")

    conversations = bundle.get("conversations")
    if conversations is not None:
        if not isinstance(conversations, list):
            errors.append("'conversations' must be a list when present.")
        else:
            for idx, conv in enumerate(conversations):
                if not isinstance(conv, dict):
                    errors.append(f"conversations[{idx}] must be an object.")
                    continue
                if not isinstance(conv.get("sessionId"), str) or not conv["sessionId"].strip():
                    errors.append(f"conversations[{idx}].sessionId must be a non-empty string.")
                if not isinstance(conv.get("messages"), list):
                    errors.append(f"conversations[{idx}].messages must be a list.")

    memory = bundle.get("memory")
    if memory is not None:
        if not isinstance(memory, dict):
            errors.append("'memory' must be an object when present.")
        else:
            for text_key in ("user_memory", "evolved_memory"):
                val = memory.get(text_key)
                if val is not None and not isinstance(val, str):
                    errors.append(f"'memory.{text_key}' must be a string.")
            knowledge = memory.get("knowledge")
            if knowledge is not None:
                if not isinstance(knowledge, dict):
                    errors.append("'memory.knowledge' must be an object.")
                else:
                    _validate_knowledge(knowledge, errors)

    if schema_version == 2:
        errors.extend(validate_v2_schema(bundle))
        _validate_v2_safe_paths(bundle, errors)
        if verify_checksums and not errors:
            errors.extend(verify_manifest_checksums(bundle))

    return errors


def _validate_v2_safe_paths(bundle: dict[str, Any], errors: list[str]) -> None:
    session_records = bundle.get("session_records")
    if isinstance(session_records, dict):
        for idx, sess in enumerate(session_records.get("sessions") or []):
            if isinstance(sess, dict):
                sdir = sess.get("session_dir")
                if isinstance(sdir, str) and not _is_safe_relative_path(
                    sdir, allow_dot=True
                ):
                    errors.append(
                        f"session_records.sessions[{idx}].session_dir has unsafe path {sdir!r}."
                    )

    personalization = bundle.get("personalization")
    if isinstance(personalization, dict):
        for idx, draft in enumerate(personalization.get("memory_drafts") or []):
            if isinstance(draft, dict):
                did = draft.get("draft_id")
                if isinstance(did, str) and not _is_safe_relative_path(did):
                    errors.append(
                        f"personalization.memory_drafts[{idx}].draft_id has unsafe path {did!r}."
                    )
        for idx, run in enumerate(personalization.get("runs") or []):
            if isinstance(run, dict):
                rid = run.get("run_id")
                if isinstance(rid, str) and not _is_safe_relative_path(rid):
                    errors.append(
                        f"personalization.runs[{idx}].run_id has unsafe path {rid!r}."
                    )
        for rel in (personalization.get("custom_prompts") or {}).keys():
            if not _is_safe_relative_path(str(rel)):
                errors.append(
                    f"personalization.custom_prompts has unsafe path {rel!r}."
                )
        for rel in (personalization.get("extra_files") or {}).keys():
            if not _is_safe_relative_path(str(rel)):
                errors.append(
                    f"personalization.extra_files has unsafe path {rel!r}."
                )

    sensing = bundle.get("sensing")
    if isinstance(sensing, dict):
        for idx, db_entry in enumerate(sensing.get("actions_databases") or []):
            if isinstance(db_entry, dict):
                src = db_entry.get("source")
                if isinstance(src, str) and not _is_safe_relative_path(src):
                    errors.append(
                        f"sensing.actions_databases[{idx}].source has unsafe path {src!r}."
                    )

    screen_history = bundle.get("screen_history")
    if isinstance(screen_history, dict):
        for rel in (screen_history.get("sqlite_tables") or {}).keys():
            if not _is_safe_relative_path(str(rel)):
                errors.append(
                    f"screen_history.sqlite_tables has unsafe path {rel!r}."
                )

    runtime_data = bundle.get("runtime_data")
    if isinstance(runtime_data, dict):
        for rel in (runtime_data.get("workspace_permissions") or {}).keys():
            if not _is_safe_relative_path(str(rel)):
                errors.append(
                    f"runtime_data.workspace_permissions has unsafe filename {rel!r}."
                )
        for rel in (runtime_data.get("command_approvals") or {}).keys():
            if not _is_safe_relative_path(str(rel)):
                errors.append(
                    f"runtime_data.command_approvals has unsafe filename {rel!r}."
                )
        for idx, item in enumerate(runtime_data.get("additional_files") or []):
            if isinstance(item, dict):
                rel = item.get("path")
                if isinstance(rel, str) and not _is_safe_relative_path(rel):
                    errors.append(
                        f"runtime_data.additional_files[{idx}].path has unsafe path {rel!r}."
                    )


def _validate_knowledge(knowledge: dict[str, Any], errors: list[str]) -> None:
    observations = knowledge.get("observations")
    if observations is not None:
        if not isinstance(observations, list):
            errors.append("'memory.knowledge.observations' must be a list.")
        else:
            for idx, obs in enumerate(observations):
                if not isinstance(obs, dict):
                    errors.append(f"observations[{idx}] must be an object.")
                    continue
                if not isinstance(obs.get("id"), str) or not obs["id"].strip():
                    errors.append(f"observations[{idx}].id must be a non-empty string.")
                if not isinstance(obs.get("content"), str):
                    errors.append(f"observations[{idx}].content must be a string.")
                if not isinstance(obs.get("created_at"), (int, float)) or isinstance(
                    obs.get("created_at"), bool
                ):
                    errors.append(f"observations[{idx}].created_at must be a number.")

    propositions = knowledge.get("propositions")
    if propositions is not None:
        if not isinstance(propositions, list):
            errors.append("'memory.knowledge.propositions' must be a list.")
        else:
            for idx, prop in enumerate(propositions):
                if not isinstance(prop, dict):
                    errors.append(f"propositions[{idx}] must be an object.")
                    continue
                if not isinstance(prop.get("text"), str) or not prop["text"].strip():
                    errors.append(f"propositions[{idx}].text must be a non-empty string.")
                if not isinstance(prop.get("reasoning"), str):
                    errors.append(f"propositions[{idx}].reasoning must be a string.")
                obs_ids = prop.get("observation_ids")
                if obs_ids is not None and (
                    not isinstance(obs_ids, list)
                    or not all(isinstance(item, str) for item in obs_ids)
                ):
                    errors.append(
                        f"propositions[{idx}].observation_ids must be a list of strings."
                    )

    updates = knowledge.get("proposition_updates")
    if updates is not None:
        if not isinstance(updates, list):
            errors.append("'memory.knowledge.proposition_updates' must be a list.")
        else:
            for idx, upd in enumerate(updates):
                if not isinstance(upd, dict):
                    errors.append(f"proposition_updates[{idx}] must be an object.")
                    continue
                for field in ("relation", "summary", "reasoning"):
                    if not isinstance(upd.get(field), str):
                        errors.append(
                            f"proposition_updates[{idx}].{field} must be a string."
                        )


# ---------------------------------------------------------------------------
# Importers
# ---------------------------------------------------------------------------


def _merge_preserving_secrets(existing: Any, incoming: Any, *, overwrite: bool) -> Any:
    """Combine *existing* and *incoming* dicts while never overwriting local secrets
    with REDACTED_PLACEHOLDER."""
    if isinstance(incoming, dict) and isinstance(existing, dict):
        result: dict[str, Any] = {} if overwrite else copy.deepcopy(existing)
        for key, value in incoming.items():
            if value == REDACTED_PLACEHOLDER and key in existing:
                result[key] = copy.deepcopy(existing[key])
            elif key in existing and isinstance(existing[key], dict) and isinstance(value, dict):
                result[key] = _merge_preserving_secrets(
                    existing[key], value, overwrite=overwrite
                )
            else:
                result[key] = copy.deepcopy(value)
        return result
    if incoming == REDACTED_PLACEHOLDER and existing is not None:
        return copy.deepcopy(existing)
    return copy.deepcopy(incoming)


def _message_identity(message: dict[str, Any]) -> tuple[Any, ...]:
    if isinstance(message.get("id"), str) and message["id"]:
        return ("id", message["id"])
    if isinstance(message.get("requestId"), str) and message["requestId"]:
        return ("req", message.get("role"), message["requestId"])
    return (
        "content",
        message.get("role"),
        message.get("text"),
        message.get("ts"),
    )


def _merge_conversation_messages(
    existing: list[dict[str, Any]], incoming: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    seen = {_message_identity(msg) for msg in existing if isinstance(msg, dict)}
    merged = list(existing)
    for msg in incoming:
        if not isinstance(msg, dict):
            continue
        ident = _message_identity(msg)
        if ident not in seen:
            seen.add(ident)
            merged.append(msg)
    return merged


def _merge_text_memory(existing: str, incoming: str, strategy: ConflictStrategy) -> tuple[str, str]:
    inc = incoming.strip()
    ext = existing.strip()
    if strategy == "overwrite":
        if inc == ext:
            return existing, "skipped"
        return incoming, "overwritten"
    if not inc:
        return existing, "skipped"
    if not ext:
        return incoming, "added"
    if inc == ext or inc in ext:
        return existing, "skipped"
    return f"{ext}\n\n{inc}\n", "merged"


def _import_knowledge(
    knowledge: dict[str, Any],
    memory_db_path: Path,
    *,
    conflict_strategy: ConflictStrategy,
    dry_run: bool,
) -> dict[str, dict[str, int]]:
    observations = knowledge.get("observations") or []
    propositions = knowledge.get("propositions") or []
    updates = knowledge.get("proposition_updates") or []

    obs_stats = {"added": 0, "skipped": 0}
    prop_stats = {"added": 0, "skipped": 0}
    upd_stats = {"added": 0, "skipped": 0}

    has_incoming = bool(observations or propositions or updates)
    if dry_run:
        if conflict_strategy == "overwrite":
            obs_stats["added"] = len(observations)
            prop_stats["added"] = len(propositions)
            upd_stats["added"] = len(updates)
            return {
                "observations": obs_stats,
                "propositions": prop_stats,
                "proposition_updates": upd_stats,
            }
        existing_obs_ids: set[str] = set()
        existing_props: set[tuple[str, int, str]] = set()
        existing_updates: set[tuple[str, str, str]] = set()
        if memory_db_path.is_file():
            conn = sqlite3.connect(memory_db_path, timeout=30)
            try:
                tables = {
                    row[0]
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                if "observations" in tables:
                    existing_obs_ids = {
                        str(row[0])
                        for row in conn.execute("SELECT id FROM observations").fetchall()
                    }
                if "propositions" in tables:
                    existing_props = {
                        (str(row[0]), int(row[1]), str(row[2]))
                        for row in conn.execute(
                            "SELECT revision_group, version, text FROM propositions"
                        ).fetchall()
                    }
                if "proposition_updates" in tables:
                    existing_updates = {
                        (str(row[0]), str(row[1]), str(row[2]))
                        for row in conn.execute(
                            "SELECT relation, summary, reasoning FROM proposition_updates"
                        ).fetchall()
                    }
            finally:
                conn.close()

        for obs in observations:
            if obs["id"] in existing_obs_ids:
                obs_stats["skipped"] += 1
            else:
                obs_stats["added"] += 1
                existing_obs_ids.add(obs["id"])
        for prop in propositions:
            key = (
                str(prop.get("revision_group") or ""),
                int(prop.get("version") or 1),
                str(prop["text"]),
            )
            if key[0] and key in existing_props:
                prop_stats["skipped"] += 1
            else:
                prop_stats["added"] += 1
                if key[0]:
                    existing_props.add(key)
        for upd in updates:
            key = (
                str(upd["relation"]),
                str(upd["summary"]),
                str(upd["reasoning"]),
            )
            if key in existing_updates:
                upd_stats["skipped"] += 1
            else:
                upd_stats["added"] += 1
                existing_updates.add(key)
        return {
            "observations": obs_stats,
            "propositions": prop_stats,
            "proposition_updates": upd_stats,
        }

    if not has_incoming and conflict_strategy == "merge":
        return {
            "observations": obs_stats,
            "propositions": prop_stats,
            "proposition_updates": upd_stats,
        }

    store = MemoryStore(memory_db_path)
    with store._connect() as conn:
        if conflict_strategy == "overwrite":
            conn.execute("DELETE FROM proposition_update_observation")
            conn.execute("DELETE FROM proposition_update_target")
            conn.execute("DELETE FROM proposition_updates")
            conn.execute("DELETE FROM observation_proposition")
            conn.execute("DELETE FROM propositions")
            conn.execute("DELETE FROM observations")
            conn.execute(
                "DELETE FROM sqlite_sequence WHERE name IN ('propositions', 'proposition_updates')"
            )

        existing_obs = {
            str(row[0])
            for row in conn.execute("SELECT id FROM observations").fetchall()
        }
        for obs in observations:
            obs_id = str(obs["id"])
            if obs_id in existing_obs:
                obs_stats["skipped"] += 1
                continue
            conn.execute(
                """INSERT INTO observations
                   (id, observer_name, content, content_type, observation_type,
                    session_id, scenario, created_at, processed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    obs_id,
                    str(obs.get("observer_name") or "ScreenObserver"),
                    str(obs["content"]),
                    str(obs.get("content_type") or "text"),
                    str(obs.get("observation_type") or "unknown"),
                    obs.get("session_id"),
                    obs.get("scenario"),
                    float(obs["created_at"]),
                    obs.get("processed_at"),
                ),
            )
            existing_obs.add(obs_id)
            obs_stats["added"] += 1

        prop_id_map: dict[int, int] = {}
        existing_prop_map: dict[tuple[str, int, str], int] = {
            (str(row["revision_group"]), int(row["version"]), str(row["text"])): int(
                row["id"]
            )
            for row in conn.execute(
                "SELECT id, revision_group, version, text FROM propositions"
            ).fetchall()
        }

        for prop in propositions:
            rev_group = str(prop.get("revision_group") or str(uuid4()))
            version = int(prop.get("version") or 1)
            text = str(prop["text"])
            dedup_key = (rev_group, version, text)
            exported_id = prop.get("id")

            if dedup_key in existing_prop_map:
                local_id = existing_prop_map[dedup_key]
                prop_stats["skipped"] += 1
            else:
                created_at = float(prop.get("created_at") or 0.0)
                updated_at = float(prop.get("updated_at") or created_at)
                cursor = conn.execute(
                    """INSERT INTO propositions
                       (text, reasoning, confidence, decay, revision_group, version,
                        created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        text,
                        str(prop["reasoning"]),
                        prop.get("confidence"),
                        prop.get("decay"),
                        rev_group,
                        version,
                        created_at,
                        updated_at,
                    ),
                )
                local_id = int(cursor.lastrowid)
                existing_prop_map[dedup_key] = local_id
                prop_stats["added"] += 1

            if isinstance(exported_id, int) and not isinstance(exported_id, bool):
                prop_id_map[exported_id] = local_id

            for obs_id in prop.get("observation_ids") or []:
                if obs_id in existing_obs:
                    conn.execute(
                        """INSERT OR IGNORE INTO observation_proposition
                           (observation_id, proposition_id) VALUES (?, ?)""",
                        (obs_id, local_id),
                    )

        existing_updates = {
            (str(row[0]), str(row[1]), str(row[2]))
            for row in conn.execute(
                "SELECT relation, summary, reasoning FROM proposition_updates"
            ).fetchall()
        }
        for upd in updates:
            relation = str(upd["relation"])
            summary = str(upd["summary"])
            reasoning = str(upd["reasoning"])
            created_at = float(upd.get("created_at") or 0.0)
            upd_key = (relation, summary, reasoning)
            if upd_key in existing_updates:
                upd_stats["skipped"] += 1
                continue

            mapped_targets = [
                prop_id_map[tid]
                for tid in (upd.get("target_proposition_ids") or [])
                if isinstance(tid, int) and tid in prop_id_map
            ]
            cursor = conn.execute(
                """INSERT INTO proposition_updates
                   (relation, summary, reasoning, created_at)
                   VALUES (?, ?, ?, ?)""",
                (relation, summary, reasoning, created_at),
            )
            update_id = int(cursor.lastrowid)
            for target_id in dict.fromkeys(mapped_targets):
                conn.execute(
                    """INSERT OR IGNORE INTO proposition_update_target
                       (update_id, proposition_id) VALUES (?, ?)""",
                    (update_id, target_id),
                )
            for obs_id in upd.get("observation_ids") or []:
                if obs_id in existing_obs:
                    conn.execute(
                        """INSERT OR IGNORE INTO proposition_update_observation
                           (update_id, observation_id) VALUES (?, ?)""",
                        (update_id, obs_id),
                    )
            existing_updates.add(upd_key)
            upd_stats["added"] += 1

    return {
        "observations": obs_stats,
        "propositions": prop_stats,
        "proposition_updates": upd_stats,
    }


def _import_session_records(
    session_records: dict[str, Any],
    user_data_dir: Path,
    *,
    records_dir: Path | None,
    conflict_strategy: ConflictStrategy,
    dry_run: bool,
) -> dict[str, Any]:
    records_root = _discover_records_root(user_data_dir, records_dir)
    sessions_imported = 0
    stream_totals: dict[str, dict[str, int]] = {
        key: {"added": 0, "skipped": 0} for key, _ in _SESSION_JSONL_STREAMS
    }
    id_keys_by_stream: dict[str, tuple[str, ...]] = {
        "observations": ("observation_id",),
        "decisions": ("decision_id",),
        "episodes": ("decision_id",),
        "feedback": (),
        "tutor_calls": (),
        "progress_judgments": (),
    }

    for sess in session_records.get("sessions") or []:
        rel = str(sess.get("session_dir") or ".")
        target_dir = records_root if rel == "." else _safe_join(records_root, rel)
        sessions_imported += 1

        manifest = sess.get("manifest")
        if isinstance(manifest, dict):
            manifest_path = target_dir / "manifest.json"
            existing_manifest = _read_json_file(manifest_path)
            if conflict_strategy == "overwrite" or not isinstance(existing_manifest, dict):
                next_manifest = manifest
            else:
                next_manifest = _merge_preserving_secrets(
                    existing_manifest, manifest, overwrite=False
                )
            if not dry_run and next_manifest != existing_manifest:
                _atomic_write_json(manifest_path, next_manifest)

        for stream_key, filename in _SESSION_JSONL_STREAMS:
            incoming_rows = sess.get(stream_key) or []
            if not incoming_rows and conflict_strategy == "merge":
                continue
            stream_path = target_dir / filename
            if conflict_strategy == "overwrite":
                stream_totals[stream_key]["added"] += len(incoming_rows)
                if not dry_run and (incoming_rows or stream_path.is_file()):
                    _atomic_write_jsonl(stream_path, incoming_rows)
            else:
                existing_rows = _read_jsonl_dicts(stream_path)
                merged, added, skipped = _merge_jsonl_rows(
                    existing_rows,
                    incoming_rows,
                    id_keys=id_keys_by_stream[stream_key],
                )
                stream_totals[stream_key]["added"] += added
                stream_totals[stream_key]["skipped"] += skipped
                if not dry_run and added > 0:
                    _atomic_write_jsonl(stream_path, merged)

    # Activity history
    activity_stats = {"added": 0, "skipped": 0}
    incoming_activity = session_records.get("activity_history") or []
    activity_path = user_data_dir / "activity-history.jsonl"
    if conflict_strategy == "overwrite":
        activity_stats["added"] = len(incoming_activity)
        if not dry_run and (incoming_activity or activity_path.is_file()):
            _atomic_write_jsonl(activity_path, incoming_activity)
    elif incoming_activity:
        existing_activity = _read_jsonl_dicts(activity_path)
        merged_act, added, skipped = _merge_jsonl_rows(
            existing_activity, incoming_activity
        )
        activity_stats["added"] = added
        activity_stats["skipped"] = skipped
        if not dry_run and added > 0:
            _atomic_write_jsonl(activity_path, merged_act)

    return {
        "sessions": sessions_imported,
        **stream_totals,
        "activity_history": activity_stats,
    }


def _import_personalization(
    personalization: dict[str, Any],
    user_data_dir: Path,
    *,
    conflict_strategy: ConflictStrategy,
    dry_run: bool,
) -> dict[str, Any]:
    pers_dir = user_data_dir / "personalization"
    stats: dict[str, Any] = {
        "signals": {"added": 0, "skipped": 0},
        "revised_labels": {"added": 0, "skipped": 0},
        "retrospective_trace": {"added": 0, "skipped": 0},
        "checkpoints_applied": 0,
        "memory_drafts_applied": 0,
        "runs_applied": 0,
        "custom_prompts_applied": 0,
        "extra_files_applied": 0,
    }

    jsonl_specs: tuple[tuple[str, str, tuple[str, ...]], ...] = (
        ("signals", "signals.jsonl", ("signal_id",)),
        ("revised_labels", "revised_labels.jsonl", ("moment_id",)),
        ("retrospective_trace", "retrospective_trace.jsonl", ()),
    )
    for key, filename, id_keys in jsonl_specs:
        incoming_rows = personalization.get(key) or []
        target = pers_dir / filename
        if conflict_strategy == "overwrite":
            stats[key]["added"] = len(incoming_rows)
            if not dry_run and (incoming_rows or target.is_file()):
                _atomic_write_jsonl(target, incoming_rows)
        elif incoming_rows:
            existing_rows = _read_jsonl_dicts(target)
            merged, added, skipped = _merge_jsonl_rows(
                existing_rows, incoming_rows, id_keys=id_keys
            )
            stats[key]["added"] = added
            stats[key]["skipped"] = skipped
            if not dry_run and added > 0:
                _atomic_write_jsonl(target, merged)

    for fname, payload in (personalization.get("checkpoints") or {}).items():
        if not isinstance(payload, dict):
            continue
        target = _safe_join(pers_dir, str(fname))
        existing = _read_json_file(target)
        next_val = _merge_preserving_secrets(
            existing, payload, overwrite=(conflict_strategy == "overwrite")
        )
        if existing != next_val:
            stats["checkpoints_applied"] += 1
            if not dry_run:
                _atomic_write_json(target, next_val)

    drafts_root = pers_dir / "memory_drafts"
    for draft_entry in personalization.get("memory_drafts") or []:
        draft_id = str(draft_entry["draft_id"])
        draft_dir = _safe_join(drafts_root, draft_id)
        changed = False
        if isinstance(draft_entry.get("draft"), dict):
            json_path = draft_dir / "memory_draft.json"
            existing = _read_json_file(json_path)
            if conflict_strategy == "overwrite" or existing is None:
                if existing != draft_entry["draft"]:
                    changed = True
                    if not dry_run:
                        _atomic_write_json(json_path, draft_entry["draft"])
        if isinstance(draft_entry.get("markdown"), str):
            md_path = draft_dir / "memory_draft.md"
            existing_md = _read_text_file(md_path) if md_path.is_file() else None
            if conflict_strategy == "overwrite" or existing_md is None:
                if existing_md != draft_entry["markdown"]:
                    changed = True
                    if not dry_run:
                        _atomic_write_text(md_path, draft_entry["markdown"])
        if changed:
            stats["memory_drafts_applied"] += 1

    runs_root = pers_dir / "runs"
    for run_entry in personalization.get("runs") or []:
        run_id = str(run_entry["run_id"])
        run_dir = _safe_join(runs_root, run_id)
        changed = False
        moments = run_entry.get("labeled_moments") or []
        if moments:
            moments_path = run_dir / "labeled_moments.jsonl"
            if conflict_strategy == "overwrite":
                changed = True
                if not dry_run:
                    _atomic_write_jsonl(moments_path, moments)
            else:
                existing_m = _read_jsonl_dicts(moments_path)
                merged_m, added, _ = _merge_jsonl_rows(
                    existing_m, moments, id_keys=("moment_id",)
                )
                if added > 0:
                    changed = True
                    if not dry_run:
                        _atomic_write_jsonl(moments_path, merged_m)
        for state_key, fname in (
            ("resume_state", "resume_state.json"),
            ("memory_state", "memory_state.json"),
        ):
            val = run_entry.get(state_key)
            if isinstance(val, dict):
                p = run_dir / fname
                existing = _read_json_file(p)
                if conflict_strategy == "overwrite" or existing is None:
                    if existing != val:
                        changed = True
                        if not dry_run:
                            _atomic_write_json(p, val)
        for extra_name, extra_val in (run_entry.get("extra_files") or {}).items():
            p = _safe_join(run_dir, str(extra_name))
            if isinstance(extra_val, str):
                existing = _read_text_file(p) if p.is_file() else None
                if (conflict_strategy == "overwrite" or existing is None) and existing != extra_val:
                    changed = True
                    if not dry_run:
                        _atomic_write_text(p, extra_val)
            else:
                existing = _read_json_file(p)
                if (conflict_strategy == "overwrite" or existing is None) and existing != extra_val:
                    changed = True
                    if not dry_run:
                        _atomic_write_json(p, extra_val)
        if changed:
            stats["runs_applied"] += 1

    prompts_root = user_data_dir / "custom_prompts"
    for rel_path, content in (personalization.get("custom_prompts") or {}).items():
        if not isinstance(content, str):
            continue
        target = _safe_join(prompts_root, str(rel_path))
        existing = _read_text_file(target) if target.is_file() else None
        if conflict_strategy == "overwrite" or existing is None:
            if existing != content:
                stats["custom_prompts_applied"] += 1
                if not dry_run:
                    _atomic_write_text(target, content)

    for rel_path, value in (personalization.get("extra_files") or {}).items():
        target = _safe_join(pers_dir, str(rel_path))
        if isinstance(value, str):
            existing = _read_text_file(target) if target.is_file() else None
            if (conflict_strategy == "overwrite" or existing is None) and existing != value:
                stats["extra_files_applied"] += 1
                if not dry_run:
                    _atomic_write_text(target, value)
        elif target.suffix.lower() == ".jsonl" and isinstance(value, list):
            if conflict_strategy == "overwrite":
                stats["extra_files_applied"] += 1
                if not dry_run:
                    _atomic_write_jsonl(target, value)
            else:
                existing_rows = _read_jsonl_file(target)
                merged, added, _ = _merge_jsonl_rows(existing_rows, value)
                if added > 0:
                    stats["extra_files_applied"] += 1
                    if not dry_run:
                        _atomic_write_jsonl(target, merged)
        else:
            existing = _read_json_file(target)
            next_val = _merge_preserving_secrets(
                existing, value, overwrite=(conflict_strategy == "overwrite")
            )
            if existing != next_val:
                stats["extra_files_applied"] += 1
                if not dry_run:
                    _atomic_write_json(target, next_val)

    return stats


def _import_sensing(
    sensing: dict[str, Any],
    user_data_dir: Path,
    *,
    records_dir: Path | None,
    exclusions_path: Path | None,
    conflict_strategy: ConflictStrategy,
    dry_run: bool,
) -> dict[str, Any]:
    excl_applied = False
    incoming_excl = sensing.get("exclusions")
    if isinstance(incoming_excl, dict):
        excl_file = resolve_exclusions_path(user_data_dir, exclusions_path)
        existing_excl = _read_json_file(excl_file)
        if conflict_strategy == "overwrite" or not isinstance(existing_excl, dict):
            next_excl = {
                "excluded_apps": _normalize_str_list(incoming_excl.get("excluded_apps")),
                "excluded_bundle_ids": _normalize_str_list(
                    incoming_excl.get("excluded_bundle_ids")
                ),
                "excluded_window_titles": _normalize_str_list(
                    incoming_excl.get("excluded_window_titles")
                ),
            }
        else:
            next_excl = {
                key: _normalize_str_list(
                    list(existing_excl.get(key) or [])
                    + list(incoming_excl.get(key) or [])
                )
                for key in (
                    "excluded_apps",
                    "excluded_bundle_ids",
                    "excluded_window_titles",
                )
            }
        has_any_excl = any(next_excl.values())
        if existing_excl != next_excl and (has_any_excl or existing_excl is not None):
            excl_applied = True
            if not dry_run:
                _atomic_write_json(excl_file, next_excl)

    obs_added = 0
    obs_skipped = 0
    dbs_imported = 0
    for db_entry in sensing.get("actions_databases") or []:
        source = str(db_entry["source"])
        incoming_obs = db_entry.get("observations") or []
        if records_dir is not None and source.startswith("coco-records/"):
            rel_under_records = source.removeprefix("coco-records/")
            target_db = _safe_join(Path(records_dir).expanduser(), rel_under_records)
        else:
            target_db = _safe_join(user_data_dir, source)

        dbs_imported += 1
        if dry_run:
            if conflict_strategy == "overwrite" or not target_db.is_file():
                obs_added += len(incoming_obs)
            else:
                existing_sigs = _existing_actions_obs_sigs(target_db)
                for row in incoming_obs:
                    sig = _actions_obs_sig(row)
                    if sig in existing_sigs:
                        obs_skipped += 1
                    else:
                        obs_added += 1
                        existing_sigs.add(sig)
            continue

        target_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(target_db, timeout=30)
        try:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    observer_name TEXT NOT NULL,
                    content TEXT NOT NULL,
                    content_type TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
                )"""
            )
            if conflict_strategy == "overwrite":
                conn.execute("DELETE FROM observations")
            existing_sigs = _existing_actions_obs_sigs_conn(conn)
            for row in incoming_obs:
                sig = _actions_obs_sig(row)
                if sig in existing_sigs:
                    obs_skipped += 1
                    continue
                conn.execute(
                    """INSERT INTO observations
                       (observer_name, content, content_type, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        str(row.get("observer_name") or "Screen"),
                        str(row.get("content") or ""),
                        str(row.get("content_type") or "input_text"),
                        str(row.get("created_at") or _utc_now_iso()),
                        str(row.get("updated_at") or row.get("created_at") or _utc_now_iso()),
                    ),
                )
                existing_sigs.add(sig)
                obs_added += 1
            conn.commit()
        finally:
            conn.close()

    return {
        "exclusions_applied": excl_applied,
        "actions_databases": dbs_imported,
        "actions_observations": {"added": obs_added, "skipped": obs_skipped},
    }


def _actions_obs_sig(row: dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        str(row.get("observer_name") or ""),
        str(row.get("content") or ""),
        str(row.get("content_type") or ""),
        str(row.get("created_at") or ""),
    )


def _existing_actions_obs_sigs_conn(conn: sqlite3.Connection) -> set[tuple[str, str, str, str]]:
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    if "observations" not in tables:
        return set()
    return {
        (str(r[0]), str(r[1]), str(r[2]), str(r[3]))
        for r in conn.execute(
            "SELECT observer_name, content, content_type, created_at FROM observations"
        ).fetchall()
    }


def _existing_actions_obs_sigs(db_path: Path) -> set[tuple[str, str, str, str]]:
    conn = sqlite3.connect(db_path, timeout=30)
    try:
        return _existing_actions_obs_sigs_conn(conn)
    except sqlite3.DatabaseError:
        return set()
    finally:
        conn.close()


def _import_screen_history(
    screen_history: dict[str, Any],
    user_data_dir: Path,
    memory_db_path: Path,
    *,
    screen_history_dir: Path | None,
    conflict_strategy: ConflictStrategy,
    dry_run: bool,
) -> dict[str, Any]:
    sh_dir = resolve_screen_history_dir(
        user_data_dir, memory_db_path, screen_history_dir
    )
    stats = {
        "metadata_files_applied": 0,
        "frames": {"added": 0, "skipped": 0},
        "seen": {"added": 0, "skipped": 0},
        "handled": {"added": 0, "skipped": 0},
    }

    json_files: tuple[tuple[str, str], ...] = (
        ("index_metadata", "index.json"),
        ("display_tags", "display-tags.json"),
        ("worker_status", "worker-status.json"),
    )
    for key, fname in json_files:
        val = screen_history.get(key)
        if not isinstance(val, dict) or (key == "display_tags" and not val and conflict_strategy == "merge"):
            continue
        target = sh_dir / fname
        existing = _read_json_file(target)
        next_val = _merge_preserving_secrets(
            existing, val, overwrite=(conflict_strategy == "overwrite")
        )
        if existing != next_val:
            stats["metadata_files_applied"] += 1
            if not dry_run:
                _atomic_write_json(target, next_val)

    text_files: tuple[tuple[str, str], ...] = (
        ("standalone_index", "standalone-index.txt"),
        ("streamembed_config", "streamembed.toml"),
    )
    for key, fname in text_files:
        val = screen_history.get(key)
        if not isinstance(val, str):
            continue
        target = sh_dir / fname
        existing = _read_text_file(target) if target.is_file() else None
        if (conflict_strategy == "overwrite" or existing is None) and existing != val:
            stats["metadata_files_applied"] += 1
            if not dry_run:
                _atomic_write_text(target, val)

    for key, fname in (
        ("frames", "frames.jsonl"),
        ("seen", "seen.jsonl"),
        ("handled", "handled.jsonl"),
    ):
        incoming_rows = screen_history.get(key) or []
        target = sh_dir / fname
        if conflict_strategy == "overwrite":
            stats[key]["added"] = len(incoming_rows)
            if not dry_run and (incoming_rows or target.is_file()):
                _atomic_write_jsonl(target, incoming_rows)
        elif incoming_rows:
            existing_rows = _read_jsonl_file(target)
            merged, added, skipped = _merge_jsonl_rows(existing_rows, incoming_rows)
            stats[key]["added"] = added
            stats[key]["skipped"] = skipped
            if not dry_run and added > 0:
                _atomic_write_jsonl(target, merged)

    return stats


def _import_runtime_data(
    runtime_data: dict[str, Any],
    user_data_dir: Path,
    *,
    conflict_strategy: ConflictStrategy,
    dry_run: bool,
) -> dict[str, Any]:
    stats = {
        "token_usage_requests": {"added": 0, "skipped": 0},
        "workspace_permissions_applied": 0,
        "command_approvals_applied": 0,
        "additional_files_applied": 0,
    }

    # 1. token-usage.json
    incoming_usage = runtime_data.get("token_usage")
    if isinstance(incoming_usage, dict):
        usage_path = user_data_dir / "token-usage.json"
        incoming_reqs = [
            r for r in (incoming_usage.get("requests") or []) if isinstance(r, dict)
        ]
        if conflict_strategy == "overwrite":
            stats["token_usage_requests"]["added"] = len(incoming_reqs)
            if not dry_run:
                _atomic_write_json(usage_path, incoming_usage)
        else:
            existing_usage = _read_json_file(usage_path)
            existing_reqs = (
                [
                    r
                    for r in (existing_usage.get("requests") or [])
                    if isinstance(r, dict)
                ]
                if isinstance(existing_usage, dict)
                else []
            )
            merged_reqs, added, skipped = _merge_jsonl_rows(
                existing_reqs, incoming_reqs, id_keys=("requestId",)
            )
            stats["token_usage_requests"]["added"] = added
            stats["token_usage_requests"]["skipped"] = skipped
            if not dry_run and (added > 0 or existing_usage is None):
                tracking_since = (
                    existing_usage.get("trackingSince")
                    if isinstance(existing_usage, dict) and existing_usage.get("trackingSince")
                    else incoming_usage.get("trackingSince") or _utc_now_iso()
                )
                _atomic_write_json(
                    usage_path,
                    {"requests": merged_reqs, "trackingSince": tracking_since},
                )

    # 2. workspace-permissions & command-approvals
    for section_key, dir_name, stat_key in (
        ("workspace_permissions", "workspace-permissions", "workspace_permissions_applied"),
        ("command_approvals", "command-approvals", "command_approvals_applied"),
    ):
        root = user_data_dir / dir_name
        for fname, rules in (runtime_data.get(section_key) or {}).items():
            if not isinstance(rules, list):
                continue
            target = _safe_join(root, str(fname))
            if conflict_strategy == "overwrite":
                stats[stat_key] += 1
                if not dry_run:
                    _atomic_write_json(target, rules)
            else:
                existing = _read_json_file(target)
                existing_list = existing if isinstance(existing, list) else []
                merged, added, _ = _merge_jsonl_rows(
                    existing_list, rules, id_keys=("id",)
                )
                if added > 0 or (existing is None and rules):
                    stats[stat_key] += 1
                    if not dry_run:
                        _atomic_write_json(target, merged)

    # 3. additional_files
    for entry in runtime_data.get("additional_files") or []:
        rel_path = str(entry["path"])
        target = _safe_join(user_data_dir, rel_path)
        if _is_excluded_credential_file(target):
            continue
        ctype = entry.get("content_type")
        content = entry.get("content")
        if ctype == "json":
            existing = _read_json_file(target)
            next_val = _merge_preserving_secrets(
                existing, content, overwrite=(conflict_strategy == "overwrite")
            )
            if existing != next_val:
                stats["additional_files_applied"] += 1
                if not dry_run:
                    _atomic_write_json(target, next_val)
        elif ctype == "jsonl" and isinstance(content, list):
            if conflict_strategy == "overwrite":
                stats["additional_files_applied"] += 1
                if not dry_run:
                    _atomic_write_jsonl(target, content)
            else:
                existing_rows = _read_jsonl_file(target)
                merged, added, _ = _merge_jsonl_rows(existing_rows, content)
                if added > 0:
                    stats["additional_files_applied"] += 1
                    if not dry_run:
                        _atomic_write_jsonl(target, merged)
        elif ctype == "text" and isinstance(content, str):
            existing = _read_text_file(target) if target.is_file() else None
            if (conflict_strategy == "overwrite" or existing is None) and existing != content:
                stats["additional_files_applied"] += 1
                if not dry_run:
                    _atomic_write_text(target, content)

    return stats


# ---------------------------------------------------------------------------
# Public Import API
# ---------------------------------------------------------------------------


def import_user_data(
    bundle: Any,
    *,
    user_data_dir: Path | None = None,
    memory_db_path: Path | None = None,
    timing_config_path: Path | None = None,
    records_dir: Path | None = None,
    screen_history_dir: Path | None = None,
    exclusions_path: Path | None = None,
    conflict_strategy: ConflictStrategy = "merge",
    dry_run: bool = False,
    tutor: Any | None = None,
) -> dict[str, Any]:
    """Validate and import a Coco data export bundle (schema v1 or v2).

    Raises ``BundleValidationError`` if the bundle is invalid, uses an
    unsupported schema version, contains unsafe paths, or fails SHA-256
    manifest checksum verification. No files or database rows are modified on
    validation failure or when ``dry_run=True``.
    """
    if conflict_strategy not in ("merge", "overwrite"):
        raise BundleValidationError(
            [f"Invalid conflict_strategy {conflict_strategy!r}; expected 'merge' or 'overwrite'."]
        )

    errors = validate_import_bundle(bundle)
    if errors:
        raise BundleValidationError(errors)

    data_dir = Path(user_data_dir or default_user_data_dir()).expanduser()
    db_path = Path(memory_db_path or default_memory_db_path()).expanduser()
    warnings: list[str] = []

    if bundle.get("redacted_secrets"):
        redacted_count = int(bundle.get("redacted_secrets_count") or 0)
        if redacted_count > 0:
            warnings.append(
                f"Backup contains {redacted_count} redacted secret(s); existing local credentials are preserved."
            )

    # 1. Settings & interval configurations
    settings_applied: list[str] = []
    settings_skipped: list[str] = []
    incoming_settings = bundle.get("settings") or {}
    for key, rel_path in _SETTINGS_FILES.items():
        if key not in incoming_settings or incoming_settings[key] is None:
            continue
        target_path = (
            resolve_timing_config_path(data_dir, timing_config_path)
            if key == "timing_intervals"
            else data_dir / rel_path
        )
        existing_val = _read_json_file(target_path)
        next_val = _merge_preserving_secrets(
            existing_val,
            incoming_settings[key],
            overwrite=(conflict_strategy == "overwrite"),
        )
        if existing_val == next_val:
            settings_skipped.append(key)
        else:
            settings_applied.append(key)
            if not dry_run:
                _atomic_write_json(target_path, next_val)

    # 2. Conversations
    conv_stats = {"added": 0, "merged": 0, "skipped": 0, "overwritten": 0}
    incoming_convs = bundle.get("conversations")
    if isinstance(incoming_convs, list):
        conv_path = data_dir / "chat-conversations.json"
        existing_convs_raw = _read_json_file(conv_path)
        existing_convs: list[dict[str, Any]] = (
            [c for c in existing_convs_raw if isinstance(c, dict)]
            if isinstance(existing_convs_raw, list)
            else []
        )
        if conflict_strategy == "overwrite":
            conv_stats["overwritten"] = len(incoming_convs)
            if not dry_run:
                _atomic_write_json(conv_path, incoming_convs)
        else:
            by_id: dict[str, dict[str, Any]] = {
                str(c["sessionId"]): copy.deepcopy(c)
                for c in existing_convs
                if isinstance(c.get("sessionId"), str)
            }
            for conv in incoming_convs:
                sid = str(conv["sessionId"])
                if sid not in by_id:
                    by_id[sid] = copy.deepcopy(conv)
                    conv_stats["added"] += 1
                else:
                    existing = by_id[sid]
                    merged_messages = _merge_conversation_messages(
                        existing.get("messages") or [],
                        conv.get("messages") or [],
                    )
                    if len(merged_messages) == len(existing.get("messages") or []):
                        conv_stats["skipped"] += 1
                    else:
                        existing["messages"] = merged_messages
                        existing["updatedAt"] = max(
                            int(existing.get("updatedAt") or 0),
                            int(conv.get("updatedAt") or 0),
                        )
                        conv_stats["merged"] += 1
            if not dry_run and (conv_stats["added"] > 0 or conv_stats["merged"] > 0):
                ordered = sorted(
                    by_id.values(),
                    key=lambda item: float(item.get("updatedAt") or 0),
                    reverse=True,
                )
                _atomic_write_json(conv_path, ordered)

    # 3. Text memory & SQLite knowledge
    incoming_memory = bundle.get("memory") or {}
    user_mem_path = data_dir / "coco-memory.txt"
    evolved_mem_path = data_dir / "personalization" / "evolved-memory.md"

    user_mem_status = "skipped"
    if isinstance(incoming_memory.get("user_memory"), str):
        existing_user_mem = _read_text_file(user_mem_path)
        next_user_mem, user_mem_status = _merge_text_memory(
            existing_user_mem, incoming_memory["user_memory"], conflict_strategy
        )
        if not dry_run and user_mem_status != "skipped":
            _atomic_write_text(user_mem_path, next_user_mem)
            if tutor is not None and hasattr(tutor, "set_memory"):
                tutor.set_memory(next_user_mem)

    evolved_mem_status = "skipped"
    if isinstance(incoming_memory.get("evolved_memory"), str):
        existing_evolved_mem = _read_text_file(evolved_mem_path)
        next_evolved_mem, evolved_mem_status = _merge_text_memory(
            existing_evolved_mem, incoming_memory["evolved_memory"], conflict_strategy
        )
        if not dry_run and evolved_mem_status != "skipped":
            _atomic_write_text(evolved_mem_path, next_evolved_mem)
            if tutor is not None and hasattr(tutor, "set_evolved_memory"):
                tutor.set_evolved_memory(next_evolved_mem)

    knowledge_stats = _import_knowledge(
        incoming_memory.get("knowledge") or {},
        db_path,
        conflict_strategy=conflict_strategy,
        dry_run=dry_run,
    )

    summary: dict[str, Any] = {
        "settings": {
            "applied": settings_applied,
            "skipped": settings_skipped,
        },
        "conversations": conv_stats,
        "memory": {
            "user_memory": user_mem_status,
            "evolved_memory": evolved_mem_status,
            **knowledge_stats,
        },
    }

    # 4-8. v2 sections (imported when present in the bundle)
    if isinstance(bundle.get("session_records"), dict):
        summary["session_records"] = _import_session_records(
            bundle["session_records"],
            data_dir,
            records_dir=records_dir,
            conflict_strategy=conflict_strategy,
            dry_run=dry_run,
        )

    if isinstance(bundle.get("personalization"), dict):
        summary["personalization"] = _import_personalization(
            bundle["personalization"],
            data_dir,
            conflict_strategy=conflict_strategy,
            dry_run=dry_run,
        )

    if isinstance(bundle.get("sensing"), dict):
        summary["sensing"] = _import_sensing(
            bundle["sensing"],
            data_dir,
            records_dir=records_dir,
            exclusions_path=exclusions_path,
            conflict_strategy=conflict_strategy,
            dry_run=dry_run,
        )

    if isinstance(bundle.get("screen_history"), dict):
        summary["screen_history"] = _import_screen_history(
            bundle["screen_history"],
            data_dir,
            db_path,
            screen_history_dir=screen_history_dir,
            conflict_strategy=conflict_strategy,
            dry_run=dry_run,
        )

    if isinstance(bundle.get("runtime_data"), dict):
        summary["runtime_data"] = _import_runtime_data(
            bundle["runtime_data"],
            data_dir,
            conflict_strategy=conflict_strategy,
            dry_run=dry_run,
        )

    result: dict[str, Any] = {
        "valid": True,
        "dry_run": dry_run,
        "schema_version": bundle["schema_version"],
        "exported_at": bundle.get("exported_at"),
        "conflict_strategy": conflict_strategy,
        "summary": summary,
        "warnings": warnings,
    }
    if isinstance(bundle.get("format"), str):
        result["format"] = bundle["format"]
    return result


__all__ = [
    "APP_ID",
    "BundleValidationError",
    "ConflictStrategy",
    "EXPORT_FORMAT",
    "REDACTED_PLACEHOLDER",
    "SCHEMA_VERSION",
    "SUPPORTED_SCHEMA_VERSIONS",
    "V2_DATA_SECTIONS",
    "build_manifest",
    "compute_checksum",
    "default_user_data_dir",
    "export_user_data",
    "get_export_schema",
    "import_user_data",
    "redact_secrets",
    "refresh_bundle_manifest",
    "resolve_exclusions_path",
    "resolve_screen_history_dir",
    "resolve_timing_config_path",
    "validate_import_bundle",
    "verify_manifest_checksums",
]
