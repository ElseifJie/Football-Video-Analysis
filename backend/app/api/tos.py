"""TOS preview endpoint (design doc §11.1)."""
from __future__ import annotations

from fastapi import APIRouter

from app.schemas.tos import TosPreviewRequest, TosPreviewResponse
from app.services.tos.preview import preview_directory

router = APIRouter(prefix="/tos", tags=["tos"])


@router.post("/preview", response_model=TosPreviewResponse)
def preview(request: TosPreviewRequest) -> TosPreviewResponse:
    """List & validate video files under a TOS prefix before task creation."""
    return preview_directory(request.tos_uri)
