import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import Asset, BulkImageJob, BulkVideoJob, Project, Scene, VideoRetryApprovalToken
from app.schemas import OrchestrateRequest
from app.services.orchestrator import master_orchestrator
from app.services.video_generation.google_flow_client import (
    FlowDownloadError,
    FlowGenerationResult,
    FlowPostSubmitUncertainError,
    FlowPreSubmitError,
    GENERATE_BUTTON_SELECTORS,
    GoogleFlowClient,
    classify_video_url,
    validate_video_bytes,
)
from app.services.video_generation.video_generation_manager import (
    BulkVideoGenerationManager,
    _hash_token,
    recover_interrupted_video_jobs,
)


VALID_MP4_BYTES = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2048
VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR"
    b"\x00\x00\x00\x10\x00\x00\x00\x10\x08\x02\x00\x00\x00"
    b"\x90\x91h6"
)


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
    img1 = tmp_path / "scene1.png"
    img2 = tmp_path / "scene2.png"
    img1.write_bytes(VALID_PNG_BYTES)
    img2.write_bytes(VALID_PNG_BYTES)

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
                        {"order_index": 1, "title": "Scene 1", "video_prompt": "A boy walking in rain", "image_path": str(img1)},
                        {"order_index": 2, "title": "Scene 2", "video_prompt": "A lantern glowing", "image_path": str(img2)},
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
            assert data["scenes"][0]["status"] == "recovery_required"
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


def test_meta_ai_image_to_flow_mapping_validation_and_persistence(tmp_path: Path):
    client, SessionLocal = _make_test_client(tmp_path)
    try:
        # Create output images on disk under media_root/output/story_slug/scene_XX/
        out_dir = tmp_path / "output" / "tuntun_story"
        (out_dir / "scene_01").mkdir(parents=True, exist_ok=True)
        (out_dir / "scene_02").mkdir(parents=True, exist_ok=True)
        img1_path = out_dir / "scene_01" / "image.png"
        img2_path = out_dir / "scene_02" / "image.png"
        img1_bytes = VALID_PNG_BYTES + b"SCENE1"
        img2_bytes = VALID_PNG_BYTES + b"SCENE2"
        img1_path.write_bytes(img1_bytes)
        img2_path.write_bytes(img2_bytes)
        img1_hash_before = hashlib.sha256(img1_path.read_bytes()).hexdigest()
        img2_hash_before = hashlib.sha256(img2_path.read_bytes()).hexdigest()

        with SessionLocal() as db:
            proj = Project(title="TunTun Story", topic="Moral story")
            db.add(proj)
            db.commit()
            db.refresh(proj)

            s1 = Scene(project_id=proj.id, order_index=1, title="Scene 1", video_prompt="Bird flies")
            s2 = Scene(project_id=proj.id, order_index=2, title="Scene 2", video_prompt="Bird lands")
            db.add_all([s1, s2])
            db.commit()
            db.refresh(s1)
            db.refresh(s2)

            # Deliberately store scene_id in reverse order inside BulkImageJob to prove
            # matching uses stable scene_id, NOT arbitrary array/directory ordering.
            db.add(
                BulkImageJob(
                    id="img_job_1",
                    project_id=proj.id,
                    story_title="TunTun Story",
                    story_slug="tuntun_story",
                    status="completed",
                    total_scenes=2,
                    scenes_state_json=json.dumps([
                        {
                            "scene_id": s2.id,
                            "scene_number": 99,
                            "status": "completed",
                            "image_url": "/media/output/tuntun_story/scene_02/image.png",
                        },
                        {
                            "scene_id": s1.id,
                            "scene_number": 98,
                            "status": "completed",
                            "image_url": "/media/output/tuntun_story/scene_01/image.png",
                        },
                    ]),
                )
            )
            db.commit()
            project_id = proj.id

        mock_session = MagicMock()
        mock_session.page = MagicMock()
        received_image_paths: list[str] = []

        async def _fake_generate(page, prompt: str, image_path: str = "", timeout_seconds: int = 180, on_stage=None, project_url: str = "", exclude_urls=None):
            received_image_paths.append(image_path)
            return FlowGenerationResult(
                video_bytes=VALID_MP4_BYTES,
                video_format="mp4",
                generated_video_url="https://storage.googleapis.com/flow/ok.mp4",
                video_url_type="https",
                flow_project_url="https://labs.google/fx/tools/flow/project/p1",
            )

        with (
            patch("app.services.video_generation.video_generation_manager.settings.media_root", str(tmp_path)),
            patch("app.services.image_generation.image_generation_manager.settings.media_root", str(tmp_path)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.connect", new=AsyncMock(return_value=mock_session)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.close", new=AsyncMock()),
            patch("app.services.video_generation.video_generation_manager.GoogleFlowClient.generate_scene_video", side_effect=_fake_generate),
        ):
            resp = client.post("/api/videos/bulk/start", json={"project_id": project_id})
            assert resp.status_code == 201
            job_id = resp.json()["job_id"]

            job_data = client.get(f"/api/videos/bulk/{job_id}").json()
            assert job_data["status"] == "completed"
            assert job_data["scenes"][0]["image_path"] == "output/tuntun_story/scene_01/image.png"
            assert job_data["scenes"][1]["image_path"] == "output/tuntun_story/scene_02/image.png"
            assert received_image_paths == [str(img1_path.resolve()), str(img2_path.resolve())]

        # Existing generated images must remain unmodified
        assert hashlib.sha256(img1_path.read_bytes()).hexdigest() == img1_hash_before
        assert hashlib.sha256(img2_path.read_bytes()).hexdigest() == img2_hash_before

        # Persisted relative path survives fresh DB session & MEDIA_ROOT relocation
        with SessionLocal() as db:
            persisted = db.get(BulkVideoJob, job_id)
            assert persisted is not None
            persisted_scenes = json.loads(persisted.scenes_state_json)
            assert persisted_scenes[0]["image_path"] == "output/tuntun_story/scene_01/image.png"
            assert persisted_scenes[1]["image_path"] == "output/tuntun_story/scene_02/image.png"

        relocated_root = tmp_path / "relocated_media"
        (relocated_root / "output" / "tuntun_story" / "scene_01").mkdir(parents=True, exist_ok=True)
        relocated_img = relocated_root / "output" / "tuntun_story" / "scene_01" / "image.png"
        relocated_img.write_bytes(img1_bytes)
        with patch("app.services.video_generation.video_generation_manager.settings.media_root", str(relocated_root)):
            mgr = BulkVideoGenerationManager()
            resolved_after_move = mgr._disk_path_from_ref("output/tuntun_story/scene_01/image.png")
            assert resolved_after_move == relocated_img.resolve()
            # Backward-compatible absolute path inside media_root
            resolved_abs = mgr._disk_path_from_ref(str(relocated_img))
            assert resolved_abs == relocated_img.resolve()

        # Missing image handling -> 400
        with patch("app.services.video_generation.video_generation_manager.settings.media_root", str(tmp_path)):
            missing_resp = client.post(
                "/api/videos/bulk/start",
                json={
                    "story_title": "Missing Image",
                    "scenes": [
                        {"order_index": 1, "title": "S1", "video_prompt": "Test prompt", "image_path": str(tmp_path / "nope.png")}
                    ],
                },
            )
            assert missing_resp.status_code == 400
            assert "not found" in missing_resp.json()["detail"].lower()

            # Invalid / unsupported image file -> 400
            bad_file = tmp_path / "not_an_image.txt"
            bad_file.write_text("plain text, not png/jpg/webp", encoding="utf-8")
            invalid_resp = client.post(
                "/api/videos/bulk/start",
                json={
                    "story_title": "Invalid Image",
                    "scenes": [
                        {"order_index": 1, "title": "S1", "video_prompt": "Test prompt", "image_path": str(bad_file)}
                    ],
                },
            )
            assert invalid_resp.status_code == 400
            assert "invalid or unsupported image" in invalid_resp.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()


def test_image_path_security_and_ambiguity_guards(tmp_path: Path):
    client, SessionLocal = _make_test_client(tmp_path)
    try:
        media_root = tmp_path / "media"
        media_root.mkdir(parents=True, exist_ok=True)
        outside_dir = tmp_path / "outside"
        outside_dir.mkdir(parents=True, exist_ok=True)
        outside_img = outside_dir / "secret.png"
        outside_img.write_bytes(VALID_PNG_BYTES)

        inside_img1 = media_root / "s1.png"
        inside_img2 = media_root / "s2.png"
        inside_img1.write_bytes(VALID_PNG_BYTES)
        inside_img2.write_bytes(VALID_PNG_BYTES)

        symlink_escape = media_root / "escape_link.png"
        os.symlink(outside_img, symlink_escape)

        with patch("app.services.video_generation.video_generation_manager.settings.media_root", str(media_root)):
            # 1. Path traversal rejection (/media/../../outside/secret.png)
            trav = client.post(
                "/api/videos/bulk/start",
                json={
                    "story_title": "Traversal",
                    "scenes": [
                        {"order_index": 1, "title": "S1", "video_prompt": "Test", "image_path": "/media/../outside/secret.png"}
                    ],
                },
            )
            assert trav.status_code == 400
            assert "escapes configured media_root" in trav.json()["detail"]

            # 2. External absolute path rejection
            ext_abs = client.post(
                "/api/videos/bulk/start",
                json={
                    "story_title": "External Abs",
                    "scenes": [
                        {"order_index": 1, "title": "S1", "video_prompt": "Test", "image_path": str(outside_img)}
                    ],
                },
            )
            assert ext_abs.status_code == 400
            assert "escapes configured media_root" in ext_abs.json()["detail"]

            # 3. Symlink escape rejection
            sym_resp = client.post(
                "/api/videos/bulk/start",
                json={
                    "story_title": "Symlink Escape",
                    "scenes": [
                        {"order_index": 1, "title": "S1", "video_prompt": "Test", "image_path": "/media/escape_link.png"}
                    ],
                },
            )
            assert sym_resp.status_code == 400
            assert "escapes configured media_root" in sym_resp.json()["detail"]

            # 4. Duplicate image assignment across scenes
            dup_scene = client.post(
                "/api/videos/bulk/start",
                json={
                    "story_title": "Dup Across Scenes",
                    "scenes": [
                        {"order_index": 1, "title": "S1", "video_prompt": "Test 1", "image_path": "/media/s1.png"},
                        {"order_index": 2, "title": "S2", "video_prompt": "Test 2", "image_path": "/media/s1.png"},
                    ],
                },
            )
            assert dup_scene.status_code == 400
            assert "duplicate image assignment" in dup_scene.json()["detail"].lower()

            # 5. Duplicate BulkImageJob matches for same scene_id -> 400 ambiguous
            with SessionLocal() as db:
                p_dup = Project(title="Dup Bulk", topic="Test")
                db.add(p_dup)
                db.commit()
                db.refresh(p_dup)
                sc_dup = Scene(project_id=p_dup.id, order_index=1, title="S1", video_prompt="Test")
                db.add(sc_dup)
                db.commit()
                db.refresh(sc_dup)
                db.add(
                    BulkImageJob(
                        id="dup_img_job",
                        project_id=p_dup.id,
                        story_title="Dup Bulk",
                        story_slug="dup_bulk",
                        status="completed",
                        total_scenes=1,
                        scenes_state_json=json.dumps([
                            {"scene_id": sc_dup.id, "scene_number": 1, "status": "completed", "image_url": "/media/s1.png"},
                            {"scene_id": sc_dup.id, "scene_number": 1, "status": "completed", "image_url": "/media/s2.png"},
                        ]),
                    )
                )
                db.commit()
                p_dup_id = p_dup.id

            amb_resp = client.post("/api/videos/bulk/start", json={"project_id": p_dup_id})
            assert amb_resp.status_code == 400
            assert "ambiguous" in amb_resp.json()["detail"].lower()

            # 6. Conflicting scene_id in BulkImageJob must NOT be assigned by scene_number fallback
            with SessionLocal() as db:
                p_conf = Project(title="Conflict ID", topic="Test")
                db.add(p_conf)
                db.commit()
                db.refresh(p_conf)
                sc_conf = Scene(project_id=p_conf.id, order_index=1, title="S1", video_prompt="Test")
                db.add(sc_conf)
                db.commit()
                db.refresh(sc_conf)
                db.add(
                    BulkImageJob(
                        id="conf_img_job",
                        project_id=p_conf.id,
                        story_title="Conflict ID",
                        story_slug="conflict_id",
                        status="completed",
                        total_scenes=1,
                        scenes_state_json=json.dumps([
                            {"scene_id": sc_conf.id + 999, "scene_number": 1, "status": "completed", "image_url": "/media/s1.png"},
                        ]),
                    )
                )
                db.commit()
                p_conf_id = p_conf.id

            conf_resp = client.post("/api/videos/bulk/start", json={"project_id": p_conf_id})
            assert conf_resp.status_code == 400
            assert "no generated or imported image" in conf_resp.json()["detail"].lower()

            # 7. Asset table fallback works when no BulkImageJob exists
            with SessionLocal() as db:
                p_asset = Project(title="Asset Fallback", topic="Test")
                db.add(p_asset)
                db.commit()
                db.refresh(p_asset)
                sc_asset = Scene(project_id=p_asset.id, order_index=1, title="S1", video_prompt="Test")
                db.add(sc_asset)
                db.commit()
                db.refresh(sc_asset)
                db.add(
                    Asset(
                        project_id=p_asset.id,
                        scene_id=sc_asset.id,
                        asset_type="image",
                        file_name="s2.png",
                        file_path="/media/s2.png",
                    )
                )
                db.commit()
                p_asset_id = p_asset.id

            mock_session = MagicMock()
            mock_session.page = MagicMock()
            with (
                patch("app.services.video_generation.video_generation_manager.BrowserManager.connect", new=AsyncMock(return_value=mock_session)),
                patch("app.services.video_generation.video_generation_manager.BrowserManager.close", new=AsyncMock()),
                patch(
                    "app.services.video_generation.video_generation_manager.GoogleFlowClient.generate_scene_video",
                    new=AsyncMock(
                        return_value=FlowGenerationResult(
                            video_bytes=VALID_MP4_BYTES,
                            video_format="mp4",
                            generated_video_url="https://storage.googleapis.com/flow/ok.mp4",
                            video_url_type="https",
                            flow_project_url="https://labs.google/fx/tools/flow/project/p1",
                        )
                    ),
                ),
            ):
                asset_resp = client.post("/api/videos/bulk/start", json={"project_id": p_asset_id})
                assert asset_resp.status_code == 201
                assert asset_resp.json()["scenes"][0]["image_path"] == "s2.png"
    finally:
        app.dependency_overrides.clear()


def test_google_flow_client_missing_file_input_guard_never_clicks_generate(tmp_path: Path):
    img_path = tmp_path / "scene.png"
    img_path.write_bytes(VALID_PNG_BYTES)

    mock_locator = MagicMock()
    mock_locator.first = mock_locator
    mock_locator.count = AsyncMock(return_value=0)

    mock_page = MagicMock()
    mock_page.url = "https://labs.google/fx/tools/flow"
    mock_page.goto = AsyncMock()
    mock_page.evaluate = AsyncMock(return_value="")
    mock_page.locator = MagicMock(return_value=mock_locator)

    flow_client = GoogleFlowClient()
    flow_client._configure_low_credit_settings = AsyncMock()
    try:
        asyncio.run(flow_client.generate_scene_video(mock_page, prompt="Test prompt", image_path=str(img_path)))
        assert False, "Expected FlowPreSubmitError when file_input.count() == 0"
    except FlowPreSubmitError as exc:
        msg = str(exc).lower()
        assert "file input element not found" in msg or "image upload trigger not found" in msg


def test_concurrent_approval_token_and_wrong_job_operation(tmp_path: Path):
    client, _ = _make_test_client(tmp_path)
    img = tmp_path / "s1.png"
    img.write_bytes(VALID_PNG_BYTES)
    try:
        mock_session = MagicMock()
        mock_session.page = MagicMock()
        with (
            patch("app.services.video_generation.video_generation_manager.settings.media_root", str(tmp_path)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.connect", new=AsyncMock(return_value=mock_session)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.close", new=AsyncMock()),
            patch(
                "app.services.video_generation.video_generation_manager.GoogleFlowClient.generate_scene_video",
                new=AsyncMock(side_effect=FlowPostSubmitUncertainError("Timeout")),
            ),
        ):
            j1 = client.post(
                "/api/videos/bulk/start",
                json={"story_title": "Job1", "scenes": [{"order_index": 1, "title": "S1", "video_prompt": "Test", "image_path": str(img)}]},
            ).json()["job_id"]
            j2 = client.post(
                "/api/videos/bulk/start",
                json={"story_title": "Job2", "scenes": [{"order_index": 1, "title": "S1", "video_prompt": "Test", "image_path": str(img)}]},
            ).json()["job_id"]

        chal = client.post(
            f"/api/videos/bulk/{j1}/request-retry-approval",
            headers={"X-Studio-Approval-Source": "studio_ui"},
            json={"scene_number": 1, "operation": "approve_retry"},
        )
        assert chal.status_code == 200
        token = chal.json()["approval_token"]

        # Wrong job_id rejected
        wrong_job = client.post(
            f"/api/videos/bulk/{j2}/approve-retry",
            headers={"X-Studio-Approval-Source": "studio_ui"},
            json={"approval_token": token, "scene_number": 1, "operation": "approve_retry"},
        )
        assert wrong_job.status_code == 403

        # Wrong operation rejected by schema
        wrong_op = client.post(
            f"/api/videos/bulk/{j1}/approve-retry",
            headers={"X-Studio-Approval-Source": "studio_ui"},
            json={"approval_token": token, "scene_number": 1, "operation": "delete_all"},
        )
        assert wrong_op.status_code == 422

        # Concurrent consumption: only 1 of 2 requests may succeed
        with (
            patch("app.services.video_generation.video_generation_manager.settings.media_root", str(tmp_path)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.connect", new=AsyncMock(return_value=mock_session)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.close", new=AsyncMock()),
            patch(
                "app.services.video_generation.video_generation_manager.GoogleFlowClient.generate_scene_video",
                new=AsyncMock(
                    return_value=FlowGenerationResult(
                        video_bytes=VALID_MP4_BYTES,
                        video_format="mp4",
                        generated_video_url="https://storage.googleapis.com/flow/ok.mp4",
                        video_url_type="https",
                        flow_project_url="https://labs.google/fx/tools/flow/project/p1",
                    )
                ),
            ),
        ):
            def _call():
                return client.post(
                    f"/api/videos/bulk/{j1}/approve-retry",
                    headers={"X-Studio-Approval-Source": "studio_ui"},
                    json={"approval_token": token, "scene_number": 1, "operation": "approve_retry"},
                ).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                codes = sorted(list(pool.map(lambda _: _call(), range(2))))
            assert codes == [200, 403]
    finally:
        app.dependency_overrides.clear()


def test_download_error_preserves_generated_state_and_non_overwriting_files(tmp_path: Path):
    client, _ = _make_test_client(tmp_path)
    img = tmp_path / "s1.png"
    img.write_bytes(VALID_PNG_BYTES)
    try:
        mock_session = MagicMock()
        mock_session.page = MagicMock()

        # Pre-create scene_1.mp4 to verify non-overwriting filename logic
        existing_dir = tmp_path / "videos" / "dl_test"
        existing_dir.mkdir(parents=True, exist_ok=True)
        (existing_dir / "scene_1.mp4").write_bytes(b"original-video")

        with (
            patch("app.services.video_generation.video_generation_manager.settings.media_root", str(tmp_path)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.connect", new=AsyncMock(return_value=mock_session)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.close", new=AsyncMock()),
            patch(
                "app.services.video_generation.video_generation_manager.GoogleFlowClient.generate_scene_video",
                new=AsyncMock(
                    side_effect=FlowDownloadError(
                        "Blob fetch failed",
                        flow_project_url="https://labs.google/fx/tools/flow/project/p9",
                        generated_video_url="blob:https://labs.google/dead-blob",
                        video_url_type="blob",
                    )
                ),
            ),
        ):
            job_id = client.post(
                "/api/videos/bulk/start",
                json={"story_title": "dl_test", "scenes": [{"order_index": 1, "title": "S1", "video_prompt": "Test", "image_path": str(img)}]},
            ).json()["job_id"]
            job_data = client.get(f"/api/videos/bulk/{job_id}").json()
            assert job_data["scenes"][0]["status"] == "generated"
            assert job_data["scenes"][0]["submission_confirmed"] is True

        # Recover download without touching original scene_1.mp4
        with (
            patch("app.services.video_generation.video_generation_manager.settings.media_root", str(tmp_path)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.connect", new=AsyncMock(return_value=mock_session)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.close", new=AsyncMock()),
            patch(
                "app.services.video_generation.video_generation_manager.GoogleFlowClient.recover_existing_video_only",
                new=AsyncMock(
                    return_value=FlowGenerationResult(
                        video_bytes=VALID_MP4_BYTES,
                        video_format="mp4",
                        generated_video_url="https://storage.googleapis.com/flow/ok.mp4",
                        video_url_type="https",
                        flow_project_url="https://labs.google/fx/tools/flow/project/p9",
                    )
                ),
            ),
        ):
            rec = client.post(f"/api/videos/bulk/{job_id}/scenes/1/recover-download")
            assert rec.status_code == 200
            assert rec.json()["scenes"][0]["video_url"] == "/media/videos/dl_test/scene_1_v2.mp4"
            assert (existing_dir / "scene_1.mp4").read_bytes() == b"original-video"
            assert (existing_dir / "scene_1_v2.mp4").read_bytes() == VALID_MP4_BYTES
    finally:
        app.dependency_overrides.clear()


def test_repeated_startup_recovery_idempotency(tmp_path: Path):
    _, SessionLocal = _make_test_client(tmp_path)
    with SessionLocal() as db:
        db.add(
            BulkVideoJob(
                id="restart_job",
                story_title="Restart",
                story_slug="restart",
                status="running",
                total_scenes=4,
                current_scene_number=2,
                scenes_state_json=json.dumps([
                    {"scene_number": 1, "title": "S1", "video_prompt": "p", "status": "completed", "submission_confirmed": True},
                    {"scene_number": 2, "title": "S2", "video_prompt": "p", "status": "submitting", "submission_confirmed": False},
                    {"scene_number": 3, "title": "S3", "video_prompt": "p", "status": "generating", "submission_confirmed": True},
                    {"scene_number": 4, "title": "S4", "video_prompt": "p", "status": "downloading", "submission_confirmed": True},
                ]),
            )
        )
        db.commit()

        changed_first = recover_interrupted_video_jobs(db)
        assert changed_first == 1
        job = db.get(BulkVideoJob, "restart_job")
        assert job.status == "paused"
        assert job.current_scene_number is None
        scenes = json.loads(job.scenes_state_json)
        assert scenes[0]["status"] == "completed"
        assert scenes[1]["status"] == "recovery_required"
        assert scenes[1]["submission_confirmed"] is True
        assert scenes[2]["status"] == "recovery_required"
        assert scenes[3]["status"] == "generated"

        # Repeated startup recovery must be idempotent
        changed_second = recover_interrupted_video_jobs(db)
        assert changed_second == 0


def test_google_flow_rejects_about_and_non_editor_urls_and_no_create_cta_selector():
    # 1. Marketing CTA selector 'Create' must not be present
    assert not any("Create" in sel for sel in GENERATE_BUTTON_SELECTORS)

    flow_client = GoogleFlowClient()
    for bad_url in (
        "https://flow.google.com/about",
        "https://accounts.google.com/v3/signin",
        "https://flow.google.com/unknown-landing",
    ):
        mock_page = MagicMock()
        mock_page.url = bad_url
        mock_page.goto = AsyncMock()
        mock_page.evaluate = AsyncMock(return_value="Create with Google Flow")
        mock_locator = MagicMock()
        mock_locator.first = mock_locator
        mock_locator.click = AsyncMock()
        mock_page.locator = MagicMock(return_value=mock_locator)

        try:
            asyncio.run(flow_client.generate_scene_video(mock_page, prompt="Test prompt"))
            assert False, f"Expected FlowPreSubmitError for {bad_url}"
        except FlowPreSubmitError:
            # Verify no Generate click occurred on unverified page
            mock_locator.click.assert_not_called()


def test_agents_1_to_5_prompt_and_scene_image_alignment_end_to_end(tmp_path: Path):
    """
    Verify Agents 1-5 pipeline + Meta AI image mapping + Google Flow video_prompt delivery:
    - Each Scene i gets its own Agent 4 image_prompt and Agent 5 video_prompt.
    - Agent 5 video_prompt references Agent 4 frame continuity.
    - GoogleFlowClient receives Scene i's exact DB video_prompt paired with Scene i's exact image_path.
    (All browser/live calls mocked; 0 credits consumed.)
    """
    client, SessionLocal = _make_test_client(tmp_path)
    try:
        with SessionLocal() as db:
            orch_job = asyncio.run(
                master_orchestrator.start_pipeline(
                    OrchestrateRequest(
                        topic="TunTunToli: ईमानदार चिड़िया और सुनहरा फल",
                        title="Alignment Verification Story",
                        language="hi",
                        platform_target="youtube_shorts",
                        target_duration_seconds=45,
                    ),
                    db,
                )
            )
            assert orch_job.status == "completed"
            for stage_key in ("research", "script", "storyboard", "image_prompts", "animation_prompts"):
                assert orch_job.stage_statuses[stage_key].status == "completed"

            project_id = orch_job.project_id
            db_scenes = sorted(
                db.query(Scene).filter(Scene.project_id == project_id).all(),
                key=lambda s: s.order_index,
            )
            assert len(db_scenes) >= 6

            # Create distinct PNG images for each scene and register in BulkImageJob
            slug = "alignment_verification_story"
            bulk_entries = []
            for sc in db_scenes:
                assert sc.image_prompt.strip()
                assert sc.video_prompt.strip()
                assert "action starts in the first second" in sc.video_prompt.lower()

                sc_dir = tmp_path / "output" / slug / f"scene_{sc.order_index:02d}"
                sc_dir.mkdir(parents=True, exist_ok=True)
                img_file = sc_dir / "image_001.png"
                img_file.write_bytes(VALID_PNG_BYTES + f"SCENE_{sc.order_index}".encode("utf-8"))
                bulk_entries.append(
                    {
                        "scene_id": sc.id,
                        "scene_number": sc.order_index,
                        "status": "completed",
                        "image_url": f"/media/output/{slug}/scene_{sc.order_index:02d}/image_001.png",
                    }
                )

            db.add(
                BulkImageJob(
                    id="align_img_job",
                    project_id=project_id,
                    story_title="Alignment Verification Story",
                    story_slug=slug,
                    status="completed",
                    total_scenes=len(db_scenes),
                    scenes_state_json=json.dumps(bulk_entries),
                )
            )
            db.commit()

            expected_pairs = [
                (
                    sc.video_prompt.strip(),
                    str((tmp_path / "output" / slug / f"scene_{sc.order_index:02d}" / "image_001.png").resolve()),
                )
                for sc in db_scenes
            ]

        mock_session = MagicMock()
        mock_session.page = MagicMock()
        captured_calls: list[tuple[str, str]] = []

        async def _capture_generate(
            page,
            prompt: str,
            image_path: str = "",
            timeout_seconds: int = 180,
            on_stage=None,
            project_url: str = "",
            exclude_urls=None,
        ):
            captured_calls.append((prompt, image_path))
            return FlowGenerationResult(
                video_bytes=VALID_MP4_BYTES,
                video_format="mp4",
                generated_video_url=f"https://flow.google.com/asb/vid_{len(captured_calls)}",
                video_url_type="https",
                flow_project_url="https://flow.google.com/project/mock",
            )

        with (
            patch("app.services.video_generation.video_generation_manager.settings.media_root", str(tmp_path)),
            patch("app.services.image_generation.image_generation_manager.settings.media_root", str(tmp_path)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.connect", new=AsyncMock(return_value=mock_session)),
            patch("app.services.video_generation.video_generation_manager.BrowserManager.close", new=AsyncMock()),
            patch("app.services.video_generation.video_generation_manager.GoogleFlowClient.generate_scene_video", side_effect=_capture_generate),
        ):
            resp = client.post("/api/videos/bulk/start", json={"project_id": project_id})
            assert resp.status_code == 201
            job_id = resp.json()["job_id"]
            final_job = client.get(f"/api/videos/bulk/{job_id}").json()
            assert final_job["status"] == "completed"
            assert final_job["completed_scenes"] == len(expected_pairs)

        # Strict 1-to-1 verification: every scene's video_prompt + image_path matches DB order
        assert captured_calls == expected_pairs
    finally:
        app.dependency_overrides.clear()


def test_orchestrator_auto_start_images_handoff(tmp_path: Path):
    """Verify MasterOrchestrator blocks Meta AI auto-start on LLM fallback and proceeds only when AI succeeds."""
    _, SessionLocal = _make_test_client(tmp_path)
    with SessionLocal() as db:
        with patch(
            "app.services.image_generation.image_generation_manager.bulk_image_manager.start_job"
        ) as mock_start_img:
            # 1. When AI stages fall back to templates, auto Meta AI generation MUST be blocked
            async def _offline(*args, **kwargs):
                return None, "offline"

            with patch(
                "app.services.providers.gemini_service.shared_gemini_service.generate_json",
                side_effect=_offline,
            ):
                blocked_job = asyncio.run(
                    master_orchestrator.start_pipeline(
                        OrchestrateRequest(
                            topic="How Chocolate are Prepared",
                            title="Chocolate Science",
                            language="hi",
                            platform_target="youtube_shorts",
                            target_duration_seconds=40,
                            auto_start_images=True,
                        ),
                        db,
                    )
                )
            assert blocked_job.status == "failed"
            assert "blocked auto meta ai" in (blocked_job.error_message or "").lower()
            assert mock_start_img.call_count == 0

            # 2. When AI stages succeed (mocked gemini source), auto_start_images proceeds cleanly
            from app.services.providers.text_providers import (
                fallback_story_script_payload,
                fallback_structured_storyboard,
            )

            mock_payload = fallback_story_script_payload(
                "Chocolate Science",
                "How is chocolate made?",
                "Step-by-step science",
                "hi",
                target_duration_seconds=40,
            )
            mock_handoff = mock_payload.get("handoff") or mock_payload
            mock_scenes = fallback_structured_storyboard(mock_handoff, "3D animated style")

            async def _fake_research(*args, **kwargs):
                return ([{"title": "Chocolate Science", "hook_question": "How is chocolate made?"}], "gemini", "p")

            async def _fake_script(*args, **kwargs):
                return ({"script_text": "test script", "handoff": mock_handoff}, "gemini", "p")

            async def _fake_storyboard(*args, **kwargs):
                return (mock_scenes, "gemini", "p")

            async def _fake_img_prompts(scenes, *args, **kwargs):
                return (scenes, "gemini")

            async def _fake_anim_prompts(scenes, *args, **kwargs):
                return (scenes, "gemini")

            with (
                patch("app.services.orchestrator.ResearchAgent.run", side_effect=_fake_research),
                patch("app.services.orchestrator.ContentScriptAgent.run", side_effect=_fake_script),
                patch("app.services.orchestrator.ScenePlanningAgent.run", side_effect=_fake_storyboard),
                patch("app.services.orchestrator.ImagePromptAgent.enrich_storyboard", side_effect=_fake_img_prompts),
                patch("app.services.orchestrator.AnimationPromptAgent.enrich_storyboard", side_effect=_fake_anim_prompts),
            ):
                job = asyncio.run(
                    master_orchestrator.start_pipeline(
                        OrchestrateRequest(
                            topic="How Chocolate are Prepared",
                            title="Chocolate Science",
                            language="hi",
                            platform_target="youtube_shorts",
                            target_duration_seconds=40,
                            auto_start_images=True,
                        ),
                        db,
                    )
                )
            assert job.status == "completed"
            assert mock_start_img.call_count == 1
            called_req = mock_start_img.call_args[0][0]
            assert called_req.project_id == job.project_id
            assert called_req.max_retries == 2


def test_pre_submit_verification_gate_rejects_mismatched_and_duplicate_prompts(tmp_path: Path):
    """Verify Pre-Generation Verification Gate rejects wrong/mismatched/duplicate prompts before any browser launch."""
    client, SessionLocal = _make_test_client(tmp_path)
    try:
        (tmp_path / "s1.png").write_bytes(VALID_PNG_BYTES)
        (tmp_path / "s2.png").write_bytes(VALID_PNG_BYTES)

        with SessionLocal() as db:
            proj = Project(title="Gate Test", topic="Test")
            db.add(proj)
            db.commit()
            db.refresh(proj)
            sc1 = Scene(project_id=proj.id, order_index=1, title="S1", video_prompt="Monkey climbs tree")
            sc2 = Scene(project_id=proj.id, order_index=2, title="S2", video_prompt="Monkey spots jar")
            db.add_all([sc1, sc2])
            db.commit()
            db.refresh(sc1)
            db.refresh(sc2)
            p_id, s1_id, s2_id = proj.id, sc1.id, sc2.id

        with patch("app.services.video_generation.video_generation_manager.settings.media_root", str(tmp_path)):
            # 1. Mismatched video_prompt against DB Scene -> 400 before browser launch
            bad_prompt = client.post(
                "/api/videos/bulk/start",
                json={
                    "project_id": p_id,
                    "scenes": [
                        {
                            "scene_id": s1_id,
                            "order_index": 1,
                            "title": "S1",
                            "video_prompt": "OLD BLUE BIRD PROMPT",
                            "image_path": "/media/s1.png",
                        }
                    ],
                },
            )
            assert bad_prompt.status_code == 400
            assert "does not match" in bad_prompt.json()["detail"].lower()

            # 2. Duplicate video_prompt across two scenes -> 400
            dup_prompt = client.post(
                "/api/videos/bulk/start",
                json={
                    "scenes": [
                        {"order_index": 1, "title": "S1", "video_prompt": "Same prompt", "image_path": "/media/s1.png"},
                        {"order_index": 2, "title": "S2", "video_prompt": "Same prompt", "image_path": "/media/s2.png"},
                    ]
                },
            )
            assert dup_prompt.status_code == 400
            assert "duplicate video_prompt" in dup_prompt.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()
