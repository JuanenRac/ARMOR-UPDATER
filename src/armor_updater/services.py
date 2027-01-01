# =============================================================================
# ARMOR-UPDATER - Projects that run as a service: services.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""A manifest may declare the port, the health path and the systemd unit of a project. The updater does not stop or start anything: it says that the service has to be
restarted and what that leaves unattended, and it looks whether the service still answers on this machine. Switched off with "service_check": false in the settings."""
from __future__ import annotations

import http.client
import socket

from .registry import ProjectEntry
from .settings import load_settings
from .updater_core import PROFILE as _PROFILE

TIMEOUT_S = 2.0


def enabled() -> bool:
    env = _PROFILE.env_text("SERVICE_CHECK").strip().lower()
    if env in {"0", "false", "no"}:
        return False
    if env in {"1", "true", "yes"}:
        return True
    return load_settings().get("service_check") is not False


def name_of(entry: ProjectEntry) -> str:
    """The unit or port of the service of the project, or an empty string when its manifest declares none (or the check is switched off)."""
    if not enabled():
        return ""
    unit, port = getattr(entry, "service_systemd_unit", ""), getattr(entry, "service_port", None)
    if unit:
        return unit
    return f"port {port}" if port else ""


def answers(entry: ProjectEntry, *, host: str = "127.0.0.1") -> bool | None:
    """Whether the service answers on this machine: an HTTP 2xx on its health path, else a connection to its port. None when there is no port to ask."""
    port: int | None = getattr(entry, "service_port", None)
    if not enabled() or not port:
        return None
    try:
        if entry.service_health_path:
            connection = http.client.HTTPConnection(host, port, timeout=TIMEOUT_S)
            try:
                connection.request("GET", "/" + entry.service_health_path.lstrip("/"))
                return 200 <= connection.getresponse().status < 300
            finally:
                connection.close()
        with socket.create_connection((host, port), timeout=TIMEOUT_S):
            return True
    except (OSError, ValueError, http.client.HTTPException):
        return False
