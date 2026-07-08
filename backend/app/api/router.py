"""API router aggregation (design doc §11, prefix /api/v1).

Health endpoints live outside the versioned prefix (§11.4) and are registered
directly on the app in ``main``.
"""
from __future__ import annotations

from fastapi import APIRouter

from app.api import config, matches, prompt_templates, tasks, tos

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(config.router)
api_router.include_router(tos.router)
api_router.include_router(tasks.router)
api_router.include_router(matches.router)
api_router.include_router(prompt_templates.router)
