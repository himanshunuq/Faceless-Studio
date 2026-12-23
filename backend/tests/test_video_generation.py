from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import BulkVideoJob, VideoRetryApprovalToken
from app.services.video_generation.google_flow_client import (
    FlowGenerationResult,
    FlowPostSubmitUncertainError,
    classify_video_url,
    validate_video_bytes,
)
from app.services.video_generation.video_generation_manager import _hash_token


VALID_MP4_BYTES = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2048


def _make_test_client(tmp_path: Path):
    db_path = tmp_path / "test_video.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False}, future=True)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), TestingSessionLocal


def test_video_url_classification_and_mp4_validation():
    assert classify_video_url("blob:https://labs.google/abc-123") == "blob"
    assert classify_video_url("https://storage.googleapis.com/flow/out.mp4") == "https"
    assert classify_video_url("data:video/mp4;base64,AAAA") == "data"
    assert validate_video_bytes(VALID_MP4_BYTES) == (True, "mp4")
    assert validate_video_bytes(b"not-a-video") == (False, "unknown")


def test_credit_safety_no_auto_retry_on_post_submit_uncertain_and_approval_security(tmp_path: Path):
    client, SessionLocal = _make_test_client(tmp_path)
    try:
        mock_session = MagicMock()
        mock_session.page = MagicMock()

        with (
            patch("app.services.video_generation.video_generation_manager.settings.media_root", str(tmp_path)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.connect", new=AsyncMock(return_value=mock_session)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.close", new=AsyncMock()),
            patch(
                "app.services.video_generation.video_generation_manager.GoogleFlowClient.generate_scene_video",
                new=AsyncMock(
                    side_effect=FlowPostSubmitUncertainError(
                        "Timed out waiting for video",
                        flow_project_url="https://labs.google/fx/tools/flow/project/p1",
                        generated_video_url="blob:https://labs.google/temp-1",
                        video_url_type="blob",
                    )
                ),
            ) as mock_gen,
        ):
            resp = client.post(
                "/api/videos/bulk/start",
                json={
                    "story_title": "Credit Safety Test",
                    "scenes": [
                        {"order_index": 1, "title": "Scene 1", "video_prompt": "A boy walking in rain"},
                        {"order_index": 2, "title": "Scene 2", "video_prompt": "A lantern glowing"},
                    ],
                },
            )
            assert resp.status_code == 201
            job_id = resp.json()["job_id"]

            # Fetch final job state after background task completes
            job_resp = client.get(f"/api/videos/bulk/{job_id}")
            assert job_resp.status_code == 200
            data = job_resp.json()
            assert data["status"] == "paused"
            assert data["uncertain_scenes"] == 2
            assert mock_gen.await_count == 2  # Exactly 1 attempt per scene, NEVER auto-retried
            assert data["scenes"][0]["status"] == "uncertain_post_submit"
            assert data["scenes"][0]["submission_confirmed"] is True
            assert data["scenes"][0]["attempts"] == 1
            assert data["scenes"][0]["flow_project_url"] == "https://labs.google/fx/tools/flow/project/p1"

        # 1. Approval header enforcement
        no_hdr = client.post(
            f"/api/videos/bulk/{job_id}/request-retry-approval",
            json={"scene_number": 1, "operation": "approve_retry"},
        )
        assert no_hdr.status_code == 403

        bad_hdr = client.post(
            f"/api/videos/bulk/{job_id}/request-retry-approval",
            headers={"X-Studio-Approval-Source": "cli_script"},
            json={"scene_number": 1, "operation": "approve_retry"},
        )
        assert bad_hdr.status_code == 403

        # 2. Issue valid approval token for scene 1
        chal = client.post(
            f"/api/videos/bulk/{job_id}/request-retry-approval",
            headers={"X-Studio-Approval-Source": "studio_ui"},
            json={"scene_number": 1, "operation": "approve_retry"},
        )
        assert chal.status_code == 200
        token = chal.json()["approval_token"]

        # 3. Scene binding enforcement (token for scene 1 rejected on scene 2)
        wrong_scene = client.post(
            f"/api/videos/bulk/{job_id}/approve-retry",
            headers={"X-Studio-Approval-Source": "studio_ui"},
            json={"approval_token": token, "scene_number": 2, "operation": "approve_retry"},
        )
        assert wrong_scene.status_code == 403

        # 4. Atomic consumption (first use succeeds, replay fails with 403)
        with (
            patch("app.services.video_generation.video_generation_manager.BrowserManager.connect", new=AsyncMock(return_value=mock_session)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.close", new=AsyncMock()),
            patch(
                "app.services.video_generation.video_generation_manager.GoogleFlowClient.generate_scene_video",
                new=AsyncMock(
                    return_value=FlowGenerationResult(
                        video_bytes=VALID_MP4_BYTES,
                        video_format="mp4",
                        generated_video_url="https://storage.googleapis.com/flow/scene1.mp4",
                        video_url_type="https",
                        flow_project_url="https://labs.google/fx/tools/flow/project/p1",
                    )
                ),
            ),
        ):
            ok_approve = client.post(
                f"/api/videos/bulk/{job_id}/approve-retry",
                headers={"X-Studio-Approval-Source": "studio_ui"},
                json={"approval_token": token, "scene_number": 1, "operation": "approve_retry"},
            )
            assert ok_approve.status_code == 200

        replay = client.post(
            f"/api/videos/bulk/{job_id}/approve-retry",
            headers={"X-Studio-Approval-Source": "studio_ui"},
            json={"approval_token": token, "scene_number": 1, "operation": "approve_retry"},
        )
        assert replay.status_code == 403

        # 5. Expired token enforcement
        with SessionLocal() as db:
            expired_tok = "expired-raw-token-1234567890"
            db.add(
                VideoRetryApprovalToken(
                    token_hash=_hash_token(expired_tok),
                    job_id=job_id,
                    scene_number=2,
                    operation="approve_retry",
                    approval_source="studio_ui",
                    expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
                )
            )
            db.commit()

        exp_resp = client.post(
            f"/api/videos/bulk/{job_id}/approve-retry",
            headers={"X-Studio-Approval-Source": "studio_ui"},
            json={"approval_token": expired_tok, "scene_number": 2, "operation": "approve_retry"},
        )
        assert exp_resp.status_code == 403

        # 6. Download-only recovery never calls generate_scene_video
        with (
            patch("app.services.video_generation.video_generation_manager.settings.media_root", str(tmp_path)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.connect", new=AsyncMock(return_value=mock_session)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.close", new=AsyncMock()),
            patch(
                "app.services.video_generation.video_generation_manager.GoogleFlowClient.generate_scene_video",
                new=AsyncMock(side_effect=AssertionError("generate_scene_video must NEVER be called during download-only recovery")),
            ),
            patch(
                "app.services.video_generation.video_generation_manager.GoogleFlowClient.recover_existing_video_only",
                new=AsyncMock(
                    return_value=FlowGenerationResult(
                        video_bytes=VALID_MP4_BYTES,
                        video_format="mp4",
                        generated_video_url="https://storage.googleapis.com/flow/scene2.mp4",
                        video_url_type="https",
                        flow_project_url="https://labs.google/fx/tools/flow/project/p1",
                    )
                ),
            ),
        ):
            rec_resp = client.post(f"/api/videos/bulk/{job_id}/scenes/2/recover-download")
            assert rec_resp.status_code == 200
            rec_scene = next(s for s in rec_resp.json()["scenes"] if s["scene_number"] == 2)
            assert rec_scene["status"] == "completed"
            assert rec_scene["file_size_bytes"] == len(VALID_MP4_BYTES)
    finally:
        app.dependency_overrides.clear()
