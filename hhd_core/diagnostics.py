# -*- coding: utf-8 -*-
"""System diagnostics and safe task-recovery helpers for HHD Muse."""

from __future__ import annotations

import os
import shutil
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from fastapi import HTTPException, Request

from hhd_core import APP_DIR, DATA_DIR, OUTPUTS_DIR, get_app_version


def _path_info(path: Path) -> Dict[str, Any]:
    try:
        usage = shutil.disk_usage(path if path.exists() else path.parent)
        return {
            "path": str(path),
            "exists": path.exists(),
            "free_gb": round(usage.free / (1024**3), 2),
            "total_gb": round(usage.total / (1024**3), 2),
        }
    except OSError as exc:
        return {"path": str(path), "exists": path.exists(), "error": str(exc)}


def collect_system_diagnostics() -> Dict[str, Any]:
    """Return non-secret health information suitable for the local UI."""
    ffmpeg = APP_DIR / "ffmpeg" / "bin" / "ffmpeg.exe"
    ffprobe = APP_DIR / "ffmpeg" / "bin" / "ffprobe.exe"
    chrome = APP_DIR / "pro_engine" / "chrome" / "chrome.exe"
    node = APP_DIR / "pro_engine" / "app" / "node.exe"
    checks = {
        "python": sys.executable,
        "ffmpeg": {"path": str(ffmpeg), "exists": ffmpeg.is_file()},
        "ffprobe": {"path": str(ffprobe), "exists": ffprobe.is_file()},
        "chromium": {"path": str(chrome), "exists": chrome.is_file()},
        "node": {"path": str(node), "exists": node.is_file()},
        "database": {"path": str(DATA_DIR / "muse_tool.sqlite3"), "exists": (DATA_DIR / "muse_tool.sqlite3").is_file()},
    }
    return {
        "ok": True,
        "app_version": get_app_version(),
        "checked_at": round(time.time(), 3),
        "hostname": socket.gethostname(),
        "python_version": sys.version.split()[0],
        "checks": checks,
        "storage": {
            "data": _path_info(DATA_DIR),
            "outputs": _path_info(OUTPUTS_DIR),
            "app": _path_info(APP_DIR),
        },
        "warnings": [
            "Ổ đĩa còn dưới 10 GB — nên dọn cache trước khi render."
            for p in (DATA_DIR, OUTPUTS_DIR)
            if _path_info(p).get("free_gb", 999) < 10
        ],
    }


def _recover_stale_tasks(max_age_minutes: int) -> Dict[str, Any]:
    """Reset stale active tasks when the database schema supports it."""
    from backend import database

    cutoff = time.time() - max_age_minutes * 60
    recovered = []
    with database._db_lock:
        conn = database.get_conn()
        try:
            rows = conn.execute(
                "SELECT id, updated_at FROM tasks WHERE archived = 0 AND status IN "
                "('connecting_account','opening_chat','sending','generating','downloading')"
            ).fetchall()
            for task_id, updated_at in rows:
                try:
                    parsed = datetime.fromisoformat(str(updated_at).replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    stamp = parsed.timestamp()
                except Exception:
                    continue
                if stamp >= cutoff:
                    continue
                conn.execute(
                    "UPDATE tasks SET status = 'queued', phase = 'queued', account_id = NULL, "
                    "error = ?, updated_at = ? WHERE id = ?",
                    ("Tác vụ được đưa lại vào hàng đợi sau khi quá thời gian heartbeat.", database.now_iso(), task_id),
                )
                recovered.append(str(task_id))
            if recovered:
                conn.commit()
        finally:
            conn.close()
    return {"ok": True, "recovered_count": len(recovered), "task_ids": recovered}


def register_diagnostics_routes(app) -> None:
    if getattr(app.state, "hhd_diagnostics_routes_registered", False):
        return

    @app.get("/api/hhd/diagnostics/system")
    async def api_system_diagnostics():
        return collect_system_diagnostics()

    @app.post("/api/hhd/diagnostics/recover-stale")
    async def api_recover_stale(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        minutes = max(10, min(24 * 60, int((body or {}).get("max_age_minutes") or 60)))
        try:
            return _recover_stale_tasks(minutes)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Không thể phục hồi task treo: {exc}") from exc

    app.state.hhd_diagnostics_routes_registered = True
