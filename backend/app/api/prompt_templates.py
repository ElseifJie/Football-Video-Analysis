"""Prompt template CRUD (design doc §11.3)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.api.deps import db_session
from app.core.errors import PromptNotFoundError, PromptVersionConflictError
from app.models.prompt_template import PromptTemplate
from app.schemas.prompt_template import (
    PromptTemplateCreate,
    PromptTemplateOut,
    PromptTemplateUpdate,
)

router = APIRouter(prefix="/prompt-templates", tags=["prompt-templates"])


@router.get("", response_model=list[PromptTemplateOut])
def list_templates(db: Session = Depends(db_session)) -> list[PromptTemplate]:
    rows = db.scalars(select(PromptTemplate).order_by(PromptTemplate.name))
    return list(rows)


@router.post("", response_model=PromptTemplateOut, status_code=201)
def create_template(body: PromptTemplateCreate, db: Session = Depends(db_session)) -> PromptTemplate:
    tpl = PromptTemplate(
        id=uuid.uuid4().hex,
        name=body.name,
        content=body.content,
        version=1,
        is_default=body.is_default,
    )
    if body.is_default:
        _clear_other_defaults(db)
    db.add(tpl)
    db.flush()
    return tpl


@router.get("/{template_id}", response_model=PromptTemplateOut)
def get_template(template_id: str, db: Session = Depends(db_session)) -> PromptTemplate:
    tpl = db.get(PromptTemplate, template_id)
    if tpl is None:
        raise PromptNotFoundError(f"template {template_id} not found")
    return tpl


@router.put("/{template_id}", response_model=PromptTemplateOut)
def update_template(
    template_id: str,
    body: PromptTemplateUpdate,
    db: Session = Depends(db_session),
) -> PromptTemplate:
    tpl = db.get(PromptTemplate, template_id)
    if tpl is None:
        raise PromptNotFoundError(f"template {template_id} not found")
    if tpl.version != body.version:
        raise PromptVersionConflictError(
            f"template {template_id} was modified; reload it before saving"
        )
    tpl.name = body.name
    tpl.content = body.content
    tpl.version += 1
    db.flush()
    return tpl


@router.delete("/{template_id}", status_code=204)
def delete_template(
    template_id: str,
    db: Session = Depends(db_session),
    force: bool = Query(default=False, description="allow deleting the default template"),
):
    tpl = db.get(PromptTemplate, template_id)
    if tpl is None:
        raise PromptNotFoundError(f"template {template_id} not found")
    if tpl.is_default and not force:
        raise PromptVersionConflictError("cannot delete the default template; set another default first")
    db.delete(tpl)
    db.flush()


@router.post("/{template_id}/set-default", response_model=PromptTemplateOut)
def set_default(template_id: str, db: Session = Depends(db_session)) -> PromptTemplate:
    tpl = db.get(PromptTemplate, template_id)
    if tpl is None:
        raise PromptNotFoundError(f"template {template_id} not found")
    _clear_other_defaults(db, except_id=template_id)
    tpl.is_default = True
    db.flush()
    return tpl


def _clear_other_defaults(db: Session, except_id: str | None = None) -> None:
    stmt = update(PromptTemplate).where(PromptTemplate.is_default.is_(True))
    if except_id:
        stmt = stmt.where(PromptTemplate.id != except_id)
    stmt = stmt.values(is_default=False)
    db.execute(stmt)
