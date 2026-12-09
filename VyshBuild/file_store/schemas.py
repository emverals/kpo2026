"""Модели ответов File Store."""

from __future__ import annotations

from pydantic import BaseModel


class ArtifactOut(BaseModel):
    artifact_id: str
    filename: str
    content_type: str
    size: int
    sha256: str
    created_at: str
