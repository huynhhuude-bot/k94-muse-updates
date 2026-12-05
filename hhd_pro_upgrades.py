# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Bộ Nâng Cấp Cao Cấp (Mục 2, 3, 4)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Bao gồm:
  [Mục 3] Xoay Vòng Đa API Key Gemini (Key Pool) & Hỗ Trợ Cổng AI Tùy Chỉnh (9Router / Groq / DeepSeek / OpenAI-compatible)
  [Mục 4] Bảo Vệ Tài Khoản Thông Minh (Human Jitter Delay + Auto-Failover Đổi Nick Khi Lỗi + Cảnh Báo Telegram / Webhook)
  [Mục 2] Auto-Movie 1-Click (Ý Tưởng / Link Đối Thủ -> Kịch Bản AI -> Vẽ Ảnh Nhân Vật Muse -> Render Chuỗi Cảnh -> Tự Ghép Phim MP4 Dài)
"""

import os
import re
import json
import time
import uuid
import shutil
import base64
import random
import asyncio
import mimetypes
import threading
import subprocess
import urllib.request
import urllib.error
import urllib.parse
import ctypes
from ctypes import wintypes
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from fastapi import FastAPI, Request, HTTPException

_APP_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
_DATA_DIR = _APP_DIR / "data"
_ADV_CONFIG_FILE = _DATA_DIR / "hhd_advanced_config.json"
_AUTOMOVIE_FILE = _DATA_DIR / "automovie_projects.json"
_STYLE_FILE = _DATA_DIR / "style_templates.json"
_CHAR_BANK_FILE = _DATA_DIR / "character_bank.json"
_AUTOMOVIE_OUT_DIR = _DATA_DIR / "outputs" / "AutoMovie_HHD"
_FFMPEG_BIN_DIR = _APP_DIR / "ffmpeg" / "bin"

_DATA_DIR.mkdir(parents=True, exist_ok=True)
_AUTOMOVIE_OUT_DIR.mkdir(parents=True, exist_ok=True)

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_cfg_lock = threading.RLock()
_am_lock = threading.RLock()
_runtime_lock = threading.Lock()

DEFAULT_ADV_CONFIG: Dict[str, Any] = {
    # Mục 3: AI Key Pool & Custom Gateway (9Router / OpenAI-compatible)
    "ai_pool_enabled": True,
    "ai_gateway_mode": "gemini_pool",  # "gemini_pool" | "custom_openai"
    "gemini_key_pool": [],             # Danh sách nhiều Gemini API Key
    "gemini_pool_model": "gemini-3-flash-preview",
    "custom_base_url": "http://127.0.0.1:20128/v1",
    "custom_api_keys": [],             # Danh sách key cho 9Router / Groq / DeepSeek / OpenRouter
    "custom_model": "gemini-3-flash-preview",

    # Mục 4: Anti-Ban Jitter + Auto-Failover + Telegram / Webhook
    "antiban_enabled": True,
    "jitter_min_sec": 8.0,
    "jitter_max_sec": 20.0,
    "failover_enabled": True,
    "failover_max_hops": 2,
    "account_cooldown_minutes": 15,
    "telegram_enabled": False,
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "webhook_url": "",
    "notify_on_batch_done": True,
    "notify_on_account_error": True,
}

# Trạng thái Runtime trong bộ nhớ
_pool_cursor: int = 0
_key_cooldown_until: Dict[str, float] = {}
_key_stats: Dict[str, Dict[str, Any]] = {}

_account_last_submit: Dict[str, float] = {}
_account_cooldown_until: Dict[str, float] = {}
_account_cooldown_reason: Dict[str, str] = {}
_task_failover_hops: Dict[str, int] = {}
_failover_total_count: int = 0
_notified_batches: Set[str] = set()
_SECRET_LIST_FIELDS = ("gemini_key_pool", "custom_api_keys")
_SECRET_TEXT_FIELDS = ("telegram_bot_token", "webhook_url")


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _dpapi_transform(value: str, protect: bool) -> str:
    """Protect secrets for the current Windows user; keep compatibility off Windows."""
    text = str(value or "")
    if not text or os.name != "nt":
        return text
    if not protect and not text.startswith("dpapi:"):
        return text
    raw = text.encode("utf-8") if protect else base64.b64decode(text[6:])
    source = ctypes.create_string_buffer(raw)
    in_blob = _DATA_BLOB(len(raw), ctypes.cast(source, ctypes.POINTER(ctypes.c_byte)))
    out_blob = _DATA_BLOB()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    try:
        if protect:
            ok = crypt32.CryptProtectData(ctypes.byref(in_blob), "HHD Muse", None, None, None, 1, ctypes.byref(out_blob))
        else:
            ok = crypt32.CryptUnprotectData(ctypes.byref(in_blob), None, None, None, None, 1, ctypes.byref(out_blob))
        if not ok:
            raise ctypes.WinError()
        result = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return "dpapi:" + base64.b64encode(result).decode("ascii") if protect else result.decode("utf-8")
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def _decrypt_config_secrets(cfg: Dict[str, Any]) -> Dict[str, Any]:
    for field in _SECRET_LIST_FIELDS:
        cfg[field] = [_dpapi_transform(item, False) for item in (cfg.get(field) or [])]
    for field in _SECRET_TEXT_FIELDS:
        cfg[field] = _dpapi_transform(cfg.get(field) or "", False)
    return cfg


def _config_for_disk(cfg: Dict[str, Any]) -> Dict[str, Any]:
    stored = dict(cfg)
    for field in _SECRET_LIST_FIELDS:
        stored[field] = [_dpapi_transform(item, True) for item in (cfg.get(field) or [])]
    for field in _SECRET_TEXT_FIELDS:
        stored[field] = _dpapi_transform(cfg.get(field) or "", True)
    return stored


def _public_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    public = dict(cfg)
    public["gemini_key_pool"] = []
    public["custom_api_keys"] = []
    public["telegram_bot_token"] = ""
    public["webhook_url"] = ""
    public["secrets_saved"] = {
        "gemini_key_pool": len(cfg.get("gemini_key_pool") or []),
        "custom_api_keys": len(cfg.get("custom_api_keys") or []),
        "telegram_bot_token": bool(cfg.get("telegram_bot_token")),
        "webhook_url": bool(cfg.get("webhook_url")),
    }
    return public


# ==============================================================================
# TIỆN ÍCH ĐỌC / GHI CẤU HÌNH & FFMPEG
# ==============================================================================

def _get_bin(name: str) -> str:
    cand = _FFMPEG_BIN_DIR / f"{name}.exe"
    if cand.exists():
        return str(cand)
    cand2 = _APP_DIR / "pro_engine" / f"{name}.exe"
    if cand2.exists():
        return str(cand2)
    return name


def load_adv_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_ADV_CONFIG)
    if _ADV_CONFIG_FILE.exists():
        try:
            with open(_ADV_CONFIG_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    return _decrypt_config_secrets(cfg)


def save_adv_config(patch: Dict[str, Any]) -> Dict[str, Any]:
    with _cfg_lock:
        cfg = load_adv_config()
        for k, v in patch.items():
            if k in DEFAULT_ADV_CONFIG:
                if k in _SECRET_LIST_FIELDS and not v and cfg.get(k):
                    continue
                if k in _SECRET_TEXT_FIELDS and not v and cfg.get(k):
                    continue
                cfg[k] = v
        # Chuẩn hóa mảng key
        for list_key in ("gemini_key_pool", "custom_api_keys"):
            raw_val = cfg.get(list_key)
            if isinstance(raw_val, str):
                cfg[list_key] = [x.strip() for x in raw_val.splitlines() if x.strip() and not x.strip().startswith("#")]
            elif isinstance(raw_val, list):
                cfg[list_key] = [str(x).strip() for x in raw_val if str(x).strip()]
            else:
                cfg[list_key] = []
        cfg["jitter_min_sec"] = max(0.0, float(cfg.get("jitter_min_sec") or 0.0))
        cfg["jitter_max_sec"] = max(cfg["jitter_min_sec"], float(cfg.get("jitter_max_sec") or 0.0))
        cfg["failover_max_hops"] = max(1, min(10, int(cfg.get("failover_max_hops") or 2)))
        cfg["account_cooldown_minutes"] = max(1, min(240, int(cfg.get("account_cooldown_minutes") or 15)))

        tmp = _ADV_CONFIG_FILE.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_config_for_disk(cfg), f, ensure_ascii=False, indent=2)
        os.replace(tmp, _ADV_CONFIG_FILE)
        return cfg


def _mask_key(k: str) -> str:
    s = (k or "").strip()
    if len(s) <= 8:
        return s[:2] + "***"
    return f"{s[:6]}...{s[-4:]}"


def _safe_filename(text: str, default: str = "AutoMovie_K94") -> str:
    s = re.sub(r'[\\/:*?"<>|]+', "_", (text or "").strip())
    s = re.sub(r"\s+", "_", s).strip("._")
    return s[:70] if s else default


def _probe_duration(file_path: str) -> float:
    ffprobe = _get_bin("ffprobe")
    try:
        out = subprocess.check_output(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", file_path],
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
            [ffprobe, "-v", "error", "-select_streams", "a", "-show_entries", "stream=codec_type", "-of", "csv=p=0", file_path],
            stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW,
            timeout=10,
        ).decode("utf-8", errors="ignore").strip()
        return "audio" in out.lower()
    except Exception:
        return False


def _merge_clips_ffmpeg(videos: List[str], out_path: Path, ratio: str = "9:16") -> bool:
    """
    Ghép nối chuỗi clip quy mô lớn (chịu tải 100-300+ cảnh không vượt giới hạn 32KB dòng lệnh Windows hay tràn RAM):
      - Bước 1: Chuẩn hóa từng clip độc lập về đồng nhất độ phân giải, 30fps, yuv420p, AAC 44.1kHz Stereo.
      - Bước 2: Nối siêu tốc bằng FFmpeg Concat Demuxer (-f concat -safe 0 -c copy).
    """
    if not videos:
        return False
    if len(videos) == 1:
        shutil.copy2(videos[0], out_path)
        return out_path.exists()

    w, h = (1080, 1920) if ratio == "9:16" else (1920, 1080)
    ffmpeg = _get_bin("ffmpeg")
    tmp_dir = out_path.parent / f"_merge_tmp_{uuid.uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    try:
        norm_files: List[Path] = []
        vf_str = (
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30,format=yuv420p"
        )
        for idx, vp in enumerate(videos):
            if not vp or not os.path.isfile(vp):
                continue
            has_a = _probe_has_audio(vp)
            seg_out = tmp_dir / f"seg_{idx:04d}.mp4"
            if has_a:
                cmd_seg = [
                    ffmpeg, "-y", "-i", vp,
                    "-vf", vf_str,
                    "-af", "aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k",
                    "-video_track_timescale", "30000",
                    str(seg_out),
                ]
            else:
                dur = max(0.5, _probe_duration(vp) or 10.0)
                cmd_seg = [
                    ffmpeg, "-y", "-i", vp,
                    "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                    "-vf", vf_str,
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k",
                    "-shortest",
                    "-video_track_timescale", "30000",
                    str(seg_out),
                ]
            r_seg = subprocess.run(cmd_seg, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=240)
            if r_seg.returncode == 0 and seg_out.is_file() and seg_out.stat().st_size > 1024:
                norm_files.append(seg_out)

        if not norm_files:
            return False
        if len(norm_files) == 1:
            shutil.copy2(norm_files[0], out_path)
            return out_path.exists()

        concat_txt = tmp_dir / "concat_list.txt"
        concat_lines = [
            "file '" + str(nf.resolve()).replace("'", "'\\''") + "'"
            for nf in norm_files
        ]
        concat_txt.write_text("\n".join(concat_lines), encoding="utf-8")
        cmd_concat = [
            ffmpeg, "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-c", "copy",
            "-movflags", "+faststart",
            str(out_path),
        ]
        proc = subprocess.run(cmd_concat, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=600)
        return proc.returncode == 0 and out_path.exists()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ==============================================================================
# MỤC 4B: THÔNG BÁO TELEGRAM BOT & WEBHOOK (ZALO / DISCORD / CUSTOM)
# ==============================================================================

def send_notification_sync(message: str, extra: Optional[Dict[str, Any]] = None, force: bool = False) -> Dict[str, Any]:
    cfg = load_adv_config()
    results = {"telegram": None, "webhook": None}

    if not force and not cfg.get("telegram_enabled") and not (cfg.get("webhook_url") or "").strip():
        return results

    full_text = f"🎬 HHD Muse AI Studio Pro · K94 Media\n{message}"

    # 1. Telegram Bot API
    bot_token = (cfg.get("telegram_bot_token") or "").strip()
    chat_id = (cfg.get("telegram_chat_id") or "").strip()
    if bot_token and chat_id and (force or cfg.get("telegram_enabled")):
        try:
            tg_url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
            payload = json.dumps({"chat_id": chat_id, "text": full_text}).encode("utf-8")
            req = urllib.request.Request(tg_url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=10) as resp:
                results["telegram"] = resp.status == 200
        except Exception as e:
            results["telegram"] = f"Lỗi: {e}"

    # 2. Webhook URL (Discord / Slack / Zalo Bot / n8n / Make)
    wh_url = (cfg.get("webhook_url") or "").strip()
    if wh_url.startswith(("http://", "https://")):
        try:
            wh_body = {
                "content": full_text,
                "text": full_text,
                "message": full_text,
                "app": "HHD Muse AI Studio Pro - K94 Media",
                "timestamp": int(time.time()),
            }
            if extra:
                wh_body["data"] = extra
            payload = json.dumps(wh_body, ensure_ascii=False).encode("utf-8")
            try:
                from hhd_core import get_app_version
                ua_ver = get_app_version()
            except Exception:
                ua_ver = "3.9.0"
            req = urllib.request.Request(
                wh_url,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": f"HHD-Muse-K94/{ua_ver}"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                results["webhook"] = 200 <= resp.status < 300
        except Exception as e:
            results["webhook"] = f"Lỗi: {e}"

    return results


def send_notification_bg(message: str, extra: Optional[Dict[str, Any]] = None) -> None:
    threading.Thread(target=send_notification_sync, args=(message, extra, False), daemon=True).start()


# ==============================================================================
# MỤC 3: BỘ XOAY VÒNG ĐA API KEY GEMINI & CUSTOM GATEWAY (9ROUTER / OPENAI)
# ==============================================================================

def _normalize_gemini_model(model: str) -> str:
    mdl = (model or "gemini-3-flash-preview").strip()
    if mdl.startswith("models/"):
        mdl = mdl[len("models/"):]
    low = mdl.lower()
    # Tự động nâng cấp các model Gemini đời cũ đã ngừng hoạt động (HTTP 404) hoặc bị cấu hình nhầm tên model hãng khác
    if (
        not mdl
        or low.startswith(("gemini-1.0", "gemini-1.5", "gemini-2.0", "gemini-2.5", "gemini-pro", "gemini-ultra", "gpt-", "claude-", "deepseek"))
        or low in ("gemini-2.0-flash-exp", "gemini-exp")
    ):
        return "gemini-3-flash-preview"
    return mdl


def _call_gemini_rest(
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    image_paths: Optional[List[Path]] = None,
    json_mode: bool = False,
) -> str:
    primary_mdl = _normalize_gemini_model(model)
    # Tự động xoay sang model Flash nhẹ cùng Key nếu chạm giới hạn 429 theo phút (mỗi model có hạn mức RPM độc lập trên Google AI)
    model_chain: List[str] = []
    for cand_m in (primary_mdl, "gemini-3-flash-preview", "gemini-flash-latest", "gemini-3.8-flash"):
        if cand_m not in model_chain:
            model_chain.append(cand_m)

    parts: List[Dict[str, Any]] = []
    if image_paths:
        for p in image_paths:
            pth = Path(p)
            if pth.exists() and pth.is_file():
                mime = mimetypes.guess_type(str(pth))[0] or "image/jpeg"
                b64 = base64.b64encode(pth.read_bytes()).decode("ascii")
                parts.append({"inline_data": {"mime_type": mime, "data": b64}})
    parts.append({"text": user_prompt or ""})

    body: Dict[str, Any] = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": 0.7},
    }
    if system_prompt:
        body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"

    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    last_he: Optional[Exception] = None
    for idx_m, use_mdl in enumerate(model_chain):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(use_mdl)}:generateContent?key={urllib.parse.quote(api_key)}"
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
            candidates = raw.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Gemini không trả kết quả: {json.dumps(raw)[:250]}")
            out_parts = ((candidates[0].get("content") or {}).get("parts")) or []
            texts = [p.get("text", "") for p in out_parts if isinstance(p, dict) and p.get("text")]
            return "\n".join(texts).strip()
        except urllib.error.HTTPError as he:
            last_he = he
            if he.code in (429, 503, 404) and idx_m + 1 < len(model_chain):
                time.sleep(0.6)
                continue
            raise
    if last_he:
        raise last_he
    raise RuntimeError("Không gọi được Gemini REST.")


def _call_openai_compatible_rest(
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    image_paths: Optional[List[Path]] = None,
    json_mode: bool = False,
) -> str:
    b_url = (base_url or "https://api.openai.com/v1").strip().rstrip("/")
    if not b_url.endswith("/chat/completions"):
        endpoint = f"{b_url}/chat/completions"
    else:
        endpoint = b_url

    messages: List[Dict[str, Any]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})

    if image_paths:
        user_content: List[Dict[str, Any]] = [{"type": "text", "text": user_prompt or ""}]
        for p in image_paths:
            pth = Path(p)
            if pth.exists() and pth.is_file():
                mime = mimetypes.guess_type(str(pth))[0] or "image/jpeg"
                b64 = base64.b64encode(pth.read_bytes()).decode("ascii")
                user_content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        messages.append({"role": "user", "content": user_content})
    else:
        messages.append({"role": "user", "content": user_prompt or ""})

    body: Dict[str, Any] = {
        "model": (model or "gpt-4o-mini").strip(),
        "messages": messages,
        "temperature": 0.7,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "HHD-Muse-Studio-Pro-K94/3.5",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(endpoint, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=120) as resp:
        raw = json.loads(resp.read().decode("utf-8", errors="ignore"))

    choices = raw.get("choices") or []
    if not choices:
        raise RuntimeError(f"Gateway không trả choices: {json.dumps(raw)[:250]}")
    msg = choices[0].get("message") or {}
    content = msg.get("content")
    if isinstance(content, list):
        return "\n".join(str(x.get("text", "")) for x in content if isinstance(x, dict)).strip()
    return str(content or "").strip()


def _record_key_stat(masked: str, ok: bool, err_msg: str = "") -> None:
    with _runtime_lock:
        st = _key_stats.setdefault(masked, {"calls": 0, "ok": 0, "errors": 0, "last_error": "", "updated_at": 0})
        st["calls"] += 1
        if ok:
            st["ok"] += 1
            st["last_error"] = ""
        else:
            st["errors"] += 1
            st["last_error"] = err_msg[:160]
        st["updated_at"] = int(time.time())


def call_llm_pooled(
    orig_call_llm: Any,
    provider: str,
    model: str,
    api_key: str,
    system_prompt: str,
    user_prompt: str,
    image_paths: Optional[List[Path]] = None,
    json_mode: bool = False,
) -> str:
    global _pool_cursor
    from backend import database

    cfg = load_adv_config()
    if not cfg.get("ai_pool_enabled", True):
        return orig_call_llm(provider, model, api_key, system_prompt, user_prompt, image_paths=image_paths, json_mode=json_mode)

    gw_mode = cfg.get("ai_gateway_mode") or "gemini_pool"

    # CHẾ ĐỘ A: CUSTOM GATEWAY (9Router / Groq / DeepSeek / OpenAI-Compatible)
    if gw_mode == "custom_openai" and (provider or "").lower() not in ("gemini", "google"):
        base_url = (cfg.get("custom_base_url") or "").strip()
        if base_url:
            keys = list(cfg.get("custom_api_keys") or [])
            if not keys:
                keys = [api_key.strip() if api_key else "sk-9router-local"]
            target_model = (cfg.get("custom_model") or model or "gemini-3-flash-preview").strip()

            last_err: Optional[Exception] = None
            now = time.time()
            with _runtime_lock:
                start_idx = _pool_cursor % len(keys)
                _pool_cursor += 1

            for offset in range(len(keys)):
                k = keys[(start_idx + offset) % len(keys)]
                if _key_cooldown_until.get(k, 0) > now and len(keys) > 1:
                    continue
                masked = _mask_key(k)
                try:
                    res = _call_openai_compatible_rest(
                        base_url=base_url,
                        api_key=k,
                        model=target_model,
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        image_paths=image_paths,
                        json_mode=json_mode,
                    )
                    _record_key_stat(masked, True)
                    return res
                except urllib.error.HTTPError as he:
                    body_err = ""
                    try:
                        body_err = he.read().decode("utf-8", errors="ignore")[:220]
                    except Exception:
                        pass
                    msg = f"HTTP {he.code}: {body_err}"
                    _record_key_stat(masked, False, msg)
                    if he.code in (429, 503):
                        _key_cooldown_until[k] = time.time() + 60
                    elif he.code in (401, 403):
                        _key_cooldown_until[k] = time.time() + 300
                    database.log_event(f"[HHD AI Gateway] Key {masked} lỗi {he.code}, xoay sang key kế tiếp...", "warning")
                    last_err = RuntimeError(msg)
                except Exception as e:
                    _record_key_stat(masked, False, str(e))
                    last_err = e

            if last_err:
                raise last_err

    # CHẾ ĐỘ B: GEMINI MULTI-KEY POOL (Xoay vòng nhiều API Key chống lỗi 429)
    pool_keys = list(cfg.get("gemini_key_pool") or [])
    if api_key and api_key.strip() and api_key.strip() not in pool_keys and (provider or "gemini") == "gemini":
        pool_keys.append(api_key.strip())

    # Nếu chưa có key nào trong pool và provider không phải gemini -> dùng hàm gốc
    if not pool_keys:
        # Thử lấy từ Cài đặt chung
        st = database.get_settings_dict()
        saved_k = (st.get("_decrypted_api_key") or "").strip()
        if saved_k:
            pool_keys.append(saved_k)

    if pool_keys and (provider or "gemini") == "gemini":
        use_model = (model or cfg.get("gemini_pool_model") or "gemini-3-flash-preview").strip()
        now = time.time()
        with _runtime_lock:
            start_idx = _pool_cursor % len(pool_keys)
            _pool_cursor += 1

        # Ưu tiên các key không nằm trong thời gian nghỉ cooldown
        ordered_keys: List[str] = []
        cooldown_keys: List[str] = []
        for offset in range(len(pool_keys)):
            k = pool_keys[(start_idx + offset) % len(pool_keys)]
            if _key_cooldown_until.get(k, 0) <= now:
                ordered_keys.append(k)
            else:
                cooldown_keys.append(k)
        candidates = ordered_keys + cooldown_keys

        last_err = None
        for k in candidates:
            masked = _mask_key(k)
            try:
                res = _call_gemini_rest(
                    api_key=k,
                    model=use_model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    image_paths=image_paths,
                    json_mode=json_mode,
                )
                _record_key_stat(masked, True)
                return res
            except urllib.error.HTTPError as he:
                err_txt = ""
                try:
                    err_txt = he.read().decode("utf-8", errors="ignore")[:240]
                except Exception:
                    pass
                msg = f"Gemini HTTP {he.code}: {err_txt}"
                _record_key_stat(masked, False, msg)
                if he.code in (429, 503):
                    _key_cooldown_until[k] = time.time() + 65
                    database.log_event(f"[HHD Key Pool] Key {masked} chạm giới hạn 429 — tự động đảo sang Key tiếp theo!", "warning")
                elif he.code in (400, 401, 403) and ("API_KEY" in err_txt.upper() or he.code in (401, 403)):
                    _key_cooldown_until[k] = time.time() + 600
                    database.log_event(f"[HHD Key Pool] Key {masked} không hợp lệ ({he.code}) — bỏ qua sang Key khác!", "warning")
                last_err = RuntimeError(msg)
            except Exception as e:
                _record_key_stat(masked, False, str(e))
                last_err = e

        if last_err:
            raise last_err

    return orig_call_llm(provider, model, api_key, system_prompt, user_prompt, image_paths=image_paths, json_mode=json_mode)


def call_ai_any(
    system_prompt: str,
    user_prompt: str,
    json_mode: bool = False,
    image_paths: Optional[List[Path]] = None,
) -> str:
    """Hàm tiện ích gọi AI (hỗ trợ cả AI Vision đọc ảnh sản phẩm) tự động lấy cấu hình từ Pool / 9Router / Cài đặt / Hồ sơ AI, tự fallback sang Meta Muse LLM."""
    from backend import ai_service, database, muse_worker

    cfg = load_adv_config()
    ext_err: Optional[Exception] = None
    valid_imgs = [Path(p) for p in (image_paths or [])[:3] if p and Path(p).is_file()] or None

    def _invoke_provider_direct(prov_raw: str, mdl_raw: str, key_raw: str) -> str:
        prov = (prov_raw or "gemini").strip().lower()
        k = (key_raw or "").strip()
        # Tự nhận diện đúng hãng theo tiền tố API Key nếu người dùng chọn nhầm dropdown Provider
        if k.startswith("sk-") and not k.startswith("sk-ant-"):
            prov = "openai"
        elif k.startswith(("AIza", "AQ.")):
            prov = "gemini"

        if prov == "gemini":
            return _call_gemini_rest(
                api_key=k,
                model=_normalize_gemini_model(mdl_raw),
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                image_paths=valid_imgs,
                json_mode=json_mode,
            )
        if prov == "openai":
            oai_model = (mdl_raw or "gpt-4o-mini").strip()
            if oai_model.lower().startswith(("gemini", "claude")):
                oai_model = "gpt-4o-mini"
            return _call_openai_compatible_rest(
                base_url="https://api.openai.com/v1",
                api_key=k,
                model=oai_model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                image_paths=valid_imgs,
                json_mode=json_mode,
            )
        return ai_service.call_llm(prov, mdl_raw, k, system_prompt, user_prompt, image_paths=valid_imgs, json_mode=json_mode)

    if cfg.get("ai_pool_enabled"):
        global _pool_cursor
        now_pool = time.time()
        if cfg.get("ai_gateway_mode") == "custom_openai" and (cfg.get("custom_base_url") or "").strip():
            gw_keys = [str(x).strip() for x in (cfg.get("custom_api_keys") or []) if str(x).strip()] or ["sk-9router-local"]
            with _runtime_lock:
                gw_start = _pool_cursor % len(gw_keys)
                _pool_cursor += 1
            for off in range(len(gw_keys)):
                gk = gw_keys[(gw_start + off) % len(gw_keys)]
                if _key_cooldown_until.get(gk, 0) > now_pool and len(gw_keys) > 1:
                    continue
                try:
                    res_gw = _call_openai_compatible_rest(
                        base_url=str(cfg.get("custom_base_url")).strip(),
                        api_key=gk,
                        model=(cfg.get("custom_model") or "gemini-3-flash-preview").strip(),
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        image_paths=valid_imgs,
                        json_mode=json_mode,
                    )
                    _record_key_stat(_mask_key(gk), True)
                    return res_gw
                except urllib.error.HTTPError as he:
                    ext_err = he
                    _record_key_stat(_mask_key(gk), False, f"HTTP {he.code}")
                    _key_cooldown_until[gk] = time.time() + (60.0 if he.code in (429, 503) else 300.0)
                except Exception as e:
                    ext_err = e
                    _record_key_stat(_mask_key(gk), False, str(e))

        gem_keys = [str(x).strip() for x in (cfg.get("gemini_key_pool") or []) if str(x).strip()]
        if gem_keys:
            with _runtime_lock:
                g_start = _pool_cursor % len(gem_keys)
                _pool_cursor += 1
            ready_g = [gem_keys[(g_start + off) % len(gem_keys)] for off in range(len(gem_keys)) if _key_cooldown_until.get(gem_keys[(g_start + off) % len(gem_keys)], 0) <= now_pool]
            cool_g = [gem_keys[(g_start + off) % len(gem_keys)] for off in range(len(gem_keys)) if _key_cooldown_until.get(gem_keys[(g_start + off) % len(gem_keys)], 0) > now_pool]
            for pool_k in (ready_g + cool_g):
                try:
                    res_g = _call_gemini_rest(
                        api_key=pool_k,
                        model=_normalize_gemini_model(cfg.get("gemini_pool_model") or "gemini-3-flash-preview"),
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        image_paths=valid_imgs,
                        json_mode=json_mode,
                    )
                    _record_key_stat(_mask_key(pool_k), True)
                    return res_g
                except urllib.error.HTTPError as he:
                    ext_err = he
                    _record_key_stat(_mask_key(pool_k), False, f"HTTP {he.code}")
                    _key_cooldown_until[pool_k] = time.time() + (65.0 if he.code in (429, 503) else 300.0)
                except Exception as e:
                    ext_err = e
                    _record_key_stat(_mask_key(pool_k), False, str(e))

    candidate_creds: List[Tuple[str, str, str]] = []
    seen_keys: Set[str] = set()

    st = database.get_settings_dict()
    st_key = (st.get("_decrypted_api_key") or "").strip()
    if st_key:
        seen_keys.add(st_key)
        candidate_creds.append((
            (st.get("ai_provider") or "gemini").strip(),
            (st.get("ai_model") or "gemini-3-flash-preview").strip(),
            st_key,
        ))

    try:
        with database._db_lock:
            conn = database.get_conn()
            try:
                rows = conn.execute("SELECT provider, model, encrypted_key FROM prompt_ai_profiles").fetchall()
                for row in rows:
                    if row and row[2]:
                        dk = (database.decrypt_secret(row[2]) or "").strip()
                        if dk and dk not in seen_keys:
                            seen_keys.add(dk)
                            candidate_creds.append((row[0] or "gemini", row[1] or "gemini-3-flash-preview", dk))
            finally:
                conn.close()
    except Exception:
        pass

    now_ts = time.time()
    for prov_c, mdl_c, key_c in candidate_creds:
        if _key_cooldown_until.get(key_c, 0) > now_ts:
            continue
        if (prov_c or "").lower() == "openai" and not key_c.startswith("sk-"):
            continue
        try:
            return _invoke_provider_direct(prov_c, mdl_c, key_c)
        except urllib.error.HTTPError as he:
            ext_err = he
            _key_cooldown_until[key_c] = time.time() + (25.0 if he.code in (429, 503) else 300.0)
        except Exception as e:
            ext_err = e
            _key_cooldown_until[key_c] = time.time() + 45.0

    # Tầng dự phòng miễn phí: Dùng trực tiếp phiên Meta Muse (muse.ai) đã đăng nhập (kèm đính ảnh sản phẩm Vision!)
    qm = getattr(muse_worker, "queue_manager", None)
    muse_llm_fn = getattr(qm, "call_muse_text_llm", None) if qm is not None else None
    if callable(muse_llm_fn):
        try:
            return muse_llm_fn(system_prompt, user_prompt, timeout_sec=110.0, image_paths=valid_imgs)
        except TypeError:
            return muse_llm_fn(system_prompt, user_prompt, timeout_sec=110.0)

    if ext_err:
        raise ext_err
    raise RuntimeError("Chưa cấu hình API Key trong Pool Key, 9Router, Cài đặt hoặc chưa đăng nhập tài khoản Muse.")


_ACTIVE_TASK_STATUSES = (
    "queued",
    "running",
    "connecting_account",
    "opening_chat",
    "sending",
    "generating",
    "downloading",
    "merging",
)

_NON_RETRYABLE_ERROR_PATTERNS = (
    "kiểm duyệt",
    "content policy",
    "safety policy",
    "policy violation",
    "unavailable for this account in your region",
    "not available in your region",
    "đã bị hủy",
    "đã bị dừng",
)

_AUTH_OR_LIMIT_PATTERNS = (
    "login", "log in", "sign in", "đăng nhập", "chưa đăng nhập", "cookie",
    "expired", "hết hạn", "401", "403", "429", "rate limit", "too many",
    "quá tải", "giới hạn", "session", "checkpoint", "unusual", "blocked",
    "no credit", "insufficient credit", "out of credit", "hết credit", "hết lượt",
    "quota", "daily limit", "limit reached", "generation limit", "usage limit",
)


def _is_failover_worthy_error(err_text: str, auth_status: str) -> bool:
    if (auth_status or "").lower() in ("expired", "error", "logged_out", "invalid"):
        return True
    low = (err_text or "").lower()
    return any(pat in low for pat in _AUTH_OR_LIMIT_PATTERNS)


def install_runtime_hooks() -> None:
    """Cài đặt hook trực tiếp vào ai_service và muse_worker.queue_manager."""
    from backend import ai_service, muse_worker, database

    # 1. Hook ai_service.call_llm
    if not getattr(ai_service, "_hhd_pool_hooked", False):
        orig_call_llm = ai_service.call_llm
        ai_service.call_llm = lambda provider, model, api_key, system_prompt, user_prompt, image_paths=None, json_mode=False: call_llm_pooled(
            orig_call_llm, provider, model, api_key, system_prompt, user_prompt, image_paths=image_paths, json_mode=json_mode
        )
        setattr(ai_service, "_hhd_pool_hooked", True)

    # 2. Hook QueueManager
    qm = muse_worker.queue_manager
    if getattr(qm, "_hhd_protection_hooked", False):
        return

    orig_pick = qm._pick_runnable_tasks
    orig_exec = qm._execute_task
    orig_check_done = qm._check_batch_completion

    def wrapped_pick_runnable_tasks(currently_running_ids: Set[str]):
        pairs = orig_pick(currently_running_ids)
        if not pairs:
            return pairs
        cfg = load_adv_config()
        if not cfg.get("failover_enabled", True):
            return pairs

        now = time.time()
        # Lấy danh sách các tài khoản đang khỏe (không nằm trong cooldown VÀ chưa vượt số lượt đã đặt trong ngày)
        healthy_accounts: List[Dict[str, Any]] = []
        done_today_map: Dict[str, int] = {}
        limit_on = False
        daily_cap = 0
        try:
            st_cfg = muse_worker.get_settings_dict()
            limit_on = str(st_cfg.get("daily_limit_enabled") or "0").strip().lower() in ("1", "true", "yes", "on")
            daily_cap = max(0, int(st_cfg.get("daily_video_limit") or 0)) if limit_on else 0
        except Exception:
            limit_on = False
            daily_cap = 0

        try:
            with database._db_lock:
                conn = database.get_conn()
                try:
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
                            done_today_map[str(dr[0])] = int(dr[1] or 0)

                    rows = conn.execute(
                        "SELECT id, name, profile_path, enabled, auth_status, proxy_id, proxy FROM accounts WHERE archived = 0 AND enabled = 1"
                    ).fetchall()
                    for r in rows:
                        aid = r[0]
                        a_st = str(r[4] or "").lower()
                        over_quota = bool(limit_on and daily_cap > 0 and done_today_map.get(aid, 0) >= daily_cap)
                        if (
                            _account_cooldown_until.get(aid, 0) <= now
                            and a_st not in ("expired", "unauthorized", "logged_out")
                            and not over_quota
                        ):
                            healthy_accounts.append({
                                "id": aid,
                                "name": r[1],
                                "profile_path": r[2],
                                "enabled": r[3],
                                "auth_status": r[4],
                                "proxy_id": r[5],
                                "proxy": r[6],
                                "_done_today": done_today_map.get(aid, 0),
                            })
                finally:
                    conn.close()
        except Exception:
            pass

        # Ưu tiên xoay sang nick chạy ít lượt nhất trong ngày để chia đều tải
        healthy_accounts.sort(key=lambda x: x.get("_done_today", 0))

        filtered = []
        rr_idx = 0
        for task, acc in pairs:
            aid = acc.get("id", "")
            acc_expired = str(acc.get("auth_status") or "").lower() in ("expired", "unauthorized", "logged_out")
            acc_over_quota = bool(limit_on and daily_cap > 0 and done_today_map.get(aid, 0) >= daily_cap)
            if acc_expired or acc_over_quota or _account_cooldown_until.get(aid, 0) > now:
                # Nếu còn nick khỏe khác chưa hết lượt, xoay sang nick khỏe ít lượt nhất ngay lập tức!
                if healthy_accounts:
                    replacement = healthy_accounts[rr_idx % len(healthy_accounts)]
                    rr_idx += 1
                    filtered.append((task, replacement))
                elif not acc_expired and not acc_over_quota:
                    # Tất cả nick đều đang nghỉ cooldown ngắn (nhưng chưa chết phiên và chưa hết lượt)
                    if currently_running_ids:
                        continue
                    with _runtime_lock:
                        _account_cooldown_until.pop(aid, None)
                        _account_last_submit[aid] = time.time() + 6.0
                    filtered.append((task, acc))
            else:
                filtered.append((task, acc))
        return filtered

    async def wrapped_execute_task(task: Dict[str, Any], account: Dict[str, Any]) -> None:
        global _failover_total_count
        cfg = load_adv_config()
        acc_id = account.get("id") or ""
        acc_name = account.get("name") or acc_id
        task_id = task.get("id") or ""
        task_kind = str(task.get("kind") or "video").lower()

        # BƯỚC A: HUMAN JITTER DELAY GIỮA CÁC LỆNH TRÊN CÙNG 1 NICK (Ảnh tĩnh dùng nhịp nhanh 1.2-2.6s để tăng tốc tối đa!)
        if cfg.get("antiban_enabled", True) and acc_id:
            j_min = float(cfg.get("jitter_min_sec") or 0.0)
            j_max = float(cfg.get("jitter_max_sec") or 0.0)
            if task_kind == "image":
                j_min = min(j_min, 1.2)
                j_max = min(j_max, 2.6)
            if j_max > 0:
                target_gap = random.uniform(j_min, j_max)
                with _runtime_lock:
                    last_ts = _account_last_submit.get(acc_id, 0.0)
                    now = time.time()
                    elapsed = now - last_ts
                    wait_s = max(0.0, target_gap - elapsed) if last_ts > 0 else 0.0
                    _account_last_submit[acc_id] = now + wait_s

                if wait_s >= 0.8 and not qm._stop_event.is_set():
                    database.log_event(
                        f"[Anti-Ban] Giãn cách tự nhiên {wait_s:.1f}s trên nick '{acc_name}' để bảo vệ cookie...",
                        "info",
                        task_id,
                    )
                    end_wait = time.time() + wait_s
                    while time.time() < end_wait and not qm._stop_event.is_set():
                        await asyncio.sleep(min(0.5, max(0.05, end_wait - time.time())))

        # BƯỚC B: CHẠY HÀM GỐC
        await orig_exec(task, account)

        # Khi Batch Guardian đã kích hoạt, nhường toàn quyền điều phối Retry 3 lần + AI Viết Lại Đồng Nhất + Tự Ghép Phim
        if getattr(qm, "_hhd_batch_guardian_active", False):
            return

        # BƯỚC C: KIỂM TRA LỖI & AUTO-FAILOVER / AUTO-RETRY ĐỂ CHUỖI CẢNH CHẠY XUYÊN SUỐT
        if not cfg.get("failover_enabled", True) or not task_id or qm._stop_event.is_set():
            return

        try:
            with database._db_lock:
                conn = database.get_conn()
                try:
                    t_row = conn.execute("SELECT status, error, seq, batch_id, output_file FROM tasks WHERE id = ?", (task_id,)).fetchone()
                    a_row = conn.execute("SELECT auth_status, enabled FROM accounts WHERE id = ?", (acc_id,)).fetchone()
                    other_live_cnt = conn.execute(
                        "SELECT COUNT(*) FROM accounts WHERE archived = 0 AND enabled = 1 AND id != ? AND lower(coalesce(auth_status,'')) NOT IN ('expired','unauthorized','logged_out')",
                        (acc_id,),
                    ).fetchone()[0]
                    any_live_cnt = conn.execute(
                        "SELECT COUNT(*) FROM accounts WHERE archived = 0 AND enabled = 1 AND lower(coalesce(auth_status,'')) NOT IN ('expired','unauthorized','logged_out')"
                    ).fetchone()[0]
                finally:
                    conn.close()

            if not t_row:
                return
            t_status, t_error, t_seq, t_batch_id, t_output_file = t_row
            a_auth = a_row[0] if a_row else ""

            if t_status == "done":
                with _runtime_lock:
                    _task_failover_hops.pop(task_id, None)
                return

            if t_status in ("failed", "needs_review"):
                # Phòng vệ kép: nếu file thực tế đã tải xong trên ổ cứng thì đánh dấu hoàn tất ngay lập tức!
                min_valid_bytes = 1024 if task_kind == "image" else 4096
                if t_output_file and os.path.isfile(t_output_file) and os.path.getsize(t_output_file) >= min_valid_bytes:
                    qm._update_task_state(task_id, status="done", phase="done", error="", output_file=str(t_output_file))
                    try:
                        qm._check_batch_completion(str(t_batch_id or ""))
                    except Exception:
                        pass
                    with _runtime_lock:
                        _task_failover_hops.pop(task_id, None)
                    return

                err_str = str(t_error or "")
                low_err = err_str.lower()
                max_hops = int(cfg.get("failover_max_hops") or 2)
                is_hard_unauth = any(
                    p in low_err for p in ("unauthorized", "chưa đăng nhập", "đã hết phiên", "logged_out")
                ) or str(a_auth or "").lower() == "expired"
                effective_max_hops = max(12, max_hops) if is_hard_unauth else max(3, max_hops)

                with _runtime_lock:
                    hops = _task_failover_hops.get(task_id, 0)

                if _is_failover_worthy_error(err_str, a_auth or ""):
                    cd_mins = int(cfg.get("account_cooldown_minutes") or 15)
                    is_quota_exhausted = any(
                        q in low_err
                        for q in ("no credit", "insufficient credit", "out of credit", "hết credit", "hết lượt", "quota", "daily limit", "limit reached", "generation limit")
                    )
                    if str(a_auth or "").lower() == "expired" or is_quota_exhausted:
                        cd_sec = max(cd_mins, 60 if is_quota_exhausted else cd_mins) * 60
                    elif any(q in low_err for q in ("429", "rate limit", "too many", "quá tải")):
                        cd_sec = max(2, cd_mins) * 60
                    else:
                        cd_sec = 30
                    with _runtime_lock:
                        _account_cooldown_until[acc_id] = time.time() + cd_sec
                        _account_cooldown_reason[acc_id] = (err_str or a_auth or "Lỗi phiên/giới hạn")[:120]

                    if is_hard_unauth and str(a_auth or "").lower() == "expired" and other_live_cnt > 0:
                        # Chỉ tạm tắt tài khoản chết phiên khi vẫn còn ít nhất 1 tài khoản sống khác đang hoạt động
                        with database._db_lock:
                            conn = database.get_conn()
                            try:
                                conn.execute("UPDATE accounts SET enabled = 0 WHERE id = ?", (acc_id,))
                                conn.commit()
                            finally:
                                conn.close()

                    if cfg.get("notify_on_account_error", True):
                        send_notification_bg(
                            f"⚠️ Cảnh báo Nick Muse: '{acc_name}' gặp sự cố ({(err_str or a_auth)[:120]}).\n"
                            f"{'Đã tự động cách ly nick hết phiên!' if is_hard_unauth else f'Đã tạm cho nick nghỉ {cd_mins} phút!'}",
                            {"account": acc_name, "error": err_str},
                        )

                    if (other_live_cnt > 0 or any_live_cnt > 0) and hops < effective_max_hops:
                        with _runtime_lock:
                            _task_failover_hops[task_id] = hops + 1
                            _failover_total_count += 1
                        with database._db_lock:
                            conn = database.get_conn()
                            try:
                                conn.execute(
                                    """
                                    UPDATE tasks
                                    SET status = 'queued', account_id = NULL, error = '', phase = 'failover_requeued', updated_at = ?
                                    WHERE id = ?
                                    """,
                                    (database.now_iso(), task_id),
                                )
                                conn.commit()
                            finally:
                                conn.close()
                        database.log_event(
                            f"[Auto-Failover] Đã tự động cứu cảnh #{t_seq} khỏi nick '{acc_name}' sang nick sống khác!",
                            "warning",
                            task_id,
                        )
                elif (
                    any_live_cnt > 0
                    and hops < max_hops
                    and not any(pat in low_err for pat in _NON_RETRYABLE_ERROR_PATTERNS)
                ):
                    # Lỗi tạm thời (timeout / gián đoạn mạng / chưa trả link media kịp) -> tự động xếp hàng chạy lại để hoàn tất trọn bộ cảnh!
                    with _runtime_lock:
                        _task_failover_hops[task_id] = hops + 1
                        _failover_total_count += 1
                    with database._db_lock:
                        conn = database.get_conn()
                        try:
                            conn.execute(
                                """
                                UPDATE tasks
                                SET status = 'queued', account_id = NULL, error = '', phase = 'auto_retry_requeued', updated_at = ?
                                WHERE id = ?
                                """,
                                (database.now_iso(), task_id),
                            )
                            conn.commit()
                        finally:
                            conn.close()
                    database.log_event(
                        f"[Auto-Retry] Cảnh #{t_seq} gặp lỗi tạm thời ({err_str[:90]}), tự động chạy lại lần {hops + 1}/{max_hops} để không đứt mạch phim!",
                        "warning",
                        task_id,
                    )
        except Exception as e:
            database.log_event(f"[Auto-Failover] Cảnh báo kiểm tra: {e}", "warning")

    def wrapped_check_batch_completion(batch_id: str) -> None:
        orig_check_done(batch_id)
        if not batch_id or batch_id in _notified_batches:
            return
        try:
            with database._db_lock:
                conn = database.get_conn()
                try:
                    placeholders = ",".join("?" for _ in _ACTIVE_TASK_STATUSES)
                    pending = conn.execute(
                        f"SELECT COUNT(*) FROM tasks WHERE batch_id = ? AND archived = 0 AND status IN ({placeholders})",
                        (batch_id, *_ACTIVE_TASK_STATUSES),
                    ).fetchone()[0]
                    if pending > 0:
                        return
                    done_cnt = conn.execute(
                        "SELECT COUNT(*) FROM tasks WHERE batch_id = ? AND archived = 0 AND status = 'done'",
                        (batch_id,),
                    ).fetchone()[0]
                    total_cnt = conn.execute(
                        "SELECT COUNT(*) FROM tasks WHERE batch_id = ? AND archived = 0",
                        (batch_id,),
                    ).fetchone()[0]
                    b_row = conn.execute("SELECT set_name, kind FROM batches WHERE id = ?", (batch_id,)).fetchone()
                finally:
                    conn.close()

            if total_cnt == 0:
                return
            _notified_batches.add(batch_id)
            set_name = (b_row[0] if b_row and b_row[0] else batch_id)
            cfg = load_adv_config()
            if cfg.get("notify_on_batch_done", True):
                send_notification_bg(
                    f"✅ Đã hoàn tất đợt render '{set_name}': {done_cnt}/{total_cnt} tác vụ thành công!",
                    {"batch_id": batch_id, "done": done_cnt, "total": total_cnt},
                )
        except Exception:
            pass

    qm._pick_runnable_tasks = wrapped_pick_runnable_tasks
    qm._execute_task = wrapped_execute_task
    qm._check_batch_completion = wrapped_check_batch_completion
    setattr(qm, "_hhd_protection_hooked", True)


# ==============================================================================
# MỤC 2: AUTO-MOVIE 1-CLICK ORCHESTRATOR (TỪ Ý TƯỞNG -> XUẤT PHIM DÀI MP4)
# ==============================================================================

def _safe_atomic_write_json(target_file: Path, data: Any) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    target_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_file.with_name(f"{target_file.stem}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp_path.write_text(payload, encoding="utf-8")
        replaced = False
        for attempt in range(8):
            try:
                os.replace(tmp_path, target_file)
                replaced = True
                break
            except (PermissionError, OSError):
                time.sleep(0.035 * (attempt + 1))
        if not replaced:
            target_file.write_text(payload, encoding="utf-8")
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass


def _read_automovies() -> List[Dict[str, Any]]:
    with _am_lock:
        if not _AUTOMOVIE_FILE.exists():
            return []
        for _ in range(3):
            try:
                d = json.loads(_AUTOMOVIE_FILE.read_text(encoding="utf-8"))
                return d if isinstance(d, list) else []
            except Exception:
                time.sleep(0.02)
        return []


def _write_automovies(items: List[Dict[str, Any]]) -> None:
    with _am_lock:
        _safe_atomic_write_json(_AUTOMOVIE_FILE, items[:80])


def _update_automovie(am_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _am_lock:
        items = _read_automovies()
        updated_obj = None
        for it in items:
            if it.get("id") == am_id:
                it.update(patch)
                it.setdefault("heartbeat_ts", round(time.time(), 2))
                if "heartbeat_ts" not in patch:
                    it["heartbeat_ts"] = round(time.time(), 2)
                it["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                updated_obj = it
                break
        if updated_obj is not None:
            _safe_atomic_write_json(_AUTOMOVIE_FILE, items[:80])
        return updated_obj


def _fetch_rival_idea_if_url(idea_or_url: str) -> str:
    txt = (idea_or_url or "").strip()
    if not txt.startswith(("http://", "https://")):
        return txt
    ytdlp = _get_bin("yt-dlp")
    tmp_dir = _DATA_DIR / "postprod_uploads" / f"am_url_{uuid.uuid4().hex[:6]}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [
                ytdlp, "--no-playlist", "--no-warnings", "--skip-download",
                "--write-subs", "--write-auto-subs", "--sub-langs", "vi.*,en.*",
                "--convert-subs", "srt", "-o", str(tmp_dir / "sub_%(id)s.%(ext)s"), txt,
            ],
            capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=90,
        )
        for f in sorted(tmp_dir.iterdir()):
            if f.name.lower().endswith((".srt", ".vtt")):
                raw_sub = f.read_text(encoding="utf-8", errors="ignore")
                clean_lines = []
                for ln in raw_sub.splitlines():
                    ln = re.sub(r"<[^>]+>", "", ln.strip())
                    if not ln or ln.isdigit() or "-->" in ln or ln.startswith("WEBVTT"):
                        continue
                    if not clean_lines or clean_lines[-1] != ln:
                        clean_lines.append(ln)
                if clean_lines:
                    return " ".join(clean_lines)[:6000]

        meta_out = subprocess.check_output(
            [ytdlp, "--no-playlist", "--dump-single-json", "--skip-download", txt],
            stderr=subprocess.DEVNULL, creationflags=_CREATE_NO_WINDOW, timeout=30,
        ).decode("utf-8", errors="ignore")
        mj = json.loads(meta_out)
        return f"{mj.get('title', '')}\n{mj.get('description', '')}".strip()[:4000] or txt
    except Exception:
        return txt
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _generate_automovie_plan(
    title: str,
    idea_text: str,
    scene_count: int,
    ratio: str,
    style_tpl: Optional[Dict[str, Any]],
    need_auto_char: bool,
) -> Dict[str, Any]:
    """Dùng AI (Key Pool / 9Router) lập kế hoạch nhân vật + chuỗi cảnh 10s; có fallback cục bộ nếu chưa nhập Key."""
    from backend import ai_service

    style_desc = (style_tpl.get("style_lock_text") or "") if style_tpl else "Photorealistic cinematic storytelling, natural lighting, high detail"
    char_lock_desc = (style_tpl.get("char_lock_text") or "") if style_tpl else ""

    sys_prompt = (
        "Do NOT call any tools or generate any media files — reply in plain text JSON ONLY.\n"
        "You are an expert Screenwriter & Storyboard Director for K94 Media. "
        "Given a movie title and story idea/quote, write a vivid, concrete multi-scene screenplay where each scene is 10 seconds long "
        "and dramatizes specific real-life situations, actions, environments, and emotions matching the core message (never repeat raw hashtags/view counts or generic idle poses).\n"
        "Return ONLY valid JSON with this exact schema:\n"
        "{\n"
        '  "character_name": "Main character English name",\n'
        '  "character_tag": "UPPERCASE_SNAKE_TAG",\n'
        '  "character_clothing": "Specific consistent outfit, hair, age, facial features",\n'
        '  "char_sheet": "Detailed single-person character reference description on clean neutral background matching the visual style",\n'
        '  "scenes": [\n'
        '    "Scene 1 concrete English scene & camera action with 0-3s: ..., 3-7s: ..., 7-10s: ..., End frame: ...",\n'
        '    "Scene 2 concrete English scene & camera action continuing seamlessly from previous final frame..."\n'
        "  ]\n"
        "}\n"
        f"Rules: Provide EXACTLY {scene_count} distinct progressive scenes in `scenes`. Aspect ratio is {ratio}. "
        "No on-screen text, no subtitles, no watermarks."
    )
    usr_prompt = json.dumps(
        {
            "movie_title": title,
            "story_idea": idea_text,
            "scene_count": scene_count,
            "aspect_ratio": ratio,
            "visual_style": style_desc,
            "character_style_rule": char_lock_desc,
        },
        ensure_ascii=False,
    )

    try:
        raw = call_ai_any(sys_prompt, usr_prompt, json_mode=True)
        parsed = ai_service._extract_json(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("scenes"), list) and parsed["scenes"]:
            p_sheet = str(parsed.get("char_sheet") or parsed.get("character_portrait_prompt") or "").strip()
            return {
                "ai_generated": True,
                "character_name": str(parsed.get("character_name") or "Protagonist").strip(),
                "character_tag": re.sub(r"[^A-Z0-9_]", "_", str(parsed.get("character_tag") or "MAIN_HERO").upper()).strip("_") or "MAIN_HERO",
                "character_clothing": str(parsed.get("character_clothing") or "consistent signature outfit").strip(),
                "character_portrait_prompt": (
                    p_sheet
                    or f"Half-body character reference of main protagonist, consistent outfit, {style_desc}, aspect ratio {ratio}, no text"
                ),
                "scenes": [str(s).strip() for s in parsed["scenes"][:scene_count] if str(s).strip()],
            }
    except Exception:
        pass

    # Fallback cục bộ thông minh nếu chưa cấu hình API Key
    raw_lines = [ln.strip() for ln in re.split(r"[\r\n]+|(?<=[\.\!\?])\s+", idea_text) if ln.strip()]
    if not raw_lines:
        raw_lines = [idea_text.strip() or title]

    scenes_fb: List[str] = []
    for i in range(scene_count):
        seg_text = raw_lines[i % len(raw_lines)]
        cont = ", continuing seamlessly from the previous final frame" if i > 0 else ""
        scenes_fb.append(
            f"Create an exactly 10-second cinematic scene, aspect ratio {ratio}{cont}. "
            f"0–3 seconds: Establish atmosphere and character expression for '{seg_text}'. "
            f"3–7 seconds: Expressive dramatic movement and camera tracking advancing the story. "
            f"7–10 seconds: Settle into a clean dramatic composition. End frame: Clear character and background continuity. "
            f"No subtitles, no watermark."
        )

    return {
        "ai_generated": False,
        "character_name": "Main Character",
        "character_tag": "MAIN_CHARACTER",
        "character_clothing": "Consistent cinematic wardrobe",
        "character_portrait_prompt": f"Character reference portrait of main protagonist for '{title}', clear face and upper body, consistent wardrobe, {style_desc}, no text, no watermark.",
        "scenes": scenes_fb,
    }


def _decorate_scenes_with_locks(
    raw_scenes: List[str],
    ratio: str,
    style_tpl: Optional[Dict[str, Any]],
    chars: List[Dict[str, Any]],
) -> List[str]:
    out = []
    for idx, sc in enumerate(raw_scenes):
        parts = []
        if style_tpl:
            if style_tpl.get("style_lock_enabled") and style_tpl.get("style_lock_text"):
                parts.append(f"STYLE LOCK: {style_tpl['style_lock_text'].strip()}")
            if style_tpl.get("char_lock_enabled") and style_tpl.get("char_lock_text"):
                parts.append(f"CHARACTER LOCK: {style_tpl['char_lock_text'].strip()}")
            if style_tpl.get("bg_lock_enabled") and style_tpl.get("bg_lock_text"):
                parts.append(f"ENVIRONMENT LOCK: {style_tpl['bg_lock_text'].strip()}")
        if chars:
            specs = [f"{c['name']} ({c['tag']}) = {c['ref']}" for c in chars if c.get("name") and c.get("ref")]
            if specs:
                parts.append("CHARACTER REFERENCES: " + "; ".join(specs) + ". Preserve their exact reference identities, facial features, clothing and voices.")
        parts.append(sc)
        if style_tpl and style_tpl.get("negative_enabled") and style_tpl.get("negative_text"):
            parts.append(f"Avoid: {style_tpl['negative_text'].strip()}.")
        out.append(" ".join(parts))
    return out


def _ensure_automovie_queue_active() -> None:
    """Đảm bảo QueueManager luôn chạy ở scope='all' để xử lý mượt cả Ảnh nhân vật lẫn Video phân cảnh không bị kẹt chéo scope."""
    from backend import muse_worker

    qm = muse_worker.queue_manager
    qm.retry_only = False
    qm._target_batch_ids = None
    qm._target_project_id = None
    if not qm.running:
        try:
            qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
        except Exception:
            pass
    else:
        qm.scope = "all"


def _enqueue_automovie_video_batch(project: Dict[str, Any], chars: List[Dict[str, Any]], style_tpl: Optional[Dict[str, Any]]) -> str:
    from backend import database, server
    from hhd_core.char_auto_matcher import is_pure_scenery_prompt, resolve_batch_prompts_and_refs

    ratio = project.get("ratio") or "9:16"
    raw_scenes = project.get("raw_scenes") or []
    style_only_prompts = _decorate_scenes_with_locks(raw_scenes, ratio, style_tpl, [])
    per_scene_res = resolve_batch_prompts_and_refs(
        items=[{"prompt": p, "refs": []} for p in style_only_prompts],
        kind="video",
        characters=chars,
        carry_over_pronouns=True,
        inject_mapping_prompt=True,
        refs_dir=database.REFS_DIR,
    )
    fallback_refs = [c["ref"] for c in chars if c.get("ref")][:4]
    final_prompts: List[str] = []
    per_scene_refs: List[List[str]] = []
    all_used_refs: List[str] = []
    for raw_sc, res in zip(raw_scenes, per_scene_res):
        sc_refs = list(res.get("refs") or [])
        if not res.get("matched_characters") and fallback_refs and not is_pure_scenery_prompt(raw_sc):
            sc_refs = list(fallback_refs[:4])
        sc_refs = sc_refs[:4]
        final_prompts.append(res["prompt"])
        per_scene_refs.append(sc_refs)
        for r in sc_refs:
            if r not in all_used_refs:
                all_used_refs.append(r)

    now = database.now_iso()
    batch_id = f"batch_am_{uuid.uuid4().hex[:8]}"
    safe_title = _safe_filename(project.get("title") or "AutoMovie")
    batch_dir = _AUTOMOVIE_OUT_DIR / f"{safe_title}_{project['id']}"
    batch_dir.mkdir(parents=True, exist_ok=True)

    task_ids: List[str] = []
    with database._db_lock:
        conn = database.get_conn()
        try:
            conn.execute(
                """
                INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                VALUES (?, 'video', 10, ?, 2, 60, ?, ?, 0, ?)
                """,
                (batch_id, ratio, str(batch_dir), now, f"[Auto-Movie] {project.get('title')}"),
            )
            prev_tid: Optional[str] = None
            for idx, (p_txt, sc_refs) in enumerate(zip(final_prompts, per_scene_refs), start=1):
                tid = f"task_{uuid.uuid4().hex[:10]}"
                seq_no = server._next_task_seq(conn)
                conn.execute(
                    """
                    INSERT INTO tasks (
                        id, batch_id, seq, prompt, refs_json, status, attempts,
                        created_at, updated_at, archived, scene_no, predecessor_id, continuity_offset
                    )
                    VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0, ?, ?, 0.25)
                    """,
                    (tid, batch_id, seq_no, p_txt, json.dumps(sc_refs, ensure_ascii=False), now, now, idx, prev_tid),
                )
                task_ids.append(tid)
                prev_tid = tid
            conn.commit()
        finally:
            conn.close()

    _update_automovie(project["id"], {
        "status": "rendering_videos",
        "step_label": f"Bước 3/4: Đang quay {len(task_ids)} cảnh nối tiếp trên Muse Video...",
        "video_batch_id": batch_id,
        "video_task_ids": task_ids,
        "final_prompts": final_prompts,
        "character_refs": all_used_refs[:8],
    })

    _ensure_automovie_queue_active()
    return batch_id


def _run_automovie_pipeline_bg(am_id: str) -> None:
    from backend import database, server, muse_worker

    projects = _read_automovies()
    proj = next((x for x in projects if x.get("id") == am_id), None)
    if not proj:
        return

    try:
        # Tải style template nếu có
        style_tpl = None
        tpl_id = proj.get("template_id") or ""
        if tpl_id and _STYLE_FILE.exists():
            try:
                st_data = json.loads(_STYLE_FILE.read_text(encoding="utf-8"))
                style_tpl = next((t for t in (st_data.get("templates") or []) if t.get("template_id") == tpl_id), None)
            except Exception:
                pass

        # Bước 1: Phân tích ý tưởng / Link đối thủ & Viết kịch bản phân cảnh
        _update_automovie(am_id, {
            "status": "planning",
            "step_label": "Bước 1/4: Đang phân tích ý tưởng & biên kịch phân cảnh AI...",
        })
        idea_expanded = _fetch_rival_idea_if_url(proj.get("idea") or "")
        char_mode = proj.get("character_mode") or "none"
        plan = _generate_automovie_plan(
            title=proj.get("title") or "Auto-Movie K94",
            idea_text=idea_expanded,
            scene_count=int(proj.get("scene_count") or 5),
            ratio=proj.get("ratio") or "9:16",
            style_tpl=style_tpl,
            need_auto_char=(char_mode == "auto_generate"),
        )

        proj = _update_automovie(am_id, {
            "raw_scenes": plan["scenes"],
            "ai_generated": plan["ai_generated"],
            "auto_char_info": {
                "name": plan["character_name"],
                "tag": plan["character_tag"],
                "clothing": plan["character_clothing"],
                "portrait_prompt": plan["character_portrait_prompt"],
            },
        }) or proj

        # Bước 2: Xử lý Nhân vật tham chiếu
        selected_chars: List[Dict[str, Any]] = []
        if char_mode == "from_bank":
            cid_set = set(proj.get("selected_char_ids") or [])
            if _CHAR_BANK_FILE.exists():
                try:
                    all_c = json.loads(_CHAR_BANK_FILE.read_text(encoding="utf-8"))
                    selected_chars = [c for c in all_c if c.get("id") in cid_set]
                except Exception:
                    pass

        if char_mode == "auto_generate":
            # Tạo 1 task Muse Image để vẽ chân dung nhân vật chính trước
            now = database.now_iso()
            img_batch_id = f"batch_amchar_{uuid.uuid4().hex[:8]}"
            img_task_id = f"task_{uuid.uuid4().hex[:10]}"
            char_dir = _AUTOMOVIE_OUT_DIR / f"Char_{proj['id']}"
            char_dir.mkdir(parents=True, exist_ok=True)

            with database._db_lock:
                conn = database.get_conn()
                try:
                    conn.execute(
                        """
                        INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                        VALUES (?, 'image', NULL, ?, 1, 30, ?, ?, 0, ?)
                        """,
                        (img_batch_id, proj.get("ratio") or "9:16", str(char_dir), now, f"[Auto-Char] {plan['character_name']}"),
                    )
                    seq_no = server._next_task_seq(conn)
                    conn.execute(
                        """
                        INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived)
                        VALUES (?, ?, ?, ?, '[]', 'queued', 0, ?, ?, 0)
                        """,
                        (img_task_id, img_batch_id, seq_no, plan["character_portrait_prompt"], now, now),
                    )
                    conn.commit()
                finally:
                    conn.close()

            _update_automovie(am_id, {
                "status": "generating_char",
                "step_label": f"Bước 2/4: Đang vẽ ảnh nhân vật gốc '{plan['character_name']}' bằng Muse Image...",
                "char_image_task_id": img_task_id,
            })

            _ensure_automovie_queue_active()
            return

        # Nếu không cần chờ Muse Image vẽ nhân vật, nạp thẳng lô Video nối cảnh!
        _enqueue_automovie_video_batch(proj, selected_chars, style_tpl)

    except Exception as e:
        _update_automovie(am_id, {
            "status": "failed",
            "step_label": f"Lỗi khởi tạo Auto-Movie: {e}",
            "error": str(e),
        })


def finalize_automovie_merge(proj: Dict[str, Any], force_partial: bool = False) -> Optional[str]:
    """Ghép toàn bộ các phân cảnh đã hoàn tất của dự án Auto-Movie thành 1 file MP4 dài."""
    from backend import database

    batch_id = proj.get("video_batch_id")
    if not batch_id:
        return None

    with database._db_lock:
        conn = database.get_conn()
        try:
            rows = conn.execute(
                "SELECT seq, status, output_file FROM tasks WHERE batch_id = ? AND archived = 0 ORDER BY seq ASC",
                (batch_id,),
            ).fetchall()
        finally:
            conn.close()

    if not rows:
        return None

    done_files = [r[2] for r in rows if r[1] == "done" and r[2] and os.path.exists(r[2])]
    pending_cnt = sum(1 for r in rows if r[1] in _ACTIVE_TASK_STATUSES)

    if pending_cnt > 0 and not force_partial:
        return None
    if not done_files:
        _update_automovie(proj["id"], {
            "status": "failed",
            "step_label": "Không có phân cảnh video nào hoàn tất để ghép phim.",
        })
        return None

    _update_automovie(proj["id"], {
        "status": "merging",
        "step_label": f"Bước 4/4: Đang dùng FFmpeg ghép nối {len(done_files)} cảnh thành phim dài MP4...",
    })

    safe_title = _safe_filename(proj.get("title") or "AutoMovie_K94")
    final_mp4 = _AUTOMOVIE_OUT_DIR / f"{safe_title}_FULL_{int(time.time()) % 100000}.mp4"
    ok = _merge_clips_ffmpeg(done_files, final_mp4, ratio=proj.get("ratio") or "9:16")

    if not ok or not final_mp4.exists():
        _update_automovie(proj["id"], {
            "status": "failed",
            "step_label": "Lỗi FFmpeg khi ghép nối phim cuối cùng.",
        })
        return None

    dur = round(_probe_duration(str(final_mp4)), 2)

    # Lưu vào Thư viện chính của Studio
    try:
        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute(
                    """
                    INSERT INTO library_items (id, task_id, batch_id, seq, kind, prompt, output_file, created_at, archived)
                    VALUES (?, ?, ?, 1, 'video', ?, ?, ?, 0)
                    """,
                    (
                        f"lib_am_{uuid.uuid4().hex[:8]}",
                        f"am_{proj['id']}",
                        batch_id,
                        f"[Auto-Movie FULL {len(done_files)} cảnh · {dur}s] {proj.get('title')}",
                        str(final_mp4),
                        database.now_iso(),
                    ),
                )
                conn.commit()
            finally:
                conn.close()
    except Exception:
        pass

    _update_automovie(proj["id"], {
        "status": "done",
        "step_label": f"✅ HOÀN TẤT PHIM ({len(done_files)}/{len(rows)} cảnh · {dur}s)!",
        "final_video": str(final_mp4),
        "final_duration": dur,
        "done_scenes": len(done_files),
        "total_scenes": len(rows),
    })

    database.log_event(f"[Auto-Movie] 🎉 Xuất xưởng thành công phim '{proj.get('title')}' ({dur}s): {final_mp4}", "info")
    send_notification_bg(
        f"🎉 AUTO-MOVIE HOÀN TẤT: '{proj.get('title')}'\n"
        f"• Số cảnh ghép: {len(done_files)}/{len(rows)} cảnh ({dur} giây)\n"
        f"• File xuất: {final_mp4}",
        {"project_id": proj["id"], "file": str(final_mp4), "duration": dur},
    )
    return str(final_mp4)


def _automovie_watcher_loop() -> None:
    """Luồng ngầm theo dõi tiến độ các dự án Auto-Movie từ bước vẽ nhân vật -> quay cảnh -> ghép phim."""
    from backend import database, muse_worker

    while True:
        time.sleep(3.5)
        try:
            projects = _read_automovies()
            for proj in projects:
                st = proj.get("status")

                # 1. Đang chờ Muse Image vẽ ảnh nhân vật gốc
                if st == "generating_char":
                    img_tid = proj.get("char_image_task_id")
                    if not img_tid:
                        continue
                    with database._db_lock:
                        conn = database.get_conn()
                        try:
                            row = conn.execute("SELECT status, output_file, error FROM tasks WHERE id = ?", (img_tid,)).fetchone()
                        finally:
                            conn.close()
                    if not row:
                        continue
                    t_st, out_f, t_err = row

                    if t_st == "queued":
                        _ensure_automovie_queue_active()

                    if t_st == "done" and out_f and os.path.exists(out_f):
                        # Lưu ảnh nhân vật vào REFS_DIR & Character Bank rồi chuyển sang quay Video!
                        c_info = proj.get("auto_char_info") or {}
                        c_tag = c_info.get("tag") or "MAIN_HERO"
                        ext = os.path.splitext(out_f)[1].lower() or ".png"
                        ref_name = f"{c_tag}_{uuid.uuid4().hex[:6]}{ext}"
                        database.REFS_DIR.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(out_f, database.REFS_DIR / ref_name)

                        new_char = {
                            "id": f"char_{uuid.uuid4().hex[:8]}",
                            "name": c_info.get("name") or "Main Hero",
                            "tag": c_tag,
                            "ref": ref_name,
                            "clothing": c_info.get("clothing") or "",
                            "voice_note": "Auto-Movie Generated",
                            "created_at": database.now_iso(),
                        }
                        # Ghi bổ sung vào Ngân hàng Nhân vật
                        try:
                            bank = json.loads(_CHAR_BANK_FILE.read_text(encoding="utf-8")) if _CHAR_BANK_FILE.exists() else []
                            if not isinstance(bank, list):
                                bank = []
                            bank.insert(0, new_char)
                            _CHAR_BANK_FILE.write_text(json.dumps(bank, ensure_ascii=False, indent=2), encoding="utf-8")
                        except Exception:
                            pass

                        style_tpl = None
                        if proj.get("template_id") and _STYLE_FILE.exists():
                            try:
                                sd = json.loads(_STYLE_FILE.read_text(encoding="utf-8"))
                                style_tpl = next((t for t in (sd.get("templates") or []) if t.get("template_id") == proj["template_id"]), None)
                            except Exception:
                                pass

                        _update_automovie(proj["id"], {"generated_char_ref": ref_name})
                        # Chuyển QueueManager sang chế độ chạy video và nạp chuỗi cảnh
                        qm = muse_worker.queue_manager
                        if qm.running and qm.scope == "image":
                            qm.stop()
                            time.sleep(0.6)
                        _enqueue_automovie_video_batch(proj, [new_char], style_tpl)

                    elif t_st in ("failed", "cancelled"):
                        # Nếu vẽ ảnh lỗi, vẫn cho phép chuyển sang quay video bằng mô tả chữ để không đứt gãy pipeline!
                        database.log_event(f"[Auto-Movie] Vẽ ảnh nhân vật gặp lỗi ({t_err}), chuyển sang quay phim với khóa nhân vật văn bản.", "warning")
                        style_tpl = None
                        if proj.get("template_id") and _STYLE_FILE.exists():
                            try:
                                sd = json.loads(_STYLE_FILE.read_text(encoding="utf-8"))
                                style_tpl = next((t for t in (sd.get("templates") or []) if t.get("template_id") == proj["template_id"]), None)
                            except Exception:
                                pass
                        qm = muse_worker.queue_manager
                        if qm.running and qm.scope == "image":
                            qm.stop()
                            time.sleep(0.6)
                        _enqueue_automovie_video_batch(proj, [], style_tpl)

                # 2. Đang quay chuỗi cảnh trên Muse Video
                elif st == "rendering_videos":
                    v_bid = proj.get("video_batch_id")
                    if not v_bid:
                        continue
                    with database._db_lock:
                        conn = database.get_conn()
                        try:
                            rows = conn.execute(
                                "SELECT status, output_file FROM tasks WHERE batch_id = ? AND archived = 0",
                                (v_bid,),
                            ).fetchall()
                        finally:
                            conn.close()
                    if not rows:
                        continue
                    total_n = len(rows)
                    done_n = sum(1 for r in rows if r[0] == "done" and r[1])
                    pending_n = sum(1 for r in rows if r[0] in _ACTIVE_TASK_STATUSES)
                    running_n = sum(1 for r in rows if r[0] in _ACTIVE_TASK_STATUSES and r[0] != "queued")

                    phase_w = {
                        "queued": 0.02,
                        "connecting_account": 0.15,
                        "opening_chat": 0.25,
                        "sending": 0.40,
                        "generating": 0.68,
                        "downloading": 0.90,
                        "merging": 0.95,
                        "done": 1.0,
                    }
                    weighted = sum(1.0 if (r[0] == "done" and r[1]) else phase_w.get(r[0] or "", 0.0) for r in rows)
                    calc_pct = round(30.0 + (weighted / max(1, total_n)) * 60.0, 1)
                    qm_alive = bool(muse_worker.queue_manager.running or running_n > 0)

                    upd_fields: Dict[str, Any] = {
                        "done_scenes": done_n,
                        "running_scenes": running_n,
                        "total_scenes": total_n,
                        "progress_pct": calc_pct,
                        "queue_running": qm_alive,
                        "step_label": (
                            f"Bước 3/4: Đã render xong {done_n}/{total_n} cảnh ({running_n} luồng đang quay)..."
                            if qm_alive or pending_n == 0
                            else f"⚠️ Hàng đợi Video đang tạm dừng ({done_n}/{total_n} cảnh xong). Hãy bấm '▶ Bắt đầu chạy' ở tab Tạo video!"
                        ),
                    }
                    if qm_alive or done_n != proj.get("done_scenes"):
                        upd_fields["heartbeat_ts"] = round(time.time(), 2)
                    else:
                        upd_fields["heartbeat_ts"] = proj.get("heartbeat_ts") or round(time.time(), 2)
                    _update_automovie(proj["id"], upd_fields)

                    if pending_n == 0:
                        finalize_automovie_merge(proj, force_partial=False)
        except Exception:
            pass


# ==============================================================================
# ĐĂNG KÝ API ROUTES CHO MỤC 2, 3, 4
# ==============================================================================

def register_pro_upgrades(app: FastAPI) -> None:
    install_runtime_hooks()
    threading.Thread(target=_automovie_watcher_loop, daemon=True).start()

    # --------------------------------------------------------------------------
    # CẤU HÌNH POOL KEY / 9ROUTER / ANTI-BAN / FAILOVER / TELEGRAM
    # --------------------------------------------------------------------------
    @app.get("/api/hhd/advanced-config")
    async def api_get_adv_config():
        cfg = load_adv_config()
        now = time.time()
        with _runtime_lock:
            cd_accounts = [
                {
                    "account_id": aid,
                    "seconds_left": max(0, int(until - now)),
                    "reason": _account_cooldown_reason.get(aid, ""),
                }
                for aid, until in _account_cooldown_until.items()
                if until > now
            ]
            key_stats_copy = dict(_key_stats)

        return {
            "ok": True,
            "config": _public_config(cfg),
            "runtime": {
                "gemini_pool_count": len(cfg.get("gemini_key_pool") or []),
                "custom_keys_count": len(cfg.get("custom_api_keys") or []),
                "key_stats": key_stats_copy,
                "cooldown_accounts": cd_accounts,
                "failover_total_count": _failover_total_count,
            },
        }

    @app.post("/api/hhd/advanced-config")
    async def api_save_adv_config(request: Request):
        body = await request.json()
        saved = save_adv_config(body)
        return {
            "ok": True,
            "config": _public_config(saved),
            "gemini_pool_count": len(saved.get("gemini_key_pool") or []),
        }

    @app.post("/api/hhd/ai-pool/test")
    async def api_test_ai_pool(request: Request):
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        if body:
            save_adv_config(body)
        cfg = load_adv_config()
        gw_mode = cfg.get("ai_gateway_mode") or "gemini_pool"

        t0 = time.time()
        if gw_mode == "custom_openai":
            base_url = (cfg.get("custom_base_url") or "").strip()
            if not base_url:
                raise HTTPException(status_code=400, detail="Vui lòng nhập Base URL (VD: http://127.0.0.1:20128/v1).")
            keys = cfg.get("custom_api_keys") or ["sk-9router-local"]
            mdl = cfg.get("custom_model") or "gemini-3-flash-preview"
            try:
                reply = _call_openai_compatible_rest(base_url, keys[0], mdl, "Reply strictly OK.", "Ping")
                ms = int((time.time() - t0) * 1000)
                return {"ok": True, "message": f"Kết nối Custom Gateway thành công ({ms}ms) · Phản hồi: {reply[:40]}"}
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Lỗi kết nối Gateway: {e}")
        else:
            keys = cfg.get("gemini_key_pool") or []
            if not keys:
                raise HTTPException(status_code=400, detail="Danh sách Gemini Key Pool đang trống. Hãy dán ít nhất 1 API Key.")
            mdl = cfg.get("gemini_pool_model") or "gemini-3-flash-preview"
            live_cnt = 0
            dead_details = []
            for k in keys[:15]:
                try:
                    _call_gemini_rest(k, mdl, "Reply OK.", "Hi")
                    live_cnt += 1
                except Exception as e:
                    dead_details.append(f"{_mask_key(k)}: {str(e)[:60]}")
            ms = int((time.time() - t0) * 1000)
            return {
                "ok": live_cnt > 0,
                "live_count": live_cnt,
                "tested_count": min(len(keys), 15),
                "message": f"Kiểm tra xong trong {ms}ms: {live_cnt}/{min(len(keys), 15)} Key hoạt động tốt!"
                + (f" (Lỗi: {'; '.join(dead_details[:2])})" if dead_details else ""),
            }

    @app.post("/api/hhd/protection/clear-cooldowns")
    async def api_clear_cooldowns():
        with _runtime_lock:
            _account_cooldown_until.clear()
            _account_cooldown_reason.clear()
            _key_cooldown_until.clear()
        return {"ok": True, "message": "Đã xóa toàn bộ trạng thái tạm nghỉ của các Nick và API Key!"}

    @app.post("/api/hhd/notify/test")
    async def api_test_notification(request: Request):
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        if body:
            save_adv_config(body)
        res = send_notification_sync(
            "✅ Tin nhắn kiểm tra kết nối thành công từ HHD Muse AI Studio Pro!\n"
            "Hệ thống sẽ tự động báo về đây khi hoàn tất lô phim hoặc khi có tài khoản cần kiểm tra.",
            force=True,
        )
        if res["telegram"] is None and res["webhook"] is None:
            raise HTTPException(status_code=400, detail="Vui lòng nhập Telegram Bot Token + Chat ID hoặc Webhook URL trước khi bấm thử.")
        return {"ok": True, "results": res}

    # --------------------------------------------------------------------------
    # AUTO-MOVIE 1-CLICK API
    # --------------------------------------------------------------------------
    @app.get("/api/hhd/automovie")
    async def api_list_automovies():
        return {"ok": True, "server_ts": round(time.time(), 2), "projects": _read_automovies()}

    @app.post("/api/hhd/automovie")
    async def api_create_automovie(request: Request):
        body = await request.json()
        idea = (body.get("idea") or "").strip()
        if not idea:
            raise HTTPException(status_code=400, detail="Vui lòng nhập ý tưởng bộ phim, cốt truyện hoặc dán link video đối thủ!")

        title = (body.get("title") or "").strip() or f"Phim_AI_{time.strftime('%H%M_%d%m')}"
        scene_count = max(2, min(30, int(body.get("scene_count") or 5)))
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"
        template_id = (body.get("template_id") or "").strip()
        character_mode = body.get("character_mode") or "none"
        selected_char_ids = body.get("selected_char_ids") or []

        am_id = uuid.uuid4().hex[:10]
        now_ts = round(time.time(), 2)
        proj = {
            "id": am_id,
            "title": title,
            "idea": idea,
            "scene_count": scene_count,
            "ratio": ratio,
            "template_id": template_id,
            "character_mode": character_mode,
            "selected_char_ids": selected_char_ids,
            "status": "starting",
            "progress_pct": 2.0,
            "started_ts": now_ts,
            "heartbeat_ts": now_ts,
            "queue_running": True,
            "step_label": "Đang khởi tạo dây chuyền sản xuất Auto-Movie...",
            "done_scenes": 0,
            "running_scenes": 0,
            "total_scenes": scene_count,
            "raw_scenes": [],
            "final_prompts": [],
            "final_video": "",
            "final_duration": 0,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

        items = _read_automovies()
        items.insert(0, proj)
        _write_automovies(items)

        threading.Thread(target=_run_automovie_pipeline_bg, args=(am_id,), daemon=True).start()
        return {"ok": True, "project": proj}

    @app.post("/api/hhd/automovie/{am_id}/merge-now")
    async def api_automovie_merge_now(am_id: str):
        items = _read_automovies()
        proj = next((x for x in items if x.get("id") == am_id), None)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án Auto-Movie.")
        out = finalize_automovie_merge(proj, force_partial=True)
        if not out:
            raise HTTPException(status_code=400, detail="Chưa có cảnh video nào hoàn tất để ghép nối.")
        return {"ok": True, "final_video": out, "projects": _read_automovies()}

    @app.delete("/api/hhd/automovie/{am_id}")
    async def api_delete_automovie(am_id: str):
        from backend import database, muse_worker

        all_items = _read_automovies()
        target_proj = next((x for x in all_items if x.get("id") == am_id), None)
        items = [x for x in all_items if x.get("id") != am_id]
        _write_automovies(items)

        # Hủy triệt để mọi task ảnh/video thuộc dự án bị xóa (kể cả task đang treo generating) để giải phóng nick ngay lập tức!
        if target_proj:
            char_tid = target_proj.get("char_image_task_id")
            vid_bid = target_proj.get("video_batch_id")
            now_iso = database.now_iso()
            try:
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        if char_tid:
                            conn.execute(
                                "UPDATE tasks SET status = 'cancelled', phase = 'cancelled', account_id = NULL, updated_at = ? "
                                "WHERE id = ? AND status NOT IN ('done', 'failed', 'cancelled')",
                                (now_iso, char_tid),
                            )
                        if vid_bid:
                            conn.execute(
                                "UPDATE tasks SET status = 'cancelled', phase = 'cancelled', account_id = NULL, updated_at = ? "
                                "WHERE batch_id = ? AND status NOT IN ('done', 'failed', 'cancelled')",
                                (now_iso, vid_bid),
                            )
                        conn.commit()
                    finally:
                        conn.close()
            except Exception:
                pass
            try:
                qm = muse_worker.queue_manager
                if not items and hasattr(qm, "_hhd_close_all_browsers"):
                    await qm._hhd_close_all_browsers()
            except Exception:
                pass

        return {"ok": True, "projects": items}

    # Kích hoạt Quản Gia Dự Án (Thư Mục Riêng · Tự Cứu Cảnh Lỗi 3x + AI Đồng Nhất · Tự Ghép Phim)
    from hhd_core.batch_guardian import install_batch_guardian
    install_batch_guardian(app)
