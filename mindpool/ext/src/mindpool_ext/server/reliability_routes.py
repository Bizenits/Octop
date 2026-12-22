"""Routes of batch 16: record-body storage, server instances and model channels."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .access import admin_user
from .blobstore import StorageError, StorageSettings
from .runtime import ServerRuntime

admin = APIRouter(prefix="/api/mindpool/admin", tags=["mindpool-admin"])


def _rt(request: Request) -> ServerRuntime:
    return ServerRuntime.of(request)


def _refuse(message: str, status: int = 400) -> JSONResponse:
    return JSONResponse(status_code=status, content={"message": message})


@admin.get("/storage", summary="Where work-record bodies are kept, and how many are where")
async def storage(request: Request, _: Any = Depends(admin_user)) -> Any:
    rt = _rt(request)
    return {
        "settings": rt.storage.public(),
        "counts": rt.storage.counts(),
        "migration": rt.storage.migration,
    }


@admin.put("/storage", summary="Keep new record bodies in a folder or S3-compatible storage")
async def put_storage(
    body: StorageSettings, request: Request, user: Any = Depends(admin_user)
) -> Any:
    rt = _rt(request)
    try:
        return {"settings": rt.storage.save(body, int(user.id)), "counts": rt.storage.counts()}
    except StorageError as exc:
        return _refuse(str(exc))


class MigrateBody(BaseModel):
    to: str = Field(pattern="^(store|db)$")


@admin.post("/storage/migrate", summary="Move existing record bodies out to the store, or back")
async def migrate(body: MigrateBody, request: Request, _: Any = Depends(admin_user)) -> Any:
    rt = _rt(request)
    try:
        rt.storage.start_migration(body.to)
    except StorageError as exc:
        return _refuse(str(exc), 409)
    return {"migration": rt.storage.migration}


@admin.get("/cluster", summary="Server instances, background-job leases and model channels")
async def cluster(request: Request, _: Any = Depends(admin_user)) -> Any:
    rt = _rt(request)
    return {
        "me": rt.cluster.me,
        "instances": rt.cluster.instances(),
        "leases": rt.cluster.leases(),
        "channels": rt.breaker.view(),
    }
