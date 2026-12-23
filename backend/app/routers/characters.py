from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import CharacterProfile
from app.schemas import CharacterCreate, CharacterRead
from app.services.storage import delete_media_file, save_character_image

router = APIRouter(prefix="/api/characters", tags=["characters"])


@router.get("", response_model=list[CharacterRead])
def list_characters(db: Session = Depends(get_db)) -> list[CharacterProfile]:
    return list(db.scalars(select(CharacterProfile).order_by(CharacterProfile.name.asc())).all())


@router.post("", response_model=CharacterRead, status_code=status.HTTP_201_CREATED)
def create_character(payload: CharacterCreate, db: Session = Depends(get_db)) -> CharacterProfile:
    existing = db.scalar(select(CharacterProfile).where(CharacterProfile.name == payload.name))
    if existing:
        raise HTTPException(status_code=409, detail="Character profile with this name already exists")
    char = CharacterProfile(
        name=payload.name,
        description=payload.description,
        visual_style=payload.visual_style,
    )
    db.add(char)
    db.commit()
    db.refresh(char)
    return char


@router.post("/{character_id}/reference-image", response_model=CharacterRead)
async def upload_character_reference(
    character_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> CharacterProfile:
    char = db.get(CharacterProfile, character_id)
    if not char:
        raise HTTPException(status_code=404, detail="Character not found")
    if char.reference_image_path:
        delete_media_file(char.reference_image_path)
    char.reference_image_path = await save_character_image(character_id, file)
    db.commit()
    db.refresh(char)
    return char


@router.delete("/{character_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_character(character_id: int, db: Session = Depends(get_db)) -> None:
    char = db.get(CharacterProfile, character_id)
    if not char:
        raise HTTPException(status_code=404, detail="Character not found")
    db.delete(char)
    db.commit()
