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
    EXPORT_FORMAT,
    REDACTED_PLACEHOLDER,
    SCHEMA_VERSION,
    V2_DATA_SECTIONS,
    BundleValidationError,
    export_user_data,
    get_export_schema,
    import_user_data,
    redact_secrets,
    refresh_bundle_manifest,
    validate_import_bundle,
    verify_manifest_checksums,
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
    refresh_bundle_manifest(bundle)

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


def _seed_full_v2_workspace(root: Path, db_path: Path) -> None:
    """Seed all v1 + v2 backend data stores in *root* and *db_path*."""
    import sqlite3

    _seed_workspace(root, db_path)

    # 1. Session & activity records (coco-records/session_* + activity-history.jsonl)
    sess_dir = root / "coco-records" / "session_20261228_100000"
    sess_dir.mkdir(parents=True, exist_ok=True)
    (sess_dir / "manifest.json").write_text(
        json.dumps({"sessions": {"sess-1": {"scenario": "everyday_support"}}}),
        encoding="utf-8",
    )
    (sess_dir / "observations.jsonl").write_text(
        json.dumps(
            {
                "observation_id": "rec-obs-1",
                "session_id": "sess-1",
                "ts": 1700000010.0,
                "type": "screen",
                "observer_output": "User editing Python tests",
                "screenshot_paths": ["/tmp/ephemeral.png"],
                "retained_screenshots": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (sess_dir / "feedback.jsonl").write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "ts": 1700000015.0,
                        "session_id": "sess-1",
                        "kind": "thumbs_up",
                        "surface": "bubble",
                        "observation_id": "rec-obs-1",
                    }
                ),
                json.dumps(
                    {
                        "ts": 1700000025.0,
                        "session_id": "sess-1",
                        "kind": "dismiss",
                        "surface": "bubble",
                        "observation_id": "rec-obs-2",
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (sess_dir / "tutor_calls.jsonl").write_text(
        json.dumps(
            {
                "session_id": "sess-1",
                "ts": 1700000020.0,
                "trigger": "user_prompt",
                "scenario": "everyday_support",
                "model": "claude-sonnet-4-5",
                "tutor_input": "Explain pytest fixtures",
                "tutor_output": "Fixtures provide reusable setup.",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (sess_dir / "decisions.jsonl").write_text(
        json.dumps(
            {
                "decision_id": "dec-1",
                "session_id": "sess-1",
                "ts": 1700000012.0,
                "scenario": "everyday_support",
                "should_intervene": True,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    (sess_dir / "episodes.jsonl").write_text(
        json.dumps(
            {
                "decision_id": "dec-1",
                "session_id": "sess-1",
                "ts": 1700000013.0,
                "trigger_reason": "struggle",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    shot_dir = sess_dir / "observer_screenshots"
    shot_dir.mkdir(parents=True, exist_ok=True)
    # Write a fake binary PNG file to verify metadata-only export (no raw binary data).
    (shot_dir / "rec-obs-1_0.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKE_PNG_BINARY_BYTES")

    (root / "activity-history.jsonl").write_text(
        json.dumps(
            {
                "ts": 1700000010,
                "status": "progress",
                "observation_id": "rec-obs-1",
                "summary": "Writing pytest suite",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    # 2. Personalization data (beyond evolved-memory.md) + custom_prompts
    pers_dir = root / "personalization"
    pers_dir.mkdir(parents=True, exist_ok=True)
    (pers_dir / "signals.jsonl").write_text(
        json.dumps({"signal_id": "sig-1", "kind": "thumbs_up", "ts": 1700000015.0}) + "\n",
        encoding="utf-8",
    )
    (pers_dir / "revised_labels.jsonl").write_text(
        json.dumps({"moment_id": "mom-1", "label": "helpful"}) + "\n",
        encoding="utf-8",
    )
    (pers_dir / "retrospective_trace.jsonl").write_text(
        json.dumps({"step": 1, "note": "retrospective ok"}) + "\n",
        encoding="utf-8",
    )
    (pers_dir / "signals_checkpoint.json").write_text(
        json.dumps({"signal_count": 1, "observation_count": 1}),
        encoding="utf-8",
    )
    draft_dir = pers_dir / "memory_drafts" / "draft-1"
    draft_dir.mkdir(parents=True, exist_ok=True)
    (draft_dir / "memory_draft.json").write_text(
        json.dumps({"draft_id": "draft-1", "summary": "Prefers pytest"}),
        encoding="utf-8",
    )
    (draft_dir / "memory_draft.md").write_text(
        "## How to support\n- Prefer pytest examples\n",
        encoding="utf-8",
    )
    run_dir = pers_dir / "runs" / "run-1"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "labeled_moments.jsonl").write_text(
        json.dumps({"moment_id": "mom-1", "score": 0.9}) + "\n",
        encoding="utf-8",
    )
    (run_dir / "memory_state.json").write_text(
        json.dumps({"bullets": [{"id": "b1", "content": "Likes terse answers"}]}),
        encoding="utf-8",
    )
    (pers_dir / "custom-notes.json").write_text(
        json.dumps({"theme": "minimal", "api_key": "sk-proj-pers-secret-999999"}),
        encoding="utf-8",
    )
    prompts_dir = root / "custom_prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    (prompts_dir / "observer.txt").write_text(
        "Custom observer prompt instructions.", encoding="utf-8"
    )

    # 3. Sensing data (app-exclusions.json + gum/streamer actions.db)
    (root / "app-exclusions.json").write_text(
        json.dumps(
            {
                "excluded_apps": ["1Password", "Signal"],
                "excluded_bundle_ids": ["com.agilebits.onepassword7"],
                "excluded_window_titles": ["Private Browsing"],
            }
        ),
        encoding="utf-8",
    )
    actions_db = sess_dir / "actions.db"
    conn = sqlite3.connect(actions_db)
    try:
        conn.execute(
            """CREATE TABLE observations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                observer_name TEXT NOT NULL,
                content TEXT NOT NULL,
                content_type TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
            )"""
        )
        conn.execute(
            """INSERT INTO observations
               (observer_name, content, content_type, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?)""",
            (
                "Screen",
                "key_press('pytest')",
                "input_text",
                "2026-12-28T10:00:00Z",
                "2026-12-28T10:00:00Z",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    # 4. Screen history data (StreamEmbed metadata + captures + vectors.f16 + sqlite)
    sh_dir = root / "screen-history"
    sh_dir.mkdir(parents=True, exist_ok=True)
    (sh_dir / "index.json").write_text(
        json.dumps({"encoder": "streamembed-2b", "dim": 2048}),
        encoding="utf-8",
    )
    (sh_dir / "display-tags.json").write_text(
        json.dumps({"monitor-1": "1"}),
        encoding="utf-8",
    )
    (sh_dir / "worker-status.json").write_text(
        json.dumps({"state": "ready", "updated_at": 1700000100.0, "stats": {"frames": 1}}),
        encoding="utf-8",
    )
    (sh_dir / "standalone-index.txt").write_text("/opt/streamembed/index", encoding="utf-8")
    (sh_dir / "streamembed.toml").write_text("retention_days = 14\n", encoding="utf-8")
    (sh_dir / "frames.jsonl").write_text(
        json.dumps({"ts": 1700000050.0, "path": "captures/1700000050_1.jpg"}) + "\n",
        encoding="utf-8",
    )
    (sh_dir / "seen.jsonl").write_text(json.dumps([0, 1700000055.0]) + "\n", encoding="utf-8")
    (sh_dir / "handled.jsonl").write_text(json.dumps("img_001.png") + "\n", encoding="utf-8")
    (sh_dir / "captures").mkdir(parents=True, exist_ok=True)
    (sh_dir / "captures" / "1700000050_1.jpg").write_bytes(b"\xff\xd8\xffRAW_JPEG_BLOB")
    (sh_dir / "vectors.f16").write_bytes(b"\x00\x01" * 2048)

    sh_sqlite = sh_dir / "summaries.db"
    conn = sqlite3.connect(sh_sqlite)
    try:
        conn.execute(
            "CREATE TABLE frame_summaries (id INTEGER PRIMARY KEY, summary TEXT, raw_blob BLOB)"
        )
        conn.execute(
            "INSERT INTO frame_summaries (id, summary, raw_blob) VALUES (?, ?, ?)",
            (1, "Editing VS Code", b"\xde\xad\xbe\xef" * 10),
        )
        conn.commit()
    finally:
        conn.close()

    # 5. Runtime data (token-usage, workspace-permissions, command-approvals, skills)
    (root / "token-usage.json").write_text(
        json.dumps(
            {
                "trackingSince": "2026-12-01T00:00:00Z",
                "requests": [
                    {
                        "sessionId": "sess-1",
                        "requestId": "req-1",
                        "at": "2026-12-28T10:00:00Z",
                        "model": "claude-sonnet-4-5",
                        "inputTokens": 400,
                        "outputTokens": 120,
                        "totalTokens": 520,
                        "successful": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (root / "workspace-permissions").mkdir(parents=True, exist_ok=True)
    (root / "workspace-permissions" / "local.json").write_text(
        json.dumps([{"id": "wp-1", "directory": "/tmp/project", "kind": "workspace"}]),
        encoding="utf-8",
    )
    (root / "command-approvals").mkdir(parents=True, exist_ok=True)
    (root / "command-approvals" / "local.json").write_text(
        json.dumps([{"id": "ca-1", "directory": "/tmp/project", "prefix": ["git", "status"]}]),
        encoding="utf-8",
    )
    (root / "skills" / "my-skill").mkdir(parents=True, exist_ok=True)
    (root / "skills" / "my-skill" / "SKILL.md").write_text(
        "# My Skill\nHelpful custom skill.\n", encoding="utf-8"
    )
    # Transient / excluded files that must NOT be exported.
    (root / "logs").mkdir(parents=True, exist_ok=True)
    (root / "logs" / "app.log").write_text("transient log line\n", encoding="utf-8")
    (root / "workspace").mkdir(parents=True, exist_ok=True)
    (root / "workspace" / "user_project.txt").write_text("do not export workspace", encoding="utf-8")
    (root / "pi-connection.json").write_text(
        json.dumps({"apiKey": "sk-proj-pi-connection-secret-123456"}),
        encoding="utf-8",
    )


def test_v2_envelope_schema_manifest_and_checksums(tmp_path: Path) -> None:
    user_dir = tmp_path / "user_data"
    db_path = tmp_path / "memory" / "memory.db"
    _seed_full_v2_workspace(user_dir, db_path)

    bundle = export_user_data(user_data_dir=user_dir, memory_db_path=db_path)

    assert bundle["schema_version"] == 2
    assert bundle["format"] == EXPORT_FORMAT
    assert bundle["app"] == APP_ID
    assert bundle["exported_at"].endswith("Z")

    # Formal JSON Schema validation and checksum verification must pass cleanly.
    assert validate_import_bundle(bundle) == []
    assert verify_manifest_checksums(bundle) == []

    manifest = bundle["manifest"]
    assert manifest["schema_version"] == 2
    assert manifest["format"] == EXPORT_FORMAT
    assert set(manifest["sections"]) == set(V2_DATA_SECTIONS)
    assert manifest["checksums"]["algorithm"] == "sha256"
    assert len(manifest["checksums"]["bundle"]) == 64
    for section in V2_DATA_SECTIONS:
        assert len(manifest["checksums"]["sections"][section]) == 64

    # Manifest counts reflect all seeded entities.
    counts = manifest["counts"]
    assert counts["session_records"]["sessions"] == 1
    assert counts["session_records"]["observations"] == 1
    assert counts["session_records"]["feedback"] == 2
    assert counts["session_records"]["tutor_calls"] == 1
    assert counts["session_records"]["decisions"] == 1
    assert counts["session_records"]["episodes"] == 1
    assert counts["session_records"]["observer_screenshots"] == 1
    assert counts["session_records"]["activity_history"] == 1
    assert counts["personalization"]["signals"] == 1
    assert counts["personalization"]["revised_labels"] == 1
    assert counts["personalization"]["memory_drafts"] == 1
    assert counts["personalization"]["runs"] == 1
    assert counts["personalization"]["custom_prompts"] == 1
    assert counts["sensing"]["excluded_apps"] == 2
    assert counts["sensing"]["actions_databases"] == 1
    assert counts["sensing"]["actions_observations"] == 1
    assert counts["screen_history"]["frames"] == 1
    assert counts["screen_history"]["captures_count"] == 1
    assert counts["screen_history"]["sqlite_tables"] == 1
    assert counts["runtime_data"]["token_usage_requests"] == 1
    assert counts["runtime_data"]["workspace_permission_files"] == 1
    assert counts["runtime_data"]["command_approval_files"] == 1
    assert counts["runtime_data"]["additional_files"] == 1

    # Raw binary blobs and secret files must NEVER appear in the serialized export.
    serialized = json.dumps(bundle)
    assert "FAKE_PNG_BINARY_BYTES" not in serialized
    assert "RAW_JPEG_BLOB" not in serialized
    assert "sk-proj-pers-secret-999999" not in serialized
    assert "sk-proj-pi-connection-secret-123456" not in serialized
    assert "transient log line" not in serialized
    assert "do not export workspace" not in serialized

    # Structured metadata is present for screenshots, vectors, and SQLite BLOBs.
    shot_ref = bundle["session_records"]["sessions"][0]["observer_screenshots"][0]
    assert shot_ref["filename"] == "rec-obs-1_0.png"
    assert shot_ref["observation_id"] == "rec-obs-1"
    assert shot_ref["size_bytes"] > 0
    assert len(shot_ref["sha256"]) == 64

    assert bundle["screen_history"]["vectors_metadata"]["exists"] is True
    assert bundle["screen_history"]["vectors_metadata"]["size_bytes"] == 4096
    sqlite_row = bundle["screen_history"]["sqlite_tables"]["summaries.db"]["frame_summaries"][0]
    assert sqlite_row["summary"] == "Editing VS Code"
    assert sqlite_row["raw_blob"] == {"__binary_omitted__": True, "size_bytes": 40}

    # Token usage counts are NOT redacted.
    req = bundle["runtime_data"]["token_usage"]["requests"][0]
    assert req["totalTokens"] == 520
    assert req["inputTokens"] == 400


def test_v2_checksum_tampering_rejected_without_mutating_state(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_db = tmp_path / "src.db"
    _seed_full_v2_workspace(src_dir, src_db)
    bundle = export_user_data(user_data_dir=src_dir, memory_db_path=src_db)

    # Tamper with a section after export without updating manifest checksums.
    bundle["settings"]["profile"]["userName"] = "Tampered"
    errors = validate_import_bundle(bundle)
    assert any("Checksum mismatch for section 'settings'" in e for e in errors)

    dst_dir = tmp_path / "dst"
    dst_db = tmp_path / "dst.db"
    with pytest.raises(BundleValidationError):
        import_user_data(bundle, user_data_dir=dst_dir, memory_db_path=dst_db)
    assert not dst_dir.exists()
    assert not dst_db.exists()


def test_v2_full_round_trip_all_stores_merge_overwrite_and_dry_run(tmp_path: Path) -> None:
    import sqlite3

    src_dir = tmp_path / "src"
    src_db = tmp_path / "src" / "memory" / "memory.db"
    _seed_full_v2_workspace(src_dir, src_db)
    bundle = export_user_data(user_data_dir=src_dir, memory_db_path=src_db)

    dst_dir = tmp_path / "dst"
    dst_db = tmp_path / "dst" / "memory" / "memory.db"

    # Dry-run must not create any files.
    dry_res = import_user_data(
        bundle,
        user_data_dir=dst_dir,
        memory_db_path=dst_db,
        conflict_strategy="merge",
        dry_run=True,
    )
    assert dry_res["valid"] is True
    assert dry_res["dry_run"] is True
    assert dry_res["format"] == EXPORT_FORMAT
    assert dry_res["summary"]["session_records"]["sessions"] == 1
    assert dry_res["summary"]["sensing"]["exclusions_applied"] is True
    assert dry_res["summary"]["sensing"]["actions_observations"]["added"] == 1
    assert dry_res["summary"]["screen_history"]["frames"]["added"] == 1
    assert not dst_dir.exists()

    # Real merge import writes all stores cleanly.
    res = import_user_data(
        bundle,
        user_data_dir=dst_dir,
        memory_db_path=dst_db,
        conflict_strategy="merge",
    )
    assert res["valid"] is True
    assert res["summary"]["session_records"]["observations"]["added"] == 1
    assert res["summary"]["session_records"]["feedback"]["added"] == 2
    assert res["summary"]["personalization"]["signals"]["added"] == 1
    assert res["summary"]["personalization"]["custom_prompts_applied"] == 1
    assert res["summary"]["personalization"]["memory_drafts_applied"] == 1
    assert res["summary"]["personalization"]["runs_applied"] == 1
    assert res["summary"]["sensing"]["exclusions_applied"] is True
    assert res["summary"]["sensing"]["actions_observations"]["added"] == 1
    assert res["summary"]["screen_history"]["frames"]["added"] == 1
    assert res["summary"]["runtime_data"]["token_usage_requests"]["added"] == 1
    assert res["summary"]["runtime_data"]["workspace_permissions_applied"] == 1
    assert res["summary"]["runtime_data"]["command_approvals_applied"] == 1
    assert res["summary"]["runtime_data"]["additional_files_applied"] == 1

    # Verify files on disk.
    assert (dst_dir / "custom_prompts" / "observer.txt").read_text(encoding="utf-8") == (
        "Custom observer prompt instructions."
    )
    assert json.loads((dst_dir / "app-exclusions.json").read_text(encoding="utf-8"))[
        "excluded_apps"
    ] == ["1Password", "Signal"]
    assert (dst_dir / "skills" / "my-skill" / "SKILL.md").is_file()
    assert (dst_dir / "screen-history" / "index.json").is_file()
    assert (dst_dir / "screen-history" / "frames.jsonl").is_file()

    # Verify sensing actions.db restored.
    conn = sqlite3.connect(
        dst_dir / "coco-records" / "session_20261228_100000" / "actions.db"
    )
    try:
        rows = conn.execute("SELECT observer_name, content FROM observations").fetchall()
        assert rows == [("Screen", "key_press('pytest')")]
    finally:
        conn.close()

    # Re-importing in merge mode deduplicates everything (0 added).
    second_merge = import_user_data(
        bundle,
        user_data_dir=dst_dir,
        memory_db_path=dst_db,
        conflict_strategy="merge",
    )
    assert second_merge["summary"]["session_records"]["observations"]["added"] == 0
    assert second_merge["summary"]["session_records"]["observations"]["skipped"] == 1
    assert second_merge["summary"]["sensing"]["actions_observations"]["added"] == 0
    assert second_merge["summary"]["sensing"]["actions_observations"]["skipped"] == 1
    assert second_merge["summary"]["screen_history"]["frames"]["added"] == 0
    assert second_merge["summary"]["screen_history"]["frames"]["skipped"] == 1

    # Overwrite mode replaces cleanly.
    overwrite_res = import_user_data(
        bundle,
        user_data_dir=dst_dir,
        memory_db_path=dst_db,
        conflict_strategy="overwrite",
    )
    assert overwrite_res["summary"]["session_records"]["observations"]["added"] == 1
    assert overwrite_res["summary"]["sensing"]["actions_observations"]["added"] == 1


def test_v1_bundle_backwards_compatibility_merge_overwrite_and_dry_run(
    tmp_path: Path,
) -> None:
    v1_bundle = {
        "schema_version": 1,
        "app": "coco",
        "exported_at": "2026-12-20T12:00:00Z",
        "redacted_secrets": True,
        "redacted_secrets_count": 1,
        "settings": {
            "profile": {"userName": "Grace", "onboardingComplete": True},
            "intervals": {"observer_interval_seconds": 30},
        },
        "conversations": [
            {
                "sessionId": "v1-sess",
                "title": "Legacy chat",
                "updatedAt": 1700000000,
                "messages": [{"id": "m1", "role": "user", "text": "Hello v1"}],
            }
        ],
        "memory": {
            "user_memory": "Legacy user note.",
            "evolved_memory": "- Legacy evolved note.",
            "knowledge": {
                "observations": [
                    {
                        "id": "v1-obs",
                        "content": "Legacy observation",
                        "created_at": 1700000001.0,
                    }
                ],
                "propositions": [],
                "proposition_updates": [],
            },
        },
    }

    assert validate_import_bundle(v1_bundle) == []
    dst_dir = tmp_path / "v1_dst"
    dst_db = tmp_path / "v1_dst.db"

    dry = import_user_data(
        v1_bundle,
        user_data_dir=dst_dir,
        memory_db_path=dst_db,
        conflict_strategy="merge",
        dry_run=True,
    )
    assert dry["schema_version"] == 1
    assert dry["valid"] is True
    assert not dst_dir.exists()

    merged = import_user_data(
        v1_bundle,
        user_data_dir=dst_dir,
        memory_db_path=dst_db,
        conflict_strategy="merge",
    )
    assert merged["schema_version"] == 1
    assert merged["summary"]["conversations"]["added"] == 1
    assert json.loads((dst_dir / "coco-profile.json").read_text())["userName"] == "Grace"

    overwritten = import_user_data(
        v1_bundle,
        user_data_dir=dst_dir,
        memory_db_path=dst_db,
        conflict_strategy="overwrite",
    )
    assert overwritten["summary"]["conversations"]["overwritten"] == 1


def test_v2_path_traversal_rejected_without_mutating_state(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_db = tmp_path / "src.db"
    _seed_workspace(src_dir, src_db)
    bundle = export_user_data(user_data_dir=src_dir, memory_db_path=src_db)
    bundle["runtime_data"]["additional_files"].append(
        {
            "path": "../escape.txt",
            "content_type": "text",
            "content": "pwned",
        }
    )
    refresh_bundle_manifest(bundle)

    dst_dir = tmp_path / "dst"
    with pytest.raises(BundleValidationError) as exc_info:
        import_user_data(bundle, user_data_dir=dst_dir, memory_db_path=tmp_path / "dst.db")
    assert any("unsafe path" in err.lower() for err in exc_info.value.errors)
    assert not (tmp_path / "escape.txt").exists()


def test_fastapi_export_schema_endpoint(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(tutor_server, "tutor", None)
    with TestClient(tutor_server.app) as client:
        resp = client.get("/data/export/schema")
        assert resp.status_code == 200
        schema = resp.json()
        assert schema == get_export_schema()
        assert schema["properties"]["schema_version"]["const"] == 2
        assert schema["properties"]["format"]["const"] == EXPORT_FORMAT


