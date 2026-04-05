from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, UploadFile

from schemas.common import NovelUploadResponse
from services.tracing import new_novel_id


router = APIRouter(prefix="/novels", tags=["novels"])


@router.post("/upload", response_model=NovelUploadResponse)
async def upload_novel(request: Request, file: UploadFile) -> NovelUploadResponse:
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    novel_id = new_novel_id()
    stored_path = request.app.state.storage.save_upload(novel_id=novel_id, filename=file.filename, content=content)
    request.app.state.persistence.register_novel_source(
        novel_id=novel_id,
        filename=file.filename,
        stored_path=str(stored_path),
        source_format=stored_path.suffix.lower().lstrip("."),
    )
    return NovelUploadResponse(
        novel_id=novel_id,
        filename=file.filename,
        stored_path=str(stored_path),
    )

