"""Settings, switching and moving of record-body storage, and the instance heartbeat."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime
from typing import Any

import httpx

from . import blobstore
from .blobstore import Blobs, StorageError, StorageSettings

logger = logging.getLogger(__name__)

PREVIOUS_NAME = "storage_previous"
TICK = 60


class Storage:
    def __init__(self, rt: Any) -> None:
        self.rt = rt
        self._version = -1
        self._task: asyncio.Task[None] | None = None
        self.migration: dict[str, Any] = {"running": False}

    # settings
    def settings(self) -> StorageSettings:
        body, _ = self.rt.store.get_policy(blobstore.SETTINGS_NAME)
        return StorageSettings.model_validate(body) if body else StorageSettings()

    def public(self) -> dict[str, Any]:
        s = self.settings().model_dump()
        s["has_secret"] = bool(s.pop("secret_key"))
        return s

    def _blobs(self, s: StorageSettings) -> Blobs:
        return Blobs(s, self.rt.orgsync._unseal(s.secret_key) if s.secret_key else "")

    def save(self, s: StorageSettings, user_id: int, *, check: bool = True) -> dict[str, Any]:
        old = self.settings()
        if s.kind == "s3" and not s.secret_key and s.access_key == old.access_key:
            s.secret_key = old.secret_key
        elif s.secret_key and s.secret_key != old.secret_key:
            s.secret_key = self.rt.orgsync._seal(s.secret_key)
        if s.kind == "files" and not s.directory.startswith("/") and ":" not in s.directory[:3]:
            raise StorageError("目录要写绝对路径")
        if s.kind == "s3" and not (s.endpoint.startswith(("http://", "https://")) and s.bucket):
            raise StorageError("请填写以 http:// 或 https:// 开头的地址和存储桶")
        if check and s.kind != "db":
            try:
                self._blobs(s).check()
            except (StorageError, OSError, httpx.HTTPError) as exc:
                raise StorageError(f"试写失败：{exc}") from exc
        if old.kind != "db" and old.model_dump() != s.model_dump():
            # Bodies already written there are still read from there.
            prev, _ = self.rt.store.get_policy(PREVIOUS_NAME)
            items = [x for x in (prev or {}).get("items", []) if x != old.model_dump()]
            self.rt.store.put_policy(
                {"items": [old.model_dump(), *items][:3]}, user_id, name=PREVIOUS_NAME
            )
        self.rt.store.put_policy(s.model_dump(), user_id, name=blobstore.SETTINGS_NAME)
        self.apply(force=True)
        return self.public()

    def apply(self, force: bool = False) -> None:
        """Use the saved settings; cheap when nothing changed."""
        _, version = self.rt.store.get_policy(blobstore.SETTINGS_NAME)
        if version == self._version and not force:
            return
        self._version = version
        s = self.settings()
        prev, _ = self.rt.store.get_policy(PREVIOUS_NAME)
        previous = [
            self._blobs(StorageSettings.model_validate(x)) for x in (prev or {}).get("items", [])
        ]
        blobstore.activate(self._blobs(s), previous)

    def counts(self) -> dict[str, int]:
        with self.rt.server.services.db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN body LIKE ? THEN 1 ELSE 0 END), 0) "
                "AS ext FROM mindpool_records",
                ('{"$ref"%',),
            ).fetchone()
        d = dict(row)
        return {
            "records": int(d["n"]),
            "outside": int(d["ext"]),
            "inside": int(d["n"]) - int(d["ext"]),
        }

    # moving existing bodies
    def start_migration(self, to: str) -> None:
        if self.migration.get("running"):
            raise StorageError("正在搬，请稍等")
        target = blobstore.active()
        if to == "store" and (target is None or not target.external):
            raise StorageError("先把存储设为文件夹或对象存储")
        if not self.rt.cluster.lead("storage-migrate", 3600):
            raise StorageError("另一台服务器正在搬")
        self.migration = {"running": True, "to": to, "moved": 0, "failed": 0, "error": ""}
        task = asyncio.create_task(self._migrate(to))
        self.rt.ops._tasks.add(task)
        task.add_done_callback(self.rt.ops._tasks.discard)

    async def _migrate(self, to: str) -> None:
        try:
            while True:
                batch = await asyncio.to_thread(self.rt.store.body_batch, to == "store", 200)
                if not batch:
                    break
                progressed = 0
                for rid, ts, raw in batch:
                    try:
                        if to == "store":
                            new = await asyncio.to_thread(blobstore.externalize, rid, ts, raw)
                        else:
                            new = await asyncio.to_thread(blobstore.body_text, raw)
                            if '"missing_body"' in new:
                                raise StorageError("正文找不到了")
                        await asyncio.to_thread(self.rt.store.set_body, rid, new)
                        if to == "db":
                            await asyncio.to_thread(blobstore.drop, [raw])
                        self.migration["moved"] += 1
                        progressed += 1
                    except Exception as exc:
                        self.migration["failed"] += 1
                        self.migration["error"] = str(exc)[:300]
                if not progressed:
                    break  # everything left fails; stop instead of looping
        finally:
            self.migration["running"] = False
            self.rt.cluster.release("storage-migrate")

    # the instance's own loop
    def start(self) -> None:
        self.apply(force=True)
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        from ..version import product_version
        from .health import gateway_alert

        ticks = 0
        while True:
            try:
                await asyncio.to_thread(self.rt.cluster.heartbeat, product_version())
                await asyncio.to_thread(self.apply)
                # Every five minutes, on one instance: alert on a high failure rate.
                if ticks % 5 == 0 and self.rt.cluster.lead("gateway-watch", TICK * 6):
                    tz = self.rt.local_midnight().tzinfo
                    hour = datetime.now(tz).strftime("%Y-%m-%dT%H")
                    found = await asyncio.to_thread(gateway_alert, self.rt, hour)
                    if found:
                        self.rt.alerts.notify(*found)
                # Every ten minutes, on one instance: embed newly adopted knowledge.
                if ticks % 10 == 0 and self.rt.cluster.lead("knowledge-vectors", TICK * 12):
                    try:
                        await asyncio.to_thread(self.rt.knowledge.index_vectors)
                    except Exception as exc:  # noqa: BLE001 - try again next round
                        logger.warning("mindpool knowledge: embedding items failed: %s", exc)
                ticks += 1
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("mindpool heartbeat failed")
            await asyncio.sleep(TICK)
