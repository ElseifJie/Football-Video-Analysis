"""System configuration API endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from app.core.config import settings

router = APIRouter(prefix="/config", tags=["config"])


@router.get("/preprocessing-defaults")
def get_preprocessing_defaults():
    """Return default video preprocessing configuration from environment."""
    defaults = {
        "mode": settings.ark_video_preprocess_mode,
    }
    if settings.ark_video_preprocess_mode == "token_budget":
        defaults["max_video_tokens"] = settings.ark_max_video_tokens
        defaults["min_frames"] = settings.ark_min_frames
    else:
        defaults["fps"] = settings.ark_video_fps
    return defaults


@router.get("/models")
def get_models():
    """Return the list of selectable analysis models from environment.

    Each entry is ``{"id": ..., "name": ...}``. Falls back to a single entry
    built from ``ARK_MODEL_ID`` when ``ARK_MODEL_OPTIONS`` is unset/invalid.
    """
    return settings.model_options
