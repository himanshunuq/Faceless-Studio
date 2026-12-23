from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Asset, Project, Scene
from app.schemas import AssetRead, AssetType
from app.services.storage import delete_media_file, save_upload_file

router = APIRouter(prefix="/api/assets", tags=["assets"])


@router.get("", response_model=list[AssetRead])
def list_assets(
    project_id: int | None = None,
    asset_type: AssetType | None = None,
    db: Session = Depends(get_db),
) -> list[Asset]:
    stmt = select(Asset).order_by(Asset.created_at.desc())
    if project_id is not None:
        stmt = stmt.where(Asset.project_id == project_id)
    if asset_type is not None:
        stmt = stmt.where(Asset.asset_type == asset_type.value)
    return list(db.scalars(stmt).all())


@router.post("/upload", response_model=AssetRead, status_code=status.HTTP_201_CREATED)
async def upload_asset(
    project_id: int = Form(...),
    asset_type: AssetType = Form(...),
    source_tool: str = Form("manual_import"),
    scene_id: int | None = Form(None),
    notes: str = Form(""),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> Asset:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    if scene_id is not None:
        scene = db.get(Scene, scene_id)
        if not scene or scene.project_id != project_id:
            raise HTTPException(status_code=404, detail="Scene not found for this project")

    relative_path, size_bytes = await save_upload_file(project_id, asset_type.value, file)

    asset = Asset(
        project_id=project_id,
        scene_id=scene_id,
        asset_type=asset_type.value,
        source_tool=source_tool,
        file_name=file.filename or "asset.bin",
        file_path=relative_path,
        mime_type=file.content_type or "application/octet-stream",
        file_size_bytes=size_bytes,
        notes=notes,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return asset


@router.post("/{asset_id}/replace", response_model=AssetRead)
async def replace_asset_file(
    asset_id: int,
    source_tool: str | None = Form(None),
    notes: str | None = Form(None),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> Asset:
    """Replace an existing asset's media file while preserving its project/scene link."""
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")

    delete_media_file(asset.file_path)
    relative_path, size_bytes = await save_upload_file(asset.project_id, asset.asset_type, file)

    asset.file_name = file.filename or asset.file_name
    asset.file_path = relative_path
    asset.mime_type = file.content_type or "application/octet-stream"
    asset.file_size_bytes = size_bytes
    if source_tool is not None:
        asset.source_tool = source_tool
    if notes is not None:
        asset.notes = notes

    db.commit()
    db.refresh(asset)
    return asset


@router.delete("/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_asset(asset_id: int, db: Session = Depends(get_db)) -> None:
    asset = db.get(Asset, asset_id)
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    delete_media_file(asset.file_path)
    db.delete(asset)
    db.commit()
