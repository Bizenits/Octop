"""Device-token authentication for the gateway and device endpoints."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from .policy import version_tuple
from .runtime import ServerRuntime
from .store import Device, now

CLIENT_VERSION_HEADER = "X-Mindpool-Client-Version"
_TOUCH_INTERVAL = 60


class DeviceAuthError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True)
class DeviceAuth:
    device: Device


def bearer(request: Request) -> str:
    raw = request.headers.get("authorization") or ""
    scheme, _, token = raw.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def authenticate_device(request: Request, rt: ServerRuntime) -> DeviceAuth:
    token = bearer(request)
    if not token.startswith("mpd_"):
        raise DeviceAuthError(401, "unauthorized", "device token required")
    device = rt.store.device_for_token(token)
    if device is None:
        raise DeviceAuthError(401, "unauthorized", "unknown device token")
    if device.status != "active":
        raise DeviceAuthError(403, "device_revoked", "this device was revoked")
    if not rt.user_active(device.user_id):
        raise DeviceAuthError(403, "user_disabled", "this account is disabled")
    client_version = request.headers.get(CLIENT_VERSION_HEADER, "")
    policy, _ = rt.policy(device.mode)
    if client_version and version_tuple(client_version) < version_tuple(policy.min_client_version):
        raise DeviceAuthError(
            426, "upgrade_required", f"client {policy.min_client_version} or newer required"
        )
    if now() - device.last_seen_at >= _TOUCH_INTERVAL:
        rt.store.touch_device(device.device_id, client_version or None)
    return DeviceAuth(device=device)
