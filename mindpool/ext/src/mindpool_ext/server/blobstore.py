"""Where work-record bodies live (batch 16): the database, a folder, or S3-compatible storage.

Full-text records are the biggest thing the server keeps. With storage set to a
folder (for example a NAS share every server instance mounts) or to an
S3-compatible bucket (MinIO, Ceph, Tencent COS, Alibaba OSS, AWS S3), a new
record's body is written there and the database keeps a small reference
``{"$ref": "<key>"}``. Listing columns (time, project, title, question start)
stay in the database, so pages that list records do not touch the store.

Reading resolves the reference wherever a body is read. Retention purges and
data deletion remove the stored bodies too. ``migrate`` moves existing bodies
out to the store, or back into the database.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlparse

import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

SETTINGS_NAME = "storage"
REF = "$ref"


class StorageSettings(BaseModel):
    kind: Literal["db", "files", "s3"] = Field(default="db")
    directory: str = Field(default="", max_length=500, description="For files: an absolute path.")
    endpoint: str = Field(default="", max_length=500, description="For s3: https://host[:port].")
    bucket: str = Field(default="", max_length=200)
    region: str = Field(default="us-east-1", max_length=60)
    access_key: str = Field(default="", max_length=200)
    secret_key: str = Field(default="", max_length=500, description="Write-only.")
    prefix: str = Field(default="mindpool/", max_length=200)


class StorageError(Exception):
    pass


# ── S3 signature version 4 ───────────────────────────────────────────────────


def _hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def sign_v4(
    method: str,
    url: str,
    headers: dict[str, str],
    payload_hash: str,
    *,
    access_key: str,
    secret_key: str,
    region: str,
    amz_date: str,
    service: str = "s3",
) -> str:
    """The Authorization header for a request; ``headers`` must hold every signed header."""
    u = urlparse(url)
    path = quote(u.path or "/", safe="/-_.~")
    query = "&".join(
        sorted(
            f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}"
            for k, _, v in (p.partition("=") for p in u.query.split("&") if p)
        )
    )
    names = sorted(k.lower() for k in headers)
    canon_headers = "".join(f"{k}:{' '.join(headers[_orig(headers, k)].split())}\n" for k in names)
    signed = ";".join(names)
    canonical = "\n".join([method, path, query, canon_headers, signed, payload_hash])
    day = amz_date[:8]
    scope = f"{day}/{region}/{service}/aws4_request"
    to_sign = "\n".join(
        ["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(canonical.encode()).hexdigest()]
    )
    key = _hmac(("AWS4" + secret_key).encode(), day)
    for part in (region, service, "aws4_request"):
        key = _hmac(key, part)
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    return (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{scope}, "
        f"SignedHeaders={signed}, Signature={signature}"
    )


def _orig(headers: dict[str, str], lower: str) -> str:
    return next(k for k in headers if k.lower() == lower)


# ── stores ───────────────────────────────────────────────────────────────────


class Blobs:
    """One configured store; ``kind == "db"`` keeps bodies in the database."""

    def __init__(self, s: StorageSettings, secret: str = "", http: httpx.Client | None = None):
        self.s = s
        self._secret = secret
        self._http = http

    @property
    def external(self) -> bool:
        return self.s.kind in ("files", "s3")

    def _path(self, key: str) -> Path:
        root = Path(self.s.directory)
        target = (root / key).resolve()
        if not str(target).startswith(str(root.resolve())):
            raise StorageError("bad key")
        return target

    def _url(self, key: str) -> str:
        return f"{self.s.endpoint.rstrip('/')}/{self.s.bucket}/{self.s.prefix}{key}"

    def _s3(self, method: str, key: str, data: bytes = b"") -> httpx.Response:
        url = self._url(key)
        amz_date = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        payload_hash = hashlib.sha256(data).hexdigest()
        headers = {
            "host": urlparse(url).netloc,
            "x-amz-date": amz_date,
            "x-amz-content-sha256": payload_hash,
        }
        headers["Authorization"] = sign_v4(
            method,
            url,
            dict(headers),
            payload_hash,
            access_key=self.s.access_key,
            secret_key=self._secret,
            region=self.s.region or "us-east-1",
            amz_date=amz_date,
        )
        http = self._http or httpx.Client(timeout=30.0)
        try:
            return http.request(method, url, content=data or None, headers=headers)
        finally:
            if self._http is None:
                http.close()

    def put(self, key: str, data: bytes) -> None:
        if self.s.kind == "files":
            p = self._path(key)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(p.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(p)
        elif self.s.kind == "s3":
            r = self._s3("PUT", key, data)
            if r.status_code >= 300:
                raise StorageError(f"存储服务写入失败：HTTP {r.status_code} {r.text[:200]}")
        else:
            raise StorageError("正文存在数据库里")

    def get(self, key: str) -> bytes:
        if self.s.kind == "files":
            try:
                return self._path(key).read_bytes()
            except FileNotFoundError:
                raise StorageError(f"找不到正文 {key}") from None
        if self.s.kind == "s3":
            r = self._s3("GET", key)
            if r.status_code >= 300:
                raise StorageError(f"存储服务读取失败：HTTP {r.status_code}")
            return r.content
        raise StorageError("正文存在数据库里")

    def delete(self, key: str) -> None:
        if self.s.kind == "files":
            self._path(key).unlink(missing_ok=True)
        elif self.s.kind == "s3":
            r = self._s3("DELETE", key)
            if r.status_code >= 300 and r.status_code != 404:
                raise StorageError(f"存储服务删除失败：HTTP {r.status_code}")

    def check(self) -> None:
        """Write, read and delete a small test object."""
        key = "check/mindpool-check.txt"
        self.put(key, b"ok")
        if self.get(key) != b"ok":
            raise StorageError("读回的内容不一致")
        self.delete(key)


# The store bodies are resolved with, set by the server runtime.
_active: Blobs | None = None
# Bodies whose reference names another store (moved settings) are read from here.
_previous: list[Blobs] = []


def activate(blobs: Blobs | None, previous: list[Blobs] | None = None) -> None:
    global _active, _previous
    _active = blobs
    _previous = previous or []


def active() -> Blobs | None:
    return _active


def record_key(rid: str, ts: int) -> str:
    month = datetime.fromtimestamp(ts, UTC).strftime("%Y-%m")
    return f"records/{month}/{hashlib.sha256(rid.encode()).hexdigest()[:40]}.json"


def ref_of(raw: str | None) -> str:
    """The stored key when ``raw`` is a reference, else ""."""
    if not raw or not raw.startswith('{"$ref"'):
        return ""
    try:
        return str(json.loads(raw).get(REF) or "")
    except ValueError:
        return ""


def externalize(rid: str, ts: int, text: str) -> str:
    """What to keep in the database for a body: the text, or a reference to the store."""
    blobs = _active
    if blobs is None or not blobs.external:
        return text
    key = record_key(rid, ts)
    blobs.put(key, text.encode("utf-8"))
    return json.dumps({REF: key})


def body_text(raw: str | None) -> str:
    key = ref_of(raw)
    if not key:
        return raw or "{}"
    for blobs in [b for b in (_active, *_previous) if b is not None and b.external]:
        try:
            return blobs.get(key).decode("utf-8")
        except StorageError:
            continue
        except httpx.HTTPError:
            continue
    logger.warning("mindpool: record body %s not found in the store", key)
    return json.dumps({"missing_body": True})


def body_of(raw: str | None) -> dict[str, Any]:
    try:
        data = json.loads(body_text(raw))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def drop(raws: list[str]) -> int:
    """Delete the stored bodies these database values refer to."""
    stores = [b for b in (_active, *_previous) if b is not None and b.external]
    n = 0
    for raw in raws:
        key = ref_of(raw)
        if not key:
            continue
        for blobs in stores:  # the body may be in a store used before a change
            try:
                blobs.delete(key)
            except (StorageError, httpx.HTTPError, OSError):
                logger.warning("mindpool: could not delete stored body %s", key)
        n += 1
    return n
