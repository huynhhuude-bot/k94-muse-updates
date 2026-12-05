# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Gói Nhân Hệ Thống Mô-đun Hóa (hhd_core)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
"""

import os
import re
import json
from pathlib import Path
from typing import Any, Dict

_CORE_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
APP_DIR: Path = _CORE_DIR.parent if _CORE_DIR.name == "hhd_core" else _CORE_DIR
DATA_DIR: Path = APP_DIR / "data"
OUTPUTS_DIR: Path = DATA_DIR / "outputs"
VIDEOS_OUT_DIR: Path = OUTPUTS_DIR / "Videos"
IMAGES_OUT_DIR: Path = OUTPUTS_DIR / "Images"
VERSION_FILE: Path = APP_DIR / "k94_version.json"

K94_GITHUB_REPO = "huynhhuude-bot/k94-muse-updates"
K94_DEFAULT_MANIFEST_URL = f"https://github.com/{K94_GITHUB_REPO}/releases/latest/download/k94_update_manifest.json"
K94_DEFAULT_SELECTORS_URL = f"https://github.com/{K94_GITHUB_REPO}/releases/latest/download/muse_selectors.json"

FALLBACK_VERSION_INFO: Dict[str, Any] = {
    "version": "3.9.0",
    "released_at": "18/11/2026",
    "title": "HHD Muse AI Studio Pro v3.9.0 - K94 Media (TTS Khép Kín, Dọn Rác Tự Động, Single-Instance & Hot-Selector)",
    "changelog": [
        "🗣 Tích hợp Xưởng Giọng Đọc AI (TTS 1-Click: Edge Neural Việt/Đa ngữ, Gemini TTS, 9Router) nối thẳng vào Voice → Video & Slide",
        "🧹 Trình Quản Lý Dung Lượng & Tự Động Xóa File Tạm (_clip_cache / _audio_chunks) sau khi xuất MP4 + Sao lưu xoay vòng Auto-Backup",
        "⚡ Chống mở trùng tiến trình (Single-Instance Mutex), tối ưu Lazy-Start Pro Engine & chống sinh rác WebView Cache",
        "🔄 Cập nhật nóng bộ Selector Meta Muse từ xa (muse_selectors.json) không cần cài lại khi Muse đổi giao diện",
    ],
    "default_manifest_url": K94_DEFAULT_MANIFEST_URL,
}


def parse_semver_tuple(ver_str: str):
    nums = [int(x) for x in re.findall(r"\d+", str(ver_str or "0.0.0"))[:4]]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums)


def get_version_info() -> Dict[str, Any]:
    info = dict(FALLBACK_VERSION_INFO)
    if VERSION_FILE.is_file():
        try:
            disk = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
            if isinstance(disk, dict) and disk.get("version"):
                if parse_semver_tuple(str(disk["version"])) >= parse_semver_tuple(FALLBACK_VERSION_INFO["version"]):
                    info.update(disk)
        except Exception:
            pass
    if not str(info.get("default_manifest_url") or "").strip():
        info["default_manifest_url"] = K94_DEFAULT_MANIFEST_URL
    return info


def get_app_version() -> str:
    return str(get_version_info().get("version") or FALLBACK_VERSION_INFO["version"])


def sync_hdsd_html() -> None:
    """Đảm bảo BANG_HDSD_CHI_TIET_K94.html và static/hdsd_k94.html luôn đồng bộ 100% nội dung."""
    root_hdsd = APP_DIR / "BANG_HDSD_CHI_TIET_K94.html"
    static_hdsd = APP_DIR / "static" / "hdsd_k94.html"
    try:
        if root_hdsd.is_file():
            src_bytes = root_hdsd.read_bytes()
            if not static_hdsd.is_file() or static_hdsd.read_bytes() != src_bytes:
                static_hdsd.parent.mkdir(parents=True, exist_ok=True)
                static_hdsd.write_bytes(src_bytes)
        elif static_hdsd.is_file():
            root_hdsd.write_bytes(static_hdsd.read_bytes())
    except Exception:
        pass
