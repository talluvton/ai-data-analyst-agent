"""Workspace routes: create (upload), read, delete, reset, suggestions and relationship edits."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Response, UploadFile, status

from app.agent.session import ai_complete
from app.agent.suggestions import generate_suggestions, refresh_suggestions
from app.api.deps import get_app_settings, get_store
from app.config import Settings
from app.data.ingestion import UploadedFile
from app.errors import FileTooLargeError, TooManyFilesError, TurnInProgressError
from app.models.chat import SuggestionsResponse, WorkspaceState
from app.models.relationships import Relationship, RelationshipCreate, RelationshipUpdate
from app.models.workspace import WorkspaceOverview
from app.workspaces import Workspace, WorkspaceStore

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])

Store = Annotated[WorkspaceStore, Depends(get_store)]
AppSettings = Annotated[Settings, Depends(get_app_settings)]
NO_CONTENT = status.HTTP_204_NO_CONTENT


async def _read_uploads(files: list[UploadFile], settings: Settings) -> list[UploadedFile]:
    if len(files) > settings.max_files:  # before reading anything into memory
        raise TooManyFilesError(f"Upload at most {settings.max_files} CSV files per workspace.")
    limit = int(settings.max_file_mb * 1024 * 1024)
    out = []
    for f in files:
        data = await f.read(limit + 1)
        if len(data) > limit:
            raise FileTooLargeError(f"'{f.filename}' is larger than {settings.max_file_mb:g} MB.")
        out.append(UploadedFile(name=f.filename or "upload.csv", data=data))
    return out


@router.post("", status_code=status.HTTP_201_CREATED, response_model=WorkspaceOverview)
async def create_workspace(
    store: Store, settings: AppSettings, files: Annotated[list[UploadFile], File()]
) -> WorkspaceOverview:
    ws = await store.create(await _read_uploads(files, settings))
    return ws.overview()


@router.get("/{workspace_id}", response_model=WorkspaceState)
async def get_workspace(workspace_id: str, store: Store) -> WorkspaceState:
    ws = store.get(workspace_id)
    return WorkspaceState(overview=ws.overview(), messages=ws.transcript)


@router.delete("/{workspace_id}", status_code=NO_CONTENT)
async def delete_workspace(workspace_id: str, store: Store) -> Response:
    await store.delete(workspace_id)
    return Response(status_code=NO_CONTENT)


@router.post("/{workspace_id}/reset", status_code=NO_CONTENT)
async def reset_conversation(workspace_id: str, store: Store) -> Response:
    store.get(workspace_id).reset_conversation()
    return Response(status_code=NO_CONTENT)


@router.get("/{workspace_id}/suggestions", response_model=SuggestionsResponse)
async def get_suggestions(
    workspace_id: str, store: Store, settings: AppSettings
) -> SuggestionsResponse:
    """Generated once per workspace (one optional tool-less AI call), then cached."""
    ws = store.get(workspace_id)
    async with ws.lock:
        if ws.suggestions is None:
            use_ai = settings.ai_suggestions and settings.anthropic_api_key is not None

            async def call(prompt: str) -> str:
                return await ai_complete(ws, settings, prompt)

            ws.suggestions = await ws.track(
                generate_suggestions(
                    ws.profiles, ws.relationships, ws.findings, call if use_ai else None
                )
            )
    return SuggestionsResponse(suggestions=ws.suggestions)


def _ensure_idle(ws: Workspace) -> None:
    if ws.busy:
        raise TurnInProgressError(
            "Relationships cannot change while the agent is answering. Try again when it finishes."
        )


def _after_relationship_change(ws: Workspace, rel: Relationship) -> Relationship:
    """Refresh cached suggestions deterministically (no AI call)."""
    if ws.suggestions is not None:
        ws.suggestions = refresh_suggestions(
            ws.suggestions,
            ws.profiles,
            ws.relationships,
            ws.findings,
            [(rel.from_table, rel.to_table)],
        )
    return rel


@router.post(
    "/{workspace_id}/relationships",
    status_code=status.HTTP_201_CREATED,
    response_model=Relationship,
)
async def add_relationship(
    workspace_id: str, body: RelationshipCreate, store: Store
) -> Relationship:
    ws = store.get(workspace_id)
    _ensure_idle(ws)
    return _after_relationship_change(ws, await ws.add_relationship(body))


@router.patch("/{workspace_id}/relationships/{rel_id}", response_model=Relationship)
async def update_relationship(
    workspace_id: str, rel_id: str, body: RelationshipUpdate, store: Store
) -> Relationship:
    ws = store.get(workspace_id)
    _ensure_idle(ws)
    return _after_relationship_change(ws, await ws.update_relationship(rel_id, body))
