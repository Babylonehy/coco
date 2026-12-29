"""Formal JSON Schema (Draft 2020-12) for Coco backend data export v2."""

from __future__ import annotations

import copy
from typing import Any

SCHEMA_VERSION = 2
EXPORT_FORMAT_V2 = "coco.backend-export.v2"
SUPPORTED_SCHEMA_VERSIONS = frozenset({1, 2})
APP_ID = "coco"

_ISO_UTC_PATTERN = (
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)
_SHA256_PATTERN = r"^[0-9a-f]{64}$"

EXPORT_SCHEMA_V2: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://coco.local/schemas/backend-export.v2.schema.json",
    "title": "Coco Backend Data Export Bundle (v2)",
    "description": (
        "Standardized, versioned export format covering all persisted Coco "
        "backend user and runtime data with integrity manifest and SHA-256 checksums."
    ),
    "type": "object",
    "required": [
        "schema_version",
        "format",
        "app",
        "exported_at",
        "manifest",
        "settings",
        "conversations",
        "memory",
        "session_records",
        "personalization",
        "sensing",
        "screen_history",
        "runtime_data",
    ],
    "additionalProperties": True,
    "properties": {
        "schema_version": {
            "type": "integer",
            "const": 2,
        },
        "format": {
            "type": "string",
            "const": EXPORT_FORMAT_V2,
        },
        "app": {
            "type": "string",
            "const": APP_ID,
        },
        "exported_at": {
            "type": "string",
            "pattern": _ISO_UTC_PATTERN,
        },
        "redacted_secrets": {
            "type": "boolean",
        },
        "redacted_secrets_count": {
            "type": "integer",
            "minimum": 0,
        },
        "manifest": {
            "type": "object",
            "required": [
                "schema_version",
                "format",
                "exported_at",
                "sections",
                "counts",
                "checksums",
            ],
            "additionalProperties": True,
            "properties": {
                "schema_version": {"type": "integer", "const": 2},
                "format": {"type": "string", "const": EXPORT_FORMAT_V2},
                "exported_at": {"type": "string", "pattern": _ISO_UTC_PATTERN},
                "sections": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "uniqueItems": True,
                },
                "counts": {
                    "type": "object",
                    "additionalProperties": {
                        "type": "object",
                        "additionalProperties": {
                            "type": ["integer", "boolean"],
                        },
                    },
                },
                "checksums": {
                    "type": "object",
                    "required": ["algorithm", "sections", "bundle"],
                    "additionalProperties": False,
                    "properties": {
                        "algorithm": {"type": "string", "const": "sha256"},
                        "sections": {
                            "type": "object",
                            "additionalProperties": {
                                "type": "string",
                                "pattern": _SHA256_PATTERN,
                            },
                        },
                        "bundle": {
                            "type": "string",
                            "pattern": _SHA256_PATTERN,
                        },
                    },
                },
            },
        },
        "settings": {
            "type": "object",
            "additionalProperties": True,
        },
        "conversations": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["sessionId", "messages"],
                "additionalProperties": True,
                "properties": {
                    "sessionId": {"type": "string", "minLength": 1},
                    "messages": {"type": "array"},
                },
            },
        },
        "memory": {
            "type": "object",
            "required": ["user_memory", "evolved_memory", "knowledge"],
            "additionalProperties": True,
            "properties": {
                "user_memory": {"type": "string"},
                "evolved_memory": {"type": "string"},
                "knowledge": {
                    "type": "object",
                    "required": [
                        "observations",
                        "propositions",
                        "proposition_updates",
                    ],
                    "additionalProperties": True,
                    "properties": {
                        "observations": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["id", "content", "created_at"],
                                "additionalProperties": True,
                                "properties": {
                                    "id": {"type": "string", "minLength": 1},
                                    "content": {"type": "string"},
                                    "created_at": {"type": "number"},
                                },
                            },
                        },
                        "propositions": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["text", "reasoning"],
                                "additionalProperties": True,
                                "properties": {
                                    "text": {"type": "string", "minLength": 1},
                                    "reasoning": {"type": "string"},
                                    "observation_ids": {
                                        "type": "array",
                                        "items": {"type": "string"},
                                    },
                                },
                            },
                        },
                        "proposition_updates": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["relation", "summary", "reasoning"],
                                "additionalProperties": True,
                                "properties": {
                                    "relation": {"type": "string"},
                                    "summary": {"type": "string"},
                                    "reasoning": {"type": "string"},
                                },
                            },
                        },
                    },
                },
            },
        },
        "session_records": {
            "type": "object",
            "required": ["sessions", "activity_history"],
            "additionalProperties": True,
            "properties": {
                "sessions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": [
                            "session_dir",
                            "observations",
                            "feedback",
                            "tutor_calls",
                            "decisions",
                            "episodes",
                            "progress_judgments",
                            "observer_screenshots",
                        ],
                        "additionalProperties": True,
                        "properties": {
                            "session_dir": {"type": "string", "minLength": 1},
                            "manifest": {"type": ["object", "null"]},
                            "observations": {
                                "type": "array",
                                "items": {"type": "object"},
                            },
                            "feedback": {
                                "type": "array",
                                "items": {"type": "object"},
                            },
                            "tutor_calls": {
                                "type": "array",
                                "items": {"type": "object"},
                            },
                            "decisions": {
                                "type": "array",
                                "items": {"type": "object"},
                            },
                            "episodes": {
                                "type": "array",
                                "items": {"type": "object"},
                            },
                            "progress_judgments": {
                                "type": "array",
                                "items": {"type": "object"},
                            },
                            "observer_screenshots": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "required": [
                                        "filename",
                                        "relative_path",
                                        "size_bytes",
                                    ],
                                    "additionalProperties": True,
                                    "properties": {
                                        "filename": {"type": "string", "minLength": 1},
                                        "relative_path": {
                                            "type": "string",
                                            "minLength": 1,
                                        },
                                        "observation_id": {"type": ["string", "null"]},
                                        "size_bytes": {"type": "integer", "minimum": 0},
                                        "modified_at": {"type": ["string", "null"]},
                                        "sha256": {
                                            "type": ["string", "null"],
                                            "pattern": _SHA256_PATTERN,
                                        },
                                        "mime_type": {"type": ["string", "null"]},
                                    },
                                },
                            },
                        },
                    },
                },
                "activity_history": {
                    "type": "array",
                    "items": {"type": "object"},
                },
            },
        },
        "personalization": {
            "type": "object",
            "required": [
                "signals",
                "revised_labels",
                "retrospective_trace",
                "checkpoints",
                "memory_drafts",
                "runs",
                "custom_prompts",
                "extra_files",
            ],
            "additionalProperties": True,
            "properties": {
                "signals": {"type": "array", "items": {"type": "object"}},
                "revised_labels": {"type": "array", "items": {"type": "object"}},
                "retrospective_trace": {"type": "array", "items": {"type": "object"}},
                "checkpoints": {
                    "type": "object",
                    "additionalProperties": {"type": "object"},
                },
                "memory_drafts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["draft_id"],
                        "additionalProperties": True,
                        "properties": {
                            "draft_id": {"type": "string", "minLength": 1},
                            "draft": {"type": ["object", "null"]},
                            "markdown": {"type": ["string", "null"]},
                        },
                    },
                },
                "runs": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["run_id"],
                        "additionalProperties": True,
                        "properties": {
                            "run_id": {"type": "string", "minLength": 1},
                            "labeled_moments": {
                                "type": "array",
                                "items": {"type": "object"},
                            },
                            "resume_state": {"type": ["object", "null"]},
                            "memory_state": {"type": ["object", "null"]},
                            "extra_files": {"type": "object"},
                        },
                    },
                },
                "custom_prompts": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                },
                "extra_files": {
                    "type": "object",
                    "additionalProperties": True,
                },
            },
        },
        "sensing": {
            "type": "object",
            "required": ["exclusions", "actions_databases"],
            "additionalProperties": True,
            "properties": {
                "exclusions": {
                    "type": "object",
                    "required": [
                        "excluded_apps",
                        "excluded_bundle_ids",
                        "excluded_window_titles",
                    ],
                    "additionalProperties": True,
                    "properties": {
                        "excluded_apps": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "excluded_bundle_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                        "excluded_window_titles": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                },
                "actions_databases": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["source", "observations"],
                        "additionalProperties": True,
                        "properties": {
                            "source": {"type": "string", "minLength": 1},
                            "observations": {
                                "type": "array",
                                "items": {"type": "object"},
                            },
                            "extra_tables": {
                                "type": "object",
                                "additionalProperties": {
                                    "type": "array",
                                    "items": {"type": "object"},
                                },
                            },
                        },
                    },
                },
            },
        },
        "screen_history": {
            "type": "object",
            "required": [
                "index_metadata",
                "display_tags",
                "worker_status",
                "standalone_index",
                "streamembed_config",
                "frames",
                "seen",
                "handled",
                "captures_summary",
                "vectors_metadata",
                "sqlite_tables",
            ],
            "additionalProperties": True,
            "properties": {
                "index_metadata": {"type": ["object", "null"]},
                "display_tags": {"type": "object"},
                "worker_status": {"type": ["object", "null"]},
                "standalone_index": {"type": ["string", "null"]},
                "streamembed_config": {"type": ["string", "null"]},
                "frames": {"type": "array", "items": {"type": "object"}},
                "seen": {"type": "array"},
                "handled": {"type": "array"},
                "captures_summary": {
                    "type": "object",
                    "required": ["count", "total_size_bytes", "files"],
                    "additionalProperties": True,
                    "properties": {
                        "count": {"type": "integer", "minimum": 0},
                        "total_size_bytes": {"type": "integer", "minimum": 0},
                        "files": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["relative_path", "size_bytes"],
                                "additionalProperties": True,
                                "properties": {
                                    "relative_path": {
                                        "type": "string",
                                        "minLength": 1,
                                    },
                                    "size_bytes": {"type": "integer", "minimum": 0},
                                    "modified_at": {"type": ["string", "null"]},
                                    "mime_type": {"type": ["string", "null"]},
                                },
                            },
                        },
                    },
                },
                "vectors_metadata": {
                    "type": "object",
                    "required": ["exists", "size_bytes"],
                    "additionalProperties": True,
                    "properties": {
                        "exists": {"type": "boolean"},
                        "size_bytes": {"type": "integer", "minimum": 0},
                        "modified_at": {"type": ["string", "null"]},
                    },
                },
                "sqlite_tables": {
                    "type": "object",
                    "additionalProperties": {
                        "type": "object",
                        "additionalProperties": {
                            "type": "array",
                            "items": {"type": "object"},
                        },
                    },
                },
            },
        },
        "runtime_data": {
            "type": "object",
            "required": [
                "token_usage",
                "workspace_permissions",
                "command_approvals",
                "additional_files",
            ],
            "additionalProperties": True,
            "properties": {
                "token_usage": {"type": ["object", "null"]},
                "workspace_permissions": {
                    "type": "object",
                    "additionalProperties": {
                        "type": "array",
                        "items": {"type": "object"},
                    },
                },
                "command_approvals": {
                    "type": "object",
                    "additionalProperties": {
                        "type": "array",
                        "items": {"type": "object"},
                    },
                },
                "additional_files": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["path", "content_type", "content"],
                        "additionalProperties": True,
                        "properties": {
                            "path": {"type": "string", "minLength": 1},
                            "content_type": {
                                "type": "string",
                                "enum": ["json", "jsonl", "text"],
                            },
                            "content": {},
                            "size_bytes": {"type": "integer", "minimum": 0},
                            "modified_at": {"type": ["string", "null"]},
                        },
                    },
                },
            },
        },
    },
}


def get_export_schema() -> dict[str, Any]:
    """Return a deep copy of the formal JSON Schema for Coco v2 exports."""
    return copy.deepcopy(EXPORT_SCHEMA_V2)


def validate_v2_schema(bundle: Any) -> list[str]:
    """Validate *bundle* against EXPORT_SCHEMA_V2 and return human-readable errors."""
    if not isinstance(bundle, dict):
        return ["Backup payload must be a JSON object."]

    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        return _fallback_validate_v2(bundle)

    validator = Draft202012Validator(EXPORT_SCHEMA_V2)
    errors: list[str] = []
    for err in sorted(validator.iter_errors(bundle), key=lambda e: list(e.path)):
        location = ".".join(str(part) for part in err.path)
        prefix = f"Schema validation error at '{location}'" if location else "Schema validation error"
        errors.append(f"{prefix}: {err.message}")
    return errors


def _fallback_validate_v2(bundle: dict[str, Any]) -> list[str]:
    """Minimal structural fallback if jsonschema is not installed."""
    errors: list[str] = []
    for key in EXPORT_SCHEMA_V2["required"]:
        if key not in bundle:
            errors.append(f"Schema validation error: missing required property '{key}'.")
    if bundle.get("format") != EXPORT_FORMAT_V2:
        errors.append(
            f"Schema validation error at 'format': expected {EXPORT_FORMAT_V2!r}."
        )
    return errors
