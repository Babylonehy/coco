"""Tests for structured, versioned user data export and import."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from memory.models import ObservationInput, PropositionDraft
from memory.store import MemoryStore
from proactive_tutor import tutor_server
from proactive_tutor.data_transfer import (
    APP_ID,
    REDACTED_PLACEHOLDER,
    SCHEMA_VERSION,
    BundleValidationError,
    export_user_data,
    import_user_data,
    redact_secrets,
)


def _seed_workspace(root: Path, db_path: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "coco-profile.json").write_text(
        json.dumps(
            {
                "onboardingComplete": True,
                "userName": "Ada",
                "tutorScenario": "everyday_support",
                "hideAvatar": False,
            }
        ),
        encoding="utf-8",
    )
    (root / "coco-model-config.json").write_text(
        json.dumps(
            {
                "version": 1,
                "sensing": {
                    "id": "sense-1",
                    "label": "Gemini",
                    "provider": "gemini",
                    "model": "gemini/gemini-2.5-flash",
                },
                "tutors": [
                    {
                        "id": "tutor-1",
                        "label": "Claude",
                        "provider": "anthropic",
                        "model": "anthropic/claude-sonnet-4-5",
                    }
                ],
                "defaultTutorId": "tutor-1",
            }
        ),
        encoding="utf-8",
    )
    # Credential files must NEVER be exported.
    (root / "coco-model-credentials.json").write_text(
        json.dumps({"tutor:anthropic": "sk-ant-super-secret-value-123456"}),
        encoding="utf-8",
    )
    (root / ".env").write_text(
        "OPENAI_API_KEY=sk-openai-super-secret-1234567890\n",
        encoding="utf-8",
    )
    (root / "wake-word.json").write_text(json.dumps({"enabled": True}), encoding="utf-8")
    (root / "screen-history-settings.json").write_text(
        json.dumps({"enabled": False}), encoding="utf-8"
    )
    (root / "coco-intervals.json").write_text(
        json.dumps(
            {
                "observer_interval_seconds": 45,
                "struggle_detection_seconds": 90,
                "personalization_evening_hour": 20,
                "missed_observation_interval": 15,
            }
        ),
        encoding="utf-8",
    )
    (root / "pi").mkdir(parents=True, exist_ok=True)
    (root / "pi" / "mcp.json").write_text(
        json.dumps(
            {
                "servers": {
                    "github": {
                        "url": "https://api.example.com/mcp",
                        "headers": {
                            "Authorization": "Bearer ghp_1234567890abcdefghij123456",
                            "X-Custom": "safe-header",
                        },
                        "env": {
                            "API_KEY": "sk-proj-secret1234567890",
                            "MODE": "readonly",
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    (root / "pi" / "mcp-auth.json").write_text(
        json.dumps({"github": {"access_token": "secret-oauth-token"}}),
        encoding="utf-8",
    )
    (root / "chat-conversations.json").write_text(
        json.dumps(
            [
                {
                    "sessionId": "sess-1",
                    "title": "Python debugging",
                    "problem": "Fix async deadlock",
                    "createdAt": 1700000000,
                    "updatedAt": 1700000100,
                    "messages": [
                        {
                            "id": "m-1",
                            "role": "user",
                            "text": "Why does my asyncio lock hang?",
                            "ts": 1700000010,
                            "tutorMetrics": {"total_tokens": 120},
                        },
                        {
                            "id": "m-2",
                            "role": "tutor",
                            "text": "Check for re-entrant lock acquisition.",
                            "ts": 1700000020,
                        },
                    ],
                }
            ]
        ),
        encoding="utf-8",
    )
    (root / "coco-memory.txt").write_text(
        "Prefers concise explanations with code examples.", encoding="utf-8"
    )
    (root / "personalization").mkdir(parents=True, exist_ok=True)
    (root / "personalization" / "evolved-memory.md").write_text(
        "- Usually works in Python and TypeScript.", encoding="utf-8"
    )

    store = MemoryStore(db_path)
    store.add_observation(
        ObservationInput(
            id="obs-1",
            content="User debugging asyncio lock in VS Code",
            created_at=1700000001.0,
            observation_type="screen",
            session_id="sess-1",
            scenario="everyday_support",
        )
    )
    prop_id = store.insert_proposition(
        PropositionDraft(
            text="User frequently writes Python asyncio services",
            reasoning="Observed debugging asyncio lock",
            confidence=8,
            decay=7,
        ),
        ["obs-1"],
        revision_group="rev-asyncio",
        version=1,
    )
    store.insert_update(
        target_ids=[prop_id],
        relation="reinforce",
        summary="Confirmed Python asyncio focus",
        reasoning="Repeated asyncio debugging session",
        observation_ids=["obs-1"],
    )


def test_export_schema_and_secret_redaction(tmp_path: Path) -> None:
    user_dir = tmp_path / "user_data"
    db_path = tmp_path / "memory" / "memory.db"
    _seed_workspace(user_dir, db_path)

    bundle = export_user_data(user_data_dir=user_dir, memory_db_path=db_path)

    assert bundle["schema_version"] == SCHEMA_VERSION
    assert bundle["app"] == APP_ID
    assert isinstance(bundle["exported_at"], str) and bundle["exported_at"].endswith("Z")
    assert bundle["redacted_secrets"] is True
    assert bundle["redacted_secrets_count"] >= 2

    # Ensure no raw secrets leaked anywhere in the serialized bundle.
    serialized = json.dumps(bundle)
    assert "sk-ant-super-secret-value-123456" not in serialized
    assert "sk-openai-super-secret-1234567890" not in serialized
    assert "ghp_1234567890abcdefghij123456" not in serialized
    assert "sk-proj-secret1234567890" not in serialized
    assert "secret-oauth-token" not in serialized

    # Safe settings & intervals are preserved intact.
    assert bundle["settings"]["profile"]["userName"] == "Ada"
    assert bundle["settings"]["intervals"]["observer_interval_seconds"] == 45
    assert bundle["settings"]["intervals"]["struggle_detection_seconds"] == 90
    mcp_server = bundle["settings"]["mcp_config"]["servers"]["github"]
    assert mcp_server["headers"]["Authorization"] == REDACTED_PLACEHOLDER
    assert mcp_server["headers"]["X-Custom"] == "safe-header"
    assert mcp_server["env"]["API_KEY"] == REDACTED_PLACEHOLDER
    assert mcp_server["env"]["MODE"] == "readonly"

    # Token usage numbers in conversation metrics are not mistakenly redacted.
    assert bundle["conversations"][0]["messages"][0]["tutorMetrics"]["total_tokens"] == 120

    # Memory & knowledge data are exported.
    assert "concise explanations" in bundle["memory"]["user_memory"]
    assert "TypeScript" in bundle["memory"]["evolved_memory"]
    knowledge = bundle["memory"]["knowledge"]
    assert len(knowledge["observations"]) == 1
    assert len(knowledge["propositions"]) == 1
    assert knowledge["propositions"][0]["observation_ids"] == ["obs-1"]
    assert len(knowledge["proposition_updates"]) == 1


def test_redact_secrets_preserves_token_counts() -> None:
    payload = {
        "total_tokens": 500,
        "api_key": "my-secret",
        "nested": {"raw": "AIzaSyD-1234567890abcdef1234567890"},
    }
    sanitized, count = redact_secrets(payload)
    assert count == 2
    assert sanitized["total_tokens"] == 500
    assert sanitized["api_key"] == REDACTED_PLACEHOLDER
    assert sanitized["nested"]["raw"] == REDACTED_PLACEHOLDER


def test_round_trip_export_to_fresh_workspace_preserves_fidelity(tmp_path: Path) -> None:
    src_dir = tmp_path / "src_data"
    src_db = tmp_path / "src_memory" / "memory.db"
    _seed_workspace(src_dir, src_db)

    bundle = export_user_data(user_data_dir=src_dir, memory_db_path=src_db)

    dst_dir = tmp_path / "dst_data"
    dst_db = tmp_path / "dst_memory" / "memory.db"
    result = import_user_data(
        bundle, user_data_dir=dst_dir, memory_db_path=dst_db, conflict_strategy="merge"
    )

    assert result["valid"] is True
    assert result["dry_run"] is False
    assert result["summary"]["conversations"]["added"] == 1
    assert result["summary"]["memory"]["user_memory"] == "added"
    assert result["summary"]["memory"]["evolved_memory"] == "added"
    assert result["summary"]["memory"]["observations"]["added"] == 1
    assert result["summary"]["memory"]["propositions"]["added"] == 1
    assert result["summary"]["memory"]["proposition_updates"]["added"] == 1

    # Verify settings & intervals persisted.
    assert json.loads((dst_dir / "coco-profile.json").read_text())["userName"] == "Ada"
    assert (
        json.loads((dst_dir / "coco-intervals.json").read_text())[
            "observer_interval_seconds"
        ]
        == 45
    )

    # Verify FTS search works on imported SQLite memory store.
    dst_store = MemoryStore(dst_db)
    hits = dst_store.search("asyncio", limit=5)
    assert len(hits) == 1
    assert "asyncio" in hits[0].proposition.text
    assert len(hits[0].observations) == 1
    assert hits[0].observations[0].id == "obs-1"
    assert len(hits[0].updates) == 1
    assert hits[0].updates[0].relation == "reinforce"


def test_import_preserves_existing_local_secrets_over_redacted_placeholders(
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "src"
    src_db = tmp_path / "src.db"
    _seed_workspace(src_dir, src_db)
    bundle = export_user_data(user_data_dir=src_dir, memory_db_path=src_db)

    # Destination already has a real local MCP API key.
    dst_dir = tmp_path / "dst"
    (dst_dir / "pi").mkdir(parents=True)
    (dst_dir / "pi" / "mcp.json").write_text(
        json.dumps(
            {
                "servers": {
                    "github": {
                        "url": "https://api.example.com/mcp",
                        "headers": {"Authorization": "Bearer local-real-token-999"},
                        "env": {"API_KEY": "local-real-key", "MODE": "readwrite"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    import_user_data(
        bundle,
        user_data_dir=dst_dir,
        memory_db_path=tmp_path / "dst.db",
        conflict_strategy="merge",
    )

    merged_mcp = json.loads((dst_dir / "pi" / "mcp.json").read_text())
    github = merged_mcp["servers"]["github"]
    assert github["headers"]["Authorization"] == "Bearer local-real-token-999"
    assert github["env"]["API_KEY"] == "local-real-key"
    assert github["env"]["MODE"] == "readonly"


def test_conflict_handling_merge_deduplicates_and_overwrite_replaces(
    tmp_path: Path,
) -> None:
    src_dir = tmp_path / "src"
    src_db = tmp_path / "src.db"
    _seed_workspace(src_dir, src_db)
    bundle = export_user_data(user_data_dir=src_dir, memory_db_path=src_db)

    # Seed destination with both overlapping (sess-1, obs-1) and unique (sess-local, obs-local) data.
    dst_dir = tmp_path / "dst"
    dst_db = tmp_path / "dst.db"
    _seed_workspace(dst_dir, dst_db)
    existing_convs = json.loads((dst_dir / "chat-conversations.json").read_text())
    existing_convs.append(
        {
            "sessionId": "sess-local",
            "title": "Local only",
            "problem": "Local task",
            "createdAt": 1700000500,
            "updatedAt": 1700000600,
            "messages": [{"id": "m-local", "role": "user", "text": "Keep me"}],
        }
    )
    (dst_dir / "chat-conversations.json").write_text(
        json.dumps(existing_convs), encoding="utf-8"
    )
    MemoryStore(dst_db).add_observation(
        ObservationInput(id="obs-local", content="Local observation", created_at=1700000700.0)
    )

    # Add a new message to sess-1 in the incoming bundle to test turn merging.
    bundle["conversations"][0]["messages"].append(
        {"id": "m-3", "role": "user", "text": "Thanks, that fixed it!"}
    )

    merge_res = import_user_data(
        bundle, user_data_dir=dst_dir, memory_db_path=dst_db, conflict_strategy="merge"
    )
    assert merge_res["summary"]["conversations"]["merged"] == 1
    assert merge_res["summary"]["memory"]["observations"]["skipped"] == 1
    assert merge_res["summary"]["memory"]["propositions"]["skipped"] == 1
    assert merge_res["summary"]["memory"]["proposition_updates"]["skipped"] == 1

    # Both local and merged conversations remain intact.
    after_merge_convs = json.loads((dst_dir / "chat-conversations.json").read_text())
    by_id = {c["sessionId"]: c for c in after_merge_convs}
    assert set(by_id.keys()) == {"sess-1", "sess-local"}
    assert len(by_id["sess-1"]["messages"]) == 3
    assert len(MemoryStore(dst_db).observations_by_id(["obs-1", "obs-local"])) == 2

    # Now test explicit overwrite: replaces conversations and knowledge cleanly.
    overwrite_res = import_user_data(
        bundle,
        user_data_dir=dst_dir,
        memory_db_path=dst_db,
        conflict_strategy="overwrite",
    )
    assert overwrite_res["summary"]["conversations"]["overwritten"] == 1
    after_overwrite_convs = json.loads((dst_dir / "chat-conversations.json").read_text())
    assert [c["sessionId"] for c in after_overwrite_convs] == ["sess-1"]
    assert [
        o.id for o in MemoryStore(dst_db).observations_by_id(["obs-1", "obs-local"])
    ] == ["obs-1"]


def test_invalid_and_corrupt_bundles_rejected_without_mutating_state(
    tmp_path: Path,
) -> None:
    dst_dir = tmp_path / "dst"
    dst_db = tmp_path / "dst.db"
    _seed_workspace(dst_dir, dst_db)
    before_profile = (dst_dir / "coco-profile.json").read_text()

    invalid_cases = [
        "not-an-object",
        {"app": "other", "schema_version": 1},
        {"app": "coco", "schema_version": 999},
        {"app": "coco", "schema_version": "1"},
        {"app": "coco", "schema_version": 1, "conversations": "bad"},
        {
            "app": "coco",
            "schema_version": 1,
            "conversations": [{"sessionId": "", "messages": []}],
        },
        {
            "app": "coco",
            "schema_version": 1,
            "memory": {"knowledge": {"observations": [{"id": "o1"}]}},
        },
    ]

    for bad_bundle in invalid_cases:
        with pytest.raises(BundleValidationError):
            import_user_data(
                bad_bundle, user_data_dir=dst_dir, memory_db_path=dst_db
            )

    # State must remain completely untouched.
    assert (dst_dir / "coco-profile.json").read_text() == before_profile


def test_fastapi_export_and_import_endpoints(monkeypatch, tmp_path: Path) -> None:
    src_dir = tmp_path / "api_src"
    src_db = tmp_path / "api_src.db"
    _seed_workspace(src_dir, src_db)

    monkeypatch.setattr(tutor_server, "tutor", None)
    monkeypatch.setattr(tutor_server, "default_user_data_dir", lambda: src_dir)
    monkeypatch.setattr(tutor_server, "default_memory_db_path", lambda: src_db)

    with TestClient(tutor_server.app) as client:
        export_resp = client.get("/data/export")
        assert export_resp.status_code == 200
        bundle = export_resp.json()
        assert bundle["schema_version"] == SCHEMA_VERSION

        # Point server at a fresh destination workspace.
        dst_dir = tmp_path / "api_dst"
        dst_db = tmp_path / "api_dst.db"
        monkeypatch.setattr(tutor_server, "default_user_data_dir", lambda: dst_dir)
        monkeypatch.setattr(tutor_server, "default_memory_db_path", lambda: dst_db)

        # Dry-run validates and previews without creating files or DB.
        dry_resp = client.post(
            "/data/import",
            json={"bundle": bundle, "conflict_strategy": "merge", "dry_run": True},
        )
        assert dry_resp.status_code == 200
        dry_data = dry_resp.json()
        assert dry_data["dry_run"] is True
        assert dry_data["summary"]["conversations"]["added"] == 1
        assert not dst_db.exists()
        assert not (dst_dir / "coco-profile.json").exists()

        # Real import writes cleanly.
        import_resp = client.post(
            "/data/import",
            json={"bundle": bundle, "conflict_strategy": "merge", "dry_run": False},
        )
        assert import_resp.status_code == 200
        assert import_resp.json()["valid"] is True
        assert dst_db.exists()
        assert (dst_dir / "coco-profile.json").exists()

        # Invalid schema version returns HTTP 400 with structured detail.
        bad_resp = client.post(
            "/data/import",
            json={
                "bundle": {"app": "coco", "schema_version": 99},
                "conflict_strategy": "merge",
            },
        )
        assert bad_resp.status_code == 400
        assert "Unsupported schema_version" in bad_resp.json()["detail"]["message"]


def test_timing_intervals_round_trip_desktop_and_env_path(
    monkeypatch, tmp_path: Path
) -> None:
    # 1. Desktop default filename (<user_data_dir>/timing-intervals-settings.json)
    #    coexists with legacy coco-intervals.json without breaking backward compat.
    monkeypatch.delenv("COCO_TIMING_CONFIG_PATH", raising=False)
    src_dir = tmp_path / "src_desktop"
    src_db = tmp_path / "src_desktop.db"
    _seed_workspace(src_dir, src_db)
    desktop_timing = {
        "capture_frame_interval_ms": 350,
        "observer_interval_seconds": 90.0,
        "event_debounce_ms": 1500,
    }
    (src_dir / "timing-intervals-settings.json").write_text(
        json.dumps(desktop_timing), encoding="utf-8"
    )

    bundle = export_user_data(user_data_dir=src_dir, memory_db_path=src_db)
    assert bundle["settings"]["timing_intervals"] == desktop_timing
    assert bundle["settings"]["intervals"]["observer_interval_seconds"] == 45

    dst_dir = tmp_path / "dst_desktop"
    dst_db = tmp_path / "dst_desktop.db"
    result = import_user_data(
        bundle, user_data_dir=dst_dir, memory_db_path=dst_db, conflict_strategy="merge"
    )
    assert "timing_intervals" in result["summary"]["settings"]["applied"]
    assert "intervals" in result["summary"]["settings"]["applied"]
    assert json.loads((dst_dir / "timing-intervals-settings.json").read_text()) == desktop_timing

    # 2. COCO_TIMING_CONFIG_PATH override (as used by sensing_server / desktop).
    custom_src_timing = tmp_path / "custom" / "timing-intervals.json"
    custom_src_timing.parent.mkdir(parents=True, exist_ok=True)
    custom_payload = {
        "capture_frame_interval_ms": 500,
        "inactivity_timeout_seconds": 120.0,
    }
    custom_src_timing.write_text(json.dumps(custom_payload), encoding="utf-8")
    monkeypatch.setenv("COCO_TIMING_CONFIG_PATH", str(custom_src_timing))

    env_bundle = export_user_data(user_data_dir=src_dir, memory_db_path=src_db)
    assert env_bundle["settings"]["timing_intervals"] == custom_payload

    custom_dst_timing = tmp_path / "custom_dst" / "timing-intervals.json"
    monkeypatch.setenv("COCO_TIMING_CONFIG_PATH", str(custom_dst_timing))
    env_result = import_user_data(
        env_bundle,
        user_data_dir=dst_dir,
        memory_db_path=dst_db,
        conflict_strategy="overwrite",
    )
    assert "timing_intervals" in env_result["summary"]["settings"]["applied"]
    assert json.loads(custom_dst_timing.read_text()) == custom_payload


def test_invalid_timing_intervals_setting_rejected(tmp_path: Path) -> None:
    with pytest.raises(BundleValidationError):
        import_user_data(
            {
                "app": "coco",
                "schema_version": 1,
                "settings": {"timing_intervals": ["not", "a", "dict"]},
            },
            user_data_dir=tmp_path / "dst",
            memory_db_path=tmp_path / "dst.db",
        )

