from fastapi import APIRouter, Depends, Header, status
from sqlalchemy.orm import Session, sessionmaker

from app.database import get_db
from app.schemas import (
    BulkVideoJobRead,
    BulkVideoSceneStatusRead,
    BulkVideoStartRequest,
    VideoApproveRetryRequest,
    VideoRetryApprovalChallengeRequest,
    VideoRetryApprovalChallengeResponse,
)
from app.services.video_generation.video_generation_manager import bulk_video_manager

router = APIRouter(prefix="/api/videos/bulk", tags=["bulk-video-generation"])


def _session_factory_from_db(db: Session) -> sessionmaker:
    return sessionmaker(bind=db.get_bind(), autocommit=False, autoflush=False)


@router.get("", response_model=list[BulkVideoJobRead])
def list_bulk_video_jobs(
    project_id: int | None = None,
    db: Session = Depends(get_db),
) -> list[BulkVideoJobRead]:
    return bulk_video_manager.list_jobs(project_id, db)


@router.post("/start", response_model=BulkVideoJobRead, status_code=status.HTTP_201_CREATED)
async def start_bulk_video_generation(
    payload: BulkVideoStartRequest,
    db: Session = Depends(get_db),
) -> BulkVideoJobRead:
    return bulk_video_manager.start_job(payload, db, _session_factory_from_db(db))


@router.get("/{job_id}", response_model=BulkVideoJobRead)
def get_bulk_video_job(job_id: str, db: Session = Depends(get_db)) -> BulkVideoJobRead:
    return bulk_video_manager.get_job(job_id, db)


@router.get("/{job_id}/scenes", response_model=list[BulkVideoSceneStatusRead])
def get_bulk_video_scenes(job_id: str, db: Session = Depends(get_db)) -> list[BulkVideoSceneStatusRead]:
    return bulk_video_manager.get_job(job_id, db).scenes


@router.post("/{job_id}/pause", response_model=BulkVideoJobRead)
def pause_bulk_video_job(job_id: str, db: Session = Depends(get_db)) -> BulkVideoJobRead:
    return bulk_video_manager.pause_job(job_id, db)


@router.post("/{job_id}/cancel", response_model=BulkVideoJobRead)
def cancel_bulk_video_job(job_id: str, db: Session = Depends(get_db)) -> BulkVideoJobRead:
    return bulk_video_manager.cancel_job(job_id, db)


@router.post("/{job_id}/request-retry-approval", response_model=VideoRetryApprovalChallengeResponse)
def request_video_retry_approval(
    job_id: str,
    payload: VideoRetryApprovalChallengeRequest,
    x_studio_approval_source: str | None = Header(default=None, alias="X-Studio-Approval-Source"),
    db: Session = Depends(get_db),
) -> VideoRetryApprovalChallengeResponse:
    return bulk_video_manager.request_retry_approval(
        job_id=job_id,
        scene_number=payload.scene_number,
        operation=payload.operation,
        approval_source=x_studio_approval_source,
        db=db,
    )


@router.post("/{job_id}/approve-retry", response_model=BulkVideoJobRead)
async def approve_video_retry(
    job_id: str,
    payload: VideoApproveRetryRequest,
    x_studio_approval_source: str | None = Header(default=None, alias="X-Studio-Approval-Source"),
    db: Session = Depends(get_db),
) -> BulkVideoJobRead:
    return bulk_video_manager.approve_retry(
        job_id=job_id,
        payload=payload,
        approval_source=x_studio_approval_source,
        db=db,
        session_factory=_session_factory_from_db(db),
    )


@router.post("/{job_id}/scenes/{scene_number}/recover-download", response_model=BulkVideoJobRead)
async def recover_video_scene_download(
    job_id: str,
    scene_number: int,
    db: Session = Depends(get_db),
) -> BulkVideoJobRead:
    return await bulk_video_manager.recover_scene_download(job_id, scene_number, db)


@router.delete("/{job_id}/scenes/{scene_number}", response_model=BulkVideoJobRead)
def delete_video_scene(
    job_id: str,
    scene_number: int,
    db: Session = Depends(get_db),
) -> BulkVideoJobRead:
    return bulk_video_manager.delete_scene_video(job_id, scene_number, db, retry_now=False)


@router.post("/{job_id}/scenes/{scene_number}/delete-and-retry", response_model=BulkVideoJobRead)
async def delete_and_retry_video_scene(
    job_id: str,
    scene_number: int,
    db: Session = Depends(get_db),
) -> BulkVideoJobRead:
    return bulk_video_manager.delete_scene_video(
        job_id,
        scene_number,
        db,
        retry_now=True,
        session_factory=_session_factory_from_db(db),
    )
