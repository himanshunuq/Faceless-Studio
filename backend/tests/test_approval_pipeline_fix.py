"""Regression tests for Approval -> Mode-Aware Start Production & Script vs Prompt validation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, ensure_schema_migrations, get_db
from app.main import app
from app.models import OrchestrationJob, Project, Scene
from app.services.providers.gemini_service import shared_gemini_service


def _setup(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'pipe_fix.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    ensure_schema_migrations(eng)
    SL = sessionmaker(bind=eng, autocommit=False, autoflush=False)

    def _override():
        db = SL()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override
    return TestClient(app), SL


def test_rejects_animation_and_image_prompts_as_story_scripts(tmp_path: Path) -> None:
    client, SL = _setup(tmp_path)
    try:
        with SL() as db:
            p = Project(title="Test", topic="Test", language="hindi")
            db.add(p)
            db.commit()
            db.refresh(p)
            pid = p.id

        # Animation prompt rejected with 422
        r_vid = client.post(
            f"/api/script-intake/projects/{pid}/analyze",
            json={
                "original_input": "Animate the supplied start frame into a cinematic 6-second vertical 9:16 3D animated shot.",
                "input_mode": "my_own_script",
                "content_type": "moral_story",
            },
        )
        assert r_vid.status_code == 422
        assert "video animation prompt" in r_vid.json()["detail"].lower()

        # Image generation prompt rejected with 422
        r_img = client.post(
            f"/api/script-intake/projects/{pid}/analyze",
            json={
                "original_input": (
                    "Shot: medium close-up. Lighting: golden hour. Object Placement: center. "
                    "No text, no titles, no subtitles, no badges, no logos, no UI overlays, no watermarks."
                ),
                "input_mode": "my_own_script",
                "content_type": "moral_story",
            },
        )
        assert r_img.status_code == 422
        assert "image-generation prompt" in r_img.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_my_own_script_approve_then_start_production_routes_to_agent3(tmp_path: Path, monkeypatch) -> None:
    client, SL = _setup(tmp_path)

    async def _offline(agent_name: str, prompt: str):
        return None, "offline"

    monkeypatch.setattr(shared_gemini_service, "generate_json", _offline)

    try:
        with SL() as db:
            p = Project(title="छोटी चिड़िया", topic="दया की कहानी", language="hindi")
            db.add(p)
            db.commit()
            db.refresh(p)
            pid = p.id

        rough = "एक छोटी चिड़िया को घायल तितली मिली। उसने प्यार से तितली की मदद की। अंत में तितली खुशी से उड़ गई और दोनों पक्के दोस्त बन गए।"
        r_an = client.post(
            f"/api/script-intake/projects/{pid}/analyze",
            json={"original_input": rough, "input_mode": "my_own_script", "content_type": "moral_story"},
        )
        assert r_an.status_code == 201
        draft = r_an.json()

        # Cannot start before explicit approval (403)
        assert client.post(f"/api/script-intake/projects/{pid}/start-production").status_code == 403

        # Approve explicitly -> does NOT auto-start an OrchestrationJob
        r_app = client.post(f"/api/script-intake/drafts/{draft['id']}/approve", json={"confirm": True})
        assert r_app.status_code == 200
        with SL() as db:
            assert db.query(OrchestrationJob).filter_by(project_id=pid).count() == 0

        # Explicit Start Production -> bypasses Agent 1 & 2, runs Agents 3 -> 6 directly
        r_start = client.post(f"/api/script-intake/projects/{pid}/start-production")
        assert r_start.status_code == 200
        job_data = r_start.json()
        assert job_data["stage_statuses"]["research"]["status"] == "completed"
        assert job_data["stage_statuses"]["research"]["source"] == "bypassed_my_own_script"
        assert job_data["stage_statuses"]["script"]["source"] == f"approved_draft:{draft['version_id']}"
        assert job_data["stage_statuses"]["storyboard"]["status"] == "completed"
        assert job_data["stage_statuses"]["image_prompts"]["status"] == "completed"
        assert job_data["stage_statuses"]["animation_prompts"]["status"] == "completed"
        assert job_data["stage_statuses"]["quality_control"]["status"] == "completed"
        assert job_data["status"] in ("completed", "qc_failed")

        # Scenes persisted in DB (survives browser refresh)
        with SL() as db:
            assert db.query(Scene).filter_by(project_id=pid).count() > 0

        # Duplicate start while running -> HTTP 409
        with SL() as db:
            running_job = OrchestrationJob(project_id=pid, topic_input="x", status="running", current_stage="storyboard")
            db.add(running_job)
            db.commit()
        assert client.post(f"/api/script-intake/projects/{pid}/start-production").status_code == 409

        # Editing an approved draft resets approval -> blocks start-production (403)
        with SL() as db:
            db.query(OrchestrationJob).filter_by(project_id=pid, status="running").delete()
            db.commit()
        r_edit = client.patch(
            f"/api/script-intake/drafts/{draft['id']}/edit",
            json={"revised_script": draft["revised_script"] + "\n[REVEAL] नया संदेश।"},
        )
        assert r_edit.status_code == 200
        assert r_edit.json()["approval_status"] == "awaiting_approval"
        assert client.post(f"/api/script-intake/projects/{pid}/start-production").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_upstream_agent_failure_surfaces_error_and_blocks_downstream(tmp_path: Path, monkeypatch) -> None:
    client, SL = _setup(tmp_path)

    async def _offline(agent_name: str, prompt: str):
        return None, "offline"

    monkeypatch.setattr(shared_gemini_service, "generate_json", _offline)

    try:
        with SL() as db:
            p = Project(title="Fail Test", topic="Test failure", language="hindi")
            db.add(p)
            db.commit()
            db.refresh(p)
            pid = p.id

        r_an = client.post(
            f"/api/script-intake/projects/{pid}/analyze",
            json={
                "original_input": "एक बहादुर लड़के ने नदी किनारे एक छोटे पिल्ले को बचाया और सबने ताली बजाई।",
                "input_mode": "my_own_script",
                "content_type": "moral_story",
            },
        )
        draft_id = r_an.json()["id"]
        client.post(f"/api/script-intake/drafts/{draft_id}/approve", json={"confirm": True})

        async def _boom(*args, **kwargs):
            raise RuntimeError("Storyboard boom!")

        with patch("app.services.orchestrator.ScenePlanningAgent.run", side_effect=_boom):
            r_start = client.post(f"/api/script-intake/projects/{pid}/start-production")
            assert r_start.status_code == 200
            data = r_start.json()
            assert data["status"] == "failed"
            assert "Storyboard boom!" in data["error_message"]
            assert data["stage_statuses"]["storyboard"]["status"] == "failed"
            assert data["stage_statuses"]["image_prompts"]["status"] == "pending"
    finally:
        app.dependency_overrides.clear()
