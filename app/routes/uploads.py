"""Upload and authenticated attachment retrieval API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app import config, db, files
from app.auth import require_auth

router = APIRouter(
    prefix="/api/uploads",
    tags=["uploads"],
    dependencies=[Depends(require_auth)],
)


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_file(file: UploadFile = File(...)) -> dict[str, object]:
    """Validate and store an uploaded image or extract text from a document."""
    attachment = await files.process_upload(file)
    return {"attachment": attachment}


@router.get("/{attachment_id}")
def get_uploaded_image(attachment_id: str) -> FileResponse:
    """Serve an uploaded image attachment behind authentication."""
    att = db.get_attachment(attachment_id)
    if not att or att["kind"] != "image" or not att.get("storage_name"):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found.")

    path = config.settings.uploads_dir / att["storage_name"]
    if not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image file missing.")

    return FileResponse(path, media_type=att["mime_type"], filename=att["filename"])
