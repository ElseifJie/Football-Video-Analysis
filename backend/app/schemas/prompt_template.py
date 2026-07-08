"""Prompt template schemas (design doc §11.3)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import TZAwareModel


class PromptTemplateBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    content: str = Field(..., min_length=1)


class PromptTemplateCreate(PromptTemplateBase):
    is_default: bool = False


class PromptTemplateUpdate(PromptTemplateBase):
    version: int = Field(..., ge=1, description="Version read by the editor")


class PromptTemplateOut(TZAwareModel):
    id: str
    name: str
    content: str
    version: int
    is_default: bool
    created_at: datetime
    updated_at: datetime
