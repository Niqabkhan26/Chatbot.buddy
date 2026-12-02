"""Upload validation, image storage, and document text extraction (PDF, TXT, DOCX)."""

from __future__ import annotations

import base64
import io
import uuid
from pathlib import Path
from typing import Any

from docx import Document
from fastapi import HTTPException, UploadFile, status
from pypdf import PdfReader

from app import db
from app.config import MAX_EXTRACTED_FILE_CHARS, MAX_UPLOAD_BYTES, settings

IMAGE_EXTENSIONS: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".jfif": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

MIME_TO_IMAGE_EXT: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

TEXT_EXTENSIONS: dict[str, str] = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
}

DOC_EXTENSIONS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _verify_image_magic(raw: bytes, ext: str) -> bool:
    if ext == ".png":
        return raw.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in {".jpg", ".jpeg", ".jfif"}:
        return raw.startswith(b"\xff\xd8\xff")
    if ext == ".gif":
        return raw.startswith((b"GIF87a", b"GIF89a"))
    if ext == ".webp":
        return len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"
    return False


async def _read_upload_bounded(upload: UploadFile) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await upload.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"File exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MB upload limit.",
            )
        chunks.append(chunk)
    data = b"".join(chunks)
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    return data


def _truncate_text(text: str) -> str:
    clean = text.strip()
    if len(clean) <= MAX_EXTRACTED_FILE_CHARS:
        return clean
    return (
        clean[:MAX_EXTRACTED_FILE_CHARS]
        + f"\n\n[Truncated to first {MAX_EXTRACTED_FILE_CHARS:,} characters]"
    )


def _extract_pdf_text(raw: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(raw))
        pages: list[str] = []
        for idx, page in enumerate(reader.pages, start=1):
            page_text = (page.extract_text() or "").strip()
            if page_text:
                pages.append(f"--- Page {idx} ---\n{page_text}")
        extracted = _truncate_text("\n\n".join(pages))
        if not extracted:
            raise HTTPException(
                status_code=422,
                detail="No readable text found in PDF (scanned image PDFs can be uploaded as images).",
            )
        return extracted
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail="Could not read PDF file. Ensure it is valid and not password-protected.",
        ) from exc


def _extract_docx_text(raw: bytes) -> str:
    try:
        doc = Document(io.BytesIO(raw))
        parts: list[str] = []
        for para in doc.paragraphs:
            text = para.text.strip()
            if text:
                parts.append(text)
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
        extracted = _truncate_text("\n".join(parts))
        if not extracted:
            raise HTTPException(
                status_code=422,
                detail="No text content found in DOCX file.",
            )
        return extracted
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail="Could not read DOCX file.",
        ) from exc


def _extract_plain_text(raw: bytes) -> str:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", errors="replace")
    extracted = _truncate_text(text)
    if not extracted:
        raise HTTPException(
            status_code=422,
            detail="Text file has no readable content.",
        )
    return extracted


async def process_upload(upload: UploadFile) -> dict[str, Any]:
    """Validate, process, and persist an uploaded image or document."""
    raw_name = Path(upload.filename or "upload").name
    ext = Path(raw_name).suffix.lower()
    if not ext and upload.content_type:
        ext = MIME_TO_IMAGE_EXT.get(upload.content_type.split(";")[0].strip().lower(), "")
        if ext:
            raw_name = f"{raw_name}{ext}"
    raw = await _read_upload_bounded(upload)
    att_id = str(uuid.uuid4())

    if ext in IMAGE_EXTENSIONS:
        if not _verify_image_magic(raw, ext):
            raise HTTPException(
                status_code=422,
                detail="File content does not match the image extension.",
            )
        mime_type = IMAGE_EXTENSIONS[ext]
        storage_name = f"{att_id}{ext}"
        settings.uploads_dir.mkdir(parents=True, exist_ok=True)
        (settings.uploads_dir / storage_name).write_bytes(raw)
        return db.create_attachment(
            attachment_id=att_id,
            kind="image",
            filename=raw_name,
            mime_type=mime_type,
            size_bytes=len(raw),
            storage_name=storage_name,
        )

    if ext in DOC_EXTENSIONS:
        mime_type = DOC_EXTENSIONS[ext]
        extracted = _extract_pdf_text(raw) if ext == ".pdf" else _extract_docx_text(raw)
        return db.create_attachment(
            attachment_id=att_id,
            kind="file",
            filename=raw_name,
            mime_type=mime_type,
            size_bytes=len(raw),
            extracted_text=extracted,
        )

    if ext in TEXT_EXTENSIONS:
        mime_type = TEXT_EXTENSIONS[ext]
        extracted = _extract_plain_text(raw)
        return db.create_attachment(
            attachment_id=att_id,
            kind="file",
            filename=raw_name,
            mime_type=mime_type,
            size_bytes=len(raw),
            extracted_text=extracted,
        )

    raise HTTPException(
        status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        detail="Unsupported file type. Allowed: PNG, JPG, WEBP, GIF, PDF, TXT, MD, CSV, DOCX.",
    )


def image_to_data_url(storage_name: str, mime_type: str) -> str | None:
    """Read an uploaded image from disk and return a base64 data URL for multimodal LLM calls."""
    if not storage_name:
        return None
    path = settings.uploads_dir / storage_name
    if not path.is_file():
        return None
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{b64}"
