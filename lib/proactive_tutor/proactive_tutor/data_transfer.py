"""Structured, versioned user data export and import for Coco.

Covers:
1. Settings, preferences, and interval configurations (excluding credential files
   and redacting any secret-like keys/values by default).
2. Conversation history (``chat-conversations.json``) and memory/knowledge data
   (``coco-memory.txt``, ``personalization/evolved-memory.md``, and the SQLite
   ``MemoryStore`` database).

Imports validate the bundle schema version and structure before mutating any
files or database rows, and support safe ``merge`` (deduplicate by ID) as well
as explicit ``overwrite`` conflict handling.
"""

from __future__ import annotations

import copy
import json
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

SCHEMA_VERSION = 1
SUPPORTED_SCHEMA_VERSIONS = frozenset({1})
APP_ID = "coco"
REDACTED_PLACEHOLDER = "[REDACTED]"

ConflictStrategy = Literal["merge", "overwrite"]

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
# Credential files (coco-model-credentials.json, .env, pi/mcp-auth.json) are
# intentionally excluded and never exported or overwritten.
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

_DEFAULT_INTERVALS: dict[str, int | float] = {
    "observer_interval_seconds": 60,
    "struggle_detection_seconds": 120,
    "personalization_evening_hour": 18,
    "missed_observation_interval": 20,
}


class BundleValidationError(ValueError):
    """Raised when an import bundle fails schema or structure validation."""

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
    2. ``COCO_TIMING_CONFIG_PATH`` environment variable (used by sensing_server
       and desktop main process).
    3. ``<user_data_dir>/timing-intervals-settings.json`` (desktop default) if it
       exists, otherwise ``<user_data_dir>/timing-intervals.json`` (sensing
       default) if it exists, falling back to the desktop filename.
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


def _is_secret_key(key: str) -> bool:
    normalized = key.strip().lower()
    if normalized in _NON_SECRET_KEYS or normalized.endswith("_tokens"):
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


def export_user_data(
    *,
    user_data_dir: Path | None = None,
    memory_db_path: Path | None = None,
    timing_config_path: Path | None = None,
    tutor: Any | None = None,
    redact: bool = True,
) -> dict[str, Any]:
    """Export Coco user settings, intervals, conversations, and memory/knowledge.

    Secrets and API keys are excluded/redacted by default (``redact=True``).
    Credential files (``coco-model-credentials.json``, ``.env``, ``pi/mcp-auth.json``)
    are never exported.
    """
    data_dir = Path(user_data_dir or default_user_data_dir()).expanduser()
    db_path = Path(memory_db_path or default_memory_db_path()).expanduser()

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
        settings, redacted_count = redact_secrets(raw_settings)
    else:
        settings = raw_settings

    conversations_raw = _read_json_file(data_dir / "chat-conversations.json")
    conversations = conversations_raw if isinstance(conversations_raw, list) else []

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

    return {
        "schema_version": SCHEMA_VERSION,
        "app": APP_ID,
        "exported_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "redacted_secrets": redact,
        "redacted_secrets_count": redacted_count,
        "settings": settings,
        "conversations": conversations,
        "memory": {
            "user_memory": user_memory,
            "evolved_memory": evolved_memory,
            "knowledge": knowledge,
        },
    }


def validate_import_bundle(bundle: Any) -> list[str]:
    """Validate an import bundle and return a list of human-readable errors."""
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
    elif schema_version not in SUPPORTED_SCHEMA_VERSIONS:
        supported = ", ".join(str(v) for v in sorted(SUPPORTED_SCHEMA_VERSIONS))
        errors.append(
            f"Unsupported schema_version {schema_version}. Supported versions: {supported}."
        )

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

    return errors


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

        # Map exported proposition id -> local SQLite proposition id so links
        # remain referentially intact even when merging into an existing DB.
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


def import_user_data(
    bundle: Any,
    *,
    user_data_dir: Path | None = None,
    memory_db_path: Path | None = None,
    timing_config_path: Path | None = None,
    conflict_strategy: ConflictStrategy = "merge",
    dry_run: bool = False,
    tutor: Any | None = None,
) -> dict[str, Any]:
    """Validate and import a Coco data export bundle.

    Raises ``BundleValidationError`` if the bundle is invalid or uses an
    unsupported schema version. No files or database rows are modified on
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

    return {
        "valid": True,
        "dry_run": dry_run,
        "schema_version": bundle["schema_version"],
        "exported_at": bundle.get("exported_at"),
        "conflict_strategy": conflict_strategy,
        "summary": {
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
        },
        "warnings": warnings,
    }
