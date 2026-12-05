# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Hệ Thống Quản Lý & Cập Nhật Nóng DOM Selector Meta Muse (muse.ai / Hatch)
Cho phép cập nhật tức thì CSS Selector từ file data/muse_selectors.json hoặc đồng bộ từ GitHub K94
mà không cần đóng gói lại toàn bộ phần mềm khi Meta thay đổi cấu trúc DOM.
"""

import json
import time
import threading
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, Request, HTTPException
from hhd_core import DATA_DIR, K94_DEFAULT_SELECTORS_URL, get_app_version

SELECTORS_FILE: Path = DATA_DIR / "muse_selectors.json"
_sel_lock = threading.RLock()
_cached_selectors: Optional[Dict[str, Any]] = None
_cached_mtime: float = -1.0

DEFAULT_MUSE_SELECTORS: Dict[str, Any] = {
    "schema_version": 2,
    "updated_at": "18/11/2026",
    "muse_home_url": "https://muse.ai/",
    "composer_root": "[data-hatch-composer-root]",
    "editor": (
        '[data-hatch-composer-root] textarea, '
        '[data-lexical-editor="true"], '
        '[data-hatch-composer-root] [contenteditable="true"], '
        'textarea, [contenteditable="true"]'
    ),
    "stop_btn": '[data-testid="hatch-composer-stop-button"]',
    "action_slot_btn": '[data-hatch-composer-root] button[aria-label="Send"], [data-hatch-composer-action-slot] button, button[aria-label="Send"]',
    "file_input": '[data-hatch-composer-root] input[type="file"], input[type="file"]',
    "assistant_msg": '[data-message-item][data-message-role="assistant"]',
    "error_notice": '[data-testid="assistant-response-error-notice"]',
    "new_chat_btn": (
        'button[aria-label*="New" i], a[aria-label*="New" i], '
        '[data-testid*="new-chat" i], [data-testid*="create-chat" i]'
    ),
}

_REQUIRED_KEYS = (
    "muse_home_url",
    "composer_root",
    "editor",
    "stop_btn",
    "action_slot_btn",
    "file_input",
    "assistant_msg",
    "error_notice",
)


def _sanitize_selectors(raw: Any) -> Dict[str, Any]:
    out = dict(DEFAULT_MUSE_SELECTORS)
    if isinstance(raw, dict):
        for k in DEFAULT_MUSE_SELECTORS:
            val = raw.get(k)
            if isinstance(val, str) and val.strip():
                out[k] = val.strip()
            elif k == "schema_version" and isinstance(val, int):
                out[k] = val
    for rk in _REQUIRED_KEYS:
        if not str(out.get(rk) or "").strip():
            out[rk] = DEFAULT_MUSE_SELECTORS[rk]
    return out


def get_muse_selectors() -> Dict[str, Any]:
    """Đọc cấu hình selector hiện hành (tự nạp lại nếu file trên đĩa vừa thay đổi)."""
    global _cached_selectors, _cached_mtime
    with _sel_lock:
        try:
            if SELECTORS_FILE.is_file():
                st_mtime = SELECTORS_FILE.stat().st_mtime
                if _cached_selectors is not None and st_mtime == _cached_mtime:
                    return dict(_cached_selectors)
                loaded = json.loads(SELECTORS_FILE.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict) or int(loaded.get("schema_version") or 1) < DEFAULT_MUSE_SELECTORS["schema_version"]:
                    SELECTORS_FILE.write_text(
                        json.dumps(DEFAULT_MUSE_SELECTORS, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    _cached_selectors = dict(DEFAULT_MUSE_SELECTORS)
                    _cached_mtime = SELECTORS_FILE.stat().st_mtime
                    return dict(_cached_selectors)
                _cached_selectors = _sanitize_selectors(loaded)
                _cached_mtime = st_mtime
                return dict(_cached_selectors)
            else:
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                SELECTORS_FILE.write_text(
                    json.dumps(DEFAULT_MUSE_SELECTORS, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                _cached_selectors = dict(DEFAULT_MUSE_SELECTORS)
                _cached_mtime = SELECTORS_FILE.stat().st_mtime
                return dict(_cached_selectors)
        except Exception:
            return dict(DEFAULT_MUSE_SELECTORS)


def save_muse_selectors(patch: Dict[str, Any]) -> Dict[str, Any]:
    global _cached_selectors, _cached_mtime
    with _sel_lock:
        cur = get_muse_selectors()
        cur.update({k: v for k, v in (patch or {}).items() if k in DEFAULT_MUSE_SELECTORS and v is not None})
        cur["updated_at"] = time.strftime("%d/%m/%Y %H:%M:%S")
        clean = _sanitize_selectors(cur)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SELECTORS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(SELECTORS_FILE)
        _cached_selectors = clean
        _cached_mtime = SELECTORS_FILE.stat().st_mtime
        return dict(clean)


def reset_muse_selectors() -> Dict[str, Any]:
    global _cached_selectors, _cached_mtime
    with _sel_lock:
        clean = dict(DEFAULT_MUSE_SELECTORS)
        clean["updated_at"] = time.strftime("%d/%m/%Y %H:%M:%S")
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        SELECTORS_FILE.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        _cached_selectors = clean
        _cached_mtime = SELECTORS_FILE.stat().st_mtime
        return dict(clean)


def sync_selectors_from_remote(url: str = "") -> Dict[str, Any]:
    """Tải cấu hình muse_selectors.json mới nhất từ GitHub K94 (nếu có phát hành)."""
    target_url = (url or "").strip() or K94_DEFAULT_SELECTORS_URL
    if not target_url.startswith(("https://", "http://")):
        raise ValueError("URL đồng bộ selector không hợp lệ.")
    sep = "&" if "?" in target_url else "?"
    req = urllib.request.Request(
        f"{target_url}{sep}cb={int(time.time())}",
        headers={
            "User-Agent": f"HHD-Muse-SelectorSync/{get_app_version()} (K94-Media)",
            "Cache-Control": "no-cache",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw_bytes = resp.read(256 * 1024)
    parsed = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(parsed, dict) or not ("editor" in parsed or "selectors" in parsed):
        raise ValueError("File selector từ máy chủ không đúng định dạng JSON chuẩn.")
    payload = parsed.get("selectors") if isinstance(parsed.get("selectors"), dict) else parsed
    saved = save_muse_selectors(payload)
    return {"ok": True, "synced_from": target_url, "selectors": saved}


def register_selector_routes(app: FastAPI) -> None:
    if getattr(app.state, "hhd_selector_routes_registered", False):
        return

    @app.get("/api/hhd/selectors")
    async def api_get_selectors():
        return {"ok": True, "selectors": get_muse_selectors(), "default_url": K94_DEFAULT_SELECTORS_URL}

    @app.post("/api/hhd/selectors")
    async def api_update_selectors(req: Request):
        body = await req.json()
        saved = save_muse_selectors(body if isinstance(body, dict) else {})
        return {"ok": True, "selectors": saved}

    @app.post("/api/hhd/selectors/reset")
    async def api_reset_selectors():
        return {"ok": True, "selectors": reset_muse_selectors()}

    @app.post("/api/hhd/selectors/sync")
    async def api_sync_selectors(req: Request):
        body = {}
        try:
            body = await req.json()
        except Exception:
            pass
        url = str((body or {}).get("url") or "").strip()
        try:
            return sync_selectors_from_remote(url)
        except Exception as exc:
            # Nếu trên GitHub Release hiện tại chưa đính kèm file muse_selectors.json riêng, giữ nguyên bản nội bộ an toàn
            return {
                "ok": False,
                "fallback_active": True,
                "detail": f"Chưa có bản cập nhật Selector rời trên máy chủ ({exc}). Đang dùng bộ Selector chuẩn v{get_app_version()}.",
                "selectors": get_muse_selectors(),
            }

    app.state.hhd_selector_routes_registered = True
