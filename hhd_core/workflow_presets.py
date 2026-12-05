# -*- coding: utf-8 -*-
"""Reusable, validated one-click workflow presets."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any, Dict

from fastapi import HTTPException, Request

from hhd_core import DATA_DIR

_FILE = DATA_DIR / "workflow_presets.json"
_LOCK = threading.RLock()

DEFAULT_PRESETS: Dict[str, Dict[str, Any]] = {
    "tiktok_story": {
        "id": "tiktok_story", "name": "TikTok kể chuyện", "kind": "video",
        "duration": 10, "ratio": "9:16", "threads_per_account": 1,
        "timeout_minutes": 60, "production_mode": "slide", "subtitle_preset": "tiktok_gold",
    },
    "youtube_story": {
        "id": "youtube_story", "name": "YouTube kể chuyện", "kind": "video",
        "duration": 10, "ratio": "16:9", "threads_per_account": 1,
        "timeout_minutes": 90, "production_mode": "slide", "subtitle_preset": "cinema_warm",
    },
    "affiliate_short": {
        "id": "affiliate_short", "name": "Affiliate video ngắn", "kind": "video",
        "duration": 8, "ratio": "9:16", "threads_per_account": 1,
        "timeout_minutes": 45, "production_mode": "slide", "subtitle_preset": "tiktok_gold",
    },
    "voice_slide_cinema": {
        "id": "voice_slide_cinema", "name": "Voice → Video điện ảnh", "kind": "voice_slide",
        "ratio": "16:9", "production_mode": "hybrid", "video_workflow": "storyboard_i2v",
        "subtitle_preset": "cinema_warm", "auto_run": True,
    },
}


def _read() -> Dict[str, Dict[str, Any]]:
    with _LOCK:
        if not _FILE.is_file():
            return dict(DEFAULT_PRESETS)
        try:
            data = json.loads(_FILE.read_text(encoding="utf-8"))
            return {**DEFAULT_PRESETS, **data} if isinstance(data, dict) else dict(DEFAULT_PRESETS)
        except (OSError, ValueError):
            return dict(DEFAULT_PRESETS)


def list_workflow_presets() -> list[Dict[str, Any]]:
    return list(_read().values())


def _validate(item: Dict[str, Any]) -> Dict[str, Any]:
    preset_id = re.sub(r"[^a-z0-9_-]+", "-", str(item.get("id") or "").lower()).strip("-")
    if not preset_id:
        raise ValueError("Preset cần có id hợp lệ.")
    out = dict(item)
    out["id"] = preset_id
    out["name"] = str(out.get("name") or preset_id)[:100]
    if out.get("ratio") not in (None, "9:16", "16:9", "1:1", "4:5", "21:9"):
        raise ValueError("Tỷ lệ khung hình không được hỗ trợ.")
    if "duration" in out:
        out["duration"] = max(1, min(120, int(out["duration"])))
    out["kind"] = str(out.get("kind") or "video")
    if out["kind"] not in ("video", "image", "voice_slide"):
        raise ValueError("Loại workflow không được hỗ trợ.")
    return out


def save_workflow_preset(item: Dict[str, Any]) -> Dict[str, Any]:
    clean = _validate(item)
    with _LOCK:
        data = _read()
        data[clean["id"]] = clean
        _FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = _FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(_FILE)
    return clean


def register_workflow_preset_routes(app) -> None:
    if getattr(app.state, "hhd_workflow_preset_routes_registered", False):
        return

    @app.get("/api/hhd/workflow-presets")
    async def api_workflow_presets():
        return {"ok": True, "presets": list_workflow_presets()}

    @app.post("/api/hhd/workflow-presets")
    async def api_save_workflow_preset(request: Request):
        try:
            body = await request.json()
            return {"ok": True, "preset": save_workflow_preset(body if isinstance(body, dict) else {})}
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    app.state.hhd_workflow_preset_routes_registered = True
