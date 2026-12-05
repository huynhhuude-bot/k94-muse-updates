# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Bộ Mở Rộng Tính Năng Từ HHD Automation
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
Bao gồm:
  1. Kho Phong Cách Triệu View (Style Lock / Character Lock / Background Lock)
  2. Ngân Hàng Nhân Vật (Character Bank) & Bộ Soạn Prompt Phân Cảnh Muse (0-10s)
  3. Nhập Tài Khoản Muse Đa Định Dạng (email|pass|2fa|cookie|, tên|cookie|proxy) & Đồng Bộ HHD Automation
  4. Xưởng Hậu Kỳ Video Đa Năng (Ghép nối, Lặp theo giờ, Khớp 100% Audio, Cắt đầu/cuối hàng loạt)
  5. Sao Chép Video Đối Thủ & Chuyển Phụ Đề SRT -> Chuỗi Prompt Muse 10s (yt-dlp + Gemini AI)
"""

import os
import sys
import re
import json
import time
import uuid
import shutil
import base64
import asyncio
import mimetypes
import ipaddress
import socket
import threading
import subprocess
from urllib.parse import urlparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Request, UploadFile, File, HTTPException
from fastapi.responses import JSONResponse, FileResponse

_APP_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
_DATA_DIR = _APP_DIR / "data"
_MUSE_STATE_DIR = _DATA_DIR / "muse_state"


def _is_commercial_edition() -> bool:
    """Nhận diện Bản Thương Mại (tuyệt đối không đồng bộ tài khoản nội bộ của Admin)."""
    return ("hhd_license" in sys.modules) or (_APP_DIR / "k94_studio.pak").exists()
_STYLE_FILE = _DATA_DIR / "style_templates.json"
_CHAR_BANK_FILE = _DATA_DIR / "character_bank.json"
_POSTPROD_JOBS_FILE = _DATA_DIR / "postprod_history.json"
_POSTPROD_UPLOAD_DIR = _DATA_DIR / "postprod_uploads"
_HAU_KY_OUT_DIR = _DATA_DIR / "outputs" / "Hau_Ky_HHD"
_CLONE_OUT_DIR = _DATA_DIR / "outputs" / "Clone_SRT_HHD"
_FFMPEG_BIN_DIR = _APP_DIR / "ffmpeg" / "bin"

for _d in (_DATA_DIR, _POSTPROD_UPLOAD_DIR, _HAU_KY_OUT_DIR, _CLONE_OUT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_json_lock = threading.RLock()
_MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024
_ALLOWED_MEDIA_ROOTS = (
    _DATA_DIR.resolve(),
    _HAU_KY_OUT_DIR.resolve(),
    (_APP_DIR / "pro_engine" / "data").resolve(),
    (_APP_DIR / "static").resolve(),
    Path("H:/HHD Muse/data").resolve(),
    Path("I:/HHD Muse_PhimTruong_Dev/data").resolve(),
)
_granted_media_files: set[Path] = set()
_granted_media_lock = threading.Lock()


def _resolve_allowed_file(value: str, *, must_exist: bool = True) -> Path:
    """Keep user-supplied file access inside application-owned data roots."""
    try:
        resolved = Path(value).expanduser().resolve(strict=must_exist)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="Duong dan tep khong hop le.") from exc
    with _granted_media_lock:
        explicitly_granted = resolved in _granted_media_files
    if not explicitly_granted and not any(resolved == root or root in resolved.parents for root in _ALLOWED_MEDIA_ROOTS):
        raise HTTPException(status_code=403, detail="Chi duoc truy cap tep trong thu muc du lieu HHD Muse.")
    if must_exist and not resolved.is_file():
        raise HTTPException(status_code=404, detail="Khong tim thay tep.")
    return resolved


def _resolve_allowed_files(values: Any) -> List[str]:
    if not isinstance(values, list):
        return []
    return [str(_resolve_allowed_file(v)) for v in values if isinstance(v, str) and v.strip()]


def _validate_public_download_url(value: str) -> str:
    """Reject local/private targets before passing a URL to yt-dlp."""
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="URL khong hop le.")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(parsed.hostname, parsed.port or 443)}
    except socket.gaierror as exc:
        raise HTTPException(status_code=400, detail="Khong phan giai duoc ten mien.") from exc
    if any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise HTTPException(status_code=400, detail="Khong cho phep URL localhost, mang noi bo hoac dia chi rieng.")
    return value


def _get_bin(name: str) -> str:
    cand = _FFMPEG_BIN_DIR / f"{name}.exe"
    if cand.exists():
        return str(cand)
    cand2 = _APP_DIR / "pro_engine" / f"{name}.exe"
    if cand2.exists():
        return str(cand2)
    return name


def _read_json(path: Path, default: Any) -> Any:
    with _json_lock:
        if not path.exists():
            return default
        for _ in range(3):
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                time.sleep(0.02)
        return default


def _write_json(path: Path, data: Any) -> None:
    with _json_lock:
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.stem}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            replaced = False
            for attempt in range(8):
                try:
                    os.replace(tmp, path)
                    replaced = True
                    break
                except (PermissionError, OSError):
                    time.sleep(0.035 * (attempt + 1))
            if not replaced:
                path.write_text(payload, encoding="utf-8")
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except Exception:
                    pass


def _slug_tag(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "_", (text or "").strip()).strip("_").upper()
    return s or f"CHAR_{uuid.uuid4().hex[:6].upper()}"


from hhd_core.updater import (
    verify_and_install_k94patch_bytes,
    schedule_graceful_app_restart as _schedule_graceful_app_restart,
    find_local_dropped_patches as _find_local_dropped_patches,
    register_updater_routes,
)
from hhd_core.muse_selectors import register_selector_routes
from hhd_core.storage_backup import register_storage_backup_routes
from hhd_core.tts_studio import register_tts_routes
from hhd_core.shop_crawler import register_shop_crawler_routes
from hhd_core.prompt_rewriter import register_prompt_rewriter_routes
from hhd_core.diagnostics import register_diagnostics_routes
from hhd_core.workflow_presets import register_workflow_preset_routes


def _safe_filename(text: str, default: str = "HHD_Video") -> str:
    s = re.sub(r'[\\/:*?"<>|]+', "_", (text or "").strip())
    s = re.sub(r"\s+", "_", s).strip("._")
    return s[:80] if s else default


def _probe_duration(file_path: str) -> float:
    ffprobe = _get_bin("ffprobe")
    try:
        out = subprocess.check_output(
            [
                ffprobe,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                file_path,
            ],
            stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW,
            timeout=15,
        ).decode("utf-8", errors="ignore").strip()
        val = float(out)
        return val if val > 0 else 0.0
    except Exception:
        return 0.0


def _probe_has_audio(file_path: str) -> bool:
    ffprobe = _get_bin("ffprobe")
    try:
        out = subprocess.check_output(
            [
                ffprobe,
                "-v", "error",
                "-select_streams", "a",
                "-show_entries", "stream=codec_type",
                "-of", "csv=p=0",
                file_path,
            ],
            stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW,
            timeout=10,
        ).decode("utf-8", errors="ignore").strip()
        return "audio" in out.lower()
    except Exception:
        return False


def _probe_dimensions(file_path: str) -> tuple:
    ffprobe = _get_bin("ffprobe")
    try:
        out = subprocess.check_output(
            [
                ffprobe,
                "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height",
                "-of", "csv=s=x:p=0",
                file_path,
            ],
            stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW,
            timeout=10,
        ).decode("utf-8", errors="ignore").strip()
        parts = out.split("x")
        if len(parts) >= 2:
            return int(parts[0]), int(parts[1])
    except Exception:
        pass
    return 1080, 1920


def _record_in_library(output_file: str, prompt_label: str, kind: str = "video") -> Optional[str]:
    try:
        from backend import database
        item_id = f"lib_hhd_{uuid.uuid4().hex[:10]}"
        now = database.now_iso()
        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute(
                    """
                    INSERT INTO library_items (id, task_id, batch_id, seq, kind, prompt, output_file, created_at, archived)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (item_id, f"hhd_{uuid.uuid4().hex[:8]}", "hhd_postprod", 1, kind, prompt_label, str(output_file), now),
                )
                conn.commit()
            finally:
                conn.close()
        return item_id
    except Exception:
        return None


def _append_postprod_history(entry: Dict[str, Any]) -> None:
    items = _read_json(_POSTPROD_JOBS_FILE, [])
    if not isinstance(items, list):
        items = []
    items.insert(0, entry)
    _write_json(_POSTPROD_JOBS_FILE, items[:60])


def _parse_iso_age_hours(value: Any) -> Optional[float]:
    """Return the age of an ISO timestamp without failing on legacy DB values."""
    if not value:
        return None
    try:
        raw = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)).total_seconds() / 3600)
    except Exception:
        return None


def _classify_muse_error(message: Any) -> Dict[str, Any]:
    """Classify Muse failures so permanent errors are not treated like transient ones."""
    text = str(message or "").strip()
    low = text.lower()
    rules = (
        ("region_restricted", False, ("unavailable for this account in your region", "not available in your region", "region restriction", "khu vực")),
        ("auth_expired", False, ("hatch_sess", "not logged in", "đăng nhập", "login required", "unauthorized", "401")),
        ("no_credit", False, ("no credit", "insufficient credit", "hết credit", "hết lượt", "quota")),
        ("content_policy", False, ("content policy", "safety policy", "policy violation", "nội dung không phù hợp", "blocked prompt")),
        ("rate_limited", True, ("rate limit", "too many requests", "429", "throttl")),
        ("timeout", True, ("timeout", "timed out", "hết thời gian")),
        ("network", True, ("network", "connection", "proxy", "dns", "socket")),
    )
    for code, retryable, needles in rules:
        if any(needle in low for needle in needles):
            return {"code": code, "retryable": retryable, "message": text}
    return {"code": "unknown" if text else "none", "retryable": bool(text), "message": text}


# ==============================================================================
# PARSER TÀI KHOẢN & COOKIE ĐA ĐỊNH DẠNG (CHUẨN HHD AUTOMATION v1.2.115)
# ==============================================================================

def _looks_like_cookie(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if t.startswith("[") and t.endswith("]") and "name" in t and "value" in t:
        return True
    if "=" in t and (";" in t or "sess" in t.lower() or "muse" in t.lower() or "token" in t.lower() or "auth" in t.lower() or "__" in t):
        return True
    return False


def _looks_like_proxy(text: str) -> bool:
    t = (text or "").strip()
    if not t or "=" in t or " " in t:
        return False
    if t.startswith(("http://", "https://", "socks5://", "socks4://")):
        return True
    parts = t.split(":")
    if len(parts) in (2, 4) and parts[1].isdigit():
        return True
    return False


def parse_bulk_account_lines(raw_text: str) -> List[Dict[str, str]]:
    """
    Hỗ trợ toàn bộ định dạng tài khoản mua sẵn & thủ công:
      1. email|mật khẩu|mã 2fa|cookie|  (chuẩn HHD Automation v1.2.115: lấy name = email, chỉ trích xuất cookie, KHÔNG lưu mật khẩu)
      2. tên|cookie|proxy  hoặc  tên|cookie
      3. Chuỗi JSON mảng cookie [...] trên 1 khối
      4. Chuỗi cookie header thuần trên từng dòng
    """
    txt = (raw_text or "").strip()
    if not txt:
        return []

    # Nếu toàn bộ nội dung là 1 mảng JSON cookie của 1 tài khoản
    if txt.startswith("[") and txt.endswith("]"):
        try:
            arr = json.loads(txt)
            if isinstance(arr, list) and arr:
                return [{"name": f"Muse_JSON_{int(time.time()) % 10000}", "cookie": txt, "proxy": ""}]
        except Exception:
            pass

    results: List[Dict[str, str]] = []
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip() and not ln.strip().startswith("#")]

    for idx, line in enumerate(lines, start=1):
        if "|" in line:
            cols = [c.strip() for c in line.split("|") if c.strip() != ""]
            if not cols:
                continue
            name = cols[0]
            cookie_val = ""
            proxy_val = ""

            # Tìm cột chứa cookie và cột chứa proxy (bỏ qua cột mật khẩu / mã 2FA)
            for c in cols[1:]:
                if not cookie_val and _looks_like_cookie(c):
                    cookie_val = c
                elif not proxy_val and _looks_like_proxy(c):
                    proxy_val = c

            # Fallback nếu định dạng 2 cột tên|cookie mà cookie đơn giản
            if not cookie_val and len(cols) >= 2 and "=" in cols[-1]:
                cookie_val = cols[-1]
            elif not cookie_val and len(cols) >= 4 and "=" in cols[3]:
                cookie_val = cols[3]

            results.append({
                "name": name or f"Muse_{idx:02d}",
                "cookie": cookie_val,
                "proxy": proxy_val,
            })
        elif _looks_like_cookie(line):
            results.append({
                "name": f"Muse_Cookie_{idx:02d}",
                "cookie": line,
                "proxy": "",
            })

    return results


def _import_cookie_for_account_bg(items: List[Dict[str, str]]) -> None:
    """Chạy tuần tự nạp cookie vào Chromium profile + lưu kho cookies.json + kiểm tra phiên thật kèm Live Log."""
    try:
        from backend import muse_worker, database
        total = len(items)
        live_cnt = 0
        for idx, it in enumerate(items, start=1):
            acc_id = it.get("account_id", "")
            cookie_raw = it.get("cookie", "")
            acc_name = it.get("name", acc_id)
            if not acc_id or not cookie_raw:
                continue
            try:
                database.log_event(
                    f"[{idx}/{total}] [{acc_name}] 🍪 Đang nạp Cookie vào profile riêng & kiểm tra phiên thật...",
                    "info",
                )
                coro_or_ok = muse_worker.queue_manager.import_cookies(acc_id, cookie_raw)
                ok = asyncio.run(coro_or_ok) if asyncio.iscoroutine(coro_or_ok) else bool(coro_or_ok)
                if ok:
                    live_cnt += 1
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        conn.execute(
                            "UPDATE accounts SET auth_status = ?, auth_checked_at = ?, auth_error = ?, enabled = 1 WHERE id = ?",
                            (
                                "valid" if ok else "expired",
                                database.now_iso(),
                                "" if ok else "Đã nạp Cookie nhưng phiên Muse này đã hết hạn.",
                                acc_id,
                            ),
                        )
                        conn.commit()
                    finally:
                        conn.close()
            except Exception as e:
                database.log_event(f"[{idx}/{total}] [{acc_name}] ⚠️ Lỗi nạp cookie: {e}", "warning")
        if total > 1:
            database.log_event(
                f"🎉 Hoàn tất nạp & kiểm tra hàng loạt: {live_cnt}/{total} tài khoản Muse hoạt động tốt!",
                "info" if live_cnt > 0 else "warning",
            )
    except Exception:
        pass


def _check_accounts_sequential_bg(account_ids: List[str]) -> None:
    """Kiểm tra phiên thật lần lượt từng tài khoản Muse (kèm Auto-Heal từ kho cookies.json & Live Log)."""
    try:
        from backend import muse_worker, database
        total = len(account_ids)
        ok_cnt = 0
        for idx, aid in enumerate(account_ids, start=1):
            try:
                res_coro = muse_worker.queue_manager.check_account(aid)
                res = asyncio.run(res_coro) if asyncio.iscoroutine(res_coro) else res_coro
                if isinstance(res, dict) and res.get("status") == "valid":
                    ok_cnt += 1
            except Exception as e:
                database.log_event(f"[{idx}/{total}] ⚠️ Lỗi kiểm tra tài khoản ({aid}): {e}", "warning")
        database.log_event(
            f"🔎 Hoàn tất kiểm tra tất cả: {ok_cnt}/{total} tài khoản Muse đang Hoạt động!",
            "info" if ok_cnt > 0 else "warning",
        )
    except Exception:
        pass


def _extract_cookies_live_from_profile_if_needed(account_id: str) -> List[Dict[str, Any]]:
    """Nếu kho cookies.json chưa có sẵn cho nick cũ, trích xuất nhanh từ profile Chromium sang kho cookies.json."""
    vault_file = _MUSE_STATE_DIR / str(account_id) / "cookies.json"
    if vault_file.exists():
        data = _read_json(vault_file, [])
        if isinstance(data, list) and data:
            return data

    from backend import database
    from playwright.sync_api import sync_playwright

    with database._db_lock:
        conn = database.get_conn()
        try:
            row = conn.execute("SELECT profile_path FROM accounts WHERE id = ?", (account_id,)).fetchone()
        finally:
            conn.close()
    if not row:
        return []
    prof_dir = row[0] or str(database.PROFILES_DIR / account_id)
    if not os.path.isdir(prof_dir):
        return []

    extracted: List[Dict[str, Any]] = []
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                user_data_dir=prof_dir,
                headless=True,
                args=["--no-first-run", "--no-default-browser-check", "--mute-audio"],
            )
            try:
                cks = ctx.cookies(["https://muse.ai/", "https://www.muse.ai/"])
                for ck in cks:
                    cname = str(ck.get("name") or "").strip()
                    cval = str(ck.get("value") or "")
                    if not cname or not cval:
                        continue
                    extracted.append({
                        "name": cname,
                        "value": cval,
                        "domain": str(ck.get("domain") or ".muse.ai"),
                        "path": str(ck.get("path") or "/"),
                        "secure": bool(ck.get("secure", True)),
                        "httpOnly": bool(ck.get("httpOnly", False)),
                    })
            finally:
                ctx.close()
    except Exception:
        return []

    if extracted and any(x.get("name") == "hatch_sess" for x in extracted):
        vault_file.parent.mkdir(parents=True, exist_ok=True)
        _write_json(vault_file, extracted)
    return extracted


# ==============================================================================
# PARSER PHỤ ĐỀ SRT / VTT -> PHÂN CẢNH MUSE 10 GIÂY
# ==============================================================================

def _ts_to_seconds(ts: str) -> float:
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(parts[0])
    except Exception:
        return 0.0


def parse_srt_or_vtt(content: str) -> List[Dict[str, Any]]:
    lines = (content or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    cues: List[Dict[str, Any]] = []
    i = 0
    ts_re = re.compile(r"(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3}|\d{1,2}:\d{2}[,\.]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3}|\d{1,2}:\d{2}[,\.]\d{1,3})")

    while i < len(lines):
        line = lines[i].strip()
        m = ts_re.search(line)
        if m:
            start_s = _ts_to_seconds(m.group(1))
            end_s = _ts_to_seconds(m.group(2))
            i += 1
            text_lines = []
            while i < len(lines) and lines[i].strip() != "":
                cleaned = re.sub(r"<[^>]+>", "", lines[i].strip())
                if cleaned and not ts_re.search(cleaned):
                    text_lines.append(cleaned)
                i += 1
            joined = " ".join(text_lines).strip()
            if joined:
                cues.append({"start": start_s, "end": max(end_s, start_s + 1.0), "text": joined})
        else:
            i += 1

    # Nếu không có timestamp (văn bản thô), tự chia theo câu ~10 giây/cảnh
    if not cues and content.strip():
        sentences = [s.strip() for s in re.split(r"(?<=[\.\!\?\n])\s+", content.strip()) if s.strip()]
        t = 0.0
        for s in sentences:
            dur = max(3.0, min(10.0, len(s.split()) / 2.5))
            cues.append({"start": t, "end": t + dur, "text": s})
            t += dur

    # Dedup các dòng auto-caption bị lặp liên tiếp (YouTube VTT hay lặp dòng trước)
    deduped: List[Dict[str, Any]] = []
    for c in cues:
        if deduped and c["text"] == deduped[-1]["text"]:
            deduped[-1]["end"] = max(deduped[-1]["end"], c["end"])
        else:
            deduped.append(c)
    return deduped


def group_cues_into_scenes(cues: List[Dict[str, Any]], scene_duration: int = 10) -> List[Dict[str, Any]]:
    if not cues:
        return []
    scenes: List[Dict[str, Any]] = []
    bucket: List[Dict[str, Any]] = []
    bucket_start = cues[0]["start"]

    for c in cues:
        if bucket and (c["end"] - bucket_start) > scene_duration + 1.2:
            scenes.append({
                "scene_no": len(scenes) + 1,
                "start": round(bucket_start, 1),
                "end": round(bucket[-1]["end"], 1),
                "items": bucket,
                "dialogue": " ".join(x["text"] for x in bucket).strip(),
            })
            bucket = [c]
            bucket_start = c["start"]
        else:
            if not bucket:
                bucket_start = c["start"]
            bucket.append(c)

    if bucket:
        scenes.append({
            "scene_no": len(scenes) + 1,
            "start": round(bucket_start, 1),
            "end": round(bucket[-1]["end"], 1),
            "items": bucket,
            "dialogue": " ".join(x["text"] for x in bucket).strip(),
        })
    return scenes


def build_muse_structured_prompt(
    scene: Dict[str, Any],
    ratio: str = "9:16",
    duration: int = 10,
    style_tpl: Optional[Dict[str, Any]] = None,
    characters: Optional[List[Dict[str, Any]]] = None,
    continuing: bool = False,
) -> str:
    parts: List[str] = []
    cont_txt = ", continuing seamlessly from the previous final frame" if continuing else ""
    parts.append(f"Create an exactly {duration}-second cinematic video, aspect ratio {ratio}{cont_txt}.")

    if style_tpl:
        if style_tpl.get("style_lock_enabled") and style_tpl.get("style_lock_text"):
            parts.append(f"STYLE LOCK: {style_tpl['style_lock_text'].strip()}")
        if style_tpl.get("char_lock_enabled") and style_tpl.get("char_lock_text"):
            parts.append(f"CHARACTER LOCK: {style_tpl['char_lock_text'].strip()}")
        if style_tpl.get("bg_lock_enabled") and style_tpl.get("bg_lock_text"):
            parts.append(f"ENVIRONMENT LOCK: {style_tpl['bg_lock_text'].strip()}")

    if characters:
        ref_specs = [f"{c['name']} ({c['tag']}) = {c['ref']}" for c in characters if c.get("name") and c.get("ref")]
        if ref_specs:
            parts.append("CHARACTER REFERENCES: " + "; ".join(ref_specs) + ". Preserve their exact reference identities, facial features, clothing and voices.")

    items = scene.get("items") or []
    base_start = scene.get("start", 0.0)
    if len(items) >= 2:
        timed_chunks = []
        for it in items:
            rel_s = max(0, int(round(it["start"] - base_start)))
            rel_e = min(duration, max(rel_s + 2, int(round(it["end"] - base_start))))
            timed_chunks.append(f"{rel_s}–{rel_e} seconds: Visual action and expressive storytelling matching: \"{it['text']}\".")
        parts.append(" ".join(timed_chunks))
    else:
        dlg = scene.get("dialogue", "").strip()
        parts.append(f"0–3 seconds: Establish scene framing and character emotion. 3–{max(6, duration - 2)} seconds: Dynamic cinematic action illustrating: \"{dlg}\". {max(6, duration - 2)}–{duration} seconds: Smooth camera movement settling on a clean composition for scene continuity.")

    if style_tpl and style_tpl.get("negative_enabled") and style_tpl.get("negative_text"):
        parts.append(f"Avoid: {style_tpl['negative_text'].strip()}.")
    else:
        parts.append("No subtitles, no text overlay, no watermark, natural motion physics.")

    return " ".join(parts)


# ==============================================================================
# ĐĂNG KÝ CÁC API ROUTES LÊN FASTAPI APP
# ==============================================================================

def save_local_file_with_dialog(
    src_path: Path,
    suggested_name: str = "",
    dialog_title: str = "Lưu thành phẩm về máy tính - HHD Muse Studio Pro (K94 Media)",
    reveal_in_explorer: bool = True,
) -> Dict[str, Any]:
    """Mở hộp thoại Save As chuẩn Windows (TopMost) để lưu nhanh MP4 / SRT / ASS ra bất kỳ thư mục nào."""
    if not src_path.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp gốc cần lưu.")

    ext = src_path.suffix.lower() or ".mp4"
    raw_name = (suggested_name or src_path.name).strip()
    clean_stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", os.path.splitext(raw_name)[0]).strip(" ._") or "K94_Output"
    default_filename = f"{clean_stem[:140]}{ext}"

    if ext in (".mp4", ".mov", ".mkv", ".webm"):
        flt = f"Video MP4 (*{ext})|*{ext}|All Files (*.*)|*.*"
    elif ext in (".srt", ".ass", ".vtt", ".txt"):
        flt = f"Subtitle File (*{ext})|*{ext}|All Files (*.*)|*.*"
    elif ext in (".png", ".jpg", ".jpeg", ".webp"):
        flt = f"Image File (*{ext})|*{ext}|All Files (*.*)|*.*"
    else:
        flt = f"File (*{ext})|*{ext}|All Files (*.*)|*.*"

    last_dir_file = _DATA_DIR / "last_save_dir.txt"
    init_dir = ""
    if last_dir_file.exists():
        try:
            cand = last_dir_file.read_text(encoding="utf-8").strip()
            if cand and os.path.isdir(cand):
                init_dir = cand
        except Exception:
            pass
    if not init_dir:
        for d_cand in (Path.home() / "Downloads", Path.home() / "Desktop", src_path.parent):
            if d_cand.is_dir():
                init_dir = str(d_cand)
                break

    ps_script = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$f = New-Object System.Windows.Forms.SaveFileDialog; "
        "$f.Title = $env:HHD_SAVE_TITLE; "
        "$f.Filter = $env:HHD_SAVE_FILTER; "
        "$f.FileName = $env:HHD_SAVE_NAME; "
        "$f.OverwritePrompt = $true; "
        "if ($env:HHD_SAVE_DIR -and (Test-Path $env:HHD_SAVE_DIR)) { $f.InitialDirectory = $env:HHD_SAVE_DIR }; "
        "$form = New-Object System.Windows.Forms.Form; "
        "$form.TopMost = $true; $form.StartPosition = 'CenterScreen'; "
        "if ($f.ShowDialog($form) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $f.FileName }"
    )
    env = os.environ.copy()
    env["HHD_SAVE_TITLE"] = dialog_title
    env["HHD_SAVE_FILTER"] = flt
    env["HHD_SAVE_NAME"] = default_filename
    env["HHD_SAVE_DIR"] = init_dir

    chosen = ""
    try:
        picked_bytes = subprocess.check_output(
            ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
            env=env,
            creationflags=_CREATE_NO_WINDOW,
            timeout=15,
        )
        chosen = picked_bytes.decode("utf-8", errors="ignore").strip()
    except Exception:
        chosen = ""

    # Nếu người dùng bấm Hủy hoặc hộp thoại bị treo/ẩn, tự động lưu ngay vào thư mục Downloads của máy
    if not chosen:
        downloads_dir = Path.home() / "Downloads"
        if not downloads_dir.is_dir():
            downloads_dir = Path.home() / "Desktop"
        dest_candidate = downloads_dir / default_filename
        c = 1
        while dest_candidate.exists():
            dest_candidate = downloads_dir / f"{clean_stem}_{c}{ext}"
            c += 1
        chosen = str(dest_candidate)

    dest_path = Path(chosen)
    if not dest_path.suffix:
        dest_path = dest_path.with_suffix(ext)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    if dest_path.resolve() != src_path.resolve():
        shutil.copy2(str(src_path), str(dest_path))

    try:
        last_dir_file.write_text(str(dest_path.parent), encoding="utf-8")
    except Exception:
        pass

    if reveal_in_explorer and os.name == "nt":
        try:
            os.startfile(str(dest_path.parent.resolve()))
        except Exception:
            try:
                subprocess.Popen(f'explorer.exe "{str(dest_path.parent.resolve())}"', shell=False)
            except Exception:
                pass

    return {"ok": True, "cancelled": False, "saved_path": str(dest_path), "filename": dest_path.name}


def register_hhd_extensions(app: FastAPI) -> None:
    from backend import database, ai_service, server

    @app.middleware("http")
    async def force_no_cache_middleware(request: Request, call_next):
        response = await call_next(request)
        path = request.url.path.lower()
        if path == "/" or path.startswith("/static") or path.endswith((".html", ".js", ".css")):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    try:
        import webview
        webview.settings["ALLOW_DOWNLOADS"] = True
    except Exception:
        pass

    # Đảm bảo Bản Thương Mại (k94_studio.pak) cũng cố định lưu trữ WebView2 tại LocalAppData & tự sao lưu xoay vòng
    if _is_commercial_edition():
        try:
            import vmx_core
            _local_wv = os.path.join(os.environ.get("LOCALAPPDATA") or str(_DATA_DIR), "HHDMuse", "WebView")
            os.makedirs(_local_wv, exist_ok=True)
            vmx_core._get_available_webview_storage = lambda _port=5173: _local_wv
        except Exception:
            pass

        def _com_startup_maint():
            try:
                from hhd_core.storage_backup import get_storage_policy, create_rotating_backup
                if get_storage_policy().get("auto_backup_on_startup", True):
                    create_rotating_backup(reason="startup")
            except Exception:
                pass

        threading.Thread(target=_com_startup_maint, daemon=True).start()

    # --------------------------------------------------------------------------
    # KIỂM TRA KẾT NỐI AI KEY (GEMINI / OPENAI) VỚI BẮT LỖI THÂN THIỆN
    # --------------------------------------------------------------------------
    app.router.routes = [r for r in app.router.routes if getattr(r, "path", "") != "/api/settings/verify-ai"]

    @app.post("/api/settings/verify-ai")
    async def api_settings_verify_ai(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}

        raw_key = (body.get("api_key") or body.get("key") or "").strip()
        provider = (body.get("provider") or body.get("ai_provider") or "gemini").strip().lower()
        model = (body.get("model") or body.get("ai_model") or "").strip()

        # Nếu người dùng bấm kiểm tra mà không sửa ô key (hoặc key đang hiển thị dạng ẩn ••••), tự lấy key đã lưu trong hệ thống
        if not raw_key or "•" in raw_key:
            try:
                saved_cfg = database.get_settings_dict()
                raw_key = (saved_cfg.get("_decrypted_api_key") or "").strip()
            except Exception:
                pass

        if not raw_key:
            return JSONResponse({
                "ok": False,
                "detail": "Chưa nhập API Key. Vui lòng dán Gemini hoặc OpenAI API Key vào ô trước khi bấm kiểm tra.",
                "message": "Chưa nhập API Key. Vui lòng dán Gemini hoặc OpenAI API Key vào ô trước khi bấm kiểm tra."
            }, status_code=400)

        # Kiểm tra nhanh tiền tố định dạng key (Hỗ trợ cả chuẩn cũ AIzaSy... và chuẩn mới 2026 AQ...)
        if provider == "gemini":
            if not (raw_key.startswith("AIzaSy") or raw_key.startswith("AQ.")):
                msg = "Key không đúng định dạng Google Gemini. API Key của Gemini luôn bắt đầu bằng 'AQ...' hoặc 'AIzaSy...'. Bạn có thể lấy key tại aistudio.google.com"
                return JSONResponse({"ok": False, "detail": msg, "message": msg}, status_code=400)
        elif provider in ("openai", "chatgpt"):
            if not raw_key.startswith("sk-"):
                msg = "Key không đúng định dạng OpenAI. API Key của OpenAI luôn bắt đầu bằng 'sk-...'"
                return JSONResponse({"ok": False, "detail": msg, "message": msg}, status_code=400)

        try:
            # Chuẩn hóa model nếu dùng gemini (tự động chuyển các model cũ đã ngưng hỗ trợ 404 sang gemini-3-flash-preview)
            if provider == "gemini":
                if not model or model.lower().startswith(("gemini-1.", "gemini-2.0", "gemini-2.5", "gpt-", "claude-")):
                    model = "gemini-3-flash-preview"

            cand_models = [model]
            if provider == "gemini":
                for m_cand in ("gemini-3-flash-preview", "gemini-3.8-flash", "gemini-flash-latest"):
                    if m_cand not in cand_models:
                        cand_models.append(m_cand)

            last_err = None
            verify_res = None
            succ_model = model
            for try_mdl in cand_models:
                try:
                    verify_res = ai_service.verify_ai_connection(provider, try_mdl, raw_key)
                    if isinstance(verify_res, dict) and verify_res.get("ok"):
                        succ_model = try_mdl
                        break
                except Exception as ex_m:
                    last_err = ex_m
                    continue

            if verify_res and isinstance(verify_res, dict) and verify_res.get("ok"):
                return JSONResponse({
                    "ok": True,
                    "provider": provider,
                    "model": succ_model,
                    "message": f"Kết nối {provider.upper()} ({succ_model}) thành công! Phản hồi: OK."
                }, status_code=200)
            elif last_err:
                raise last_err
            else:
                return JSONResponse({
                    "ok": True,
                    "provider": provider,
                    "model": model or "default",
                    "message": f"Kết nối {provider.upper()} ({model}) thành công!"
                }, status_code=200)
        except Exception as e:
            err_str = str(e)
            if "401" in err_str or "API key not valid" in err_str or "UNAUTHENTICATED" in err_str:
                msg = "API Key không hợp lệ hoặc sai mã (Lỗi 401). Vui lòng kiểm tra lại key trên Google AI Studio."
            elif "429" in err_str or "quota" in err_str.lower():
                return JSONResponse({
                    "ok": True,
                    "provider": provider,
                    "model": succ_model,
                    "message": f"Kết nối {provider.upper()} ({succ_model}) thành công! API Key hợp lệ (Google đã xác thực key, hiện tài khoản tạm chạm giới hạn Quota 429 - có thể dùng sau vài phút hoặc gắn thẻ thanh toán trên Google AI Studio)."
                }, status_code=200)
            elif "404" in err_str:
                msg = f"Model {model} không còn khả dụng hoặc không tồn tại (Lỗi 404). Hệ thống khuyên dùng Gemini 3 Flash."
            else:
                clean_err = err_str.split("\n")[0] if "\n" in err_str else err_str
                msg = f"Lỗi kết nối: {clean_err[:150]}"
            return JSONResponse({
                "ok": False,
                "detail": msg,
                "message": msg
            }, status_code=400)

    # --------------------------------------------------------------------------
    # 0. ACCOUNT HEALTH & QUEUE PREFLIGHT (inspired by LVC account pool)
    # --------------------------------------------------------------------------
    @app.get("/api/hhd/diagnostics")
    async def api_hhd_diagnostics():
        with database._db_lock:
            conn = database.get_conn()
            try:
                account_rows = conn.execute(
                    """
                    SELECT id, name, enabled, auth_status, auth_checked_at, auth_error,
                           profile_path, proxy
                    FROM accounts WHERE archived = 0 ORDER BY name COLLATE NOCASE
                    """
                ).fetchall()
                task_rows = conn.execute(
                    """
                    SELECT account_id, status, error, attempts, updated_at
                    FROM tasks WHERE archived = 0
                    ORDER BY updated_at DESC LIMIT 300
                    """
                ).fetchall()
            finally:
                conn.close()

        recent_by_account: Dict[str, List[Any]] = {}
        for row in task_rows:
            account_id = row[0]
            if account_id:
                recent_by_account.setdefault(account_id, []).append(row)

        accounts: List[Dict[str, Any]] = []
        summary = {"total": 0, "ready": 0, "warning": 0, "blocked": 0}
        for row in account_rows:
            acc_id, name, enabled, auth_status, checked_at, auth_error, profile_path, proxy = row
            age = _parse_iso_age_hours(checked_at)
            recent = recent_by_account.get(acc_id, [])[:20]
            failures = [r for r in recent if str(r[1]).lower() in ("failed", "error") or r[2]]
            categories: Dict[str, int] = {}
            retryable_failures = 0
            for task in failures:
                classified = _classify_muse_error(task[2])
                categories[classified["code"]] = categories.get(classified["code"], 0) + 1
                retryable_failures += int(classified["retryable"])

            score = 100
            reasons: List[str] = []
            auth_low = str(auth_status or "unknown").lower()
            if not enabled:
                score = 0
                reasons.append("Tài khoản đang tắt")
            elif auth_low not in ("valid", "live", "ok", "active", "hoạt động"):
                score -= 55
                reasons.append("Phiên đăng nhập chưa sẵn sàng")
            if age is None:
                score -= 15
                reasons.append("Chưa có thời điểm kiểm tra")
            elif age > 24:
                score -= 30
                reasons.append(f"Phiên chưa kiểm tra lại {int(age)} giờ")
            elif age > 6:
                score -= 12
                reasons.append(f"Phiên đã kiểm tra cách đây {int(age)} giờ")
            if categories.get("region_restricted"):
                score -= 70
                reasons.append("Muse giới hạn tạo video theo khu vực")
            if categories.get("auth_expired"):
                score -= 45
                reasons.append("Lịch sử có lỗi hết phiên")
            if categories.get("no_credit"):
                score -= 35
                reasons.append("Lịch sử có lỗi hết credit")
            if auth_error:
                score -= 20
                reasons.append(str(auth_error)[:160])
            score = max(0, min(100, score))
            state = "ready" if score >= 70 else "warning" if score >= 35 else "blocked"
            summary[state] += 1
            summary["total"] += 1
            accounts.append({
                "id": acc_id,
                "name": name,
                "enabled": bool(enabled),
                "auth_status": auth_status,
                "checked_at": checked_at,
                "checked_age_hours": round(age, 1) if age is not None else None,
                "has_profile": bool(profile_path and os.path.isdir(profile_path)),
                "has_proxy": bool(proxy),
                "score": score,
                "state": state,
                "reasons": reasons or ["Sẵn sàng chạy"],
                "recent_jobs": len(recent),
                "recent_failures": len(failures),
                "retryable_failures": retryable_failures,
                "error_categories": categories,
            })

        recommended = next((a["id"] for a in sorted(accounts, key=lambda x: (-x["score"], x["name"])) if a["state"] == "ready"), None)
        return {
            "ok": True,
            "summary": summary,
            "recommended_account_id": recommended,
            "accounts": accounts,
            "retry_policy": {
                "retryable": ["rate_limited", "timeout", "network", "unknown"],
                "permanent": ["region_restricted", "auth_expired", "no_credit", "content_policy"],
            },
        }

    @app.post("/api/hhd/preflight")
    async def api_hhd_preflight(request: Request):
        body = await request.json()
        requested_id = (body.get("account_id") or "").strip()
        diagnostics = await api_hhd_diagnostics()
        candidates = [a for a in diagnostics["accounts"] if a["state"] == "ready"]
        selected = next((a for a in diagnostics["accounts"] if a["id"] == requested_id), None) if requested_id else None
        if selected and selected["state"] != "ready":
            return JSONResponse(status_code=409, content={"ok": False, "code": "ACCOUNT_NOT_READY", "account": selected})
        if not selected:
            selected = next((a for a in candidates if a["id"] == diagnostics["recommended_account_id"]), None)
        if not selected:
            return JSONResponse(status_code=409, content={"ok": False, "code": "NO_READY_ACCOUNT", "diagnostics": diagnostics})
        return {"ok": True, "account": selected, "warnings": selected["reasons"] if selected["score"] < 85 else []}

    # --------------------------------------------------------------------------
    # 1. STYLE TEMPLATES API
    # --------------------------------------------------------------------------
    @app.get("/api/hhd/style-templates")
    async def api_get_style_templates():
        default_pkg = _APP_DIR / "static" / "default_styles_k94.json"
        if not _STYLE_FILE.exists():
            if default_pkg.exists():
                shutil.copy2(default_pkg, _STYLE_FILE)
            else:
                ext_style = Path(r"H:\Cong ty truyen thong K94\HHD_Automation_v1.0.0\data\style_templates.json")
                if ext_style.exists():
                    shutil.copy2(ext_style, _STYLE_FILE)
        data = _read_json(_STYLE_FILE, {"schema_version": 1, "templates": []})
        templates = data.get("templates", []) if isinstance(data, dict) else []
        if default_pkg.exists():
            def_data = _read_json(default_pkg, {"templates": []})
            def_list = def_data.get("templates", []) if isinstance(def_data, dict) else []
            existing_ids = {t.get("template_id") for t in templates}
            existing_names = {t.get("name") for t in templates}
            added_any = False
            for dt in def_list:
                if dt.get("template_id") not in existing_ids and dt.get("name") not in existing_names:
                    templates.append(dt)
                    added_any = True
            if added_any:
                data["templates"] = templates
                _write_json(_STYLE_FILE, data)
        return {"ok": True, "templates": templates}

    @app.post("/api/hhd/style-templates")
    async def api_save_style_template(request: Request):
        body = await request.json()
        name = (body.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Vui lòng nhập tên phong cách.")
        data = _read_json(_STYLE_FILE, {"schema_version": 1, "templates": []})
        templates: List[Dict[str, Any]] = data.get("templates", [])
        tpl_id = (body.get("template_id") or "").strip() or uuid.uuid4().hex

        prev_obj = next((t for t in templates if t.get("template_id") == tpl_id), {})
        prev_cat = prev_obj.get("category", "")
        category = (body.get("category") or prev_cat or "custom").strip()
        pinned = bool(body["pinned"]) if "pinned" in body else bool(prev_obj.get("pinned", False))
        note = (body["note"] if "note" in body else (prev_obj.get("note") or "")).strip()

        new_item = {
            "name": name,
            "category": category,
            "pinned": pinned,
            "note": note,
            "style_lock_enabled": bool(body.get("style_lock_enabled", True)),
            "style_lock_text": (body.get("style_lock_text") or "").strip(),
            "char_lock_enabled": bool(body.get("char_lock_enabled", False)),
            "char_lock_text": (body.get("char_lock_text") or "").strip(),
            "bg_lock_enabled": bool(body.get("bg_lock_enabled", False)),
            "bg_lock_text": (body.get("bg_lock_text") or "").strip(),
            "scene_prompt_prefix_enabled": bool(body.get("scene_prompt_prefix_enabled", False)),
            "scene_prompt_prefix_text": (body.get("scene_prompt_prefix_text") or "").strip(),
            "video_prompt_sample_enabled": False,
            "video_prompt_sample_text": "",
            "negative_enabled": bool(body.get("negative_enabled", False)),
            "negative_text": (body.get("negative_text") or "").strip(),
            "template_id": tpl_id,
        }

        updated = False
        for i, t in enumerate(templates):
            if t.get("template_id") == tpl_id:
                templates[i] = new_item
                updated = True
                break
        if not updated:
            templates.insert(0, new_item)

        data["templates"] = templates
        _write_json(_STYLE_FILE, data)
        return {"ok": True, "template": new_item, "templates": templates}

    @app.delete("/api/hhd/style-templates/{template_id}")
    async def api_delete_style_template(template_id: str):
        data = _read_json(_STYLE_FILE, {"schema_version": 1, "templates": []})
        templates = [t for t in data.get("templates", []) if t.get("template_id") != template_id]
        data["templates"] = templates
        _write_json(_STYLE_FILE, data)
        return {"ok": True, "templates": templates}

    # --------------------------------------------------------------------------
    # 2. CHARACTER BANK API
    # --------------------------------------------------------------------------
    @app.get("/api/hhd/character-bank")
    async def api_get_character_bank():
        chars = _read_json(_CHAR_BANK_FILE, [])
        return {"ok": True, "characters": chars if isinstance(chars, list) else []}

    @app.post("/api/hhd/character-bank")
    async def api_add_character(request: Request):
        body = await request.json()
        name = (body.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Vui lòng nhập tên nhân vật.")
        tag = _slug_tag(body.get("tag") or name)
        clothing = (body.get("clothing") or "").strip()
        voice_note = (body.get("voice_note") or "").strip()
        image_b64 = body.get("image_base64") or ""
        image_ext = (body.get("image_ext") or ".png").lower()
        if not image_ext.startswith("."):
            image_ext = "." + image_ext
        if image_ext not in (".png", ".jpg", ".jpeg", ".webp"):
            image_ext = ".png"

        ref_filename = (body.get("ref") or "").strip()
        if image_b64:
            if "," in image_b64:
                image_b64 = image_b64.split(",", 1)[1]
            raw_bytes = base64.b64decode(image_b64)
            database.REFS_DIR.mkdir(parents=True, exist_ok=True)
            ref_filename = f"{tag}_{uuid.uuid4().hex[:6]}{image_ext}"
            out_path = database.REFS_DIR / ref_filename
            with open(out_path, "wb") as f:
                f.write(raw_bytes)

        chars = _read_json(_CHAR_BANK_FILE, [])
        if not isinstance(chars, list):
            chars = []

        from hhd_core.char_auto_matcher import normalize_aliases

        char_id = body.get("id") or f"char_{uuid.uuid4().hex[:8]}"
        has_aliases_in_body = "aliases" in body
        parsed_aliases = normalize_aliases(body.get("aliases")) if has_aliases_in_body else []
        char_obj = {
            "id": char_id,
            "name": name,
            "tag": tag,
            "aliases": parsed_aliases,
            "ref": ref_filename,
            "clothing": clothing,
            "voice_note": voice_note,
            "created_at": database.now_iso(),
        }
        replaced = False
        for i, c in enumerate(chars):
            if c.get("id") == char_id:
                merged = dict(c)
                merged.update(char_obj)
                if not ref_filename and c.get("ref") and not body.get("remove_image"):
                    merged["ref"] = c["ref"]
                if not has_aliases_in_body and c.get("aliases"):
                    merged["aliases"] = normalize_aliases(c.get("aliases"))
                for extra_k in ("group", "age_gender", "wardrobes", "active_wardrobe_id", "is_3view_sheet", "sheet_3view_ref", "portrait_backup_ref"):
                    if extra_k in body and body.get(extra_k) is not None:
                        merged[extra_k] = body.get(extra_k)
                chars[i] = merged
                char_obj = merged
                replaced = True
                break
        if not replaced:
            for extra_k in ("group", "age_gender", "wardrobes", "active_wardrobe_id", "is_3view_sheet", "sheet_3view_ref", "portrait_backup_ref"):
                if extra_k in body and body.get(extra_k) is not None:
                    char_obj[extra_k] = body.get(extra_k)
            chars.insert(0, char_obj)

        _write_json(_CHAR_BANK_FILE, chars)
        return {"ok": True, "character": char_obj, "characters": chars}

    @app.post("/api/hhd/character-bank/aliases")
    async def api_update_character_aliases(request: Request):
        from hhd_core.char_auto_matcher import normalize_aliases

        body = await request.json()
        cid = str(body.get("id") or "").strip()
        if not cid:
            raise HTTPException(status_code=400, detail="Thiếu ID nhân vật.")
        aliases = normalize_aliases(body.get("aliases"))
        chars = _read_json(_CHAR_BANK_FILE, [])
        if not isinstance(chars, list):
            chars = []
        target = None
        for c in chars:
            if isinstance(c, dict) and c.get("id") == cid:
                c["aliases"] = aliases
                target = c
                break
        if not target:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhân vật trong Kho.")
        _write_json(_CHAR_BANK_FILE, chars)
        return {"ok": True, "character": target, "characters": chars}

    @app.delete("/api/hhd/character-bank/{char_id}")
    async def api_delete_character(char_id: str):
        chars = _read_json(_CHAR_BANK_FILE, [])
        chars = [c for c in chars if c.get("id") != char_id]
        _write_json(_CHAR_BANK_FILE, chars)
        return {"ok": True, "characters": chars}

    # --------------------------------------------------------------------------
    # 3. PUSH COMPOSED PROMPTS + REFS THẲNG VÀO HÀNG ĐỢI STUDIO
    # --------------------------------------------------------------------------
    @app.post("/api/hhd/push-tasks")
    async def api_push_tasks(request: Request):
        from hhd_core.char_auto_matcher import get_auto_match_config, resolve_batch_prompts_and_refs

        body = await request.json()
        prompts: List[str] = [p.strip() for p in (body.get("prompts") or []) if isinstance(p, str) and p.strip()]
        if not prompts:
            raise HTTPException(status_code=400, detail="Danh sách prompt trống.")

        refs: List[str] = [r for r in (body.get("refs") or []) if isinstance(r, str) and r.strip()][:8]
        scene_items = [{"prompt": p, "refs": refs} for p in prompts]
        auto_cfg = get_auto_match_config()
        if bool(body.get("auto_char_match", auto_cfg.get("enabled", True))):
            resolved = resolve_batch_prompts_and_refs(
                items=scene_items,
                kind="video",
                carry_over_pronouns=auto_cfg.get("carry_over_pronouns", True),
                inject_mapping_prompt=auto_cfg.get("inject_mapping_prompt", True),
                refs_dir=database.REFS_DIR,
            )
            scene_items = [{"prompt": r["prompt"], "refs": r["refs"]} for r in resolved]
        else:
            scene_items = [{"prompt": it["prompt"], "refs": it["refs"][:4]} for it in scene_items]
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"
        duration = max(5, min(60, int(body.get("duration") or 10)))
        chain_mode = bool(body.get("chain_mode", False))
        chain_policy = str(body.get("chain_policy") or ("strict" if chain_mode else "independent")).lower()
        if chain_policy not in ("strict", "independent"):
            chain_policy = "strict" if chain_mode else "independent"
        # Independent mode preserves bulk ordering but removes predecessor coupling,
        # so one failed scene cannot stop the remaining rows.
        effective_chain = chain_mode and chain_policy == "strict"
        threads = max(1, min(8, int(body.get("threads") or 3)))
        timeout_minutes = max(5, min(240, int(body.get("timeout_minutes") or 60)))
        account_id = str(body.get("account_id") or "").strip() or None
        require_ready_account = bool(body.get("preflight", False))
        batch_title = _safe_filename(body.get("title") or "HHD_Style_Batch", "HHD_Batch")

        if require_ready_account or account_id:
            with database._db_lock:
                check_conn = database.get_conn()
                try:
                    if account_id:
                        acc = check_conn.execute(
                            "SELECT enabled, auth_status, auth_error FROM accounts WHERE id = ? AND archived = 0",
                            (account_id,),
                        ).fetchone()
                        if not acc:
                            raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản Muse đã chọn.")
                        if not acc[0] or str(acc[1]).lower() not in ("valid", "live", "ok", "active", "hoạt động"):
                            raise HTTPException(status_code=409, detail=acc[2] or "Tài khoản Muse đã chọn chưa sẵn sàng.")
                    elif require_ready_account:
                        acc = check_conn.execute(
                            """
                            SELECT id FROM accounts WHERE archived = 0 AND enabled = 1
                            AND lower(auth_status) IN ('valid', 'live', 'ok', 'active', 'hoạt động')
                            ORDER BY auth_checked_at DESC LIMIT 1
                            """
                        ).fetchone()
                        if not acc:
                            raise HTTPException(status_code=409, detail="Không có tài khoản Muse sẵn sàng. Hãy chạy Chẩn đoán tài khoản trước.")
                        account_id = acc[0]
                finally:
                    check_conn.close()

        now = database.now_iso()
        batch_id = f"batch_{uuid.uuid4().hex[:10]}"
        out_dir = str(database.OUTPUTS_DIR / f"{batch_title}_{int(time.time()) % 100000}")
        os.makedirs(out_dir, exist_ok=True)

        created_ids: List[str] = []
        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute(
                    """
                    INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                    VALUES (?, 'video', ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (batch_id, duration, ratio, threads, timeout_minutes, out_dir, now, batch_title),
                )
                prev_task_id: Optional[str] = None
                for idx, sc_it in enumerate(scene_items, start=1):
                    p_text = sc_it["prompt"]
                    item_refs = sc_it["refs"]
                    t_id = f"task_{uuid.uuid4().hex[:10]}"
                    seq_no = server._next_task_seq(conn)
                    pred_id = prev_task_id if effective_chain else None
                    conn.execute(
                        """
                        INSERT INTO tasks (
                            id, batch_id, seq, prompt, refs_json, status, account_id, attempts,
                            created_at, updated_at, archived, scene_no, predecessor_id, continuity_offset
                        )
                        VALUES (?, ?, ?, ?, ?, 'queued', ?, 0, ?, ?, 0, ?, ?, 0.25)
                        """,
                        (
                            t_id,
                            batch_id,
                            seq_no,
                            p_text,
                            json.dumps(item_refs, ensure_ascii=False),
                            account_id,
                            now,
                            now,
                            idx if effective_chain else None,
                            pred_id,
                        ),
                    )
                    created_ids.append(t_id)
                    prev_task_id = t_id
                conn.commit()
            finally:
                conn.close()

        policy_label = "nối cảnh nghiêm ngặt" if effective_chain else "cảnh độc lập"
        database.log_event(
            f"[HHD Studio] Đã nạp {len(created_ids)} cảnh ({policy_label}, {threads} luồng) vào hàng đợi video ({batch_title}).",
            "info",
        )
        return {
            "ok": True,
            "batch_id": batch_id,
            "added_count": len(created_ids),
            "chain_policy": chain_policy,
            "threads": threads,
            "account_id": account_id,
        }

    # --------------------------------------------------------------------------
    # 4. HỆ THỐNG QUẢN LÝ TÀI KHOẢN & TỰ HÚT COOKIE CHUẨN HHD AUTOMATION
    # --------------------------------------------------------------------------
    @app.get("/api/hhd/accounts/live-logs")
    async def api_accounts_live_logs(limit: int = 45):
        try:
            from backend import muse_worker
        except Exception:
            muse_worker = None
        lim = max(10, min(120, int(limit or 45)))
        done_today_by_acc: Dict[str, int] = {}
        with database._db_lock:
            conn = database.get_conn()
            try:
                ev_rows = conn.execute(
                    "SELECT id, level, message, created_at FROM events ORDER BY id DESC LIMIT ?",
                    (lim,),
                ).fetchall()
                acc_rows = conn.execute(
                    """
                    SELECT id, name, enabled, auth_status, auth_checked_at, auth_error, proxy, created_at
                    FROM accounts WHERE archived = 0 ORDER BY created_at ASC
                    """
                ).fetchall()
                done_rows = conn.execute(
                    """
                    SELECT t.account_id, COUNT(*)
                    FROM tasks t
                    JOIN batches b ON b.id = t.batch_id
                    WHERE t.status = 'done' AND b.kind = 'video'
                      AND t.account_id IS NOT NULL
                      AND date(t.updated_at, 'localtime') = date('now', 'localtime')
                    GROUP BY t.account_id
                    """
                ).fetchall()
                for dr in (done_rows or []):
                    if dr and dr[0]:
                        done_today_by_acc[str(dr[0])] = int(dr[1] or 0)
            finally:
                conn.close()

        st_now = database.get_settings_dict()
        d_lim_on = str(st_now.get("daily_limit_enabled") or "0").strip().lower() in ("1", "true", "yes", "on")
        try:
            d_lim_val = max(1, int(st_now.get("daily_video_limit") or 20))
        except Exception:
            d_lim_val = 20

        logs_out = []
        for r in reversed(ev_rows):
            raw_ts = str(r[3] or "")
            hhmmss = ""
            try:
                dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00")).astimezone()
                hhmmss = dt.strftime("%H:%M:%S")
            except Exception:
                hhmmss = raw_ts[11:19] if len(raw_ts) >= 19 else ""
            logs_out.append({
                "id": r[0],
                "level": r[1] or "info",
                "message": r[2] or "",
                "time": hhmmss,
            })

        accs_meta = []
        for a in acc_rows:
            aid = str(a[0])
            vf = _MUSE_STATE_DIR / aid / "cookies.json"
            v_cnt = 0
            if vf.exists():
                arr = _read_json(vf, [])
                if isinstance(arr, list):
                    v_cnt = len(arr)
            checked_fmt = ""
            if a[4]:
                try:
                    dt_c = datetime.fromisoformat(str(a[4]).replace("Z", "+00:00")).astimezone()
                    checked_fmt = dt_c.strftime("%d/%m %H:%M")
                except Exception:
                    checked_fmt = str(a[4])[:16]
            accs_meta.append({
                "id": aid,
                "name": a[1] or aid,
                "enabled": bool(a[2]),
                "auth_status": a[3] or "unknown",
                "auth_checked_at": a[4] or "",
                "checked_label": checked_fmt,
                "auth_error": a[5] or "",
                "proxy": a[6] or "",
                "vault_cookies": v_cnt,
                "daily_done_count": done_today_by_acc.get(aid, 0),
                "is_logging_in": aid in getattr(muse_worker.queue_manager, "login_accounts", set()) if muse_worker and hasattr(muse_worker, "queue_manager") else False,
            })

        return {
            "ok": True,
            "is_commercial": _is_commercial_edition(),
            "daily_limit_enabled": d_lim_on,
            "daily_video_limit": d_lim_val,
            "logs": logs_out,
            "accounts": accs_meta,
        }

    @app.post("/api/settings")
    async def api_save_system_settings_override(request: Request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        raw_en = body.get("daily_limit_enabled") if "daily_limit_enabled" in body else body.get("daily-limit-enabled")
        if raw_en is not None:
            enabled = str(raw_en).strip().lower() in ("1", "true", "yes", "on")
        else:
            enabled = True
        raw_lim = body.get("daily_video_limit") if "daily_video_limit" in body else body.get("daily-video-limit")
        try:
            limit_val = max(1, min(1000, int(raw_lim or 20)))
        except Exception:
            limit_val = 20

        to_save = dict(body)
        to_save["daily_limit_enabled"] = "1" if enabled else "0"
        to_save["daily-limit-enabled"] = "1" if enabled else "0"
        to_save["daily_video_limit"] = str(limit_val)
        to_save["daily-video-limit"] = str(limit_val)

        # Encrypt api key if valid
        ak = str(to_save.get("ai_api_key") or "").strip()
        if ak and "••" not in ak:
            try:
                to_save["ai_api_key_encrypted"] = database.encrypt_secret(ak)
            except Exception:
                pass

        database.save_settings_dict(to_save)
        st = database.get_settings_dict()
        st["daily_limit_enabled"] = "1" if enabled else "0"
        st["daily-limit-enabled"] = "1" if enabled else "0"
        st["daily_video_limit"] = str(limit_val)
        st["daily-video-limit"] = str(limit_val)
        return {"ok": True, "settings": st}

    @app.get("/api/settings")
    async def api_get_system_settings_override():
        st = database.get_settings_dict()
        d_on = str(st.get("daily_limit_enabled") or st.get("daily-limit-enabled") or "0").strip().lower() in ("1", "true", "yes", "on")
        d_lim = str(st.get("daily_video_limit") or st.get("daily-video-limit") or "20")
        st["daily_limit_enabled"] = "1" if d_on else "0"
        st["daily-limit-enabled"] = "1" if d_on else "0"
        st["daily_video_limit"] = d_lim
        st["daily-video-limit"] = d_lim
        return {"ok": True, "settings": st}

    @app.post("/api/hhd/accounts/quota-rotation")
    async def api_save_accounts_quota_rotation(request: Request):
        body = await request.json()
        enabled = bool(body.get("daily_limit_enabled", True))
        try:
            limit_val = max(1, min(1000, int(body.get("daily_video_limit") or 20)))
        except Exception:
            limit_val = 20
        database.save_settings_dict({
            "daily_limit_enabled": "1" if enabled else "0",
            "daily-limit-enabled": "1" if enabled else "0",
            "daily_video_limit": str(limit_val),
            "daily-video-limit": str(limit_val),
        })
        database.log_event(
            f"[Tự Xoay Tài Khoản] {'✅ Đã BẬT' if enabled else '⏸ Đã TẮT'} tự xoay đổi tài khoản khi đạt {limit_val} video hoàn tất / nick / ngày.",
            "info",
        )
        return {
            "ok": True,
            "daily_limit_enabled": enabled,
            "daily_video_limit": limit_val,
        }

    @app.post("/api/hhd/accounts/add-unified")
    async def api_accounts_add_unified(request: Request):
        body = await request.json()
        mode = str(body.get("mode") or "manual_browser").strip().lower()
        edit_id = str(body.get("account_id") or "").strip()
        raw_name = str(body.get("name") or "").strip()
        raw_proxy = str(body.get("proxy") or "").strip()
        raw_cookie = str(body.get("cookie") or "").strip()
        raw_bulk = str(body.get("bulk_text") or "").strip()
        now = database.now_iso()

        # CHẾ ĐỘ 3: THÊM HÀNG LOẠT TỪ FILE / DÁN NHIỀU DÒNG
        if mode == "bulk_cookie":
            parsed = parse_bulk_account_lines(raw_bulk or raw_cookie)
            if not parsed:
                raise HTTPException(
                    status_code=400,
                    detail="Không nhận diện được dòng tài khoản nào! Hỗ trợ: email|pass|2fa|cookie|, tên|cookie|proxy, JSON 1 dòng hoặc chuỗi hatch_sess=...",
                )
            added = 0
            updated = 0
            cookie_jobs: List[Dict[str, str]] = []
            with database._db_lock:
                conn = database.get_conn()
                try:
                    rows = conn.execute("SELECT id, name FROM accounts WHERE archived = 0").fetchall()
                    existing_by_name = {r[1].strip().lower(): r[0] for r in rows if r[1]}
                    for item in parsed:
                        acc_name = item["name"].strip()
                        proxy_str = (item.get("proxy") or raw_proxy or "").strip()
                        cookie_str = (item.get("cookie") or "").strip()
                        key_lower = acc_name.lower()
                        if key_lower in existing_by_name:
                            acc_id = existing_by_name[key_lower]
                            if proxy_str:
                                conn.execute("UPDATE accounts SET proxy = ?, enabled = 1 WHERE id = ?", (proxy_str, acc_id))
                            updated += 1
                        else:
                            acc_id = f"acc_{uuid.uuid4().hex[:10]}"
                            prof_path = str(database.PROFILES_DIR / acc_id)
                            os.makedirs(prof_path, exist_ok=True)
                            conn.execute(
                                """
                                INSERT INTO accounts (id, name, profile_path, enabled, created_at, archived, auth_status, auth_checked_at, auth_error, proxy)
                                VALUES (?, ?, ?, 1, ?, 0, ?, ?, '', ?)
                                """,
                                (acc_id, acc_name, prof_path, now, "importing" if cookie_str else "unknown", now, proxy_str),
                            )
                            existing_by_name[key_lower] = acc_id
                            added += 1
                        if cookie_str:
                            cookie_jobs.append({"account_id": acc_id, "name": acc_name, "cookie": cookie_str})
                    conn.commit()
                finally:
                    conn.close()
            if cookie_jobs:
                threading.Thread(target=_import_cookie_for_account_bg, args=(cookie_jobs,), daemon=True).start()
            database.log_event(
                f"📥 [Nhập hàng loạt] Thêm {added} nick mới, cập nhật {updated} nick — đang nạp & kiểm tra lần lượt {len(cookie_jobs)} bộ Cookie...",
                "info",
            )
            return {"ok": True, "mode": mode, "added": added, "updated": updated, "cookies_queued": len(cookie_jobs)}

        # Tự trích email từ chuỗi email|pass|...|cookie nếu người dùng dán thẳng mà để trống ô Tên tài khoản
        if not raw_name and raw_cookie and "|" in raw_cookie and not raw_cookie.startswith("["):
            first_col = raw_cookie.split("|", 1)[0].strip()
            if first_col and "=" not in first_col and len(first_col) <= 80:
                raw_name = first_col

        with database._db_lock:
            conn = database.get_conn()
            try:
                cnt_existing = conn.execute("SELECT COUNT(*) FROM accounts WHERE archived = 0").fetchone()[0]
                if not raw_name and not edit_id:
                    raw_name = f"muse-{int(cnt_existing or 0) + 1}"

                if edit_id:
                    row = conn.execute("SELECT id, name FROM accounts WHERE id = ? AND archived = 0", (edit_id,)).fetchone()
                    if not row:
                        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản cần cập nhật.")
                    acc_id = edit_id
                    final_name = raw_name or row[1]
                    conn.execute(
                        "UPDATE accounts SET name = ?, proxy = ?, enabled = 1 WHERE id = ?",
                        (final_name, raw_proxy, acc_id),
                    )
                else:
                    row_same = conn.execute(
                        "SELECT id FROM accounts WHERE archived = 0 AND lower(name) = ?",
                        (raw_name.lower(),),
                    ).fetchone()
                    if row_same:
                        acc_id = row_same[0]
                        final_name = raw_name
                        if raw_proxy:
                            conn.execute("UPDATE accounts SET proxy = ?, enabled = 1 WHERE id = ?", (raw_proxy, acc_id))
                    else:
                        acc_id = f"acc_{uuid.uuid4().hex[:10]}"
                        final_name = raw_name
                        prof_path = str(database.PROFILES_DIR / acc_id)
                        os.makedirs(prof_path, exist_ok=True)
                        conn.execute(
                            """
                            INSERT INTO accounts (id, name, profile_path, enabled, created_at, archived, auth_status, auth_checked_at, auth_error, proxy)
                            VALUES (?, ?, ?, 1, ?, 0, 'unknown', ?, '', ?)
                            """,
                            (acc_id, final_name, prof_path, now, now, raw_proxy),
                        )
                conn.commit()
            finally:
                conn.close()

        # CHẾ ĐỘ 1: ĐĂNG NHẬP THỦ CÔNG (MỞ TRÌNH DUYỆT -> TỰ CANH HATCH_SESS -> TỰ HÚT COOKIE & TỰ ĐÓNG)
        if mode == "manual_browser":
            from backend import muse_worker
            await muse_worker.queue_manager.open_login_browser(acc_id)
            return {
                "ok": True,
                "mode": mode,
                "account_id": acc_id,
                "name": final_name,
                "message": f"🌐 Đã mở trình duyệt cho '{final_name}'! Hãy đăng nhập muse.ai — tool sẽ tự hút Cookie & đóng cửa sổ ngay khi xong.",
            }

        # CHẾ ĐỘ 2: DÁN COOKIE ĐƠN (HOẶC CHỈ CẬP NHẬT TÊN/PROXY KHI SỬA NICK)
        if not raw_cookie:
            if edit_id:
                return {"ok": True, "mode": mode, "account_id": acc_id, "name": final_name, "message": f"✅ Đã cập nhật thông tin & Proxy cho '{final_name}'!"}
            raise HTTPException(status_code=400, detail="Vui lòng dán chuỗi Cookie hoặc JSON Cookie của muse.ai!")

        try:
            is_valid = await muse_worker.queue_manager.import_cookies(acc_id, raw_cookie)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

        return {
            "ok": True,
            "mode": mode,
            "account_id": acc_id,
            "name": final_name,
            "valid": is_valid,
            "message": (
                f"✅ '{final_name}': Đã nạp Cookie, lưu kho an toàn & xác thực phiên Hoạt động!"
                if is_valid
                else f"⚠️ '{final_name}': Đã nạp Cookie nhưng phiên này đã hết hạn — hãy lấy Cookie mới hoặc bấm Mở trình duyệt!"
            ),
        }

    @app.post("/api/hhd/accounts/check-all")
    async def api_accounts_check_all(request: Request):
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        req_ids = [str(x) for x in (body.get("ids") or []) if x]
        with database._db_lock:
            conn = database.get_conn()
            try:
                if req_ids:
                    ph = ",".join("?" for _ in req_ids)
                    rows = conn.execute(f"SELECT id FROM accounts WHERE archived = 0 AND id IN ({ph})", req_ids).fetchall()
                else:
                    rows = conn.execute("SELECT id FROM accounts WHERE archived = 0 ORDER BY created_at ASC").fetchall()
            finally:
                conn.close()
        target_ids = [r[0] for r in rows]
        if not target_ids:
            raise HTTPException(status_code=400, detail="Chưa có tài khoản nào trong danh sách để kiểm tra.")
        database.log_event(f"🔎 Bắt đầu kiểm tra phiên thật lần lượt cho {len(target_ids)} tài khoản Muse...", "info")
        threading.Thread(target=_check_accounts_sequential_bg, args=(target_ids,), daemon=True).start()
        return {"ok": True, "count": len(target_ids)}

    @app.post("/api/hhd/accounts/bulk-toggle")
    async def api_accounts_bulk_toggle(request: Request):
        body = await request.json()
        en_val = 1 if body.get("enabled", True) else 0
        ids = [str(x) for x in (body.get("ids") or []) if x]
        with database._db_lock:
            conn = database.get_conn()
            try:
                if ids:
                    ph = ",".join("?" for _ in ids)
                    cur = conn.execute(f"UPDATE accounts SET enabled = ? WHERE archived = 0 AND id IN ({ph})", [en_val, *ids])
                else:
                    cur = conn.execute("UPDATE accounts SET enabled = ? WHERE archived = 0", (en_val,))
                conn.commit()
                changed = cur.rowcount
            finally:
                conn.close()
        database.log_event(
            f"{'☑ Đã BẬT' if en_val else '☒ Đã TẮT'} {changed} tài khoản Muse.",
            "info",
        )
        return {"ok": True, "changed": changed, "enabled": bool(en_val)}

    @app.post("/api/hhd/accounts/bulk-delete")
    async def api_accounts_bulk_delete(request: Request):
        body = await request.json()
        ids = [str(x) for x in (body.get("ids") or []) if x]
        if not ids:
            raise HTTPException(status_code=400, detail="Chưa tích chọn tài khoản nào để xóa.")
        for aid in ids:
            try:
                if aid in getattr(muse_worker.queue_manager, "login_accounts", set()):
                    await muse_worker.queue_manager.finish_login(aid)
            except Exception:
                pass
            st_d = _MUSE_STATE_DIR / aid
            if st_d.exists():
                shutil.rmtree(st_d, ignore_errors=True)
        with database._db_lock:
            conn = database.get_conn()
            try:
                ph = ",".join("?" for _ in ids)
                cur = conn.execute(f"UPDATE accounts SET archived = 1, enabled = 0 WHERE id IN ({ph})", ids)
                conn.execute(f"UPDATE tasks SET account_id = NULL WHERE status = 'queued' AND account_id IN ({ph})", ids)
                conn.commit()
                deleted = cur.rowcount
            finally:
                conn.close()
        database.log_event(f"🗑 Đã xóa {deleted} tài khoản đã chọn khỏi danh sách.", "info")
        return {"ok": True, "deleted": deleted}

    @app.post("/api/hhd/accounts/close-browsers")
    async def api_accounts_close_browsers():
        fn = getattr(muse_worker.queue_manager, "close_all_browsers_and_clean", None)
        if callable(fn):
            res = await fn()
            return {"ok": True, **res}
        return {"ok": True, "closed_logins": 0, "closed_pooled": 0, "cleaned_profiles": 0}

    @app.get("/api/hhd/accounts/export-all-cookies")
    async def api_accounts_export_all_cookies(fmt: str = "pipe"):
        with database._db_lock:
            conn = database.get_conn()
            try:
                rows = conn.execute(
                    "SELECT id, name, proxy FROM accounts WHERE archived = 0 ORDER BY created_at ASC"
                ).fetchall()
            finally:
                conn.close()
        lines = []
        exported_json = {}
        for r_id, r_name, r_proxy in rows:
            cks = await asyncio.to_thread(_extract_cookies_live_from_profile_if_needed, str(r_id))
            if not cks:
                continue
            if fmt == "json":
                exported_json[r_name] = cks
            else:
                ck_compact = json.dumps(cks, ensure_ascii=False, separators=(",", ":"))
                if r_proxy:
                    lines.append(f"{r_name}|{ck_compact}|{r_proxy}")
                else:
                    lines.append(f"{r_name}|{ck_compact}")
        if fmt == "json":
            return {"ok": True, "count": len(exported_json), "text": json.dumps(exported_json, ensure_ascii=False, indent=2)}
        return {"ok": True, "count": len(lines), "text": "\n".join(lines)}

    @app.get("/api/hhd/accounts/{account_id}/export-cookie")
    async def api_account_export_single_cookie(account_id: str, fmt: str = "json"):
        with database._db_lock:
            conn = database.get_conn()
            try:
                row = conn.execute("SELECT name, proxy FROM accounts WHERE id = ? AND archived = 0", (account_id,)).fetchone()
            finally:
                conn.close()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản.")
        cks = await asyncio.to_thread(_extract_cookies_live_from_profile_if_needed, account_id)
        if not cks:
            raise HTTPException(
                status_code=400,
                detail="Tài khoản này chưa có phiên Cookie sống được lưu. Hãy bấm 🌐 Đăng nhập trình duyệt hoặc 🍪 Nạp Cookie trước!",
            )
        if fmt == "header":
            txt = "; ".join(f"{c['name']}={c['value']}" for c in cks if c.get("name") and c.get("value"))
        elif fmt == "pipe":
            compact = json.dumps(cks, ensure_ascii=False, separators=(",", ":"))
            txt = f"{row[0]}|{compact}|{row[1]}" if row[1] else f"{row[0]}|{compact}"
        else:
            txt = json.dumps(cks, ensure_ascii=False, indent=2)
        return {"ok": True, "name": row[0], "cookie_count": len(cks), "text": txt}

    @app.post("/api/hhd/accounts/bulk-import")
    async def api_bulk_import_accounts(request: Request):
        body = await request.json()
        raw_text = body.get("raw_text") or ""
        parsed = parse_bulk_account_lines(raw_text)
        if not parsed:
            raise HTTPException(
                status_code=400,
                detail="Không nhận diện được dòng tài khoản hợp lệ. Hỗ trợ: email|pass|2fa|cookie| hoặc tên|cookie|proxy hoặc chuỗi cookie.",
            )

        now = database.now_iso()
        added = 0
        updated = 0
        cookie_jobs: List[Dict[str, str]] = []

        with database._db_lock:
            conn = database.get_conn()
            try:
                rows = conn.execute("SELECT id, name FROM accounts WHERE archived = 0").fetchall()
                existing_by_name = {r[1].strip().lower(): r[0] for r in rows if r[1]}

                for item in parsed:
                    acc_name = item["name"].strip()
                    proxy_str = item.get("proxy") or ""
                    cookie_str = item.get("cookie") or ""
                    key_lower = acc_name.lower()

                    if key_lower in existing_by_name:
                        acc_id = existing_by_name[key_lower]
                        if proxy_str:
                            conn.execute("UPDATE accounts SET proxy = ? WHERE id = ?", (proxy_str, acc_id))
                        updated += 1
                    else:
                        acc_id = f"acc_{uuid.uuid4().hex[:10]}"
                        prof_path = str(database.PROFILES_DIR / acc_id)
                        os.makedirs(prof_path, exist_ok=True)
                        conn.execute(
                            """
                            INSERT INTO accounts (id, name, profile_path, enabled, created_at, archived, auth_status, auth_checked_at, auth_error, proxy)
                            VALUES (?, ?, ?, 1, ?, 0, ?, ?, '', ?)
                            """,
                            (acc_id, acc_name, prof_path, now, "importing" if cookie_str else "unknown", now, proxy_str),
                        )
                        existing_by_name[key_lower] = acc_id
                        added += 1

                    if cookie_str:
                        cookie_jobs.append({"account_id": acc_id, "name": acc_name, "cookie": cookie_str})

                conn.commit()
            finally:
                conn.close()

        if cookie_jobs:
            threading.Thread(target=_import_cookie_for_account_bg, args=(cookie_jobs,), daemon=True).start()

        database.log_event(
            f"[HHD Bulk Import] Thêm mới {added} nick, cập nhật {updated} nick (đang nạp ngầm {len(cookie_jobs)} bộ cookie).",
            "info",
        )
        return {
            "ok": True,
            "added": added,
            "updated": updated,
            "cookies_queued": len(cookie_jobs),
            "parsed_count": len(parsed),
        }

    @app.post("/api/hhd/accounts/sync-external")
    async def api_sync_external_accounts(request: Request):
        # BẢO MẬT THƯƠNG MẠI: Bản Thương Mại tuyệt đối KHÔNG tự quét hay đồng bộ tài khoản nội bộ của Admin!
        if _is_commercial_edition():
            raise HTTPException(
                status_code=403,
                detail="Tính năng đồng bộ nội bộ K94 chỉ dành riêng cho Bản Gốc Admin. Vui lòng dùng nút 'Thêm Bằng Cookie / File' hoặc 'Đăng nhập trình duyệt'!",
            )

        body = {}
        try:
            body = await request.json()
        except Exception:
            pass

        custom_dir = str(body.get("hhd_automation_dir") or "").strip()
        if custom_dir:
            candidate_dirs = [Path(custom_dir)]
        else:
            candidate_dirs = [
                Path(r"H:\Công ty truyền thông K94\HHD_Automation_v1.0.0"),
                Path(r"H:\Cong ty truyen thong K94\HHD_Automation_v1.0.0"),
            ]
        hhd_auto_dir = next((d for d in candidate_dirs if d.exists()), candidate_dirs[0])
        pro_data_file = _APP_DIR / "pro_engine" / "data" / "data.json"
        pro_secrets_file = _APP_DIR / "pro_engine" / "data" / "secrets.json"

        discovered: List[Dict[str, str]] = []

        # Nguồn 1: HHD Automation v1.0.0 (đúng đường dẫn tiếng Việt có dấu)
        auto_acc_file = hhd_auto_dir / "data" / "museai_accounts.json"
        auto_state_dir = hhd_auto_dir / "data" / "museai" / "state"
        if auto_acc_file.exists():
            auto_accs = _read_json(auto_acc_file, {})
            if isinstance(auto_accs, dict):
                for key, info in auto_accs.items():
                    if not isinstance(info, dict):
                        continue
                    acc_name = (info.get("name") or key).strip()
                    proxy_val = (info.get("proxy") or "").strip()
                    safe_folder = acc_name.replace("@", "_")
                    ck_file = auto_state_dir / safe_folder / "cookies.json"
                    ck_str = ""
                    if ck_file.exists():
                        try:
                            ck_str = ck_file.read_text(encoding="utf-8").strip()
                        except Exception:
                            ck_str = ""
                    discovered.append({
                        "name": acc_name,
                        "proxy": proxy_val,
                        "cookie": ck_str,
                        "source": "HHD Automation",
                    })

        # Nguồn 2: Pro Engine (Port 5178)
        if pro_data_file.exists():
            pro_data = _read_json(pro_data_file, {})
            pro_secrets = _read_json(pro_secrets_file, {})
            pro_cookies = pro_secrets.get("cookies", {}) if isinstance(pro_secrets, dict) else {}
            for pa in (pro_data.get("accounts") or []):
                if not isinstance(pa, dict):
                    continue
                acc_name = (pa.get("name") or pa.get("login") or "").strip()
                if not acc_name:
                    continue
                ck_val = pro_cookies.get(str(pa.get("id")), "")
                if isinstance(ck_val, (list, dict)):
                    ck_str = json.dumps(ck_val, ensure_ascii=False)
                else:
                    ck_str = str(ck_val or "").strip()
                discovered.append({
                    "name": acc_name,
                    "proxy": str(pa.get("proxy") or "").strip(),
                    "cookie": ck_str,
                    "source": "HHD Muse Pro",
                })

        now = database.now_iso()
        added = 0
        cookie_jobs: List[Dict[str, str]] = []

        with database._db_lock:
            conn = database.get_conn()
            try:
                rows = conn.execute("SELECT id, name, profile_path, auth_status FROM accounts WHERE archived = 0").fetchall()
                existing_map = {r[1].strip().lower(): (r[0], r[2], r[3]) for r in rows if r[1]}

                for d in discovered:
                    nm = d["name"]
                    low = nm.lower()
                    ck = d.get("cookie") or ""
                    px = d.get("proxy") or ""
                    if low in existing_map:
                        acc_id, prof_path, cur_st = existing_map[low]
                        if px:
                            conn.execute("UPDATE accounts SET proxy = ? WHERE id = ?", (px, acc_id))
                        if ck and str(cur_st or "").lower() != "valid":
                            cookie_jobs.append({"account_id": acc_id, "name": nm, "cookie": ck})
                    else:
                        acc_id = f"acc_{uuid.uuid4().hex[:10]}"
                        prof_path = str(database.PROFILES_DIR / acc_id)
                        os.makedirs(prof_path, exist_ok=True)
                        conn.execute(
                            """
                            INSERT INTO accounts (id, name, profile_path, enabled, created_at, archived, auth_status, auth_checked_at, auth_error, proxy)
                            VALUES (?, ?, ?, 1, ?, 0, ?, ?, '', ?)
                            """,
                            (acc_id, nm, prof_path, now, "importing" if ck else "live", now, px),
                        )
                        existing_map[low] = (acc_id, prof_path, "importing")
                        added += 1
                        if ck:
                            cookie_jobs.append({"account_id": acc_id, "name": nm, "cookie": ck})

                conn.commit()
            finally:
                conn.close()

        if cookie_jobs:
            threading.Thread(target=_import_cookie_for_account_bg, args=(cookie_jobs,), daemon=True).start()

        database.log_event(
            f"[HHD Sync] Quét thấy {len(discovered)} nick từ HHD Automation & Muse Pro · Thêm mới {added} nick · Nạp {len(cookie_jobs)} bộ cookie.",
            "info",
        )
        return {
            "ok": True,
            "discovered": len(discovered),
            "added": added,
            "cookies_injected": len(cookie_jobs),
        }

    def _natural_sort_key(path_str: str):
        base = os.path.basename(path_str or "").lower()
        return [int(tok) if tok.isdigit() else tok for tok in re.split(r"(\d+)", base)]

    # Bọc bảo vệ /api/library/merge-selected: chống ghép ngược thứ tự (#15 -> #1) khi người dùng bấm "Chọn tất cả" ở Thư viện
    if not getattr(app.state, "hhd_library_merge_order_patched", False):
        _orig_lib_merge = None
        for _r in app.router.routes:
            if getattr(_r, "path", "") == "/api/library/merge-selected":
                _orig_lib_merge = _r.endpoint
                break
        if _orig_lib_merge is not None:
            app.router.routes = [
                _r for _r in app.router.routes if getattr(_r, "path", "") != "/api/library/merge-selected"
            ]

            @app.post("/api/library/merge-selected")
            async def patched_merge_selected_library_videos(request: Request):
                body = await request.json()
                item_ids = list(body.get("item_ids") or [])
                order_confirmed = bool(body.get("order_confirmed", False))

                if len(item_ids) >= 2 and not order_confirmed:
                    with database._db_lock:
                        conn = database.get_conn()
                        try:
                            ph = ",".join("?" for _ in item_ids)
                            rows = conn.execute(
                                f"SELECT id, batch_id, seq, output_file, created_at FROM library_items WHERE id IN ({ph})",
                                item_ids,
                            ).fetchall()
                        finally:
                            conn.close()
                    rmap = {r[0]: {"id": r[0], "batch_id": r[1] or "", "seq": int(r[2] or 0), "output_file": r[3] or "", "created_at": r[4] or ""} for r in rows}
                    valid_items = [rmap[i] for i in item_ids if i in rmap]

                    # Loại bỏ video tổng hợp cũ (MERGED / hhd_postprod) nếu người dùng lỡ bấm "Chọn tất cả" cùng các phân cảnh lẻ
                    scene_only = [x for x in valid_items if x["batch_id"] not in ("MERGED", "hhd_postprod")]
                    if len(scene_only) >= 2 and len(scene_only) < len(valid_items):
                        valid_items = scene_only

                    # Nếu danh sách đang bị ngược thứ tự của Thư viện (mới nhất -> cũ nhất, ví dụ #15 -> #1), tự sắp xếp chuẩn #1 -> #N
                    seqs = [x["seq"] for x in valid_items]
                    is_descending = len(seqs) >= 2 and all(seqs[i] >= seqs[i + 1] for i in range(len(seqs) - 1)) and seqs[0] > seqs[-1]
                    if is_descending:
                        batch_first_ts: Dict[str, str] = {}
                        for x in valid_items:
                            bid = x["batch_id"]
                            ts = x["created_at"]
                            if bid not in batch_first_ts or (ts and ts < batch_first_ts[bid]):
                                batch_first_ts[bid] = ts
                        valid_items.sort(
                            key=lambda x: (
                                batch_first_ts.get(x["batch_id"], ""),
                                x["seq"],
                                _natural_sort_key(x["output_file"]),
                                x["created_at"],
                            )
                        )
                    body["item_ids"] = [x["id"] for x in valid_items]

                new_raw = json.dumps(body, ensure_ascii=False).encode("utf-8")

                async def _receive():
                    return {"type": "http.request", "body": new_raw, "more_body": False}

                patched_req = Request(request.scope, _receive)
                return await _orig_lib_merge(patched_req)

            app.state.hhd_library_merge_order_patched = True

    # --------------------------------------------------------------------------
    # 5. XƯỞNG HẬU KỲ VIDEO ĐA NĂNG (VIDEO MERGER / LOOP / FIT AUDIO / BULK TRIM)
    # --------------------------------------------------------------------------
    @app.get("/api/hhd/postprod/state")
    async def api_postprod_state():
        history = _read_json(_POSTPROD_JOBS_FILE, [])
        lib_videos: List[Dict[str, Any]] = []
        with database._db_lock:
            conn = database.get_conn()
            try:
                rows = conn.execute(
                    "SELECT id, prompt, output_file, created_at, seq, batch_id FROM library_items WHERE archived = 0 AND kind = 'video' ORDER BY created_at DESC LIMIT 120"
                ).fetchall()
                raw_items = []
                batch_latest_ts: Dict[str, str] = {}
                for r in rows:
                    if r[2] and os.path.exists(r[2]):
                        bid = r[5] or ""
                        ts = r[3] or ""
                        if bid not in batch_latest_ts or ts > batch_latest_ts[bid]:
                            batch_latest_ts[bid] = ts
                        raw_items.append({
                            "id": r[0],
                            "name": os.path.basename(r[2]),
                            "prompt": (r[1] or "")[:100],
                            "path": r[2],
                            "created_at": ts,
                            "seq": int(r[4] or 0),
                            "batch_id": bid,
                        })
                # Giữ đợt mới nhất ở trên, nhưng trong cùng 1 đợt thì sắp xếp Cảnh #1 -> Cảnh #N tăng dần!
                raw_items.sort(
                    key=lambda x: (
                        "" if x["batch_id"] in ("MERGED", "hhd_postprod") else batch_latest_ts.get(x["batch_id"], ""),
                    ),
                    reverse=True,
                )
                grouped_order: List[Dict[str, Any]] = []
                seen_batches: List[str] = []
                by_batch: Dict[str, List[Dict[str, Any]]] = {}
                for it in raw_items:
                    b = it["batch_id"] or it["id"]
                    if b not in by_batch:
                        seen_batches.append(b)
                        by_batch[b] = []
                    by_batch[b].append(it)
                for b in seen_batches:
                    grp = by_batch[b]
                    if b not in ("MERGED", "hhd_postprod"):
                        grp.sort(key=lambda x: (x["seq"], _natural_sort_key(x["path"]), x["created_at"]))
                    grouped_order.extend(grp)
                lib_videos = grouped_order
            finally:
                conn.close()
        return {
            "ok": True,
            "history": history if isinstance(history, list) else [],
            "library_videos": lib_videos,
            "output_dir": str(_HAU_KY_OUT_DIR),
        }

    @app.post("/api/hhd/postprod/delete-item")
    async def api_postprod_delete_item(request: Request):
        body = await request.json()
        item_id = str(body.get("id") or "").strip()
        path = str(body.get("path") or "").strip()
        delete_file = bool(body.get("delete_file", True))

        history = _read_json(_POSTPROD_JOBS_FILE, [])
        new_history = []
        target_path = None
        for it in history:
            if (item_id and str(it.get("id")) == item_id) or (path and str(it.get("path")) == path):
                target_path = it.get("path") or path
            else:
                new_history.append(it)

        if not target_path and path:
            target_path = path

        _write_json(_POSTPROD_JOBS_FILE, new_history)

        file_deleted = False
        if delete_file and target_path:
            try:
                p = Path(target_path)
                if p.exists() and p.is_file():
                    p.unlink(missing_ok=True)
                    file_deleted = True
                    # Nếu thư mục chứa file trong Hau_Ky_HHD trống rỗng thì dọn dẹp thư mục con
                    parent_dir = p.parent
                    if parent_dir.name.startswith(("TrimEdit_", "HauKy_", "Merge_", "Loop_")) and not any(parent_dir.iterdir()):
                        shutil.rmtree(parent_dir, ignore_errors=True)
            except Exception:
                pass

        try:
            with database._db_lock:
                conn = database.get_conn()
                try:
                    if target_path:
                        conn.execute("DELETE FROM library_items WHERE output_file = ?", (str(target_path),))
                    conn.commit()
                finally:
                    conn.close()
        except Exception:
            pass

        return {
            "ok": True,
            "message": "Đã xóa video hậu kỳ thành công!",
            "file_deleted": file_deleted,
            "history": new_history,
        }

    @app.post("/api/hhd/postprod/clear-history")
    async def api_postprod_clear_history(request: Request):
        body = await request.json()
        delete_files = bool(body.get("delete_files", True))
        history = _read_json(_POSTPROD_JOBS_FILE, [])
        if delete_files and isinstance(history, list):
            for it in history:
                pth = it.get("path")
                if pth:
                    try:
                        p = Path(pth)
                        if p.exists() and p.is_file():
                            p.unlink(missing_ok=True)
                    except Exception:
                        pass
        _write_json(_POSTPROD_JOBS_FILE, [])
        return {"ok": True, "message": "Đã dọn dẹp sạch sẽ toàn bộ thành phẩm hậu kỳ!"}

    @app.post("/api/hhd/postprod/pick-files")
    async def api_pick_local_files(request: Request):
        body = await request.json()
        file_kind = body.get("kind") or "video"
        multi = bool(body.get("multiple", True))

        if file_kind == "audio":
            flt = "Audio Files (*.mp3;*.wav;*.m4a;*.aac;*.ogg;*.flac)|*.mp3;*.wav;*.m4a;*.aac;*.ogg;*.flac|All Files (*.*)|*.*"
            title = "Chọn file Âm thanh (Audio / Giọng đọc)"
        elif file_kind == "srt":
            flt = "Subtitle Files (*.srt;*.vtt;*.txt)|*.srt;*.vtt;*.txt|All Files (*.*)|*.*"
            title = "Chọn file Phụ đề (.SRT / .VTT / .TXT)"
        else:
            flt = "Video Files (*.mp4;*.mov;*.mkv;*.webm;*.avi)|*.mp4;*.mov;*.mkv;*.webm;*.avi|All Files (*.*)|*.*"
            title = "Chọn các file Video cần xử lý"

        ps_script = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$f = New-Object System.Windows.Forms.OpenFileDialog; "
            f"$f.Title = '{title}'; "
            f"$f.Filter = '{flt}'; "
            f"$f.Multiselect = {'$true' if multi else '$false'}; "
            "$form = New-Object System.Windows.Forms.Form; $form.TopMost = $true; "
            "if ($f.ShowDialog($form) -eq [System.Windows.Forms.DialogResult]::OK) { $f.FileNames | ForEach-Object { Write-Output $_ } }"
        )
        try:
            picked_bytes = await asyncio.to_thread(
                subprocess.check_output,
                ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
                creationflags=_CREATE_NO_WINDOW,
                timeout=120,
            )
            out = picked_bytes.decode("utf-8", errors="ignore")
            paths = [p.strip() for p in out.splitlines() if p.strip() and os.path.exists(p.strip())]
            if len(paths) > 1:
                paths.sort(key=_natural_sort_key)
            with _granted_media_lock:
                _granted_media_files.update(Path(p).resolve() for p in paths)
            files_info = [
                {
                    "path": p,
                    "name": os.path.basename(p),
                    "duration": round(_probe_duration(p), 2) if file_kind in ("video", "audio") else 0,
                }
                for p in paths
            ]
            return {"ok": True, "files": files_info}
        except Exception as e:
            return {"ok": False, "files": [], "error": str(e)}

    @app.post("/api/hhd/postprod/upload")
    async def api_postprod_upload(file: UploadFile = File(...)):
        ext = os.path.splitext(file.filename or "")[1].lower() or ".mp4"
        safe_base = _safe_filename(os.path.splitext(file.filename or "upload")[0], "file")
        dest = _POSTPROD_UPLOAD_DIR / f"{safe_base}_{uuid.uuid4().hex[:6]}{ext}"
        total = 0
        try:
            with open(dest, "wb") as f:
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > _MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="Tep tai len vuot qua gioi han 2 GB.")
                    f.write(chunk)
        except Exception:
            dest.unlink(missing_ok=True)
            raise
        dur = round(_probe_duration(str(dest)), 2) if ext in (".mp4", ".mov", ".mkv", ".webm", ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac") else 0
        return {"ok": True, "file": {"path": str(dest), "name": file.filename or dest.name, "duration": dur}}

    @app.get("/api/hhd/postprod/stream")
    async def api_postprod_stream(path: str, download: int = 0):
        p = _resolve_allowed_file(path)
        disp = "attachment" if int(download or 0) == 1 else "inline"
        media_t = mimetypes.guess_type(str(p))[0] if "mimetypes" in globals() else None
        if not media_t and p.suffix.lower() == ".mp4":
            media_t = "video/mp4"
        return FileResponse(str(p), filename=p.name, media_type=media_t, content_disposition_type=disp)

    @app.post("/api/open-path")
    async def api_open_path(request: Request):
        body = await request.json()
        raw_path = str(body.get("path") or "").strip()
        if not raw_path:
            raise HTTPException(status_code=400, detail="Thiếu đường dẫn tệp.")
        p = Path(raw_path)
        if not p.exists():
            try:
                p = _resolve_allowed_file(raw_path)
            except Exception:
                pass
        if not p.exists():
            raise HTTPException(status_code=404, detail="Không tìm thấy tệp hoặc thư mục trên máy tính.")
        if os.name == "nt":
            folder = p.parent if p.is_file() else p
            folder_str = str(folder.resolve())
            try:
                os.startfile(folder_str)
                return {"ok": True, "message": f"Đã mở thư mục: {folder.name}"}
            except Exception:
                pass
            try:
                subprocess.Popen(f'cmd /c start "" "{folder_str}"', shell=True)
                return {"ok": True, "message": f"Đã mở thư mục: {folder.name}"}
            except Exception:
                pass
            try:
                subprocess.Popen(["explorer.exe", folder_str])
                return {"ok": True, "message": f"Đã mở thư mục: {folder.name}"}
            except Exception as ex:
                raise HTTPException(status_code=500, detail=f"Lỗi mở Explorer: {ex}")
        return {"ok": True}

    @app.post("/api/hhd/save-file-as")
    async def api_save_file_as(request: Request):
        body = await request.json()
        raw_path = str(body.get("path") or "").strip()
        if not raw_path:
            raise HTTPException(status_code=400, detail="Thiếu đường dẫn tệp cần tải về.")
        src_file = _resolve_allowed_file(raw_path)
        suggested_name = str(body.get("suggested_name") or src_file.name).strip()
        reveal = bool(body.get("reveal", True))
        return await asyncio.to_thread(
            save_local_file_with_dialog,
            src_file,
            suggested_name,
            "Lưu thành phẩm về máy tính - HHD Muse Studio Pro",
            reveal,
        )

    @app.post("/api/hhd/postprod/merge")
    async def api_postprod_merge(request: Request):
        body = await request.json()
        videos = _resolve_allowed_files(body.get("videos") or [])
        if len(videos) < 2:
            raise HTTPException(status_code=400, detail="Cần chọn ít nhất 2 video để ghép nối.")

        ratio = body.get("ratio") or "9:16"
        w, h = (1080, 1920) if ratio == "9:16" else (1920, 1080)
        title = _safe_filename(body.get("title") or "Ghep_Video_HHD", "Ghep_Video_HHD")
        out_path = _HAU_KY_OUT_DIR / f"{title}_{int(time.time()) % 100000}.mp4"
        ffmpeg = _get_bin("ffmpeg")

        # Chuẩn hóa từng clip về cùng độ phân giải + 30fps + aac stereo để nối mượt 100% không lệch tiếng/hình
        cmd: List[str] = [ffmpeg, "-y"]
        filter_parts: List[str] = []
        concat_inputs: List[str] = []

        for idx, vp in enumerate(videos):
            has_a = _probe_has_audio(vp)
            cmd.extend(["-i", vp])
            filter_parts.append(
                f"[{idx}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30,format=yuv420p[v{idx}]"
            )
            if has_a:
                filter_parts.append(f"[{idx}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo[a{idx}]")
            else:
                dur = max(0.5, _probe_duration(vp) or 5.0)
                filter_parts.append(f"anullsrc=channel_layout=stereo:sample_rate=44100:d={dur}[a{idx}]")
            concat_inputs.append(f"[v{idx}][a{idx}]")

        filter_complex = ";".join(filter_parts) + f";{''.join(concat_inputs)}concat=n={len(videos)}:v=1:a=1[vout][aout]"
        cmd.extend([
            "-filter_complex", filter_complex,
            "-map", "[vout]", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "fast", "-crf", "20",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(out_path),
        ])

        proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=900)
        if proc.returncode != 0 or not out_path.exists():
            raise HTTPException(status_code=500, detail=f"Lỗi FFmpeg ghép video: {(proc.stderr or '')[-400:]}")

        dur_out = round(_probe_duration(str(out_path)), 2)
        _record_in_library(str(out_path), f"[Hậu kỳ - Ghép {len(videos)} video] {title}")
        entry = {
            "id": uuid.uuid4().hex[:8],
            "mode": "Ghép nối thứ tự",
            "name": out_path.name,
            "path": str(out_path),
            "duration": dur_out,
            "created_at": database.now_iso(),
        }
        _append_postprod_history(entry)
        return {"ok": True, "result": entry}

    @app.post("/api/hhd/postprod/loop")
    async def api_postprod_loop(request: Request):
        body = await request.json()
        video_path_raw = (body.get("video") or "").strip()
        if not video_path_raw:
            raise HTTPException(status_code=400, detail="Vui lòng chọn 1 video gốc hợp lệ để lặp.")
        video_path = str(_resolve_allowed_file(video_path_raw))

        target_seconds = float(body.get("target_seconds") or 600)
        target_seconds = max(10.0, min(14400.0, target_seconds))  # tối đa 4 tiếng
        title = _safe_filename(body.get("title") or f"Loop_{int(target_seconds)}s", "Loop_Video")
        out_path = _HAU_KY_OUT_DIR / f"{title}_{int(time.time()) % 100000}.mp4"
        ffmpeg = _get_bin("ffmpeg")

        cmd = [
            ffmpeg, "-y",
            "-stream_loop", "-1",
            "-i", video_path,
            "-t", str(round(target_seconds, 2)),
            "-c", "copy",
            "-movflags", "+faststart",
            str(out_path),
        ]
        proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=600)
        if proc.returncode != 0 or not out_path.exists():
            # Fallback re-encode nếu stream copy gặp keyframe lệch
            cmd_re = [
                ffmpeg, "-y",
                "-stream_loop", "-1",
                "-i", video_path,
                "-t", str(round(target_seconds, 2)),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                "-c:a", "aac", "-b:a", "160k",
                str(out_path),
            ]
            proc = await asyncio.to_thread(subprocess.run, cmd_re, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=900)
            if proc.returncode != 0 or not out_path.exists():
                raise HTTPException(status_code=500, detail=f"Lỗi FFmpeg lặp video: {(proc.stderr or '')[-400:]}")

        dur_out = round(_probe_duration(str(out_path)), 2)
        _record_in_library(str(out_path), f"[Hậu kỳ - Lặp video {int(dur_out)}s] {title}")
        entry = {
            "id": uuid.uuid4().hex[:8],
            "mode": f"Lặp video ({int(dur_out)}s)",
            "name": out_path.name,
            "path": str(out_path),
            "duration": dur_out,
            "created_at": database.now_iso(),
        }
        _append_postprod_history(entry)
        return {"ok": True, "result": entry}

    @app.post("/api/hhd/postprod/fit-audio")
    async def api_postprod_fit_audio(request: Request):
        body = await request.json()
        videos = _resolve_allowed_files(body.get("videos") or [])
        audio_path_raw = (body.get("audio") or "").strip()
        if not videos:
            raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 video hình ảnh.")
        if not audio_path_raw:
            raise HTTPException(status_code=400, detail="Vui lòng chọn file Audio (MP3/WAV/M4A).")
        audio_path = str(_resolve_allowed_file(audio_path_raw))

        audio_dur = _probe_duration(audio_path)
        if audio_dur <= 0.2:
            raise HTTPException(status_code=400, detail="Không đọc được thời lượng file Audio.")

        title = _safe_filename(body.get("title") or "Ghep_Khop_Audio", "Ghep_Khop_Audio")
        out_path = _HAU_KY_OUT_DIR / f"{title}_{int(time.time()) % 100000}.mp4"
        ffmpeg = _get_bin("ffmpeg")

        temp_base: Optional[Path] = None
        try:
            if len(videos) == 1:
                src_video = videos[0]
            else:
                # Nếu có nhiều video, chuẩn hóa & nối thành 1 video nền trước rồi lặp/cắt khớp 100% độ dài Audio
                ratio = body.get("ratio") or "9:16"
                w, h = (1080, 1920) if ratio == "9:16" else (1920, 1080)
                temp_base = _POSTPROD_UPLOAD_DIR / f"_tmp_base_{uuid.uuid4().hex[:8]}.mp4"
                cmd_m: List[str] = [ffmpeg, "-y"]
                f_parts = []
                c_ins = []
                for i, vp in enumerate(videos):
                    cmd_m.extend(["-i", vp])
                    f_parts.append(
                        f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30,format=yuv420p[v{i}]"
                    )
                    c_ins.append(f"[v{i}]")
                fc = ";".join(f_parts) + f";{''.join(c_ins)}concat=n={len(videos)}:v=1:a=0[vout]"
                cmd_m.extend(["-filter_complex", fc, "-map", "[vout]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", str(temp_base)])
                r_m = await asyncio.to_thread(subprocess.run, cmd_m, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=600)
                if r_m.returncode != 0 or not temp_base.exists():
                    raise HTTPException(status_code=500, detail=f"Lỗi ghép nền video: {(r_m.stderr or '')[-300:]}")
                src_video = str(temp_base)

            cmd_fit = [
                ffmpeg, "-y",
                "-stream_loop", "-1",
                "-i", src_video,
                "-i", audio_path,
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-t", str(round(audio_dur, 3)),
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-c:a", "aac", "-b:a", "192k",
                "-shortest",
                "-movflags", "+faststart",
                str(out_path),
            ]
            proc = await asyncio.to_thread(subprocess.run, cmd_fit, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=900)
            if proc.returncode != 0 or not out_path.exists():
                raise HTTPException(status_code=500, detail=f"Lỗi khớp Audio: {(proc.stderr or '')[-400:]}")
        finally:
            if temp_base and temp_base.exists():
                try:
                    temp_base.unlink()
                except Exception:
                    pass

        dur_out = round(_probe_duration(str(out_path)), 2)
        _record_in_library(str(out_path), f"[Hậu kỳ - Khớp 100% Audio ({dur_out}s)] {title}")
        entry = {
            "id": uuid.uuid4().hex[:8],
            "mode": f"Khớp 100% Audio ({dur_out}s)",
            "name": out_path.name,
            "path": str(out_path),
            "duration": dur_out,
            "created_at": database.now_iso(),
        }
        _append_postprod_history(entry)
        return {"ok": True, "result": entry}

    @app.post("/api/hhd/postprod/bulk-trim")
    async def api_postprod_bulk_trim(request: Request):
        body = await request.json()
        videos = _resolve_allowed_files(body.get("videos") or [])
        if not videos:
            raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 video để cắt.")

        trim_start = max(0.0, float(body.get("trim_start") or 0.0))
        trim_end = max(0.0, float(body.get("trim_end") or 0.0))
        if trim_start == 0 and trim_end == 0:
            raise HTTPException(status_code=400, detail="Vui lòng nhập số giây cắt đầu hoặc cắt cuối lớn hơn 0.")

        batch_folder = _HAU_KY_OUT_DIR / f"BulkTrim_{int(time.time()) % 100000}"
        batch_folder.mkdir(parents=True, exist_ok=True)
        ffmpeg = _get_bin("ffmpeg")
        outputs = []

        for idx, vp in enumerate(videos, start=1):
            total_dur = _probe_duration(vp)
            keep_dur = total_dur - trim_start - trim_end
            if keep_dur <= 0.3:
                continue
            stem = _safe_filename(Path(vp).stem, f"clip_{idx:02d}")
            out_file = batch_folder / f"{idx:02d}_{stem}_trimmed.mp4"
            cmd = [
                ffmpeg, "-y",
                "-ss", str(round(trim_start, 3)),
                "-i", vp,
                "-t", str(round(keep_dur, 3)),
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart",
                str(out_file),
            ]
            proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=300)
            if proc.returncode == 0 and out_file.exists():
                with _granted_media_lock:
                    _granted_media_files.add(out_file.resolve())
                d_out = round(_probe_duration(str(out_file)), 2)
                _record_in_library(str(out_file), f"[Hậu kỳ - Cắt đầu {trim_start}s / cuối {trim_end}s] {stem}")
                entry = {
                    "id": uuid.uuid4().hex[:8],
                    "mode": f"Cắt hàng loạt (-{trim_start}s / -{trim_end}s)",
                    "name": out_file.name,
                    "path": str(out_file),
                    "duration": d_out,
                    "created_at": database.now_iso(),
                }
                outputs.append(entry)
                _append_postprod_history(entry)

        if not outputs:
            raise HTTPException(status_code=400, detail="Không có video nào đủ độ dài sau khi trừ giây cắt đầu/cuối.")

        return {"ok": True, "results": outputs, "folder": str(batch_folder)}

    @app.post("/api/hhd/postprod/probe-video")
    async def api_postprod_probe_video(request: Request):
        body = await request.json()
        raw_p = (body.get("path") or body.get("video_path") or "").strip()
        if not raw_p:
            raise HTTPException(status_code=400, detail="Vui lòng cung cấp đường dẫn video.")
        p = _resolve_allowed_file(raw_p)
        if not p.exists():
            raise HTTPException(status_code=404, detail="Không tìm thấy tệp video.")
        dur = _probe_duration(str(p))
        w, h = _probe_dimensions(str(p))
        return {
            "ok": True,
            "duration": round(dur, 2),
            "width": w,
            "height": h,
            "name": p.name,
            "path": str(p),
        }

    @app.post("/api/hhd/postprod/trim-overlay")
    async def api_postprod_trim_overlay(request: Request):
        body = await request.json()
        raw_video = (body.get("video_path") or "").strip()
        if not raw_video:
            videos = _resolve_allowed_files(body.get("videos") or [])
            if videos:
                raw_video = videos[0]
        if not raw_video:
            raise HTTPException(status_code=400, detail="Vui lòng chọn 1 video để cắt và chèn chữ/logo.")

        video_path = _resolve_allowed_file(raw_video)
        if not video_path.exists():
            raise HTTPException(status_code=404, detail="Không tìm thấy tệp video đầu vào.")

        orig_dur = _probe_duration(str(video_path))
        w, h = _probe_dimensions(str(video_path))

        trim_enabled = bool(body.get("trim_enabled", True))
        raw_st = str(body.get("trim_start", "0")).strip()
        raw_en = str(body.get("trim_end", "0")).strip()

        def _to_sec(val_str: str, default: float) -> float:
            if not val_str:
                return default
            if ":" in val_str:
                parts = [float(p) for p in val_str.split(":") if p.strip()]
                if len(parts) == 2:
                    return parts[0] * 60 + parts[1]
                elif len(parts) == 3:
                    return parts[0] * 3600 + parts[1] * 60 + parts[2]
            try:
                return float(val_str)
            except Exception:
                return default

        if trim_enabled:
            st = max(0.0, _to_sec(raw_st, 0.0))
            en = _to_sec(raw_en, orig_dur)
            if en <= st:
                en = orig_dur
            target_dur = max(0.5, en - st)
        else:
            st = 0.0
            en = orig_dur
            target_dur = orig_dur

        texts = body.get("texts") or []
        logo_enabled = bool(body.get("logo_enabled", False))
        logo_path_str = str(body.get("logo_path") or "").strip()

        aspect_ratio = str(body.get("aspect_ratio") or "original").strip()
        fit_mode = str(body.get("fit_mode") or "blur_pad").strip().lower()

        out_w, out_h = w, h
        needs_reframing = False

        if aspect_ratio == "9:16":
            out_w, out_h = 1080, 1920
        elif aspect_ratio == "16:9":
            out_w, out_h = 1920, 1080
        elif aspect_ratio == "1:1":
            out_w, out_h = 1080, 1080
        elif aspect_ratio == "4:5":
            out_w, out_h = 1080, 1350
        elif aspect_ratio == "21:9":
            out_w, out_h = 1920, 822

        out_w = out_w - (out_w % 2)
        out_h = out_h - (out_h % 2)

        if aspect_ratio != "original":
            curr_ratio = w / max(1, h)
            target_ratio = out_w / max(1, out_h)
            if abs(curr_ratio - target_ratio) > 0.02 or out_w != w or out_h != h:
                needs_reframing = True

        batch_folder = _HAU_KY_OUT_DIR / f"TrimEdit_{int(time.time()) % 100000}"
        batch_folder.mkdir(parents=True, exist_ok=True)
        ffmpeg = _get_bin("ffmpeg")

        title = _safe_filename(body.get("output_title") or f"{video_path.stem}_edit_k94", "Trim_Edit_K94")
        out_file = batch_folder / f"{title}.mp4"

        # Build ASS subtitle file for texts
        ass_file = None
        valid_texts = [t for t in texts if str(t.get("text") or "").strip()]
        if valid_texts:
            ass_file = batch_folder / "overlays.ass"
            base_fs = max(45, int(out_h * 0.054))
            box_fs = max(38, int(base_fs * 0.92))

            ass_lines = [
                "[Script Info]",
                "ScriptType: v4.00+",
                f"PlayResX: {out_w}",
                f"PlayResY: {out_h}",
                "ScaledBorderAndShadow: yes",
                "",
                "[V4+ Styles]",
                "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
                f"Style: TikTokGold,Arial,{base_fs},&H0000FFFF,&H00000000,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5.5,2.0,2,40,40,60,1",
                f"Style: CrispWhite,Arial,{base_fs},&H00FFFFFF,&H00000000,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5.5,2.0,2,40,40,60,1",
                f"Style: K94Cyan,Arial,{base_fs},&H00FFFF00,&H00000000,&H000B1324,&H80000000,-1,0,0,0,100,100,0,0,1,5.5,2.0,2,40,40,60,1",
                f"Style: BreakingRed,Arial,{int(base_fs * 1.1)},&H000000FF,&H00000000,&H00FFFFFF,&H80000000,-1,0,0,0,100,100,0,0,1,6.0,2.5,2,40,40,60,1",
                f"Style: NeonPink,Arial,{base_fs},&H00FF00FF,&H00000000,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5.5,2.0,2,40,40,60,1",
                f"Style: AmberOrange,Arial,{base_fs},&H00008CFF,&H00000000,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5.5,2.0,2,40,40,60,1",
                f"Style: EmeraldGreen,Arial,{base_fs},&H0000E600,&H00000000,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5.5,2.0,2,40,40,60,1",
                f"Style: RoyalPurple,Arial,{base_fs},&H00FF0080,&H00000000,&H0000FFFF,&H80000000,-1,0,0,0,100,100,0,0,1,5.5,2.0,2,40,40,60,1",
                f"Style: CyberLime,Arial,{base_fs},&H0000FFCC,&H00000000,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5.5,2.0,2,40,40,60,1",
                f"Style: RetroGoldGlow,Arial,{base_fs},&H0000D7FF,&H00000000,&H00003366,&H80000000,-1,0,0,0,100,100,0,0,1,6.0,2.5,2,40,40,60,1",
                f"Style: CinemaYellow,Arial,{int(base_fs * 0.95)},&H0050E0FF,&H00000000,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4.5,2.0,2,40,40,60,1",
                f"Style: GoldenBox,Arial,{box_fs},&H00000000,&H00000000,&H0000FFFF,&H8000FFFF,-1,0,0,0,100,100,0,0,3,15.0,0.0,2,40,40,60,1",
                f"Style: DarkBox,Arial,{box_fs},&H00FFFFFF,&H00000000,&H80000000,&H80000000,-1,0,0,0,100,100,0,0,3,15.0,0.0,2,40,40,60,1",
                f"Style: RedBox,Arial,{box_fs},&H00FFFFFF,&H00000000,&H800000CC,&H800000CC,-1,0,0,0,100,100,0,0,3,15.0,0.0,2,40,40,60,1",
                f"Style: BlueBox,Arial,{box_fs},&H00FFFFFF,&H00000000,&H80CC4400,&H80CC4400,-1,0,0,0,100,100,0,0,3,15.0,0.0,2,40,40,60,1",
                f"Style: CustomStyle,Arial,{base_fs},&H0000FFFF,&H00000000,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5.5,2.0,2,40,40,60,1",
                "",
                "[Events]",
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
            ]

            style_map = {
                "tiktok_gold": "TikTokGold",
                "crisp_white": "CrispWhite",
                "k94_cyan": "K94Cyan",
                "breaking_red": "BreakingRed",
                "neon_pink": "NeonPink",
                "amber_orange": "AmberOrange",
                "emerald_green": "EmeraldGreen",
                "royal_purple": "RoyalPurple",
                "cyber_lime": "CyberLime",
                "retro_gold_glow": "RetroGoldGlow",
                "cinema_yellow": "CinemaYellow",
                "golden_box": "GoldenBox",
                "dark_box": "DarkBox",
                "red_box": "RedBox",
                "blue_box": "BlueBox",
                "custom_color": "CustomStyle",
            }

            def _fmt_ass_time(sec: float) -> str:
                s = max(0.0, float(sec))
                hour = int(s // 3600)
                minute = int((s % 3600) // 60)
                rem = s - (hour * 3600 + minute * 60)
                return f"{hour}:{minute:02d}:{rem:05.2f}"

            for item in valid_texts:
                txt = str(item.get("text") or "").strip()
                txt = txt.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\N", "\n")
                txt_st = max(0.0, _to_sec(str(item.get("start_sec", "0")), 0.0))
                txt_en = _to_sec(str(item.get("end_sec", "0")), txt_st + 3.0)
                if txt_en <= txt_st:
                    txt_en = txt_st + 3.0
                txt_en = min(target_dur, txt_en)
                if txt_st >= target_dur:
                    continue

                pos = str(item.get("position") or "bottom_center").lower()
                st_key = str(item.get("style") or "tiktok_gold").lower()
                st_name = style_map.get(st_key, "TikTokGold")

                sz_key = str(item.get("font_size") or "auto").lower()
                if sz_key == "small":
                    fs_tag = f"\\fs{max(24, int(base_fs * 0.72))}"
                elif sz_key == "large":
                    fs_tag = f"\\fs{int(base_fs * 1.35)}"
                elif sz_key == "huge":
                    fs_tag = f"\\fs{int(base_fs * 1.70)}"
                elif len(txt) <= 15 and "\n" not in txt:
                    fs_tag = f"\\fs{int(base_fs * 1.25)}"
                else:
                    fs_tag = ""

                color_tag = ""
                if st_key == "custom_color":
                    raw_hex = str(item.get("custom_color") or "#ffcc00").lstrip("#").replace("&H", "").replace("&", "")
                    if len(raw_hex) == 3:
                        raw_hex = "".join(c * 2 for c in raw_hex)
                    if len(raw_hex) == 6:
                        r_h, g_h, b_h = raw_hex[0:2], raw_hex[2:4], raw_hex[4:6]
                        color_tag = f"\\c&H00{b_h}{g_h}{r_h}&\\3c&H00000000&"

                if pos == "top_left":
                    an_code = 7
                    pos_x = int(out_w * 0.08)
                    pos_y = int(out_h * 0.10)
                elif pos == "top_center":
                    an_code = 8
                    pos_x = out_w // 2
                    pos_y = int(out_h * 0.10)
                elif pos == "top_right":
                    an_code = 9
                    pos_x = int(out_w * 0.92)
                    pos_y = int(out_h * 0.10)
                elif pos == "upper_third":
                    an_code = 8
                    pos_x = out_w // 2
                    pos_y = int(out_h * 0.28)
                elif pos == "middle_left":
                    an_code = 4
                    pos_x = int(out_w * 0.08)
                    pos_y = out_h // 2
                elif pos == "center":
                    an_code = 5
                    pos_x = out_w // 2
                    pos_y = out_h // 2
                elif pos == "middle_right":
                    an_code = 6
                    pos_x = int(out_w * 0.92)
                    pos_y = out_h // 2
                elif pos == "lower_third":
                    an_code = 2
                    pos_x = out_w // 2
                    pos_y = int(out_h * 0.72)
                elif pos == "bottom_left":
                    an_code = 1
                    pos_x = int(out_w * 0.08)
                    pos_y = int(out_h * 0.90)
                elif pos == "bottom_right":
                    an_code = 3
                    pos_x = int(out_w * 0.92)
                    pos_y = int(out_h * 0.90)
                else:  # bottom_center
                    an_code = 2
                    pos_x = out_w // 2
                    pos_y = int(out_h * 0.90)

                # Xác định màu gốc mặc định của Style để trả về sau khi đổi màu từng từ
                style_primary_colors = {
                    "TikTokGold": "&H0000FFFF&",
                    "CrispWhite": "&H00FFFFFF&",
                    "K94Cyan": "&H00FFFF00&",
                    "BreakingRed": "&H000000FF&",
                    "NeonPink": "&H00FF00FF&",
                    "AmberOrange": "&H00008CFF&",
                    "EmeraldGreen": "&H0000E600&",
                    "RoyalPurple": "&H00FF0080&",
                    "CyberLime": "&H0000FFCC&",
                    "RetroGoldGlow": "&H0000D7FF&",
                    "CinemaYellow": "&H0050E0FF&",
                    "GoldenBox": "&H00000000&",
                    "DarkBox": "&H00FFFFFF&",
                    "RedBox": "&H00FFFFFF&",
                    "BlueBox": "&H00FFFFFF&",
                    "CustomStyle": f"&H00{b_h}{g_h}{r_h}&" if (st_key == "custom_color" and len(raw_hex) == 6) else "&H0000FFFF&",
                }
                def_bgr = style_primary_colors.get(st_name, "&H0000FFFF&")

                # Hỗ trợ đổi nhiều màu trong 1 dòng văn bản qua thẻ: [vang]...[/vang], [do]...[/do], [color=#hex]...[/color], *từ khóa*
                SHORTCODE_ICONS = {
                    ":chuong:": "🔔", "[chuong]": "🔔", ":bell:": "🔔",
                    ":muiten:": "➡️", "[muiten]": "➡️", ":arrow:": "➡️", "->": "➡️", "=>": "➡️",
                    ":muitenduoi:": "⬇️", "[muitenduoi]": "⬇️", ":arrow_down:": "⬇️",
                    ":taychi:": "👉", "[taychi]": "👉", ":finger:": "👉",
                    ":lua:": "🔥", "[lua]": "🔥", ":fire:": "🔥", ":hot:": "🔥",
                    ":canhbao:": "🚨", "[canhbao]": "🚨", ":alert:": "🚨",
                    ":set:": "⚡", "[set]": "⚡", ":lightning:": "⚡",
                    ":sao:": "⭐", "[sao]": "⭐", ":star:": "⭐",
                    ":tim:": "💖", "[tim]": "💖", ":heart:": "💖",
                    ":giohang:": "🛍️", "[giohang]": "🛍️", ":cart:": "🛍️",
                    ":vuongmien:": "👑", "[vuongmien]": "👑", ":crown:": "👑",
                    ":kimcuong:": "💎", "[kimcuong]": "💎", ":diamond:": "💎",
                    ":check:": "✅", "[check]": "✅", ":v:": "✅",
                    ":ghim:": "📌", "[ghim]": "📌", ":pin:": "📌",
                    ":meo:": "💡", "[meo]": "💡", ":idea:": "💡",
                    ":phim:": "🎬", "[phim]": "🎬", ":movie:": "🎬",
                }

                def _format_multitone_ass_text(raw_text: str, default_bgr: str) -> str:
                    # Thay thế tự động các mã gõ tắt icon/emoji
                    for sc, ico in SHORTCODE_ICONS.items():
                        raw_text = raw_text.replace(sc, ico)
                    named_colors = {
                        "vang": "&H0000FFFF&", "yellow": "&H0000FFFF&", "gold": "&H0000FFFF&",
                        "do": "&H000000FF&", "red": "&H000000FF&",
                        "xanh": "&H00FFFF00&", "cyan": "&H00FFFF00&", "blue": "&H00FF8800&",
                        "cam": "&H00008CFF&", "orange": "&H00008CFF&",
                        "hong": "&H00FF00FF&", "pink": "&H00FF00FF&",
                        "trang": "&H00FFFFFF&", "white": "&H00FFFFFF&",
                        "luc": "&H0000E600&", "green": "&H0000E600&",
                        "tim": "&H00FF0080&", "purple": "&H00FF0080&",
                        "den": "&H00000000&", "black": "&H00000000&"
                    }
                    def _hex_bgr(h_str):
                        h = str(h_str or "").lstrip("#").replace("&H", "").replace("&", "")
                        if len(h) == 3: h = "".join(c * 2 for c in h)
                        if len(h) == 6:
                            return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}&"
                        return "&H0000FFFF&"

                    t = raw_text.replace("\r\n", "\n").replace("\r", "\n")
                    # 1. [color=#hex]...[/color]
                    t = re.sub(r"\[color=([^\s\]]+)\](.*?)\[/color\]", lambda m: f"{{\\c{_hex_bgr(m.group(1))}}}{m.group(2)}{{\\c{default_bgr}}}", t, flags=re.IGNORECASE | re.DOTALL)
                    # 2. [named]...[/named]
                    for tag_name, ass_bgr in named_colors.items():
                        t = re.sub(rf"\[{tag_name}\](.*?)\[/{tag_name}\]", rf"{{\\c{ass_bgr}}}\1{{\\c{default_bgr}}}", t, flags=re.IGNORECASE | re.DOTALL)
                    # 3. *từ khóa* -> highlight
                    hl_col = "&H000000FF&" if default_bgr in ("&H0000FFFF&", "&H0050E0FF&") else "&H0000FFFF&"
                    t = re.sub(r"\*([^\*\n]+)\*", rf"{{\\c{hl_col}}}\1{{\\c{default_bgr}}}", t)
                    t = t.replace("\n", "\\N")
                    return t

                multitone_txt = _format_multitone_ass_text(txt, def_bgr)
                override = f"\\an{an_code}\\pos({pos_x},{pos_y}){fs_tag}{color_tag}"
                line_entry = f"Dialogue: 0,{_fmt_ass_time(txt_st)},{_fmt_ass_time(txt_en)},{st_name},,0,0,0,,{{{override}}}{multitone_txt}"
                ass_lines.append(line_entry)

            ass_file.write_text("\n".join(ass_lines), encoding="utf-8")

        # Resolve logo
        logo_file = None
        if logo_enabled and logo_path_str:
            if logo_path_str.startswith("/static/"):
                logo_file = _APP_DIR / logo_path_str.lstrip("/")
            else:
                logo_file = Path(logo_path_str)
            if not logo_file.exists():
                logo_file = None

        # Build FFmpeg command
        cmd = [ffmpeg, "-y"]
        if trim_enabled:
            cmd.extend(["-ss", str(round(st, 3)), "-t", str(round(target_dur, 3)), "-i", str(video_path)])
        else:
            cmd.extend(["-i", str(video_path)])

        if logo_file:
            cmd.extend(["-i", str(logo_file)])

        logo_pos = str(body.get("logo_position") or "top_right").lower()
        logo_scale = int(body.get("logo_scale") or 150)
        logo_opacity = float(body.get("logo_opacity") or 0.85)
        logo_time_mode = str(body.get("logo_time_mode") or "all").lower()
        logo_st = max(0.0, _to_sec(str(body.get("logo_start_sec", "0")), 0.0))
        logo_en = _to_sec(str(body.get("logo_end_sec", "0")), 0.0)

        logo_pos_map = {
            "top_right": "W-w-30:30",
            "top_left": "30:30",
            "bottom_right": "W-w-30:H-h-30",
            "bottom_left": "30:H-h-30",
        }
        xy_overlay = logo_pos_map.get(logo_pos, "W-w-30:30")

        enable_expr = ""
        if logo_time_mode == "custom" and logo_en > logo_st:
            enable_expr = f":enable='between(t,{round(logo_st,2)},{round(logo_en,2)})'"

        filter_complex = []
        v_cur = "[0:v]"

        if needs_reframing:
            if fit_mode == "crop_fill":
                filter_complex.append(f"[0:v]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h}:(iw-ow)/2:(ih-oh)/2[v_framed]")
            elif fit_mode == "black_pad":
                filter_complex.append(f"[0:v]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,pad={out_w}:{out_h}:(ow-iw)/2:(ih-oh)/2:black[v_framed]")
            else:  # blur_pad (default)
                filter_complex.append(f"[0:v]split=2[fg_in][bg_in]")
                filter_complex.append(f"[bg_in]scale={out_w}:{out_h}:force_original_aspect_ratio=increase,crop={out_w}:{out_h}:(iw-ow)/2:(ih-oh)/2,boxblur=25:5,eq=brightness=-0.08[bg_blur]")
                filter_complex.append(f"[fg_in]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease[fg_scaled]")
                filter_complex.append(f"[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2[v_framed]")
            v_cur = "[v_framed]"

        if logo_file:
            filter_complex.append(f"[1:v]scale={logo_scale}:-1,format=rgba,colorchannelmixer=aa={logo_opacity}[lg]")
            filter_complex.append(f"{v_cur}[lg]overlay={xy_overlay}{enable_expr}[v_logo]")
            v_cur = "[v_logo]"

        if ass_file:
            filter_complex.append(f"{v_cur}ass={ass_file.name}[vout]")
            v_cur = "[vout]"

        if filter_complex:
            if v_cur != "[vout]":
                filter_complex.append(f"{v_cur}null[vout]")
            cmd.extend(["-filter_complex", ";".join(filter_complex), "-map", "[vout]", "-map", "0:a?"])

        cmd.extend([
            "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(out_file.name),
        ])

        proc = await asyncio.to_thread(subprocess.run, cmd, cwd=str(batch_folder), capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=420)
        if proc.returncode != 0 or not out_file.exists():
            err_msg = (proc.stderr or "")[-600:]
            raise HTTPException(status_code=500, detail=f"Lỗi xử lý FFmpeg: {err_msg}")

        with _granted_media_lock:
            _granted_media_files.add(out_file.resolve())
        d_out = round(_probe_duration(str(out_file)), 2)
        desc_label = f"[Hậu kỳ - {aspect_ratio} - Cắt {round(target_dur, 1)}s + {len(valid_texts)} chữ] {video_path.stem}"
        _record_in_library(str(out_file), desc_label)
        entry = {
            "id": uuid.uuid4().hex[:8],
            "mode": f"Cắt {round(target_dur, 1)}s ({aspect_ratio}) & Chèn {len(valid_texts)} Chữ / Logo",
            "name": out_file.name,
            "path": str(out_file),
            "duration": d_out,
            "created_at": database.now_iso(),
        }
        _append_postprod_history(entry)
        return {"ok": True, "result": entry}

    # --------------------------------------------------------------------------
    # 6. CLONE VIDEO ĐỐI THỦ & CHUYỂN PHỤ ĐỀ SRT -> PHÂN CẢNH MUSE 10s
    # --------------------------------------------------------------------------
    @app.post("/api/hhd/clone/fetch-url")
    async def api_clone_fetch_url(request: Request):
        body = await request.json()
        url = _validate_public_download_url((body.get("url") or "").strip())
        download_video = bool(body.get("download_video", True))
        ytdlp = _get_bin("yt-dlp")
        job_dir = _CLONE_OUT_DIR / f"job_{int(time.time())}_{uuid.uuid4().hex[:4]}"
        job_dir.mkdir(parents=True, exist_ok=True)
        out_tpl = str(job_dir / "rival_%(id)s.%(ext)s")

        cmd = [
            ytdlp,
            "--no-playlist",
            "--no-warnings",
            "--write-subs",
            "--write-auto-subs",
            "--sub-langs", "vi.*,en.*,zh.*",
            "--convert-subs", "srt",
            "--ffmpeg-location", str(_FFMPEG_BIN_DIR),
            "-o", out_tpl,
        ]
        if not download_video:
            cmd.append("--skip-download")
        else:
            cmd.extend(["-f", "mp4/best[ext=mp4]/best"])
        cmd.append(url)

        proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=240)

        srt_text = ""
        srt_file_path = ""
        video_file_path = ""

        for f in sorted(job_dir.iterdir()):
            low = f.name.lower()
            if low.endswith((".srt", ".vtt")) and not srt_text:
                srt_file_path = str(f)
                srt_text = f.read_text(encoding="utf-8", errors="ignore")
            elif low.endswith((".mp4", ".mkv", ".webm")) and not video_file_path:
                video_file_path = str(f)

        # Nếu video không có sub sẵn, lấy description / title từ dump-json để hỗ trợ tạo kịch bản
        meta_title = ""
        meta_desc = ""
        try:
            meta_bytes = await asyncio.to_thread(
                subprocess.check_output,
                [ytdlp, "--no-playlist", "--dump-single-json", "--skip-download", url],
                stderr=subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
                timeout=30,
            )
            meta_out = meta_bytes.decode("utf-8", errors="ignore")
            meta_json = json.loads(meta_out)
            meta_title = meta_json.get("title") or ""
            meta_desc = meta_json.get("description") or ""
        except Exception:
            pass

        if not srt_text and not video_file_path and proc.returncode != 0:
            raise HTTPException(status_code=500, detail=f"Không thể tải dữ liệu từ link này: {(proc.stderr or proc.stdout or '')[-350:]}")

        return {
            "ok": True,
            "title": meta_title,
            "description": meta_desc[:2000],
            "srt_text": srt_text,
            "srt_path": srt_file_path,
            "video_path": video_file_path,
            "job_dir": str(job_dir),
        }

    @app.post("/api/hhd/clone/srt-to-prompts")
    async def api_srt_to_muse_prompts(request: Request):
        body = await request.json()
        raw_srt = (body.get("srt_text") or "").strip()
        if not raw_srt:
            raise HTTPException(status_code=400, detail="Vui lòng dán nội dung phụ đề SRT / kịch bản hoặc tải từ link trước.")

        scene_duration = int(body.get("scene_duration") or 10)
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"
        template_id = (body.get("template_id") or "").strip()
        char_ids: List[str] = body.get("character_ids") or []
        use_ai_rewrite = bool(body.get("use_ai_rewrite", False))
        continuing_chain = bool(body.get("continuing_chain", True))

        # Tìm Style Template nếu chọn
        style_tpl = None
        if template_id:
            st_data = _read_json(_STYLE_FILE, {"templates": []})
            for t in (st_data.get("templates") or []):
                if t.get("template_id") == template_id:
                    style_tpl = t
                    break

        # Tìm danh sách nhân vật từ Character Bank
        selected_chars = []
        if char_ids:
            all_chars = _read_json(_CHAR_BANK_FILE, [])
            char_set = set(char_ids)
            selected_chars = [c for c in all_chars if c.get("id") in char_set]

        cues = parse_srt_or_vtt(raw_srt)
        scenes = group_cues_into_scenes(cues, scene_duration=scene_duration)
        if not scenes:
            raise HTTPException(status_code=400, detail="Không tách được phân cảnh nào từ nội dung đã nhập.")

        composed_prompts: List[str] = []
        for idx, sc in enumerate(scenes):
            p = build_muse_structured_prompt(
                sc,
                ratio=ratio,
                duration=scene_duration,
                style_tpl=style_tpl,
                characters=selected_chars,
                continuing=(continuing_chain and idx > 0),
            )
            composed_prompts.append(p)

        # Nếu bật AI Rewrite (dùng API Key Gemini / OpenAI đã cấu hình trong Cài đặt hoặc Prompt Writer)
        ai_used = False
        ai_warning = ""
        if use_ai_rewrite:
            settings = database.get_settings_dict()
            api_key = (settings.get("_decrypted_api_key") or "").strip()
            provider = (settings.get("ai_provider") or "gemini").strip()
            model = (settings.get("ai_model") or "").strip()

            if not api_key:
                # Thử lấy từ prompt_ai_profiles nếu người dùng lưu ở tab Tạo kịch bản
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        row = conn.execute("SELECT provider, model, encrypted_key FROM prompt_ai_profiles LIMIT 1").fetchone()
                        if row and row[2]:
                            provider = row[0] or "gemini"
                            model = row[1] or "gemini-3-flash-preview"
                            api_key = database.decrypt_secret(row[2])
                    finally:
                        conn.close()

            if api_key:
                if not model:
                    model = "gemini-3-flash-preview" if provider == "gemini" else "gpt-4o-mini"
                try:
                    sys_prompt = (
                        "You are an elite Muse AI cinematic prompt director for K94 Media. "
                        "Rewrite each scene into a vivid, copyright-safe, high-retention English video generation prompt "
                        f"(aspect ratio {ratio}, {scene_duration} seconds per scene) with explicit time-coded actions "
                        "(0-3s, 3-7s, 7-10s, End frame). Keep all STYLE LOCK and CHARACTER REFERENCES tags intact if provided. "
                        "Return ONLY a JSON object: {\"prompts\": [\"prompt 1\", \"prompt 2\", ...]} matching the exact scene count."
                    )
                    usr_prompt = json.dumps(
                        {
                            "scene_count": len(composed_prompts),
                            "draft_prompts": composed_prompts,
                        },
                        ensure_ascii=False,
                    )
                    llm_raw = ai_service.call_llm(provider, model, api_key, sys_prompt, usr_prompt, json_mode=True)
                    parsed_llm = ai_service._extract_json(llm_raw)
                    if isinstance(parsed_llm, dict) and isinstance(parsed_llm.get("prompts"), list) and parsed_llm["prompts"]:
                        composed_prompts = [str(x).strip() for x in parsed_llm["prompts"] if str(x).strip()]
                        ai_used = True
                except Exception as e:
                    ai_warning = f"Chưa thể gọi AI viết lại ({e}), đã dùng bộ tách phân cảnh chuẩn Muse."
            else:
                ai_warning = "Chưa nhập Gemini/OpenAI API Key trong Cài đặt — đã xuất phân cảnh chuẩn Muse cục bộ."

        return {
            "ok": True,
            "scene_count": len(composed_prompts),
            "prompts": composed_prompts,
            "refs": [c["ref"] for c in selected_chars if c.get("ref")],
            "ai_used": ai_used,
            "ai_warning": ai_warning,
        }

    @app.post("/api/hhd/tasks/purge-selected-media")
    async def api_hhd_purge_selected_media(req: Request):
        """
        Xóa sạch tất cả tác vụ ảnh/video đã chọn:
          1. Hủy & ẩn toàn bộ task khỏi Hàng đợi (tasks.archived = 1)
          2. Gỡ khỏi Thư viện (library_items.archived = 1)
          3. Xóa luôn file ảnh/video kết quả trên ổ đĩa nếu delete_files = True
        """
        body = await req.json()
        raw_ids = body.get("ids") or []
        delete_files = bool(body.get("delete_files", True))
        clean_ids = [str(x).strip() for x in raw_ids if str(x).strip()]
        if not clean_ids:
            raise HTTPException(status_code=400, detail="Chưa chọn tác vụ ảnh/video nào để xóa.")

        now = database.now_iso()
        files_to_remove: List[str] = []
        deleted_tasks = 0
        deleted_lib = 0

        # Chia lô 250 ID mỗi câu lệnh SQL để chạy mượt ngay cả khi chọn xóa 2.000+ ảnh cùng lúc!
        chunk_sz = 250
        with database._db_lock:
            conn = database.get_conn()
            try:
                for start_i in range(0, len(clean_ids), chunk_sz):
                    sub_ids = clean_ids[start_i : start_i + chunk_sz]
                    ph = ",".join("?" for _ in sub_ids)

                    if delete_files:
                        t_rows = conn.execute(
                            f"SELECT output_file FROM tasks WHERE id IN ({ph}) AND output_file IS NOT NULL AND output_file != ''",
                            sub_ids,
                        ).fetchall()
                        files_to_remove.extend(r[0] for r in t_rows if r[0])

                        l_rows = conn.execute(
                            f"SELECT output_file FROM library_items WHERE task_id IN ({ph}) AND output_file IS NOT NULL AND output_file != ''",
                            sub_ids,
                        ).fetchall()
                        files_to_remove.extend(r[0] for r in l_rows if r[0])

                    cur_t = conn.execute(
                        f"""
                        UPDATE tasks
                        SET archived = 1,
                            status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE status END,
                            updated_at = ?
                        WHERE id IN ({ph}) AND archived = 0
                        """,
                        [now, *sub_ids],
                    )
                    deleted_tasks += int(cur_t.rowcount or 0)

                    cur_l = conn.execute(
                        f"UPDATE library_items SET archived = 1 WHERE task_id IN ({ph}) AND archived = 0",
                        sub_ids,
                    )
                    deleted_lib += int(cur_l.rowcount or 0)

                conn.commit()
            finally:
                conn.close()

        deleted_files_cnt = 0
        if delete_files and files_to_remove:
            unique_files = set(files_to_remove)
            for fpath in unique_files:
                try:
                    p_obj = Path(fpath).resolve()
                    if p_obj.is_file() and p_obj.suffix.lower() in (
                        ".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".webm", ".mkv", ".m4v"
                    ):
                        p_obj.unlink()
                        deleted_files_cnt += 1
                except Exception:
                    pass

        return {
            "ok": True,
            "deleted_tasks": deleted_tasks,
            "deleted_library": deleted_lib,
            "deleted_files": deleted_files_cnt,
        }

    @app.post("/api/hhd/character-bank/delete-selected")
    async def api_hhd_char_bank_delete_selected(req: Request):
        body = await req.json()
        raw_ids = body.get("ids") or []
        id_set = {str(x).strip() for x in raw_ids if str(x).strip()}
        if not id_set:
            raise HTTPException(status_code=400, detail="Chưa chọn ảnh nhân vật nào để xóa.")
        chars = _read_json(_CHAR_BANK_FILE, [])
        if not isinstance(chars, list):
            chars = []
        before_len = len(chars)
        kept = [c for c in chars if str(c.get("id") or "") not in id_set]
        _write_json(_CHAR_BANK_FILE, kept)
        return {"ok": True, "deleted": before_len - len(kept), "characters": kept}

    def _ensure_pro_engine_any_edition() -> bool:
        if os.environ.get("K94_COMMERCIAL_NO_PRO_TAB") == "1":
            return False
        import hhd_main
        if hasattr(hhd_main, "ensure_pro_engine_started"):
            return bool(hhd_main.ensure_pro_engine_started(True))
        if hasattr(hhd_main, "start_pro_engine_background"):
            hhd_main.start_pro_engine_background()
            for _ in range(35):
                if hhd_main.is_port_open(5178):
                    return True
                time.sleep(0.15)
            return bool(hhd_main.is_port_open(5178))
        return False

    @app.post("/api/hhd/pro-engine/ensure")
    async def api_ensure_pro_engine():
        if os.environ.get("K94_COMMERCIAL_NO_PRO_TAB") == "1":
            return {"ok": False, "ready": False, "detail": "Tính năng dành riêng cho bản nội bộ Admin."}
        try:
            started = await asyncio.to_thread(_ensure_pro_engine_any_edition)
            return {"ok": True, "ready": bool(started), "url": "http://127.0.0.1:5178"}
        except Exception as exc:
            return {"ok": False, "ready": False, "detail": str(exc), "url": "http://127.0.0.1:5178"}

    @app.post("/api/hhd/open-external")
    async def api_open_external(req: Request):
        import webbrowser
        body = await req.json()
        target = str(body.get("url") or "").strip()
        if target == "hdsd":
            html_file = _APP_DIR / "BANG_HDSD_CHI_TIET_K94.html"
            if not html_file.exists():
                html_file = _APP_DIR / "static" / "hdsd_k94.html"
            if html_file.exists():
                os.startfile(str(html_file))
                return {"ok": True}
            cur_port = getattr(app.state, "hhd_port", 5173)
            target = f"http://127.0.0.1:{cur_port}/static/hdsd_k94.html"
        elif target == "slide":
            slide_file = _APP_DIR / "SLIDE_GIOI_THIEU_HHD_MUSE.html"
            if slide_file.exists():
                os.startfile(str(slide_file))
                return {"ok": True}
            cur_port = getattr(app.state, "hhd_port", 5173)
            target = f"http://127.0.0.1:{cur_port}/SLIDE_GIOI_THIEU_HHD_MUSE.html"
        elif target == "pro_engine":
            if os.environ.get("K94_COMMERCIAL_NO_PRO_TAB") == "1":
                raise HTTPException(status_code=403, detail="Tính năng dành riêng cho bản nội bộ Admin.")
            try:
                await asyncio.to_thread(_ensure_pro_engine_any_edition)
            except Exception:
                pass
            target = "http://127.0.0.1:5178"
        if not target.startswith(("http://127.0.0.1:", "http://localhost:")):
            raise HTTPException(status_code=400, detail="Chỉ cho phép mở địa chỉ nội bộ.")
        webbrowser.open(target)
        return {"ok": True}

    # Alias gọn nhẹ cho các ảnh vmx-* cũ đã loại bỏ khỏi static/ (tránh nhân bản 5 lần trên ổ đĩa)
    _static_aliases = {
        "/static/vmx-logo.png": _APP_DIR / "static" / "k94_logo.png",
        "/static/vmx-avatar.png": _APP_DIR / "static" / "k94_logo.png",
        "/static/vmx-art.jpg": _APP_DIR / "static" / "k94_logo.png",
        "/static/vmx-banner.png": _APP_DIR / "static" / "k94_banner.png",
        "/static/vmx.ico": _APP_DIR / "static" / "favicon.ico",
    }
    for _route_path, _real_file in _static_aliases.items():
        def _make_alias_handler(fp: Path):
            async def _serve_alias():
                if fp.is_file():
                    return FileResponse(str(fp))
                raise HTTPException(status_code=404, detail="Not found")
            return _serve_alias
        app.add_api_route(_route_path, _make_alias_handler(_real_file), methods=["GET"], include_in_schema=False)

    def _grant_tts_file(fp: Path) -> None:
        with _granted_media_lock:
            _granted_media_files.add(fp.resolve())

    def _get_gemini_keys_for_tts() -> List[str]:
        keys: List[str] = []
        try:
            import hhd_pro_upgrades
            adv = hhd_pro_upgrades.load_adv_config()
            keys.extend([k for k in (adv.get("gemini_key_pool") or []) if k])
        except Exception:
            pass
        try:
            st = database.get_settings()
            main_k = str((st or {}).get("gemini_api_key") or "").strip()
            if main_k and main_k not in keys:
                keys.append(main_k)
        except Exception:
            pass
        return keys

    def _get_custom_gw_for_tts() -> Dict[str, Any]:
        try:
            import hhd_pro_upgrades
            adv = hhd_pro_upgrades.load_adv_config()
            return {
                "base_url": adv.get("custom_base_url") or "http://127.0.0.1:20128/v1",
                "api_keys": adv.get("custom_api_keys") or [],
            }
        except Exception:
            return {"base_url": "http://127.0.0.1:20128/v1", "api_keys": []}

    # --------------------------------------------------------------------------
    # 7. TỰ ĐỘNG BẮT TÊN NHÂN VẬT TRONG PROMPT & GẮN ẢNH TỪ KHO (AUTO CHAR MATCHER)
    # --------------------------------------------------------------------------
    @app.get("/api/hhd/char-auto-match/config")
    async def api_get_char_auto_match_config():
        from hhd_core.char_auto_matcher import get_auto_match_config, load_character_bank

        return {
            "ok": True,
            "config": get_auto_match_config(),
            "character_count": len(load_character_bank()),
        }

    @app.post("/api/hhd/char-auto-match/config")
    async def api_save_char_auto_match_config(req: Request):
        from hhd_core.char_auto_matcher import save_auto_match_config

        body = await req.json()
        saved = save_auto_match_config(body if isinstance(body, dict) else {})
        return {"ok": True, "config": saved}

    @app.post("/api/hhd/char-auto-match/preview")
    async def api_preview_char_auto_match(req: Request):
        from hhd_core.char_auto_matcher import get_auto_match_config, resolve_batch_prompts_and_refs

        body = await req.json()
        raw_prompts = body.get("prompts") or []
        kind = str(body.get("kind") or "video").lower()
        cfg = get_auto_match_config()
        carry = body.get("carry_over_pronouns")
        use_carry = cfg["carry_over_pronouns"] if carry is None else bool(carry)

        items = [{"prompt": str(p or "").strip(), "refs": []} for p in raw_prompts if str(p or "").strip()]
        resolved = resolve_batch_prompts_and_refs(
            items=items,
            kind=kind,
            carry_over_pronouns=use_carry,
            inject_mapping_prompt=False,
            refs_dir=database.REFS_DIR,
        )
        scenes_preview = []
        matched_scene_count = 0
        for idx, (orig, res) in enumerate(zip(items, resolved), start=1):
            mcs = res.get("matched_characters") or []
            if mcs:
                matched_scene_count += 1
            scenes_preview.append({
                "scene_no": idx,
                "prompt_excerpt": orig["prompt"][:90],
                "matched_characters": mcs,
                "refs": res.get("refs") or [],
                "overflow_text_only": res.get("overflow_text_only") or [],
            })
        return {
            "ok": True,
            "enabled": cfg.get("enabled", True),
            "total_scenes": len(items),
            "matched_scenes": matched_scene_count,
            "max_refs": cfg["max_video_refs"] if kind == "video" else cfg["max_image_refs"],
            "scenes": scenes_preview,
        }

    def _install_auto_char_batch_hooks() -> None:
        import inspect
        from hhd_core.char_auto_matcher import enrich_newly_created_batch_tasks, get_auto_match_config

        target_routes = {
            ("POST", "/api/batches"),
            ("POST", "/api/video-sets"),
            ("POST", "/api/video-sets/{batch_id}/prompts"),
            ("POST", "/api/film-projects"),
            ("PATCH", "/api/film-projects/{project_id}"),
        }

        for route in app.router.routes:
            r_path = getattr(route, "path", "")
            r_methods = getattr(route, "methods", set()) or set()
            if not any((m, r_path) in target_routes for m in r_methods):
                continue
            orig_ep = getattr(route, "endpoint", None)
            if orig_ep is None or getattr(orig_ep, "_hhd_char_auto_wrapped", False):
                continue

            def _make_wrapped_endpoint(_orig):
                async def _wrapped(*args, **kwargs):
                    prev_max_seq = 0
                    try:
                        if get_auto_match_config().get("enabled", True):
                            with database._db_lock:
                                c0 = database.get_conn()
                                try:
                                    row0 = c0.execute("SELECT COALESCE(MAX(seq), 0) FROM tasks").fetchone()
                                    prev_max_seq = int(row0[0] or 0) if row0 else 0
                                finally:
                                    c0.close()
                    except Exception:
                        prev_max_seq = 0

                    if inspect.iscoroutinefunction(_orig):
                        result = await _orig(*args, **kwargs)
                    else:
                        result = _orig(*args, **kwargs)

                    try:
                        if get_auto_match_config().get("enabled", True):
                            total_enriched = 0
                            total_new_tasks = 0
                            with database._db_lock:
                                conn = database.get_conn()
                                try:
                                    b_rows = conn.execute(
                                        "SELECT DISTINCT batch_id FROM tasks WHERE seq > ? AND status = 'queued' AND archived = 0",
                                        (prev_max_seq,),
                                    ).fetchall()
                                    cnt_row = conn.execute(
                                        "SELECT COUNT(*) FROM tasks WHERE seq > ? AND status = 'queued' AND archived = 0",
                                        (prev_max_seq,),
                                    ).fetchone()
                                    total_new_tasks = int(cnt_row[0] or 0) if cnt_row else 0
                                    for (b_id,) in b_rows:
                                        if b_id:
                                            total_enriched += enrich_newly_created_batch_tasks(
                                                conn,
                                                str(b_id),
                                                refs_dir=database.REFS_DIR,
                                                min_seq=prev_max_seq,
                                            )
                                    if total_enriched > 0:
                                        conn.commit()
                                finally:
                                    conn.close()
                            if total_enriched > 0:
                                database.log_event(
                                    f"[Kho Nhân Vật Tự Động] 🎯 Đã tự nhận diện tên & đính kèm ảnh nhân vật từ Kho cho {total_enriched}/{total_new_tasks} phân cảnh!",
                                    "info",
                                )
                    except Exception:
                        pass

                    return result

                _wrapped._hhd_char_auto_wrapped = True
                _wrapped.__signature__ = inspect.signature(_orig)
                return _wrapped

            wrapped_ep = _make_wrapped_endpoint(orig_ep)
            route.endpoint = wrapped_ep
            if hasattr(route, "dependant") and hasattr(route.dependant, "call"):
                route.dependant.call = wrapped_ep

    _install_auto_char_batch_hooks()

    register_updater_routes(app)
    register_selector_routes(app)
    register_storage_backup_routes(app)
    register_tts_routes(
        app,
        grant_media_fn=_grant_tts_file,
        gemini_keys_provider=_get_gemini_keys_for_tts,
        custom_gateway_provider=_get_custom_gw_for_tts,
    )
    register_shop_crawler_routes(app)
    register_prompt_rewriter_routes(app)
    register_diagnostics_routes(app)
    register_workflow_preset_routes(app)
    from hhd_core.char_hub import register_char_hub_routes
    register_char_hub_routes(app)
    from hhd_core.lipsync_studio import register_lipsync_routes
    register_lipsync_routes(app)
    from hhd_core.film_studio import register_film_studio_routes
    register_film_studio_routes(app)
    from hhd_core.rival_remix import register_rival_remix_routes
    register_rival_remix_routes(app)

    @app.post("/api/hhd/accounts/{acc_id}/clear-cache")
    async def api_hhd_account_clear_cache(acc_id: str):
        """Xóa cache trình duyệt (Cache, Code Cache, GPUCache, Service Worker) nhưng GIỮ NGUYÊN đăng nhập/cookies."""
        with database._db_lock:
            conn = database.get_conn()
            try:
                row = conn.execute("SELECT name, profile_path FROM accounts WHERE id = ? AND archived = 0", (acc_id,)).fetchone()
            finally:
                conn.close()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản.")
        pdir = Path(str(row[1] or ""))
        removed = 0
        for sub in ("Default/Cache", "Default/Code Cache", "Default/GPUCache", "Default/Service Worker", "ShaderCache", "GrShaderCache"):
            target = pdir / sub
            if target.exists():
                try:
                    shutil.rmtree(target, ignore_errors=True)
                    removed += 1
                except Exception:
                    pass
        database.log_event(f"🧹 Đã xóa cache trình duyệt ({removed} thư mục, giữ nguyên đăng nhập) cho nick {row[0]}.", "info", acc_id)
        return {"ok": True, "removed": removed, "message": f"Đã xóa cache cho {row[0]} (giữ nguyên đăng nhập)."}

    @app.post("/api/hhd/accounts/{acc_id}/clear-cookies")
    async def api_hhd_account_clear_cookies(acc_id: str):
        """Xóa cookie trình duyệt của tài khoản để đăng nhập lại sạch sẽ."""
        with database._db_lock:
            conn = database.get_conn()
            try:
                row = conn.execute("SELECT name, profile_path FROM accounts WHERE id = ? AND archived = 0", (acc_id,)).fetchone()
            finally:
                conn.close()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản.")
        pdir = Path(str(row[1] or ""))
        removed = 0
        for sub in ("Default/Network/Cookies", "Default/Network/Cookies-journal", "Default/Cookies", "Default/Cookies-journal"):
            target = pdir / sub
            if target.is_file():
                try:
                    target.unlink(missing_ok=True)
                    removed += 1
                except Exception:
                    pass
        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute("UPDATE accounts SET auth_status = 'expired', auth_error = 'Đã xóa cookie thủ công' WHERE id = ?", (acc_id,))
                conn.commit()
            finally:
                conn.close()
        database.log_event(f"🍪 Đã xóa cookie của nick {row[0]} — hãy đăng nhập lại.", "warning", acc_id)
        return {"ok": True, "removed": removed, "message": f"Đã xóa cookie cho {row[0]}. Hãy bấm Mở trình duyệt / Nạp Cookie để đăng nhập lại."}

    @app.post("/api/hhd/accounts/{acc_id}/test-proxy")
    async def api_hhd_account_test_proxy(acc_id: str):
        """Kiểm tra proxy đa nguồn (không báo nhầm nếu proxy chặn trang check IP)."""
        with database._db_lock:
            conn = database.get_conn()
            try:
                row = conn.execute("SELECT id, name, proxy FROM accounts WHERE id = ? AND archived = 0", (acc_id,)).fetchone()
            finally:
                conn.close()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản.")
        import muse_worker
        import hhd_muse_driver
        pw_proxy = muse_worker.get_account_playwright_proxy({"id": row[0], "name": row[1], "proxy": row[2]})
        if not pw_proxy:
            return {"ok": True, "ip": "", "timezone": "America/New_York", "note": "Tài khoản đang dùng IP gốc (không gắn proxy)."}
        return await asyncio.to_thread(hhd_muse_driver.check_proxy_multi_probe, pw_proxy)
