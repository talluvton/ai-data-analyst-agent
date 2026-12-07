"""Request dependencies: the per-app settings and workspace store (held on app.state)."""

from __future__ import annotations

from fastapi import Request

from app.config import Settings
from app.workspaces import WorkspaceStore


def get_store(request: Request) -> WorkspaceStore:
    store: WorkspaceStore = request.app.state.store
    return store


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings
