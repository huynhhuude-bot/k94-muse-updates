# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro v4.1.2 — Xưởng Nhân Bản & Chuyển Kiếp Đối Thủ (Rival Remix Studio Pro)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Nâng cấp trọng tâm:
  - Hỗ trợ CLONE CHUẨN 1:1 THỜI GIAN & NỘI DUNG (Timecode-Locked 1:1 Engine):
    + Tự chia video dài (5-20 phút) thành từng ô 10 giây chính xác (00:00-00:10, 00:10-00:20... khớp đúng tổng giây gốc).
    + Bóc băng Đa phương thức theo từng cửa sổ 150s (FFmpeg Audio Slice + Keyframes + Gemini 2.5 Flash) không bỏ sót bất kỳ câu hay cảnh nào.
    + Chuyển thể theo lô không giới hạn (lên tới 120 cảnh = 20 phút), giữ nguyên 1:1 mốc giây & nội dung từng đoạn, khoác 74 Style Phim Trường 5 Lớp + Diễn viên + Bối cảnh riêng.
    + Bộ Thu Âm Khóa Thời Gian 1:1 (Time-Locked TTS): tự căn nhịp từng phân đoạn thoại khớp đúng từng ô 10s để tổng độ dài Voice & MP4 bằng đúng 1:1 video gốc!
"""

import asyncio
import base64
import ipaddress
import json
import math
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from . import APP_DIR, DATA_DIR, OUTPUTS_DIR, VIDEOS_OUT_DIR
from .film_studio import (
    CHAR_BANK_FILE,
    SET_BANK_FILE,
    SHOT_TYPE_LABELS,
    build_ffmpeg_studio_grade_filter,
    compile_studio_locks,
    load_enriched_style_templates,
    load_set_bank,
)
from .subtitle_studio import SUBTITLE_PRESETS, ensure_cache_fonts_dir, write_ass_subtitles
from .tts_studio import TTS_OUT_DIR, synthesize_script_to_voice

REMIX_JOBS_FILE: Path = DATA_DIR / "rival_remix_jobs.json"
AUTOPILOT_JOBS_FILE: Path = DATA_DIR / "rival_autopilot_jobs.json"
REMIX_WORK_ROOT: Path = OUTPUTS_DIR / "Clone_SRT_HHD"
FFMPEG_BIN_DIR: Path = APP_DIR / "ffmpeg" / "bin"
_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_remix_lock = threading.RLock()
_autopilot_lock = threading.RLock()
_autopilot_cancel_flags: Dict[str, threading.Event] = {}

REMIX_WORK_ROOT.mkdir(parents=True, exist_ok=True)


def _read_autopilots() -> List[Dict[str, Any]]:
    """Module-level job reader shared by Rival Remix and Director Auto."""
    with _autopilot_lock:
        if not AUTOPILOT_JOBS_FILE.is_file():
            return []
        try:
            raw = json.loads(AUTOPILOT_JOBS_FILE.read_text(encoding="utf-8"))
            return raw if isinstance(raw, list) else []
        except Exception:
            return []


def _write_autopilots(items: List[Dict[str, Any]]) -> None:
    """Atomically persist shared Rival Remix job state."""
    with _autopilot_lock:
        AUTOPILOT_JOBS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = AUTOPILOT_JOBS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items[:25], ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, AUTOPILOT_JOBS_FILE)

REMIX_MODES: Dict[str, Dict[str, str]] = {
    "exact_1to1": {
        "label": "🎯 1. Clone Chuẩn 1:1 Thời Gian & Nội Dung (Khớp Từng Giây ⭐)",
        "desc": "Khóa cứng 100% thời lượng gốc & số phân cảnh 10s, giữ sát 1:1 nội dung lời kể và tình tiết ở từng mốc giây, khoác Phong cách + Nhân vật + Giọng đọc riêng của bạn.",
        "prompt_rule": (
            "MODE 0 (EXACT 1:1 TIME & CONTENT CLONE): Strictly preserve 1:1 timestamp alignment, factual content, story events, emotional beats, "
            "and scene-by-scene progression for EVERY SINGLE time slot from start to finish! "
            "Do NOT skip, merge, or summarize away any beat. Translate/adapt each slot's spoken narration faithfully into the target language "
            "so it fits naturally when spoken inside its exact time window (~22-30 words per 10 seconds), while rendering the visuals in the creator's chosen Film Studio Style, Actors, and Sets."
        ),
    },
    "universe_swap": {
        "label": "🌌 2. Đổi Vũ Trụ & Chủng Loài (Universe Swap)",
        "desc": "Giữ cốt truyện/drama gốc & thời lượng nhưng chuyển kiếp toàn bộ sang thế giới riêng (Người thật ➔ Mèo Tổng Tài / Người Que / 3D Pixar).",
        "prompt_rule": (
            "MODE 2 (UNIVERSE & SPECIES SWAP): Preserve the dramatic tension, timeline pacing, and core story arc of each beat, "
            "but reincarnate the ENTIRE world, characters, species, props, and locations into the creator's target universe and locked film style!"
        ),
    },
    "spin_polish": {
        "label": "✨ 3. Làm Mới Câu Chữ & Nâng Cấp Hook (Spin & Polish)",
        "desc": "Giữ khung nhịp giữ chân thắng cuộc, diễn đạt lại câu chữ mới mẻ sắc bén hơn & dịch đa ngôn ngữ.",
        "prompt_rule": (
            "MODE 1 (SPIN & POLISH): Keep the winning retention pacing and core story/insight per beat, "
            "but rewrite 100% of the wording, phrasing, and hook expressions so the script feels fresh and sharper."
        ),
    },
    "visual_action": {
        "label": "🐾 4. Clone Hành Động Video Câm (Visual Action)",
        "desc": "Chuyên ngách Mèo · Chó · Hổ, Kungfu, Sinh tồn ít lời — bám chuẩn nhịp hành động vật lý từng mốc giây với diễn viên mới.",
        "prompt_rule": (
            "MODE 3 (SILENT / VISUAL ACTION REMIX): Match the physical choreography, camera timing, and emotional micro-expressions beat-for-beat (0-2s, 2-5s, 5-8s, 8-10s) "
            "so the visual storytelling is crystal clear even without dialogue, replacing characters and locations with the creator's own."
        ),
    },
    "counter_sequel": {
        "label": "🔥 5. Phản Biện / Kể Tiếp Phần 2 (Counter / Sequel)",
        "desc": "Lật ngược góc nhìn chuyên sâu hoặc phát triển tập tiếp theo từ chủ đề đang hot của đối thủ.",
        "prompt_rule": (
            "MODE 4 (COUNTER-ANGLE / SEQUEL): Take the rival video's viral premise and craft either a compelling counter-perspective or an escalated 'Part 2' continuation."
        ),
    },
}

OUTPUT_LANGUAGE_CATALOG: List[Dict[str, str]] = [
    {"code": "vi", "label": "🇻🇳 Tiếng Việt (Vietnamese)", "llm_spec": "Vietnamese (Tiếng Việt tự nhiên, truyền cảm, chuẩn văn nói)", "pacing": "~24-32 words per 10s", "default_voice": "edge:vi-VN-HoaiMyNeural", "sub_font": ""},
    {"code": "same_as_source", "label": "🔄 Giữ nguyên Ngôn ngữ gốc của Video đối thủ", "llm_spec": "Same language as the rival source video", "pacing": "natural 8.5-9.5s spoken length per 10s slot", "default_voice": "gemini:Kore", "sub_font": ""},
    {"code": "en", "label": "🇺🇸 Tiếng Anh Mỹ (English US · RPM Cao)", "llm_spec": "American English (Natural high-retention US storytelling)", "pacing": "~22-28 words per 10s", "default_voice": "edge:en-US-AvaMultilingualNeural", "sub_font": ""},
    {"code": "en-GB", "label": "🇬🇧 Tiếng Anh - Anh (English UK British)", "llm_spec": "British English (Natural UK phrasing)", "pacing": "~22-28 words per 10s", "default_voice": "edge:en-GB-SoniaNeural", "sub_font": ""},
    {"code": "zh-CN", "label": "🇨🇳 Tiếng Trung Giản Thể (Mandarin · Douyin)", "llm_spec": "Simplified Chinese (Natural Mainland Douyin spoken storytelling)", "pacing": "~36-46 Chinese characters per 10s", "default_voice": "edge:zh-CN-XiaoxiaoNeural", "sub_font": "Microsoft YaHei"},
    {"code": "zh-TW", "label": "🇹🇼 Tiếng Trung Phồn Thể (Đài Loan / HK)", "llm_spec": "Traditional Chinese (Natural Taiwan/HK spoken style)", "pacing": "~34-44 Traditional Chinese characters per 10s", "default_voice": "edge:zh-TW-HsiaoChenNeural", "sub_font": "Microsoft JhengHei"},
    {"code": "ja", "label": "🇯🇵 Tiếng Nhật (Japanese · RPM Siêu Cao)", "llm_spec": "Japanese (Natural engaging Japanese narration)", "pacing": "~42-55 Japanese kana/kanji characters per 10s", "default_voice": "edge:ja-JP-NanamiNeural", "sub_font": "Yu Gothic UI"},
    {"code": "ko", "label": "🇰🇷 Tiếng Hàn (Korean)", "llm_spec": "Korean (Natural engaging Korean spoken storytelling)", "pacing": "~28-36 Korean eojeol/syllable blocks per 10s", "default_voice": "edge:ko-KR-SunHiNeural", "sub_font": "Malgun Gothic"},
    {"code": "es", "label": "🇲🇽 Tiếng Tây Ban Nha (Spanish · Mỹ Latinh & Âu)", "llm_spec": "Spanish (Natural high-retention Latin American/Global Spanish)", "pacing": "~22-28 words per 10s", "default_voice": "edge:es-MX-DaliaNeural", "sub_font": ""},
    {"code": "pt", "label": "🇧🇷 Tiếng Bồ Đào Nha (Portuguese · Brazil)", "llm_spec": "Brazilian Portuguese (Natural engaging spoken Portuguese)", "pacing": "~22-28 words per 10s", "default_voice": "edge:pt-BR-FranciscaNeural", "sub_font": ""},
    {"code": "fr", "label": "🇫🇷 Tiếng Pháp (French)", "llm_spec": "French (Natural engaging spoken French)", "pacing": "~22-28 words per 10s", "default_voice": "edge:fr-FR-VivienneMultilingualNeural", "sub_font": ""},
    {"code": "de", "label": "🇩🇪 Tiếng Đức (German · RPM Cao)", "llm_spec": "German (Natural engaging spoken German)", "pacing": "~18-25 words per 10s", "default_voice": "edge:de-DE-SeraphinaMultilingualNeural", "sub_font": ""},
    {"code": "ru", "label": "🇷🇺 Tiếng Nga (Russian)", "llm_spec": "Russian (Natural expressive spoken Russian)", "pacing": "~18-24 words per 10s", "default_voice": "edge:ru-RU-SvetlanaNeural", "sub_font": "Segoe UI"},
    {"code": "th", "label": "🇹🇭 Tiếng Thái (Thai)", "llm_spec": "Thai (Natural conversational Thai storytelling)", "pacing": "~35-48 Thai syllables per 10s", "default_voice": "edge:th-TH-PremwadeeNeural", "sub_font": "Leelawadee UI"},
    {"code": "id", "label": "🇮🇩 Tiếng Indonesia (Bahasa Indonesia)", "llm_spec": "Indonesian (Natural Bahasa Indonesia storytelling)", "pacing": "~20-26 words per 10s", "default_voice": "edge:id-ID-GadisNeural", "sub_font": ""},
    {"code": "ms", "label": "🇲🇾 Tiếng Mã Lai (Bahasa Melayu)", "llm_spec": "Malay (Natural Bahasa Melayu storytelling)", "pacing": "~20-26 words per 10s", "default_voice": "edge:ms-MY-YasminNeural", "sub_font": ""},
    {"code": "tl", "label": "🇵🇭 Tiếng Philippines (Tagalog / Filipino)", "llm_spec": "Filipino / Tagalog (Natural engaging Tagalog storytelling)", "pacing": "~20-26 words per 10s", "default_voice": "edge:fil-PH-BlessicaNeural", "sub_font": ""},
    {"code": "km", "label": "🇰🇭 Tiếng Campuchia (Khmer)", "llm_spec": "Khmer (Natural spoken Cambodian Khmer)", "pacing": "natural 8.5-9.5s spoken Khmer per 10s", "default_voice": "edge:km-KH-SreymomNeural", "sub_font": "Leelawadee UI"},
    {"code": "lo", "label": "🇱🇦 Tiếng Lào (Lao)", "llm_spec": "Lao (Natural spoken Lao)", "pacing": "natural 8.5-9.5s spoken Lao per 10s", "default_voice": "edge:lo-LA-KeomanyNeural", "sub_font": "Leelawadee UI"},
    {"code": "hi", "label": "🇮🇳 Tiếng Ấn Độ (Hindi)", "llm_spec": "Hindi (Natural spoken Devanagari Hindi storytelling)", "pacing": "~22-28 words per 10s", "default_voice": "edge:hi-IN-SwaraNeural", "sub_font": "Nirmala UI"},
    {"code": "ar", "label": "🇸🇦 Tiếng Ả Rập (Arabic)", "llm_spec": "Modern Standard / Conversational Arabic", "pacing": "~18-24 words per 10s", "default_voice": "edge:ar-SA-ZariyahNeural", "sub_font": "Tahoma"},
    {"code": "it", "label": "🇮🇹 Tiếng Ý (Italian)", "llm_spec": "Italian (Natural expressive spoken Italian)", "pacing": "~20-26 words per 10s", "default_voice": "edge:it-IT-ElsaNeural", "sub_font": ""},
    {"code": "tr", "label": "🇹🇷 Tiếng Thổ Nhĩ Kỳ (Turkish)", "llm_spec": "Turkish (Natural spoken Turkish)", "pacing": "~18-24 words per 10s", "default_voice": "edge:tr-TR-EmelNeural", "sub_font": "Segoe UI"},
    {"code": "pl", "label": "🇵🇱 Tiếng Ba Lan (Polish)", "llm_spec": "Polish (Natural spoken Polish)", "pacing": "~18-24 words per 10s", "default_voice": "edge:pl-PL-ZofiaNeural", "sub_font": "Segoe UI"},
    {"code": "nl", "label": "🇳🇱 Tiếng Hà Lan (Dutch)", "llm_spec": "Dutch (Natural spoken Dutch)", "pacing": "~20-26 words per 10s", "default_voice": "edge:nl-NL-ColetteNeural", "sub_font": ""},
    {"code": "custom", "label": "🌍 Ngôn ngữ bất kỳ khác (Tự nhập tên ngôn ngữ...)", "llm_spec": "Custom language", "pacing": "natural 8.5-9.5s spoken length per 10s slot", "default_voice": "gemini:Kore", "sub_font": "Segoe UI"},
]
_LANG_BY_CODE: Dict[str, Dict[str, str]] = {item["code"]: item for item in OUTPUT_LANGUAGE_CATALOG}


def _normalize_lang_code(raw_code: str) -> str:
    c = (raw_code or "").strip()
    if c in _LANG_BY_CODE:
        return c
    low = c.lower()
    alias_map = {
        "zh": "zh-CN", "zh-hans": "zh-CN", "chinese": "zh-CN", "mandarin": "zh-CN",
        "zh-hant": "zh-TW", "cantonese": "zh-TW",
        "en-us": "en", "english": "en",
        "en-gb": "en-GB", "uk": "en-GB",
        "fil": "tl", "tagalog": "tl", "filipino": "tl",
        "vn": "vi", "vietnamese": "vi",
    }
    if low in alias_map:
        return alias_map[low]
    for k in _LANG_BY_CODE:
        if k.lower() == low:
            return k
    return c or "vi"


def _get_bin(name: str) -> str:
    for folder in (FFMPEG_BIN_DIR, APP_DIR / "pro_engine", APP_DIR / "runtime" / "Scripts", APP_DIR):
        cand = folder / f"{name}.exe"
        if cand.is_file():
            return str(cand)
    return name


def _create_silent_voice_track(scenes: List[Dict[str, Any]], title_hint: str = "NoVoice") -> Dict[str, Any]:
    """Create a duration carrier so video pipelines can run with Voice disabled."""
    scene_end = max(
        (float(s.get("end_sec") or 0.0) for s in scenes if isinstance(s, dict)),
        default=0.0,
    )
    duration = max(1.0, scene_end or float(len(scenes) * 10 or 10))
    safe_slug = re.sub(r"[^0-9A-Za-zÀ-ỹ_-]+", "_", title_hint.strip())[:32].strip("_") or "NoVoice"
    TTS_OUT_DIR.mkdir(parents=True, exist_ok=True)
    silent_path = TTS_OUT_DIR / f"silent_{safe_slug}_{uuid.uuid4().hex[:8]}.mp3"
    cmd = [
        _get_bin("ffmpeg"), "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-t", f"{duration:.3f}", "-c:a", "libmp3lame", "-b:a", "128k", str(silent_path),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW,
        timeout=max(30, int(duration) + 15),
    )
    if proc.returncode != 0 or not silent_path.is_file():
        raise RuntimeError("Không thể tạo track im lặng cho chế độ tắt Voice.")
    return {"path": str(silent_path), "duration": round(duration, 3), "silent": True}


def _extract_original_voice_track(
    media_path: Optional[Path],
    scenes: List[Dict[str, Any]],
    title_hint: str = "OriginalVoice",
) -> Dict[str, Any]:
    """Tách trực tiếp track âm thanh/voice gốc từ video đối thủ để ghép vào video Muse mới."""
    if media_path is None or not Path(media_path).is_file():
        return _create_silent_voice_track(scenes, title_hint)

    src = Path(media_path).resolve()
    safe_slug = re.sub(r"[^0-9A-Za-zÀ-ỹ_-]+", "_", title_hint.strip())[:32].strip("_") or "OriginalVoice"
    TTS_OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_mp3 = TTS_OUT_DIR / f"orig_voice_{safe_slug}_{uuid.uuid4().hex[:8]}.mp3"
    cmd = [
        _get_bin("ffmpeg"), "-y", "-i", str(src),
        "-vn", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-c:a", "libmp3lame", "-ar", "44100", "-ac", "2", "-b:a", "192k",
        str(out_mp3),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=180,
    )
    if proc.returncode != 0 or not out_mp3.is_file() or out_mp3.stat().st_size < 1024:
        # Nếu video nguồn không có audio stream hoặc lỗi filter -> fallback tạo track im lặng
        return _create_silent_voice_track(scenes, title_hint)
    dur = _probe_media_duration(out_mp3)
    return {"path": str(out_mp3), "duration": round(dur, 3), "original": True}


def _fmt_mmss(sec: float) -> str:
    s = max(0, int(round(sec)))
    if s >= 3600:
        return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"
    return f"{s // 60:02d}:{s % 60:02d}"


def _validate_public_url(value: str) -> str:
    raw = (value or "").strip()
    m_url = re.search(r"https?://[^\s<>\"']+", raw)
    if m_url:
        raw = m_url.group(0).rstrip(".,;)")
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="Đường dẫn URL không hợp lệ (chỉ hỗ trợ http/https công khai).")
    host = parsed.hostname.strip().lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        raise HTTPException(status_code=400, detail="Không cho phép tải địa chỉ nội bộ.")
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise HTTPException(status_code=400, detail="Không phân giải được tên miền của liên kết này.") from exc
    for info in infos:
        ip_obj = ipaddress.ip_address(info[4][0])
        if not ip_obj.is_global:
            raise HTTPException(status_code=400, detail="Chỉ cho phép liên kết công khai ngoài Internet.")
    return raw


def _read_jobs() -> List[Dict[str, Any]]:
    with _remix_lock:
        if not REMIX_JOBS_FILE.is_file():
            return []
        try:
            data = json.loads(REMIX_JOBS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def _write_jobs(jobs: List[Dict[str, Any]]) -> None:
    with _remix_lock:
        REMIX_JOBS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = REMIX_JOBS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(jobs[:40], ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, REMIX_JOBS_FILE)


def _upsert_job(job_obj: Dict[str, Any]) -> Dict[str, Any]:
    with _remix_lock:
        jobs = _read_jobs()
        jid = str(job_obj.get("job_id") or "")
        replaced = False
        for idx, it in enumerate(jobs):
            if str(it.get("job_id") or "") == jid:
                jobs[idx] = job_obj
                replaced = True
                break
        if not replaced:
            jobs.insert(0, job_obj)
        _write_jobs(jobs)
    return job_obj


def _get_job(job_id: str) -> Optional[Dict[str, Any]]:
    for it in _read_jobs():
        if str(it.get("job_id") or "") == str(job_id):
            return it
    return None


def _read_char_bank() -> List[Dict[str, Any]]:
    if not CHAR_BANK_FILE.is_file():
        return []
    try:
        raw = json.loads(CHAR_BANK_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


def _write_char_bank(chars: List[Dict[str, Any]]) -> None:
    CHAR_BANK_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = CHAR_BANK_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(chars, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, CHAR_BANK_FILE)


def _collect_gemini_keys_and_model() -> Tuple[List[str], str]:
    keys: List[str] = []
    model_pref = "gemini-2.5-flash"

    def _add_k(val: str) -> None:
        v = (val or "").strip()
        if v and v not in keys and len(v) >= 16:
            keys.append(v)

    try:
        import hhd_pro_upgrades
        adv = hhd_pro_upgrades.load_adv_config()
        for k in (adv.get("gemini_key_pool") or []):
            _add_k(str(k))
    except Exception:
        pass

    try:
        from backend import database
        st = database.get_settings_dict()
        if (st.get("ai_provider") or "gemini") == "gemini":
            _add_k(str(st.get("_decrypted_api_key") or ""))
            m = str(st.get("ai_model") or "").strip()
            if m and m.lower().startswith("gemini-") and "1.5" not in m:
                model_pref = m
        with database._db_lock:
            conn = database.get_conn()
            try:
                rows = conn.execute(
                    "SELECT provider, model, encrypted_key FROM prompt_ai_profiles ORDER BY CASE WHEN verify_status='valid' THEN 0 ELSE 1 END"
                ).fetchall()
                for prov, mdl, enc_k in rows:
                    if enc_k and (str(prov or "").lower() == "gemini" or str(mdl or "").lower().startswith("gemini-")):
                        dec_k = database.decrypt_secret(enc_k)
                        if dec_k.startswith("AIza"):
                            _add_k(dec_k)
                        if mdl and str(mdl).lower().startswith("gemini-") and "1.5" not in str(mdl):
                            model_pref = str(mdl)
            finally:
                conn.close()
    except Exception:
        pass

    return keys, model_pref


def _probe_media_duration(file_path: Path) -> float:
    ffprobe = _get_bin("ffprobe")
    try:
        out = subprocess.check_output(
            [
                ffprobe, "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(file_path),
            ],
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
            timeout=20,
        )
        return max(0.0, float(out.decode("utf-8", errors="ignore").strip() or 0.0))
    except Exception:
        return 0.0


def _build_1to1_time_slots(duration: float, slot_sec: float = 10.0) -> List[Dict[str, Any]]:
    """Chia chính xác tổng thời lượng video thành các ô mốc giây 10s nối tiếp 1:1 (tối đa 120 ô = 20 phút)."""
    if duration <= 0.5:
        return []
    count = max(1, min(120, int(round(duration / slot_sec))))
    slots: List[Dict[str, Any]] = []
    for i in range(count):
        st_s = round(i * slot_sec, 1)
        en_s = round(duration, 1) if i == count - 1 else round((i + 1) * slot_sec, 1)
        if en_s <= st_s:
            en_s = round(st_s + slot_sec, 1)
        slots.append({
            "beat_no": i + 1,
            "start_sec": st_s,
            "end_sec": en_s,
            "duration_sec": round(en_s - st_s, 1),
            "time_range": f"{_fmt_mmss(st_s)} - {_fmt_mmss(en_s)}",
        })
    return slots


def _extract_scene_keyframes(video_path: Path, job_dir: Path, job_id: str, max_frames: int = 18) -> List[Dict[str, Any]]:
    """Trích dải Keyframe rải đều khắp thời lượng thực của video để phục vụ đối chiếu mốc giây 1:1."""
    ffmpeg = _get_bin("ffmpeg")
    dur = _probe_media_duration(video_path)
    kf_dir = job_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)

    timestamps: List[float] = []
    if dur > 1.5:
        # Với video dài (VD 421s), lấy tối đa 18-24 mốc trải đều từ đầu tới cuối
        target_n = min(max_frames, max(4, int(math.ceil(dur / 20.0)) + 2))
        for i in range(target_n):
            ts = round(min(dur - 0.25, max(0.3, (i + 0.4) * (dur / target_n))), 1)
            if all(abs(ts - p) >= 1.5 for p in timestamps):
                timestamps.append(ts)
    else:
        timestamps = [0.3]

    results: List[Dict[str, Any]] = []
    for idx, ts in enumerate(timestamps, start=1):
        fname = f"kf_{idx:02d}_{int(ts * 10):05d}.jpg"
        out_jpg = kf_dir / fname
        cmd = [
            ffmpeg, "-y",
            "-ss", f"{ts:.2f}",
            "-i", str(video_path),
            "-frames:v", "1",
            "-vf", "scale='min(860,iw)':-2",
            "-q:v", "4",
            str(out_jpg),
        ]
        try:
            subprocess.run(cmd, capture_output=True, creationflags=_CREATE_NO_WINDOW, timeout=20)
            if out_jpg.is_file() and out_jpg.stat().st_size > 512:
                results.append({
                    "index": idx,
                    "filename": fname,
                    "ts_sec": ts,
                    "path": str(out_jpg),
                    "url": f"/api/hhd/rival-remix/media/{job_id}/{fname}",
                })
        except Exception:
            continue
    return results


def _extract_audio_slice_mp3(media_path: Path, out_mp3: Path, start_sec: float, length_sec: float) -> Optional[Path]:
    """Cắt chính xác đoạn âm thanh [start_sec .. start_sec + length_sec] nén nhẹ để Gemini nghe rõ 100% từng chữ."""
    ffmpeg = _get_bin("ffmpeg")
    cmd = [
        ffmpeg, "-y",
        "-ss", f"{max(0.0, start_sec):.2f}",
        "-t", f"{max(1.0, length_sec):.2f}",
        "-i", str(media_path),
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-b:a", "40k",
        str(out_mp3),
    ]
    try:
        subprocess.run(cmd, capture_output=True, creationflags=_CREATE_NO_WINDOW, timeout=45)
        if out_mp3.is_file() and out_mp3.stat().st_size > 600:
            return out_mp3
    except Exception:
        pass
    return None


def _clean_srt_to_plain_lines(raw_srt: str) -> List[Dict[str, Any]]:
    text = (raw_srt or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    blocks = re.split(r"\n\s*\n", text)
    cues: List[Dict[str, Any]] = []
    time_re = re.compile(
        r"(\d{1,2}:\d{2}:\d{2}[\.,]\d{1,3}|\d{1,2}:\d{2}[\.,]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}:\d{2}[\.,]\d{1,3}|\d{1,2}:\d{2}[\.,]\d{1,3})"
    )

    def _to_sec(s: str) -> float:
        parts = s.replace(",", ".").split(":")
        try:
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
            return int(parts[0]) * 60 + float(parts[1])
        except Exception:
            return 0.0

    for blk in blocks:
        lines = [ln.strip() for ln in blk.split("\n") if ln.strip() and not ln.strip().startswith("WEBVTT")]
        if not lines:
            continue
        m_idx = -1
        m_obj = None
        for i, ln in enumerate(lines[:2]):
            m = time_re.search(ln)
            if m:
                m_idx = i
                m_obj = m
                break
        if m_obj is not None:
            st_s = _to_sec(m_obj.group(1))
            en_s = _to_sec(m_obj.group(2))
            body_lines = [re.sub(r"<[^>]+>", "", x).strip() for x in lines[m_idx + 1:]]
            joined = " ".join(x for x in body_lines if x)
            if joined:
                cues.append({"start": round(st_s, 1), "end": round(en_s, 1), "text": joined})

    if not cues:
        raw_sentences = [ln.strip() for ln in re.split(r"[\n]+|(?<=[\.\!\?])\s+", text) if ln.strip()]
        cur = 0.0
        for s in raw_sentences[:120]:
            dur = max(6.0, min(10.0, len(s.split()) * 0.42))
            cues.append({"start": round(cur, 1), "end": round(cur + dur, 1), "text": s})
            cur += dur
    return cues


def _download_rival_url(url: str, job_dir: Path) -> Dict[str, Any]:
    # Kiểm tra xem link này vừa được tải sẵn trên ổ đĩa ở phiên gần nhất chưa để tiết kiệm thời gian tải lại!
    for prev_j in _read_jobs():
        if str(prev_j.get("source_url") or "").strip() == url and prev_j.get("video_path"):
            prev_vid = Path(str(prev_j["video_path"]))
            if prev_vid.is_file() and prev_vid.stat().st_size > 10000:
                cached_dst = job_dir / f"rival_source{prev_vid.suffix.lower() or '.mp4'}"
                shutil.copy2(prev_vid, cached_dst)
                dur = round(_probe_media_duration(cached_dst), 1)
                return {
                    "title": str(prev_j.get("title") or "Video Đối Thủ"),
                    "description": "",
                    "uploader": "",
                    "duration": dur,
                    "video_path": str(cached_dst),
                    "srt_text": str(prev_j.get("srt_text") or ""),
                }

    ytdlp = _get_bin("yt-dlp")
    out_tpl = str(job_dir / "rival_source.%(ext)s")

    meta_title = ""
    meta_desc = ""
    meta_uploader = ""
    meta_dur = 0.0

    try:
        meta_bytes = subprocess.check_output(
            [ytdlp, "--no-playlist", "--dump-single-json", "--skip-download", url],
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
            timeout=35,
        )
        meta_json = json.loads(meta_bytes.decode("utf-8", errors="ignore"))
        meta_title = str(meta_json.get("title") or "").strip()
        meta_desc = str(meta_json.get("description") or "").strip()[:2500]
        meta_uploader = str(meta_json.get("uploader") or meta_json.get("channel") or "").strip()
        meta_dur = float(meta_json.get("duration") or 0.0)
    except Exception:
        pass

    cmd = [
        ytdlp,
        "--no-playlist",
        "--no-warnings",
        "--ignore-errors",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs", "all,-live_chat",
        "--convert-subs", "srt",
        "--ffmpeg-location", str(FFMPEG_BIN_DIR),
        "-f", "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
        "--merge-output-format", "mp4",
        "-o", out_tpl,
        url,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=280)

    def _scan_dl_files():
        v_path: Optional[Path] = None
        s_txt = ""
        for f in sorted(job_dir.iterdir()):
            low = f.name.lower()
            if low.endswith((".mp4", ".mkv", ".webm", ".mov")) and v_path is None:
                v_path = f
            elif low.endswith((".srt", ".vtt")) and not s_txt:
                s_txt = f.read_text(encoding="utf-8", errors="ignore")
        return v_path, s_txt

    video_path, srt_text = _scan_dl_files()

    # Fallback cho link Facebook/Reels cần cookie trình duyệt nếu lần đầu không tải được
    if video_path is None and any(dom in url.lower() for dom in ("facebook.com", "fb.watch", "fb.com")):
        for browser in ("chrome", "edge"):
            fb_cmd = cmd[:-1] + ["--cookies-from-browser", browser, url]
            proc = subprocess.run(fb_cmd, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=280)
            video_path, srt_text = _scan_dl_files()
            if video_path is not None:
                break

    if video_path is None and not srt_text and not meta_desc:
        tail = (proc.stderr or proc.stdout or "Không tải được dữ liệu từ link này.")[-320:]
        raise HTTPException(
            status_code=500,
            detail=f"Không thể tải video từ link này (có thể link riêng tư hoặc cần tải file MP4 về máy rồi thả vào ô Tải File): {tail}",
        )

    return {
        "title": meta_title or "Video Đối Thủ",
        "description": meta_desc,
        "uploader": meta_uploader,
        "duration": round(_probe_media_duration(video_path), 1) if video_path else round(meta_dur, 1),
        "video_path": str(video_path) if video_path else "",
        "srt_text": srt_text,
    }


def _extract_json_dict(raw_text: str) -> Optional[Dict[str, Any]]:
    if not raw_text:
        return None
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(raw_text).strip(), flags=re.IGNORECASE)
    m = re.search(r"\{[\s\S]*\}", cleaned)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _call_gemini_multimodal_json(
    sys_prompt: str,
    user_payload: Dict[str, Any],
    keyframes: List[Dict[str, Any]],
    audio_mp3: Optional[Path],
) -> Optional[Dict[str, Any]]:
    gem_keys, gem_model = _collect_gemini_keys_and_model()
    if not gem_keys:
        return None

    mdl = (gem_model or "gemini-2.5-flash").replace("models/", "")
    if not mdl.lower().startswith("gemini-") or "1.5" in mdl:
        mdl = "gemini-2.5-flash"

    parts: List[Dict[str, Any]] = []
    if audio_mp3 and audio_mp3.is_file() and audio_mp3.stat().st_size < 14 * 1024 * 1024:
        b64_aud = base64.b64encode(audio_mp3.read_bytes()).decode("ascii")
        parts.append({"inline_data": {"mime_type": "audio/mp3", "data": b64_aud}})

    for kf in keyframes[:6]:
        kp = Path(str(kf.get("path") or ""))
        if kp.is_file() and kp.stat().st_size < 4 * 1024 * 1024:
            parts.append({"text": f"[Keyframe at {kf['ts_sec']}s]"})
            parts.append({
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": base64.b64encode(kp.read_bytes()).decode("ascii"),
                }
            })

    parts.append({"text": json.dumps(user_payload, ensure_ascii=False)})

    gen_cfg: Dict[str, Any] = {
        "temperature": 0.25,
        "maxOutputTokens": 8192,
        "responseMimeType": "application/json",
    }
    if "2.5" in mdl or "thinking" in mdl:
        gen_cfg["thinkingConfig"] = {"thinkingBudget": 384}

    req_body = {
        "systemInstruction": {"parts": [{"text": sys_prompt}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": gen_cfg,
    }
    payload_bytes = json.dumps(req_body, ensure_ascii=False).encode("utf-8")

    for api_key in gem_keys:
        try:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{urllib.parse.quote(mdl)}:generateContent?key={urllib.parse.quote(api_key)}"
            )
            req = urllib.request.Request(
                url,
                data=payload_bytes,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=115) as resp:
                raw_json = json.loads(resp.read().decode("utf-8", errors="ignore"))
            cand_parts = (((raw_json.get("candidates") or [{}])[0].get("content") or {}).get("parts")) or []
            out_txt = "\n".join(
                p.get("text", "")
                for p in cand_parts
                if isinstance(p, dict) and not p.get("thought") and p.get("text")
            ).strip()
            parsed = _extract_json_dict(out_txt)
            if parsed:
                return parsed
        except Exception:
            continue
    return None


def _analyze_rival_xray_1to1(
    title: str,
    duration: float,
    srt_text: str,
    description: str,
    keyframes: List[Dict[str, Any]],
    media_source_path: Optional[Path],
    job_dir: Path,
    source_lang_hint: str = "auto",
) -> Tuple[bool, Dict[str, Any]]:
    """
    Giải phẫu X-Quang 1:1 Đa Ngôn Ngữ Toàn Cầu theo ĐÚNG THỜI LƯỢNG THỰC & ĐÚNG NỘI DUNG TỪNG Ô 10 GIÂY:
      - Nghe & đọc được TẤT CẢ ngôn ngữ trên thế giới (Việt, Anh, Trung/Douyin, Nhật, Hàn, Thái, Indo, Nga, Pháp, Đức, Tây Ban Nha, Ả Rập, Hindi, Lào, Khmer...).
      - Lưu song song lời gốc (`original_text`) VÀ bản hiểu nghĩa tiếng Việt (`transcript_or_sub`) để kiểm tra dễ dàng & dịch thẳng sang bất kỳ ngôn ngữ đầu ra nào không sai lệch!
    """
    cues = _clean_srt_to_plain_lines(srt_text)
    if duration <= 1.0 and cues:
        duration = max(10.0, cues[-1]["end"])
    elif duration <= 1.0:
        duration = max(20.0, len(re.split(r"[\n\.!\?。！？]+", srt_text or title)) * 6.0)

    all_slots = _build_1to1_time_slots(duration, slot_sec=10.0)
    chunk_size = 15  # 15 ô x 10s = 150 giây mỗi lượt gọi Gemini Multimodal

    overall_meta: Optional[Dict[str, Any]] = None
    merged_beats: List[Dict[str, Any]] = []
    any_ai_ok = False
    hint_note = f"Source language hint from user: {source_lang_hint}." if source_lang_hint and source_lang_hint != "auto" else "Auto-detect ANY spoken or on-screen language in the world."

    if media_source_path and media_source_path.is_file():
        for c_idx in range(0, len(all_slots), chunk_size):
            chunk_slots = all_slots[c_idx: c_idx + chunk_size]
            c_start = chunk_slots[0]["start_sec"]
            c_end = chunk_slots[-1]["end_sec"]
            c_len = max(2.0, c_end - c_start)

            slice_mp3 = _extract_audio_slice_mp3(
                media_source_path,
                job_dir / f"aud_chunk_{c_idx:03d}.mp3",
                c_start,
                c_len,
            )
            chunk_kfs = [k for k in keyframes if (c_start - 2.0) <= float(k.get("ts_sec", 0)) <= (c_end + 2.0)][:6]

            chunk_srt_lines = [
                f"[{c['start']}s-{c['end']}s] {c['text']}"
                for c in cues
                if c["end"] > c_start and c["start"] < c_end
            ]

            need_header = (c_idx == 0)
            sys_prompt = (
                "Do NOT call any tools. Reply ONLY with valid JSON.\n"
                "You are K94 Media's Multilingual 1:1 Timecode Transcription & Visual Scene Analyst.\n"
                f"{hint_note}\n"
                f"You are given an audio slice covering [{_fmt_mmss(c_start)} to {_fmt_mmss(c_end)}] (relative audio starts at 00:00 = {_fmt_mmss(c_start)} in full video) plus keyframes.\n"
                f"You MUST transcribe and describe EVERY SINGLE ONE of the {len(chunk_slots)} 10-second slots listed in `required_time_slots` 1-to-1!\n"
                "- `original_text`: Exact spoken words or burned-in on-screen text in the video's ORIGINAL language (any language on Earth; empty string if silent).\n"
                "- `transcript_or_sub`: Faithful Vietnamese meaning/translation of what is spoken or shown in that exact 10-second window so the Vietnamese director can inspect it easily (if source is already Vietnamese, keep the exact Vietnamese words; write '[Hành động không lời]' ONLY if truly silent).\n"
                "- `visual_action`: Accurate Vietnamese description of what happens visually in that 10-second window.\n"
                "Return ONLY valid JSON matching:\n"
                "{\n"
                + (
                    '  "detected_title_vi": "Tiêu đề tiếng Việt ngắn gọn phản ánh đúng nội dung thật của video",\n'
                    '  "source_summary_vi": "Tóm tắt cốt truyện/nội dung chính xác của video bằng tiếng Việt (2-3 câu)",\n'
                    '  "is_silent_visual": false,\n'
                    '  "detected_language": "ISO language code e.g. vi | en | zh-CN | zh-TW | ja | ko | th | id | es | pt | fr | de | ru | hi | ar | tl | ms | km | lo | it | tr | silent",\n'
                    '  "detected_language_name": "Tên ngôn ngữ gốc bằng tiếng Việt (VD: Tiếng Trung (Douyin) / Tiếng Anh / Tiếng Thái / Tiếng Nga...)",\n'
                    '  "viral_dna": {\n'
                    '    "viral_score": 93,\n'
                    '    "hook_0_3s": "Phân tích câu mở đầu / hình ảnh 3 giây đầu (tiếng Việt)",\n'
                    '    "pacing_rhythm": "Nhịp độ kể chuyện & cắt cảnh",\n'
                    '    "conflict_climax": "Tình tiết kịch tính & cao trào chính",\n'
                    '    "twist_cta": "Kết thúc / thông điệp giữ chân",\n'
                    '    "recommended_style_cat": "One of: animal_viral | stickman | viral | vn_asian | cinema_scifi | horror | knowledge_news | anim_art"\n'
                    "  },\n"
                    '  "detected_roles": [{"role_id": "role_1", "name": "Tên nhân vật chính", "role_type": "Chính", "original_traits": "Mô tả ngoại hình & vai trò"}],\n'
                    '  "detected_sets": [{"set_key": "set_1", "name": "Bối cảnh chính", "original_env": "Mô tả không gian"}],\n'
                    if need_header
                    else ""
                )
                + '  "beats": [\n'
                '    {"beat_no": 1, "original_text": "Nguyên văn ngôn ngữ gốc trong 10s này", "transcript_or_sub": "Lời thoại/nghĩa tiếng Việt đầy đủ trong đúng 10s này", "visual_action": "Hành động hình ảnh trong 10s này", "shot_type": "establishing_wide | medium_action | ots_dialogue | closeup_emotion | insert_detail | low_angle_hero"}\n'
                "  ]\n"
                "}"
            )

            rel_slots = [
                {
                    "beat_no": sl["beat_no"],
                    "full_video_time": sl["time_range"],
                    "slice_audio_offset": f"{_fmt_mmss(sl['start_sec'] - c_start)} - {_fmt_mmss(sl['end_sec'] - c_start)}",
                }
                for sl in chunk_slots
            ]
            usr_payload = {
                "video_title_hint": title[:160],
                "total_video_duration_sec": duration,
                "slice_window": f"{_fmt_mmss(c_start)} - {_fmt_mmss(c_end)}",
                "required_time_slots": rel_slots,
                "existing_subtitles_in_window": "\n".join(chunk_srt_lines)[:4000],
            }

            parsed_chunk = _call_gemini_multimodal_json(sys_prompt, usr_payload, chunk_kfs, slice_mp3)
            try:
                if slice_mp3 and slice_mp3.exists():
                    slice_mp3.unlink(missing_ok=True)
            except Exception:
                pass

            if parsed_chunk:
                any_ai_ok = True
                if need_header:
                    overall_meta = parsed_chunk
                raw_b_list = parsed_chunk.get("beats") or parsed_chunk.get("original_beats") or []
                by_no = {int(b.get("beat_no", -1)): b for b in raw_b_list if isinstance(b, dict) and str(b.get("beat_no", "")).isdigit()}

                for local_i, sl in enumerate(chunk_slots):
                    b_match = by_no.get(sl["beat_no"]) or (raw_b_list[local_i] if local_i < len(raw_b_list) and isinstance(raw_b_list[local_i], dict) else {})
                    shot = str(b_match.get("shot_type") or "medium_action").strip()
                    if shot not in SHOT_TYPE_LABELS:
                        shot = "medium_action"
                    orig_t = str(b_match.get("original_text") or "").strip()
                    vi_t = str(b_match.get("transcript_or_sub") or orig_t or "").strip()
                    merged_beats.append({
                        "beat_no": sl["beat_no"],
                        "start_sec": sl["start_sec"],
                        "end_sec": sl["end_sec"],
                        "duration_sec": sl["duration_sec"],
                        "time_range": sl["time_range"],
                        "original_text": orig_t,
                        "transcript_or_sub": vi_t or "[Tiếp nối tình tiết cảnh]",
                        "visual_action": str(b_match.get("visual_action") or "").strip() or f"Diễn biến hình ảnh tại mốc {sl['time_range']}",
                        "shot_type": shot,
                    })
            else:
                for sl in chunk_slots:
                    ov_txt = " ".join(c["text"] for c in cues if c["end"] > sl["start_sec"] and c["start"] < sl["end_sec"]).strip()
                    merged_beats.append({
                        "beat_no": sl["beat_no"],
                        "start_sec": sl["start_sec"],
                        "end_sec": sl["end_sec"],
                        "duration_sec": sl["duration_sec"],
                        "time_range": sl["time_range"],
                        "original_text": ov_txt,
                        "transcript_or_sub": ov_txt or "[Hành động trực quan theo khung hình]",
                        "visual_action": f"Khung hình diễn biến tại mốc {sl['time_range']}",
                        "shot_type": "medium_action",
                    })

    # Trường hợp chỉ dán Kịch bản chữ / SRT (mọi ngôn ngữ trên thế giới)
    if not merged_beats:
        sys_txt_only = (
            "Do NOT call any tools. Reply ONLY with valid JSON.\n"
            f"Analyze the provided rival script/SRT (in ANY language in the world; {hint_note}) and map it 1:1 into sequential 10-second beats preserving 100% of the content.\n"
            "Return JSON with keys: detected_title_vi, source_summary_vi, is_silent_visual, detected_language (ISO code), detected_language_name (Vietnamese label), viral_dna (viral_score, hook_0_3s, pacing_rhythm, conflict_climax, twist_cta, recommended_style_cat), detected_roles, detected_sets, beats ([{beat_no, original_text, transcript_or_sub (in Vietnamese), visual_action, shot_type}])."
        )
        parsed_txt = _call_gemini_multimodal_json(
            sys_txt_only,
            {"title": title, "script_or_srt": (srt_text or description)[:16000], "target_slots": len(all_slots)},
            [],
            None,
        )
        if parsed_txt and isinstance(parsed_txt.get("beats"), list) and parsed_txt["beats"]:
            any_ai_ok = True
            overall_meta = parsed_txt
            raw_list = parsed_txt["beats"]
            slots_txt = _build_1to1_time_slots(len(raw_list) * 10.0, 10.0)
            duration = round(len(raw_list) * 10.0, 1)
            for idx_b, b_it in enumerate(raw_list):
                sl = slots_txt[idx_b]
                orig_t = str(b_it.get("original_text") or "").strip()
                merged_beats.append({
                    "beat_no": sl["beat_no"],
                    "start_sec": sl["start_sec"],
                    "end_sec": sl["end_sec"],
                    "duration_sec": sl["duration_sec"],
                    "time_range": sl["time_range"],
                    "original_text": orig_t,
                    "transcript_or_sub": str(b_it.get("transcript_or_sub") or orig_t).strip(),
                    "visual_action": str(b_it.get("visual_action") or "").strip(),
                    "shot_type": str(b_it.get("shot_type") or "medium_action"),
                })
        else:
            shot_cycle = ["establishing_wide", "medium_action", "closeup_emotion", "ots_dialogue", "low_angle_hero"]
            for idx_s, sl in enumerate(all_slots):
                ov_txt = " ".join(c["text"] for c in cues if c["end"] > sl["start_sec"] and c["start"] < sl["end_sec"]).strip()
                fallback_line = ov_txt or (cues[idx_s % len(cues)]["text"] if cues else f"Nội dung phân đoạn {sl['time_range']}")
                merged_beats.append({
                    "beat_no": sl["beat_no"],
                    "start_sec": sl["start_sec"],
                    "end_sec": sl["end_sec"],
                    "duration_sec": sl["duration_sec"],
                    "time_range": sl["time_range"],
                    "original_text": fallback_line,
                    "transcript_or_sub": fallback_line,
                    "visual_action": f"Diễn biến tại mốc {sl['time_range']}",
                    "shot_type": shot_cycle[idx_s % len(shot_cycle)],
                })

    meta = overall_meta or {}
    det_code = _normalize_lang_code(str(meta.get("detected_language") or (source_lang_hint if source_lang_hint != "auto" else "vi")))
    det_label = str(meta.get("detected_language_name") or (_LANG_BY_CODE.get(det_code, {}).get("label")) or det_code).strip()

    roles = meta.get("detected_roles") if isinstance(meta.get("detected_roles"), list) and meta.get("detected_roles") else [
        {"role_id": "role_1", "name": "Nhân vật chính", "role_type": "Chính", "original_traits": "Nhân vật trung tâm xuyên suốt video"}
    ]
    for idx, r in enumerate(roles, start=1):
        r["role_id"] = str(r.get("role_id") or f"role_{idx}")
        r["name"] = str(r.get("name") or f"Nhân vật #{idx}")

    sets = meta.get("detected_sets") if isinstance(meta.get("detected_sets"), list) and meta.get("detected_sets") else [
        {"set_key": "set_1", "name": "Bối cảnh chính", "original_env": "Không gian chính của câu chuyện"}
    ]
    for idx, s in enumerate(sets, start=1):
        s["set_key"] = str(s.get("set_key") or f"set_{idx}")
        s["name"] = str(s.get("name") or f"Bối cảnh #{idx}")

    dna = meta.get("viral_dna") if isinstance(meta.get("viral_dna"), dict) else {}
    final_xray = {
        "detected_title_vi": str(meta.get("detected_title_vi") or title or "Video Đối Thủ").strip(),
        "source_summary_vi": str(
            meta.get("source_summary_vi")
            or f"Đã bóc tách chuẩn 1:1 toàn bộ {len(merged_beats)} phân đoạn 10 giây (tổng thời lượng {round(duration, 1)}s = {_fmt_mmss(duration)})."
        ).strip(),
        "exact_duration_sec": round(duration, 1),
        "exact_scene_count_10s": len(merged_beats),
        "is_silent_visual": bool(meta.get("is_silent_visual", False)),
        "detected_language": det_code,
        "detected_language_label": det_label,
        "viral_dna": {
            "viral_score": int(dna.get("viral_score") or 92),
            "hook_0_3s": str(dna.get("hook_0_3s") or (merged_beats[0]["transcript_or_sub"][:160] if merged_beats else "")),
            "pacing_rhythm": str(dna.get("pacing_rhythm") or f"Khóa chuẩn 1:1: {len(merged_beats)} cảnh x 10s = {round(duration, 1)} giây ({_fmt_mmss(duration)})."),
            "conflict_climax": str(dna.get("conflict_climax") or "Cao trào phát triển bám sát mạch thời gian gốc."),
            "twist_cta": str(dna.get("twist_cta") or "Kết cảnh khớp đúng giây cuối của video gốc."),
            "recommended_style_cat": str(dna.get("recommended_style_cat") or "cinema_scifi"),
        },
        "detected_roles": roles,
        "detected_sets": sets,
        "original_beats": merged_beats,
    }
    return any_ai_ok, final_xray


def _resolve_active_char_info(char_obj: Dict[str, Any]) -> Dict[str, str]:
    base_ref = str(char_obj.get("ref") or "").strip()
    clothing = str(char_obj.get("clothing") or "").strip()
    active_wid = str(char_obj.get("active_wardrobe_id") or "").strip()
    for w in (char_obj.get("wardrobes") or []):
        if isinstance(w, dict) and str(w.get("id") or "") == active_wid:
            if str(w.get("clothing") or "").strip():
                clothing = str(w.get("clothing")).strip()
            if str(w.get("ref") or "").strip():
                base_ref = str(w.get("ref")).strip()
            break
    return {
        "id": str(char_obj.get("id") or ""),
        "name": str(char_obj.get("name") or "Diễn viên"),
        "tag": str(char_obj.get("tag") or ""),
        "clothing": clothing,
        "ref": base_ref,
    }


def _transform_rival_into_own_brand(
    xray: Dict[str, Any],
    keyframes: List[Dict[str, Any]],
    remix_mode: str,
    target_lang: str,
    scene_count: int,
    ratio: str,
    custom_universe_hint: str,
    style_tpl: Optional[Dict[str, Any]],
    role_mapping: Dict[str, str],
    set_mapping: Dict[str, str],
    custom_target_lang: str = "",
) -> Tuple[bool, Dict[str, Any]]:
    """
    Chuyển thể toàn bộ kịch bản sang Phong cách + Nhân vật + Bối cảnh riêng.
    Khi remix_mode == 'exact_1to1', khóa cứng 1:1 số phân cảnh và mốc giây [start_sec -> end_sec] của từng đoạn gốc,
    chạy theo lô 15 cảnh/lượt để hỗ trợ mượt cả video dài 40-120 cảnh (7-20 phút)!
    """
    mode_info = REMIX_MODES.get(remix_mode) or REMIX_MODES["exact_1to1"]
    orig_beats: List[Dict[str, Any]] = list(xray.get("original_beats") or [])
    exact_dur = float(xray.get("exact_duration_sec") or (len(orig_beats) * 10.0) or 30.0)

    if remix_mode == "exact_1to1" and orig_beats:
        scene_count = len(orig_beats)
    else:
        scene_count = max(2, min(120, scene_count))

    # Tạo danh sách slot mục tiêu khớp thời gian
    if remix_mode == "exact_1to1" and len(orig_beats) == scene_count:
        target_beats = orig_beats
    else:
        slots = _build_1to1_time_slots(scene_count * 10.0, 10.0)
        target_beats = []
        for idx_s, sl in enumerate(slots):
            src_b = orig_beats[min(len(orig_beats) - 1, int(idx_s * len(orig_beats) / max(1, scene_count)))] if orig_beats else {}
            target_beats.append({
                **sl,
                "transcript_or_sub": src_b.get("transcript_or_sub", ""),
                "visual_action": src_b.get("visual_action", ""),
                "shot_type": src_b.get("shot_type", "medium_action"),
            })

    all_chars = {_c.get("id"): _resolve_active_char_info(_c) for _c in _read_char_bank() if _c.get("id")}
    all_sets = {_s.get("id"): _s for _s in load_set_bank() if _s.get("id")}

    mapped_actors_desc: List[Dict[str, Any]] = []
    for r in (xray.get("detected_roles") or []):
        rid = str(r.get("role_id") or "")
        cid = str(role_mapping.get(rid) or "").strip()
        if cid and cid in all_chars:
            ac = all_chars[cid]
            mapped_actors_desc.append({
                "rival_role_id": rid,
                "rival_role_name": r.get("name"),
                "my_actor_id": cid,
                "my_actor_name": ac["name"],
                "my_actor_outfit": ac["clothing"],
            })

    mapped_sets_desc: List[Dict[str, Any]] = []
    for s in (xray.get("detected_sets") or []):
        skey = str(s.get("set_key") or "")
        sid = str(set_mapping.get(skey) or "").strip()
        if sid and sid in all_sets:
            st_obj = all_sets[sid]
            mapped_sets_desc.append({
                "rival_set_key": skey,
                "rival_set_name": s.get("name"),
                "my_set_id": sid,
                "my_set_name": st_obj.get("name"),
                "my_set_architecture": st_obj.get("architecture") or st_obj.get("architecture_lock") or "",
            })

    effective_lang = _normalize_lang_code(target_lang)
    if effective_lang == "same_as_source":
        det_c = _normalize_lang_code(str(xray.get("detected_language") or "vi"))
        effective_lang = "vi" if det_c in ("silent", "auto", "") else det_c

    if effective_lang == "custom" and custom_target_lang.strip():
        lang_desc = f"{custom_target_lang.strip()} (Natural fluent spoken storytelling in {custom_target_lang.strip()})"
        pacing_rule = "natural 8.5-9.5 seconds of spoken speech per 10s slot"
        resolved_lang_label = f"🌍 {custom_target_lang.strip()}"
    elif effective_lang in _LANG_BY_CODE and effective_lang not in ("same_as_source", "custom"):
        spec_item = _LANG_BY_CODE[effective_lang]
        lang_desc = spec_item["llm_spec"]
        pacing_rule = spec_item["pacing"]
        resolved_lang_label = spec_item["label"]
    else:
        lang_desc = f"{effective_lang} (Natural fluent spoken narration)"
        pacing_rule = "~22-28 words per 10s"
        resolved_lang_label = effective_lang

    style_summary = ""
    if style_tpl:
        style_summary = (
            f"Style Name: {style_tpl.get('name')} | Category: {style_tpl.get('category')} | "
            f"Visual Medium: {(style_tpl.get('style_lock_text') or '')[:240]}"
        )

    valid_cids = set(all_chars.keys())
    valid_sids = set(all_sets.keys())
    default_cids = [m["my_actor_id"] for m in mapped_actors_desc if m["my_actor_id"] in valid_cids]
    default_sid = mapped_sets_desc[0]["my_set_id"] if mapped_sets_desc and mapped_sets_desc[0]["my_set_id"] in valid_sids else ""

    batch_size = 15
    raw_scenes_out: List[Dict[str, Any]] = []
    header_meta: Dict[str, Any] = {}
    any_ai_used = False

    for b_idx in range(0, len(target_beats), batch_size):
        batch_beats = target_beats[b_idx: b_idx + batch_size]
        need_head = (b_idx == 0)

        sys_prompt = (
            "Do NOT call any tools. Reply ONLY with valid JSON.\n"
            "You are K94 Media's Precision Multilingual 1:1 Story & Cinematography Adapter.\n"
            f"{mode_info['prompt_rule']}\n"
            f"- OUTPUT LANGUAGE LOCK: You MUST write `new_title`, `hook_variants`, `hashtags`, and EVERY `voiceover_line` 100% in **{lang_desc}**!\n"
            f"- PACING LOCK: Craft each `voiceover_line` in {lang_desc} so it takes ~8.5-9.5 seconds to read aloud ({pacing_rule}) and faithfully conveys 100% of the content/events in that slot (using both `original_text` and `transcript_or_sub` for zero translation loss).\n"
            "- Write `s02`, `s25`, `s58`, `s810`, `end_frame` in vivid English visual camera/acting directions for Meta Muse AI 10-second video generation (zero text/subtitles/watermarks in video). If `target_film_style` is a Drone Light Show / Sky Drone Formation, stage every beat's characters, symbols, and actions as colossal 3D glowing RGB LED drone swarm formations morphing and performing high in the night sky above a riverfront skyline with shimmering water reflections and distant crowd silhouettes below.\n"
            f"- Return EXACTLY {len(batch_beats)} scenes matching `source_slots` 1-to-1 in order!\n"
            "JSON schema:\n"
            "{\n"
            + (
                f'  "new_title": "Compelling title written in {lang_desc}",\n'
                f'  "hook_variants": ["Hook 1 in {lang_desc}", "Hook 2 in {lang_desc}", "Hook 3 in {lang_desc}"],\n'
                '  "hashtags": ["#tag1", "#tag2", "#tag3", "#tag4"],\n'
                '  "creative_changes_summary_vi": "Tóm tắt 1 câu bằng tiếng Việt về chế độ chuyển thể & ngôn ngữ đầu ra",\n'
                if need_head
                else ""
            )
            + '  "scenes": [\n'
            "    {\n"
            '      "scene_no": 1,\n'
            '      "shot_type": "establishing_wide | medium_action | ots_dialogue | closeup_emotion | insert_detail | low_angle_hero",\n'
            '      "set_id": "my_set_id or empty",\n'
            '      "char_ids": ["my_actor_id"],\n'
            '      "voiceover_line": "Lời bình khớp đúng nội dung & độ dài 10s của mốc giờ này",\n'
            '      "s02": "0-2s opening framing & action",\n'
            '      "s25": "2-5s main character action matching this beat",\n'
            '      "s58": "5-8s emotional peak / camera movement",\n'
            '      "s810": "8-10s smooth settle",\n'
            '      "end_frame": "Clean stable final frame for continuity"\n'
            "    }\n"
            "  ]\n"
            "}"
        )

        usr_payload = {
            "remix_mode": remix_mode,
            "aspect_ratio": ratio,
            "creator_direction": custom_universe_hint or "Giữ sát nội dung gốc 1:1, áp phong cách hình ảnh Phim Trường",
            "target_film_style": style_summary,
            "mapped_actors": mapped_actors_desc,
            "mapped_sets": mapped_sets_desc,
            "overall_summary": xray.get("source_summary_vi"),
            "source_slots": batch_beats,
        }

        parsed_b = _call_gemini_multimodal_json(sys_prompt, usr_payload, keyframes[:3] if need_head else [], None)
        if parsed_b and isinstance(parsed_b.get("scenes"), list) and parsed_b["scenes"]:
            any_ai_used = True
            if need_head:
                header_meta = parsed_b
            got_list = parsed_b["scenes"]
            by_no = {int(s.get("scene_no", -1)): s for s in got_list if isinstance(s, dict) and str(s.get("scene_no", "")).isdigit()}
            for loc_i, src_sl in enumerate(batch_beats):
                s_item = by_no.get(src_sl["beat_no"]) or (got_list[loc_i] if loc_i < len(got_list) and isinstance(got_list[loc_i], dict) else {})
                raw_scenes_out.append({
                    **s_item,
                    "scene_no": src_sl["beat_no"],
                    "start_sec": src_sl["start_sec"],
                    "end_sec": src_sl["end_sec"],
                    "duration_sec": src_sl.get("duration_sec", round(src_sl["end_sec"] - src_sl["start_sec"], 1)),
                    "time_range": src_sl["time_range"],
                    "voiceover_line": str(s_item.get("voiceover_line") or src_sl.get("transcript_or_sub") or "").strip(),
                })
        else:
            style_name = style_tpl.get("name") if style_tpl else "Phim Trường K94"
            actor_label = mapped_actors_desc[0]["my_actor_name"] if mapped_actors_desc else "Nhân vật chính"
            for src_sl in batch_beats:
                vo_src = str(src_sl.get("transcript_or_sub") or "").replace("[Hành động không lời]", "").strip()
                act_src = str(src_sl.get("visual_action") or "").strip()
                raw_scenes_out.append({
                    "scene_no": src_sl["beat_no"],
                    "start_sec": src_sl["start_sec"],
                    "end_sec": src_sl["end_sec"],
                    "duration_sec": src_sl.get("duration_sec", 10.0),
                    "time_range": src_sl["time_range"],
                    "shot_type": src_sl.get("shot_type") or "medium_action",
                    "set_id": default_sid,
                    "char_ids": list(default_cids),
                    "voiceover_line": vo_src,
                    "s02": f"Opening {ratio} shot in {style_name}: {actor_label} ({act_src[:90]})",
                    "s25": f"{actor_label} performs exact beat action: {(act_src or vo_src)[:120]}",
                    "s58": "Expressive close-up reaction and smooth camera movement",
                    "s810": "Balanced cinematic composition settling cleanly",
                    "end_frame": f"{actor_label} and setting remain sharp for seamless continuity into next 10s beat",
                })

    # Biên dịch từng cảnh qua Bộ Khóa Phim Trường 5 Lớp
    compiled_scenes: List[Dict[str, Any]] = []
    vo_lines_acc: List[str] = []

    for idx, sc in enumerate(raw_scenes_out, start=1):
        shot = str(sc.get("shot_type") or "medium_action").strip()
        if shot not in SHOT_TYPE_LABELS:
            shot = "medium_action"
        sid = str(sc.get("set_id") or "").strip()
        if sid not in valid_sids:
            sid = default_sid
        cids = [str(x).strip() for x in (sc.get("char_ids") or []) if str(x).strip() in valid_cids]
        if not cids and default_cids:
            cids = list(default_cids)

        scene_chars = [all_chars[c] for c in cids if c in all_chars]
        scene_set = all_sets.get(sid) if sid else None

        s02 = str(sc.get("s02") or "").strip()
        s25 = str(sc.get("s25") or "").strip()
        s58 = str(sc.get("s58") or "").strip()
        s810 = str(sc.get("s810") or "").strip()
        end_f = str(sc.get("end_frame") or "").strip()
        vo_line = str(sc.get("voiceover_line") or "").strip()
        if vo_line:
            vo_lines_acc.append(vo_line)

        lock_bundle = compile_studio_locks(
            style_tpl=style_tpl,
            characters=scene_chars,
            standing_sets=[scene_set] if scene_set else None,
            media_kind="video",
            include_char_refs=True,
        )
        shot_label = SHOT_TYPE_LABELS.get(shot, "Medium tracking shot")
        cont_note = " Continuing seamlessly from the previous scene's final frame." if idx > 1 else ""
        timeline_bits = [
            f"0-2s ({shot_label}): {s02}." if s02 else f"0-2s: {shot_label} establishing the scene.",
            f"2-5s: {s25}." if s25 else "",
            f"5-8s: {s58}." if s58 else "",
            f"8-10s: {s810}." if s810 else "",
            f"End frame: {end_f}." if end_f else "",
        ]
        core_timeline = " ".join(b for b in timeline_bits if b)
        compiled_prompt = " ".join(
            part
            for part in (
                f"Create an exactly 10-second cinematic video in {ratio} aspect ratio.{cont_note}",
                lock_bundle["prefix"],
                core_timeline,
                lock_bundle["suffix"],
                "Zero text, zero subtitles, zero watermarks inside the video frame.",
            )
            if part
        )

        compiled_scenes.append({
            "id": f"sb_remix_{uuid.uuid4().hex[:6]}",
            "scene_no": idx,
            "start_sec": sc.get("start_sec", (idx - 1) * 10.0),
            "end_sec": sc.get("end_sec", idx * 10.0),
            "duration_sec": sc.get("duration_sec", 10.0),
            "time_range": sc.get("time_range") or f"{_fmt_mmss((idx - 1) * 10)} - {_fmt_mmss(idx * 10)}",
            "shot_type": shot,
            "set_id": sid,
            "char_ids": cids,
            "voiceover_line": vo_line,
            "action": vo_line or s25,
            "s02": s02,
            "s25": s25,
            "s58": s58,
            "s810": s810,
            "end_frame": end_f,
            "compiled_prompt": compiled_prompt,
            "compiled_refs": list(lock_bundle["refs"]),
        })

    total_out_dur = round(compiled_scenes[-1]["end_sec"], 1) if compiled_scenes else round(exact_dur, 1)
    full_script = "\n".join(vo_lines_acc)

    result_obj = {
        "new_title": str(header_meta.get("new_title") or xray.get("detected_title_vi") or "Phim Clone 1:1 Độc Bản K94").strip(),
        "hook_variants": [str(x).strip() for x in (header_meta.get("hook_variants") or []) if str(x).strip()][:3]
        or ([compiled_scenes[0]["voiceover_line"]] if compiled_scenes and compiled_scenes[0].get("voiceover_line") else []),
        "hashtags": [str(x).strip() for x in (header_meta.get("hashtags") or ["#K94Media", "#PhimAI", "#Shorts", "#Viral"]) if str(x).strip()][:8],
        "creative_changes_summary_vi": str(
            header_meta.get("creative_changes_summary_vi")
            or f"🎯 Đã khóa chuẩn 1:1 Thời gian & Nội dung: {len(compiled_scenes)} phân cảnh khớp đúng {total_out_dur}s ({_fmt_mmss(total_out_dur)}) của video gốc!"
        ).strip(),
        "exact_duration_sec": total_out_dur,
        "is_1to1_locked": (remix_mode == "exact_1to1"),
        "full_narration_script": full_script,
        "remix_mode": remix_mode,
        "target_lang": effective_lang,
        "target_lang_label": resolved_lang_label,
        "custom_target_lang": custom_target_lang.strip(),
        "ratio": ratio,
        "template_id": style_tpl.get("template_id") if style_tpl else "",
        "style_name": style_tpl.get("name") if style_tpl else "Mặc định",
        "post_grade_preset": style_tpl.get("post_grade_preset", "none") if style_tpl else "none",
        "default_sub_preset": style_tpl.get("default_sub_preset", "tiktok_gold") if style_tpl else "tiktok_gold",
        "scenes": compiled_scenes,
    }
    return any_ai_used, result_obj


# ==============================================================================
# BỘ THU ÂM KHÓA CHUẨN THỜI GIAN 1:1 TỪNG MỐC CẢNH (TIME-LOCKED 1:1 TTS)
# ==============================================================================

def _synthesize_time_locked_1to1_voice(
    scenes: List[Dict[str, Any]],
    voice_spec: str,
    base_speed: float,
    title_hint: str,
    gem_keys: List[str],
    gw_cfg: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Thu giọng đọc AI theo từng phân cảnh [start_sec -> end_sec] và dùng FFmpeg căn chuẩn xác từng mili-giây:
      - Nếu câu đọc dài hơn slot (VD: 11.4s trên ô 10.0s) -> tự tăng nhẹ nhịp atempo vừa khít ô 10.0s.
      - Nếu câu đọc ngắn hơn slot (VD: 7.8s trên ô 10.0s) -> tự đệm khoảng nghỉ tự nhiên (apad) đủ đúng 10.0s.
    => Đảm bảo TỔNG ĐỘ DÀI MP3 & MỐC GIÂY MỌI CÂU THOẠI KHỚP 1:1 VỚI VIDEO ĐỐI THỦ!
    """
    ffmpeg = _get_bin("ffmpeg")
    safe_slug = re.sub(r"[^0-9A-Za-zÀ-ỹ_-]+", "_", (title_hint or "Clone1to1_TTS").strip())[:40].strip("_") or "Clone1to1_TTS"
    job_tag = f"{safe_slug}_1to1_{int(time.time())}_{uuid.uuid4().hex[:5]}"
    work_dir = TTS_OUT_DIR / f"_tts1to1_{job_tag}"
    work_dir.mkdir(parents=True, exist_ok=True)
    final_mp3 = TTS_OUT_DIR / f"{job_tag}.mp3"

    def _render_one_slot(idx_and_sc: Tuple[int, Dict[str, Any]]) -> Path:
        idx, sc = idx_and_sc
        st_s = float(sc.get("start_sec", idx * 10.0))
        en_s = float(sc.get("end_sec", (idx + 1) * 10.0))
        slot_dur = max(2.0, round(en_s - st_s, 2))
        vo_txt = str(sc.get("voiceover_line") or "").replace("[Hành động không lời]", "").strip()
        fitted_mp3 = work_dir / f"slot_{idx:04d}.mp3"

        if not vo_txt:
            # Ô không có lời thoại -> xuất đúng slot_dur giây im lặng chuẩn 24kHz
            subprocess.run(
                [
                    ffmpeg, "-y",
                    "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                    "-t", f"{slot_dur:.2f}",
                    "-c:a", "libmp3lame", "-b:a", "192k",
                    str(fitted_mp3),
                ],
                capture_output=True,
                creationflags=_CREATE_NO_WINDOW,
                timeout=25,
            )
            return fitted_mp3

        raw_tts = synthesize_script_to_voice(
            text=vo_txt,
            voice_spec=voice_spec,
            speed=base_speed,
            title_hint=f"s{idx:03d}",
            gemini_keys_provider=lambda: gem_keys,
            custom_gateway_provider=lambda: gw_cfg,
        )
        raw_mp3 = Path(str(raw_tts["path"]))
        actual_dur = max(0.2, _probe_media_duration(raw_mp3))

        # Căn khít vào đúng slot_dur giây
        usable_target = max(1.2, slot_dur - 0.18)
        if actual_dur > usable_target:
            ratio_spd = min(1.55, actual_dur / usable_target)
            af_chain = f"atempo={ratio_spd:.3f},apad=whole_dur={slot_dur:.2f},atrim=0:{slot_dur:.2f}"
        else:
            af_chain = f"apad=whole_dur={slot_dur:.2f},atrim=0:{slot_dur:.2f}"

        subprocess.run(
            [
                ffmpeg, "-y",
                "-i", str(raw_mp3),
                "-af", af_chain,
                "-ar", "24000",
                "-ac", "1",
                "-c:a", "libmp3lame", "-b:a", "192k",
                str(fitted_mp3),
            ],
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=40,
        )
        try:
            raw_mp3.unlink(missing_ok=True)
        except Exception:
            pass
        return fitted_mp3

    # Nếu dùng Gemini TTS thì chạy tối đa 2 luồng để tránh chạm RPM, Edge TTS chạy 5 luồng siêu tốc
    workers = 2 if voice_spec.startswith("gemini:") else 5
    indexed_scenes = list(enumerate(scenes))
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            slot_files = list(pool.map(_render_one_slot, indexed_scenes))

        concat_txt = work_dir / "concat.txt"
        lines = [
            f"file '{str(sf.resolve()).replace(chr(39), chr(39)+chr(92)+chr(39)+chr(39))}'"
            for sf in slot_files
            if sf.is_file()
        ]
        concat_txt.write_text("\n".join(lines), encoding="utf-8")
        subprocess.run(
            [
                ffmpeg, "-y",
                "-f", "concat", "-safe", "0",
                "-i", str(concat_txt),
                "-c:a", "libmp3lame", "-b:a", "192k",
                str(final_mp3),
            ],
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=180,
            check=True,
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)

    final_dur = round(_probe_media_duration(final_mp3), 1)
    return {
        "ok": True,
        "path": str(final_mp3.resolve()),
        "filename": final_mp3.name,
        "duration": final_dur,
        "slots_count": len(scenes),
        "time_locked_1to1": True,
    }


def _build_1to1_srt_string(scenes: List[Dict[str, Any]]) -> str:
    def _sec_to_srt(val: float) -> str:
        ms_total = max(0, int(round(val * 1000)))
        h = ms_total // 3600000
        m = (ms_total % 3600000) // 60000
        s = (ms_total % 60000) // 1000
        ms = ms_total % 1000
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    blocks: List[str] = []
    for idx, sc in enumerate(scenes, start=1):
        vo = str(sc.get("voiceover_line") or "").replace("[Hành động không lời]", "").strip()
        if not vo:
            continue
        st_s = float(sc.get("start_sec", (idx - 1) * 10.0))
        en_s = float(sc.get("end_sec", idx * 10.0))
        blocks.append(f"{len(blocks) + 1}\n{_sec_to_srt(st_s)} --> {_sec_to_srt(en_s)}\n{vo}")
    return "\n\n".join(blocks)


# ==============================================================================
# ĐĂNG KÝ FASTAPI ROUTES
# ==============================================================================

def register_rival_remix_routes(app: FastAPI) -> None:
    if getattr(app.state, "hhd_rival_remix_registered", False):
        return

    @app.get("/api/hhd/rival-remix/jobs")
    async def api_list_remix_jobs():
        return {"ok": True, "modes": REMIX_MODES, "languages": OUTPUT_LANGUAGE_CATALOG, "jobs": _read_jobs()}

    @app.delete("/api/hhd/rival-remix/jobs/{job_id}")
    async def api_delete_remix_job(job_id: str):
        jobs = _read_jobs()
        target = next((j for j in jobs if str(j.get("job_id") or "") == job_id), None)
        kept = [j for j in jobs if str(j.get("job_id") or "") != job_id]
        _write_jobs(kept)
        if target and target.get("job_dir"):
            try:
                jd = Path(str(target["job_dir"])).resolve()
                if REMIX_WORK_ROOT.resolve() in jd.parents and jd.is_dir():
                    shutil.rmtree(jd, ignore_errors=True)
            except Exception:
                pass
        return {"ok": True, "jobs": kept}

    @app.get("/api/hhd/rival-remix/media/{job_id}/{filename}")
    async def api_serve_remix_keyframe(job_id: str, filename: str):
        safe_job = re.sub(r"[^a-zA-Z0-9_-]", "", job_id)
        safe_name = os.path.basename(filename)
        cand = (REMIX_WORK_ROOT / f"remix_{safe_job}" / "keyframes" / safe_name).resolve()
        if not cand.is_file() or REMIX_WORK_ROOT.resolve() not in cand.parents:
            raise HTTPException(status_code=404, detail="Không tìm thấy ảnh Keyframe.")
        return FileResponse(str(cand))

    @app.post("/api/hhd/rival-remix/upload-media")
    async def api_upload_rival_media(file: UploadFile = File(...)):
        ext = Path(file.filename or "rival.mp4").suffix.lower()
        if ext not in (".mp4", ".mov", ".mkv", ".webm", ".mp3", ".wav", ".m4a", ".srt", ".vtt", ".txt"):
            raise HTTPException(status_code=400, detail="Hỗ trợ tệp .mp4, .mov, .mkv, .webm, .mp3, .wav, .m4a, .srt, .txt")
        up_dir = REMIX_WORK_ROOT / "_uploads"
        up_dir.mkdir(parents=True, exist_ok=True)
        dest = up_dir / f"up_{int(time.time())}_{uuid.uuid4().hex[:6]}{ext}"
        total = 0
        with open(dest, "wb") as fh:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > 1536 * 1024 * 1024:
                    fh.close()
                    dest.unlink(missing_ok=True)
                    raise HTTPException(status_code=413, detail="Tệp vượt quá giới hạn 1.5GB.")
                fh.write(chunk)
        return {
            "ok": True,
            "path": str(dest.resolve()),
            "filename": file.filename or dest.name,
            "ext": ext,
        }

    @app.post("/api/hhd/rival-remix/analyze")
    async def api_analyze_rival_source(request: Request):
        body = await request.json()
        source_type = str(body.get("source_type") or "url").strip().lower()
        if source_type == "text":
            source_type = "script"
        if source_type not in ("url", "file", "script"):
            raise HTTPException(status_code=400, detail=f"source_type không hợp lệ: {source_type}")
        url = str(body.get("url") or "").strip()
        uploaded_path = str(body.get("uploaded_path") or "").strip()
        raw_script = str(body.get("raw_script") or body.get("script_text") or "").strip()
        body["source_type"] = source_type
        body["raw_script"] = raw_script
        custom_title = str(body.get("title") or "").strip()

        job_id = f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
        job_dir = REMIX_WORK_ROOT / f"remix_{job_id}"
        job_dir.mkdir(parents=True, exist_ok=True)

        video_path: Optional[Path] = None
        media_for_audio: Optional[Path] = None
        srt_text = raw_script
        meta_title = custom_title or "Phân tích đối thủ"
        meta_desc = ""
        duration = 0.0

        if source_type == "url":
            if not url:
                raise HTTPException(status_code=400, detail="Vui lòng dán link video đối thủ (TikTok, Douyin, YouTube, Reels...).")
            clean_url = _validate_public_url(url)
            dl_info = await asyncio.to_thread(_download_rival_url, clean_url, job_dir)
            url = clean_url
            meta_title = custom_title or dl_info["title"]
            meta_desc = dl_info["description"]
            duration = dl_info["duration"]
            if dl_info["srt_text"]:
                srt_text = dl_info["srt_text"] + ("\n" + raw_script if raw_script else "")
            if dl_info["video_path"]:
                video_path = Path(dl_info["video_path"])
                media_for_audio = video_path

        elif source_type == "file":
            if not uploaded_path:
                raise HTTPException(status_code=400, detail="Vui lòng chọn tệp Video (.mp4) hoặc Audio (.mp3) của đối thủ từ máy tính.")
            up_file = Path(uploaded_path).resolve()
            if not up_file.is_file() or OUTPUTS_DIR.resolve() not in up_file.parents:
                raise HTTPException(status_code=400, detail="Tệp tải lên không hợp lệ hoặc không tồn tại.")
            meta_title = custom_title or up_file.stem
            if up_file.suffix.lower() in (".srt", ".vtt", ".txt"):
                srt_text = up_file.read_text(encoding="utf-8", errors="ignore")
            elif up_file.suffix.lower() in (".mp3", ".wav", ".m4a"):
                duration = await asyncio.to_thread(_probe_media_duration, up_file)
                media_for_audio = up_file
            else:
                local_vid = job_dir / f"rival_local{up_file.suffix.lower()}"
                shutil.copy2(up_file, local_vid)
                video_path = local_vid
                media_for_audio = local_vid
                duration = await asyncio.to_thread(_probe_media_duration, video_path)

        else:
            if not raw_script:
                raise HTTPException(status_code=400, detail="Vui lòng dán nội dung kịch bản chữ, lời thoại hoặc phụ đề của đối thủ.")

        keyframes: List[Dict[str, Any]] = []
        if video_path and video_path.is_file():
            keyframes = await asyncio.to_thread(_extract_scene_keyframes, video_path, job_dir, job_id, 18)

        ai_used, xray = await asyncio.to_thread(
            _analyze_rival_xray_1to1,
            meta_title,
            duration,
            srt_text,
            meta_desc,
            keyframes,
            media_for_audio,
            job_dir,
            str(body.get("source_lang_hint") or "auto").strip(),
        )

        final_dur = float(xray.get("exact_duration_sec") or duration)
        public_kfs = [
            {"index": k["index"], "filename": k["filename"], "ts_sec": k["ts_sec"], "url": k["url"]}
            for k in keyframes
        ]

        job_record = {
            "job_id": job_id,
            "created_at": time.strftime("%d/%m/%Y %H:%M"),
            "source_type": source_type,
            "source_url": url,
            "title": xray.get("detected_title_vi") or meta_title,
            "duration": final_dur,
            "job_dir": str(job_dir),
            "video_path": str(video_path) if video_path else "",
            "srt_text": srt_text[:25000],
            "keyframes": public_kfs,
            "ai_used": ai_used,
            "xray": xray,
            "remix_result": None,
        }
        _upsert_job(job_record)
        return {"ok": True, "job": job_record}

    @app.post("/api/hhd/rival-remix/spawn-actor-from-role")
    async def api_spawn_actor_from_role(request: Request):
        body = await request.json()
        role_name = str(body.get("name") or "Diễn viên mới").strip()[:60]
        clothing_desc = str(body.get("clothing") or "Original distinctive signature outfit, clean cinematic design").strip()[:400]
        tag_slug = re.sub(r"[^A-Z0-9_]", "", role_name.upper().replace(" ", "_"))[:14] or f"ACTOR_{uuid.uuid4().hex[:4].upper()}"

        new_char = {
            "id": f"char_{uuid.uuid4().hex[:8]}",
            "name": role_name,
            "tag": f"@{tag_slug}",
            "clothing": clothing_desc,
            "ref": "",
            "active_wardrobe_id": "w_default",
            "wardrobes": [{"id": "w_default", "label": "Trang phục gốc", "clothing": clothing_desc, "ref": ""}],
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        chars = _read_char_bank()
        chars.insert(0, new_char)
        _write_char_bank(chars)
        return {"ok": True, "character": new_char, "characters": chars}

    @app.post("/api/hhd/rival-remix/transform")
    async def api_transform_rival(request: Request):
        body = await request.json()
        job_id = str(body.get("job_id") or "").strip()
        job = _get_job(job_id) if job_id else None
        xray = body.get("xray") if isinstance(body.get("xray"), dict) else (job.get("xray") if job else None)
        if not xray:
            raise HTTPException(status_code=400, detail="Vui lòng bấm Bước 1 (Giải Phẫu X-Quang Đối Thủ) trước khi Chuyển Kiếp.")

        remix_mode = str(body.get("remix_mode") or "exact_1to1").strip()
        if remix_mode not in REMIX_MODES:
            remix_mode = "exact_1to1"
        target_lang = str(body.get("target_lang") or "vi").strip()
        custom_target_lang = str(body.get("custom_target_lang") or "").strip()
        orig_len = len(xray.get("original_beats") or []) or 5
        scene_count = orig_len if remix_mode == "exact_1to1" else max(2, min(120, int(body.get("scene_count") or orig_len)))
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"
        custom_universe_hint = str(body.get("custom_universe_hint") or "").strip()
        template_id = str(body.get("template_id") or "").strip()
        role_mapping = body.get("role_mapping") if isinstance(body.get("role_mapping"), dict) else {}
        set_mapping = body.get("set_mapping") if isinstance(body.get("set_mapping"), dict) else {}

        style_tpl: Optional[Dict[str, Any]] = None
        if template_id:
            all_styles = load_enriched_style_templates()
            style_tpl = next((t for t in all_styles if t.get("template_id") == template_id), None)

        kf_with_paths: List[Dict[str, Any]] = []
        if job and job.get("job_dir"):
            jdir = Path(str(job["job_dir"])) / "keyframes"
            for k in (job.get("keyframes") or []):
                fp = jdir / os.path.basename(str(k.get("filename") or ""))
                if fp.is_file():
                    kf_with_paths.append({**k, "path": str(fp)})

        ai_used, remix_res = await asyncio.to_thread(
            _transform_rival_into_own_brand,
            xray,
            kf_with_paths,
            remix_mode,
            target_lang,
            scene_count,
            ratio,
            custom_universe_hint,
            style_tpl,
            role_mapping,
            set_mapping,
            custom_target_lang,
        )

        if job:
            job["remix_result"] = remix_res
            job["updated_at"] = time.strftime("%d/%m/%Y %H:%M")
            _upsert_job(job)

        return {"ok": True, "ai_used": ai_used, "remix_result": remix_res}

    @app.post("/api/hhd/rival-remix/preview-1to1-voice")
    async def api_preview_1to1_voice(request: Request):
        """Thu thử file Voice TTS mới có khóa chuẩn thời lượng 1:1 theo đúng mốc giây từng cảnh."""
        import hhd_extensions
        import hhd_pro_upgrades

        body = await request.json()
        scenes = body.get("scenes") if isinstance(body.get("scenes"), list) else []
        narration_text = str(body.get("narration_text") or "").strip()
        voice_spec = str(body.get("voice") or "edge:vi-VN-HoaiMyNeural").strip()
        voice_speed = max(0.75, min(1.45, float(body.get("speed") or 1.0)))
        title = str(body.get("title") or "Voice_1to1_K94").strip()
        lock_1to1 = bool(body.get("lock_duration_1to1", True))

        def _work():
            gem_keys, _ = _collect_gemini_keys_and_model()
            adv = hhd_pro_upgrades.load_adv_config()
            gw_cfg = {
                "base_url": adv.get("custom_base_url") or "",
                "api_keys": adv.get("custom_api_keys") or [],
            }
            if lock_1to1 and scenes:
                return _synthesize_time_locked_1to1_voice(scenes, voice_spec, voice_speed, title, gem_keys, gw_cfg)
            return synthesize_script_to_voice(
                text=narration_text,
                voice_spec=voice_spec,
                speed=voice_speed,
                title_hint=title,
                gemini_keys_provider=lambda: gem_keys,
                custom_gateway_provider=lambda: gw_cfg,
            )

        res = await asyncio.to_thread(_work)
        with hhd_extensions._granted_media_lock:
            hhd_extensions._granted_media_files.add(Path(str(res["path"])).resolve())
        return res

    @app.post("/api/hhd/rival-remix/reproduce-mp4")
    async def api_reproduce_mp4_pipeline(request: Request):
        import httpx
        import hhd_extensions
        import hhd_pro_upgrades

        body = await request.json()
        pipeline_target = str(body.get("pipeline_target") or "voiceslide_hybrid").strip().lower()
        title = str(body.get("title") or "Rival_Remix_1to1").strip()
        narration_text = str(body.get("narration_text") or "").strip()
        voice_spec = str(body.get("voice") or "edge:vi-VN-HoaiMyNeural").strip()
        voice_speed = max(0.75, min(1.45, float(body.get("speed") or 1.0)))
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"
        template_id = str(body.get("template_id") or "").strip()
        char_ids = [str(x) for x in (body.get("char_ids") or []) if x]
        set_ids = [str(x) for x in (body.get("set_ids") or []) if x]
        scenes = body.get("scenes") if isinstance(body.get("scenes"), list) else []
        voice_enabled = bool(body.get("voice_enabled", True))
        burn_subtitles = bool(body.get("burn_subtitles", True))
        lock_duration_1to1 = bool(body.get("lock_duration_1to1", True))

        sub_preset_key = "tiktok_gold"
        if template_id:
            for t in load_enriched_style_templates():
                if t.get("template_id") == template_id and t.get("default_sub_preset") in SUBTITLE_PRESETS:
                    sub_preset_key = str(t["default_sub_preset"])
                    break
        sub_style_override = dict(SUBTITLE_PRESETS.get(sub_preset_key) or SUBTITLE_PRESETS["tiktok_gold"])
        out_lang_code = _normalize_lang_code(str(body.get("target_lang") or "vi"))
        safe_sub_font = (_LANG_BY_CODE.get(out_lang_code) or {}).get("sub_font", "")
        if safe_sub_font:
            sub_style_override["font_family"] = safe_sub_font

        if pipeline_target == "automovie":
            story_lines = []
            for idx, sc in enumerate(scenes, start=1):
                if isinstance(sc, dict):
                    act = str(sc.get("s25") or sc.get("voiceover_line") or sc.get("action") or "").strip()
                    if act:
                        story_lines.append(f"Scene {idx}: {act}")
            idea_payload = "\n".join(story_lines) or narration_text
            if not idea_payload:
                raise HTTPException(status_code=400, detail="Chưa có kịch bản phân cảnh để chạy Auto-Movie.")

            am_req = {
                "title": title,
                "idea": idea_payload,
                "scene_count": max(2, min(60, len(scenes) or 5)),
                "ratio": ratio,
                "template_id": template_id,
                "character_mode": "bank" if char_ids else "none",
                "selected_char_ids": char_ids,
                "selected_set_ids": set_ids,
            }
            transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 5273))
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
                resp = await client.post("/api/hhd/automovie", json=am_req, timeout=30.0)
                if resp.status_code >= 400:
                    raise HTTPException(status_code=resp.status_code, detail=resp.text)
                am_data = resp.json()
            return {
                "ok": True,
                "target_view": "automovie",
                "voice_generated": False,
                "project": am_data.get("project"),
                "message": f"🎬 Đã kích hoạt Auto-Movie ({len(scenes)} cảnh x 10s = {len(scenes)*10}s) cho '{title}'!",
            }

        if not narration_text and scenes:
            narration_text = "\n".join(str(s.get("voiceover_line") or "").strip() for s in scenes if isinstance(s, dict)).strip()
        if voice_enabled and not narration_text:
            raise HTTPException(status_code=400, detail="Kịch bản chưa có lời bình đọc Voice TTS! Hãy nhập lời bình hoặc chọn 'Auto-Movie Không Lời'.")

        def _gen_tts():
            gem_keys, _ = _collect_gemini_keys_and_model()
            adv = hhd_pro_upgrades.load_adv_config()
            gw_cfg = {
                "base_url": adv.get("custom_base_url") or "",
                "api_keys": adv.get("custom_api_keys") or [],
            }
            if lock_duration_1to1 and scenes:
                return _synthesize_time_locked_1to1_voice(scenes, voice_spec, voice_speed, title, gem_keys, gw_cfg)
            return synthesize_script_to_voice(
                text=narration_text,
                voice_spec=voice_spec,
                speed=voice_speed,
                title_hint=title,
                gemini_keys_provider=lambda: gem_keys,
                custom_gateway_provider=lambda: gw_cfg,
            )

        if voice_enabled:
            try:
                tts_res = await asyncio.to_thread(_gen_tts)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Không thể tạo giọng đọc AI mới: {exc}") from exc
        else:
            try:
                tts_res = await asyncio.to_thread(_create_silent_voice_track, scenes, title)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc

        voice_file = Path(str(tts_res["path"])).resolve()
        with hhd_extensions._granted_media_lock:
            hhd_extensions._granted_media_files.add(voice_file)

        pmode_map = {
            "voiceslide_slide": "slide",
            "voiceslide_hybrid": "hybrid",
            "voiceslide_video": "full_video",
        }
        prod_mode = pmode_map.get(pipeline_target, "hybrid")

        # Truyền chuỗi SRT khóa mốc giây 1:1 vào script_text để Xưởng Voice-Slide chia slide/clip khớp đúng từng giây!
        srt_1to1 = _build_1to1_srt_string(scenes) if (lock_duration_1to1 and scenes) else narration_text

        vs_req = {
            "title": title,
            "voice_path": str(voice_file),
            "production_mode": prod_mode,
            "video_workflow": "frame_chain" if prod_mode == "full_video" else "direct_t2v",
            "video_clip_dur": 10,
            "hybrid_hook_sec": 20.0,
            "sec_per_slide": 10.0 if lock_duration_1to1 else 0.0,
            "gen_mode": "grid_2x2",
            "ratio": ratio,
            "template_id": template_id,
            "selected_char_ids": char_ids,
            "selected_set_ids": set_ids,
            "script_text": srt_1to1 or narration_text,
            "burn_subtitles": burn_subtitles,
            "subtitle_style": sub_style_override,
            "auto_render_on_images_done": True,
            "auto_run": True,
        }

        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 5273))
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            resp = await client.post("/api/hhd/voice-slide/create", json=vs_req, timeout=45.0)
            if resp.status_code >= 400:
                raise HTTPException(status_code=resp.status_code, detail=resp.text)
            vs_data = resp.json()

        return {
            "ok": True,
            "target_view": "voice-slide",
            "voice_generated": voice_enabled,
            "voice_duration": tts_res.get("duration", 0),
            "voice_path": str(voice_file),
            "sub_preset": sub_preset_key,
            "project": vs_data.get("project"),
            "message": (
                f"🎯 Đã khóa Voice 1:1 chuẩn {tts_res.get('duration')}s & kích hoạt dựng MP4 cho '{title}'!"
                if voice_enabled
                else f"🎬 Đã kích hoạt dựng MP4 không Voice cho '{title}'!"
            ),
        }

    # ==========================================================================
    # SIÊU DÂY CHUYỀN 1-CLICK AUTO-PRODUCE (GIẢI PHẪU -> VẼ NHÂN VẬT & BỐI CẢNH -> DỰNG MP4)
    # ==========================================================================

    def _read_autopilots() -> List[Dict[str, Any]]:
        with _autopilot_lock:
            if not AUTOPILOT_JOBS_FILE.is_file():
                return []
            try:
                raw = json.loads(AUTOPILOT_JOBS_FILE.read_text(encoding="utf-8"))
                return raw if isinstance(raw, list) else []
            except Exception:
                return []

    def _write_autopilots(items: List[Dict[str, Any]]) -> None:
        with _autopilot_lock:
            AUTOPILOT_JOBS_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = AUTOPILOT_JOBS_FILE.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(items[:25], ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, AUTOPILOT_JOBS_FILE)

    def _patch_autopilot(ap_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with _autopilot_lock:
            items = _read_autopilots()
            updated = None
            for idx, it in enumerate(items):
                if str(it.get("ap_id") or "") == ap_id:
                    it.update(patch)
                    it["updated_at"] = time.strftime("%H:%M:%S %d/%m/%Y")
                    items[idx] = it
                    updated = dict(it)
                    break
            if updated is not None:
                _write_autopilots(items)
            return updated

    def _write_set_bank(sets_list: List[Dict[str, Any]]) -> None:
        SET_BANK_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = SET_BANK_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(sets_list, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, SET_BANK_FILE)

    def _design_cast_and_sets_for_style(
        xray: Dict[str, Any],
        style_tpl: Optional[Dict[str, Any]],
        universe_hint: str,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Dùng AI thiết kế hồ sơ Diễn viên (tối đa 2) & Trường quay cố định (tối đa 2) khớp 100% với Phong cách 74 Style đã chọn."""
        roles_in = (xray.get("detected_roles") or [])[:2]
        sets_in = (xray.get("detected_sets") or [])[:2]
        if not roles_in:
            roles_in = [{"role_id": "role_1", "name": "Nhân vật chính", "original_traits": "Main protagonist"}]
        if not sets_in:
            sets_in = [{"set_key": "set_1", "name": "Bối cảnh chính", "original_env": "Main recurring setting"}]

        style_name = style_tpl.get("name") if style_tpl else "Điện ảnh K94"
        style_lock = (style_tpl.get("style_lock_text") or "")[:300] if style_tpl else ""
        char_rule = (style_tpl.get("char_lock_text") or "")[:200] if style_tpl else ""

        sys_p = (
            "Do NOT call any tools. Reply ONLY with valid JSON.\n"
            "You are K94 Media's Art & Casting Director.\n"
            "Redesign the rival video's character roles and recurring locations into 100% ORIGINAL, copyright-safe Character Casting Profiles and Empty Standing Set Architectural Plates that strictly fit the chosen `target_film_style`!\n"
            "CRITICAL: If `target_film_style` is an animal world (e.g. Cat/Dog/Tiger), stickman world, Drone Light Show (colossal 3D glowing RGB LED drone point-cloud sculptures hovering in the night sky above a dark riverfront skyline), Pixar 3D, Anime, or Wuxia, redesign every character's species/anatomy/medium, facial traits, and standing set environment to match that exact world!\n"
            "Return JSON:\n"
            "{\n"
            '  "characters": [{"role_id": "role_1", "name_vi": "Tên nhân vật mới ngắn gọn tiếng Việt", "outfit_en": "Detailed English physical appearance, species/age, hair, facial traits, and signature outfit (40-70 words)"}],\n'
            '  "sets": [{"set_key": "set_1", "name_vi": "Tên bối cảnh mới ngắn gọn tiếng Việt", "architecture_en": "Detailed English empty environment architecture, props, layout, and lighting — NO PEOPLE IN FRAME (40-70 words)"}]\n'
            "}"
        )
        usr_p = {
            "target_film_style": f"{style_name} — {style_lock} — {char_rule}",
            "creator_universe_hint": universe_hint,
            "rival_roles": roles_in,
            "rival_sets": sets_in,
            "story_summary": xray.get("source_summary_vi"),
        }
        parsed = _call_gemini_multimodal_json(sys_p, usr_p, [], None)

        out_chars: List[Dict[str, Any]] = []
        raw_c = (parsed.get("characters") if isinstance(parsed, dict) else None) or []
        for idx, r in enumerate(roles_in):
            m_c = next((x for x in raw_c if isinstance(x, dict) and x.get("role_id") == r["role_id"]), None)
            if not m_c and idx < len(raw_c) and isinstance(raw_c[idx], dict):
                m_c = raw_c[idx]
            nm = str((m_c or {}).get("name_vi") or f"{r.get('name', 'Diễn viên')} ({style_name[:14]})").strip()
            outfit = str(
                (m_c or {}).get("outfit_en")
                or f"Original lead character adapted to {style_name}, distinctive expressive features and signature outfit ({r.get('original_traits', '')})"
            ).strip()
            out_chars.append({"role_id": r["role_id"], "name": nm, "clothing": outfit})

        out_sets: List[Dict[str, Any]] = []
        raw_s = (parsed.get("sets") if isinstance(parsed, dict) else None) or []
        for idx, s in enumerate(sets_in):
            m_s = next((x for x in raw_s if isinstance(x, dict) and x.get("set_key") == s["set_key"]), None)
            if not m_s and idx < len(raw_s) and isinstance(raw_s[idx], dict):
                m_s = raw_s[idx]
            nm = str((m_s or {}).get("name_vi") or f"{s.get('name', 'Trường quay')} ({style_name[:14]})").strip()
            arch = str(
                (m_s or {}).get("architecture_en")
                or f"Original recurring standing set in {style_name}, detailed spatial architecture and atmospheric lighting ({s.get('original_env', '')}), empty set with no people"
            ).strip()
            out_sets.append({"set_key": s["set_key"], "name": nm, "architecture": arch})

        return out_chars, out_sets

    def _assemble_autopilot_master_mp4(
        clip_paths: List[Path],
        voice_mp3: Optional[Path],
        scenes: List[Dict[str, Any]],
        style_tpl: Optional[Dict[str, Any]],
        ratio: str,
        burn_subs: bool,
        sub_style: Dict[str, Any],
        title: str,
        work_dir: Path,
    ) -> Path:
        """Chuẩn hóa từng clip video 10s, ghép nối liền mạch, lồng Voice 1:1, áp Màu Phim FFmpeg LUT + đốt Phụ đề Karaoke ra MP4 cuối."""
        ffmpeg = _get_bin("ffmpeg")
        res_w, res_h = (1080, 1920) if ratio == "9:16" else (1920, 1080)
        norm_dir = work_dir / "_norm_clips"
        norm_dir.mkdir(parents=True, exist_ok=True)

        norm_files: List[Path] = []
        for idx, cp in enumerate(clip_paths):
            nf = norm_dir / f"norm_{idx:04d}.mp4"
            vf_scale = f"scale={res_w}:{res_h}:force_original_aspect_ratio=increase,crop={res_w}:{res_h},setsar=1,fps=30"
            subprocess.run(
                [
                    ffmpeg, "-y",
                    "-i", str(cp),
                    "-vf", vf_scale,
                    "-an",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
                    str(nf),
                ],
                capture_output=True,
                creationflags=_CREATE_NO_WINDOW,
                timeout=120,
                check=True,
            )
            norm_files.append(nf)

        concat_txt = norm_dir / "concat.txt"
        concat_txt.write_text(
            "\n".join(f"file '{str(p.resolve()).replace(chr(39), chr(39)+chr(92)+chr(39)+chr(39))}'" for p in norm_files),
            encoding="utf-8",
        )

        vf_filters: List[str] = []
        lut_f = (build_ffmpeg_studio_grade_filter(style_tpl, ratio=ratio) or "").strip(" ,")
        if lut_f:
            vf_filters.append(lut_f)

        if burn_subs and scenes:
            ass_file = norm_dir / "subs_1to1.ass"
            ensure_cache_fonts_dir(norm_dir)
            slides_for_ass = [
                {
                    "start": float(sc.get("start_sec", i * 10.0)),
                    "end": float(sc.get("end_sec", (i + 1) * 10.0)),
                    "subtitle": str(sc.get("voiceover_line") or "").replace("[Hành động không lời]", "").strip(),
                }
                for i, sc in enumerate(scenes)
            ]
            if write_ass_subtitles(
                slides=slides_for_ass,
                ass_path=ass_file,
                ratio=ratio,
                subtitle_style=sub_style,
                project_title=title,
            ):
                vf_filters.append("ass=filename='subs_1to1.ass':fontsdir='fonts'")

        safe_slug = re.sub(r"[^0-9A-Za-zÀ-ỹ_-]+", "_", title)[:42].strip("_") or "Phim_1Click_K94"
        out_folder = VIDEOS_OUT_DIR / f"1Click_{safe_slug}_{int(time.time()) % 100000}"
        out_folder.mkdir(parents=True, exist_ok=True)
        final_mp4 = out_folder / f"{safe_slug}_FULL_1CLICK.mp4"

        cmd = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt.resolve())]
        if voice_mp3 and voice_mp3.is_file():
            cmd.extend(["-i", str(voice_mp3.resolve())])
        if vf_filters:
            cmd.extend(["-vf", ",".join(vf_filters)])
        cmd.extend(["-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p"])
        if voice_mp3 and voice_mp3.is_file():
            cmd.extend(["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "192k", "-shortest"])
        cmd.extend(["-movflags", "+faststart", str(final_mp4.resolve())])

        subprocess.run(
            cmd,
            cwd=str(norm_dir.resolve()),
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=600,
            check=True,
        )
        shutil.rmtree(norm_dir, ignore_errors=True)
        return final_mp4

    def _run_1click_autopilot_bg(ap_id: str, params: Dict[str, Any]) -> None:
        from backend import database, muse_worker, server
        import hhd_extensions
        import hhd_pro_upgrades

        cancel_ev = _autopilot_cancel_flags.get(ap_id)

        def _check_cancelled() -> bool:
            return bool(cancel_ev and cancel_ev.is_set())

        try:
            source_type = str(params.get("source_type") or "url").strip().lower()
            url = str(params.get("url") or "").strip()
            uploaded_path = str(params.get("uploaded_path") or "").strip()
            raw_script = str(params.get("raw_script") or "").strip()
            source_lang_hint = str(params.get("source_lang_hint") or "auto").strip()
            target_lang = str(params.get("target_lang") or "vi").strip()
            custom_target_lang = str(params.get("custom_target_lang") or "").strip()
            template_id = str(params.get("template_id") or "").strip()
            remix_mode = str(params.get("remix_mode") or "exact_1to1").strip()
            universe_hint = str(params.get("custom_universe_hint") or "").strip()
            ratio = params.get("ratio") if params.get("ratio") in ("9:16", "16:9") else "9:16"
            voice_spec = str(params.get("voice") or "edge:vi-VN-HoaiMyNeural").strip()
            voice_speed = max(0.75, min(1.45, float(params.get("speed") or 1.0)))
            prod_engine = str(params.get("prod_engine") or "full_muse_1to1").strip().lower()
            voice_enabled = bool(params.get("voice_enabled", True))
            voice_mode = str(params.get("voice_mode") or ("tts" if voice_enabled else "mute")).strip().lower()
            if voice_mode not in ("original", "tts", "mute"):
                voice_mode = "tts" if voice_enabled else "mute"
            burn_subs = bool(params.get("burn_subtitles", True))

            all_styles = load_enriched_style_templates()
            style_tpl = next((t for t in all_styles if t.get("template_id") == template_id), None)
            if not style_tpl and all_styles:
                style_tpl = all_styles[0]
                template_id = style_tpl["template_id"]

            # ------------------------------------------------------------------
            # CHẶNG 1 (5% -> 22%): TỰ TẢI & GIẢI PHẪU X-QUANG ĐA NGÔN NGỮ 1:1
            # ------------------------------------------------------------------
            _patch_autopilot(ap_id, {
                "stage": 1,
                "progress_pct": 6.0,
                "step_label": "🔬 Chặng 1/5: Đang tải nguồn đối thủ, cắt Keyframe FFmpeg & quét X-Quang 1:1 bằng Gemini Multimodal...",
            })
            job_id = f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
            job_dir = REMIX_WORK_ROOT / f"remix_{job_id}"
            job_dir.mkdir(parents=True, exist_ok=True)

            video_path: Optional[Path] = None
            media_for_audio: Optional[Path] = None
            srt_text = raw_script
            meta_title = "AutoClone_1Click"
            meta_desc = ""
            duration = 0.0

            if source_type == "url":
                clean_url = _validate_public_url(url)
                dl_info = _download_rival_url(clean_url, job_dir)
                url = clean_url
                meta_title = dl_info["title"]
                meta_desc = dl_info["description"]
                duration = dl_info["duration"]
                if dl_info["srt_text"]:
                    srt_text = dl_info["srt_text"] + ("\n" + raw_script if raw_script else "")
                if dl_info["video_path"]:
                    video_path = Path(dl_info["video_path"])
                    media_for_audio = video_path
            elif source_type == "file":
                up_file = Path(uploaded_path).resolve()
                meta_title = up_file.stem
                if up_file.suffix.lower() in (".srt", ".vtt", ".txt"):
                    srt_text = up_file.read_text(encoding="utf-8", errors="ignore")
                elif up_file.suffix.lower() in (".mp3", ".wav", ".m4a"):
                    duration = _probe_media_duration(up_file)
                    media_for_audio = up_file
                else:
                    local_vid = job_dir / f"rival_local{up_file.suffix.lower()}"
                    shutil.copy2(up_file, local_vid)
                    video_path = local_vid
                    media_for_audio = local_vid
                    duration = _probe_media_duration(video_path)

            if _check_cancelled():
                _patch_autopilot(ap_id, {"status": "cancelled", "step_label": "🛑 Đã dừng theo yêu cầu người dùng."})
                return

            keyframes = _extract_scene_keyframes(video_path, job_dir, job_id, 18) if (video_path and video_path.is_file()) else []
            _patch_autopilot(ap_id, {
                "progress_pct": 14.0,
                "step_label": f"🧠 Chặng 1/5: Đang nghe âm thanh & bóc băng chuẩn 1:1 từng ô 10s ({round(duration, 1)}s)...",
            })
            ai_used, xray = _analyze_rival_xray_1to1(
                meta_title, duration, srt_text, meta_desc, keyframes, media_for_audio, job_dir, source_lang_hint
            )
            final_dur = float(xray.get("exact_duration_sec") or duration)
            public_kfs = [{"index": k["index"], "filename": k["filename"], "ts_sec": k["ts_sec"], "url": k["url"]} for k in keyframes]

            job_record = {
                "job_id": job_id,
                "created_at": time.strftime("%d/%m/%Y %H:%M"),
                "source_type": source_type,
                "source_url": url,
                "title": xray.get("detected_title_vi") or meta_title,
                "duration": final_dur,
                "job_dir": str(job_dir),
                "video_path": str(video_path) if video_path else "",
                "srt_text": srt_text[:25000],
                "keyframes": public_kfs,
                "ai_used": ai_used,
                "xray": xray,
                "remix_result": None,
            }
            _upsert_job(job_record)

            # Nếu người dùng để target_lang == 'same_as_source', tự động chọn đúng giọng bản xứ của ngôn ngữ vừa phát hiện
            if target_lang == "same_as_source":
                det_c = _normalize_lang_code(str(xray.get("detected_language") or "vi"))
                voice_spec = (_LANG_BY_CODE.get(det_c) or {}).get("default_voice") or voice_spec

            # ------------------------------------------------------------------
            # CHẶNG 2 (22% -> 50%): AI THIẾT KẾ & TỰ VẼ ẢNH NHÂN VẬT + BỐI CẢNH TRÊN MUSE
            # ------------------------------------------------------------------
            if _check_cancelled():
                _patch_autopilot(ap_id, {"status": "cancelled", "step_label": "🛑 Đã dừng theo yêu cầu."})
                return

            _patch_autopilot(ap_id, {
                "stage": 2,
                "job_id": job_id,
                "title": job_record["title"],
                "progress_pct": 23.0,
                "step_label": f"🎨 Chặng 2/5: AI đang thiết kế Nhân vật & Trường quay mới theo phong cách '{style_tpl['name'] if style_tpl else 'K94'}'...",
            })
            designed_chars, designed_sets = _design_cast_and_sets_for_style(xray, style_tpl, universe_hint)

            style_lock_txt = (style_tpl.get("style_lock_text") or "High-end cinematic visual style") if style_tpl else "High-end cinematic visual style"
            char_rule_txt = (style_tpl.get("char_lock_text") or "") if style_tpl else ""
            light_txt = (style_tpl.get("lighting_mood") or "") if style_tpl else ""

            role_mapping: Dict[str, str] = {}
            set_mapping: Dict[str, str] = {}
            asset_tasks: List[Dict[str, Any]] = []

            chars_bank = _read_char_bank()
            for dc in designed_chars:
                cid = f"char_{uuid.uuid4().hex[:8]}"
                slug = re.sub(r"[^A-Z0-9_]", "", dc["name"].upper().replace(" ", "_"))[:12] or f"ACT_{uuid.uuid4().hex[:4].upper()}"
                c_entry = {
                    "id": cid,
                    "name": dc["name"],
                    "tag": f"@{slug}",
                    "clothing": dc["clothing"],
                    "ref": "",
                    "active_wardrobe_id": "w_default",
                    "wardrobes": [{"id": "w_default", "label": "Trang phục chính", "clothing": dc["clothing"], "ref": ""}],
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
                chars_bank.insert(0, c_entry)
                role_mapping[dc["role_id"]] = cid
                c_prompt = (
                    f"STYLE LOCK: {style_lock_txt}. "
                    + (f"CHARACTER LOCK: {char_rule_txt}. " if char_rule_txt else "")
                    + f"Character casting reference portrait of {dc['name']}: {dc['clothing']}. "
                    "Clear expressive face and upper-body framing, clean uncluttered cinematic background, consistent lighting, no text, no watermark."
                )
                asset_tasks.append({"kind": "character", "target_id": cid, "name": dc["name"], "prompt": c_prompt})
            _write_char_bank(chars_bank)

            sets_bank = load_set_bank()
            for ds in designed_sets:
                sid = f"set_{uuid.uuid4().hex[:8]}"
                slug_s = re.sub(r"[^A-Z0-9_]", "", ds["name"].upper().replace(" ", "_"))[:12] or f"SET_{uuid.uuid4().hex[:4].upper()}"
                s_entry = {
                    "id": sid,
                    "name": ds["name"],
                    "tag": f"@{slug_s}",
                    "architecture": ds["architecture"],
                    "lighting_time": light_txt,
                    "props_note": "",
                    "ref": "",
                }
                sets_bank.insert(0, s_entry)
                set_mapping[ds["set_key"]] = sid
                s_prompt = (
                    f"STYLE LOCK: {style_lock_txt}. "
                    f"Empty film studio standing set establishing plate (NO PEOPLE, NO CHARACTERS IN FRAME) for '{ds['name']}': {ds['architecture']}. "
                    + (f"Lighting: {light_txt}. " if light_txt else "")
                    + "Wide architectural establishing shot, crisp spatial depth, no text, no watermark."
                )
                asset_tasks.append({"kind": "set", "target_id": sid, "name": ds["name"], "prompt": s_prompt})
            _write_set_bank(sets_bank)

            # Đẩy lệnh vẽ toàn bộ Nhân vật & Bối cảnh lên Muse Image
            concept_out_dir = OUTPUTS_DIR / "Studio_Concepts"
            concept_out_dir.mkdir(parents=True, exist_ok=True)
            now_iso = database.now_iso()
            asset_batch_id = f"batch_apcast_{uuid.uuid4().hex[:8]}"

            with database._db_lock:
                conn = database.get_conn()
                try:
                    conn.execute(
                        """
                        INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                        VALUES (?, 'image', NULL, ?, 3, 25, ?, ?, 0, ?)
                        """,
                        (asset_batch_id, ratio, str(concept_out_dir), now_iso, f"[1Click Cast&Set] {job_record['title'][:28]}"),
                    )
                    for at in asset_tasks:
                        tid = f"task_{uuid.uuid4().hex[:10]}"
                        seq_no = server._next_task_seq(conn)
                        conn.execute(
                            """
                            INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived)
                            VALUES (?, ?, ?, ?, '[]', 'queued', 0, ?, ?, 0)
                            """,
                            (tid, asset_batch_id, seq_no, at["prompt"], now_iso, now_iso),
                        )
                        at["task_id"] = tid
                        at["status"] = "queued"
                        at["ref_url"] = ""
                    conn.commit()
                finally:
                    conn.close()

            qm = muse_worker.queue_manager
            if not qm.running:
                try:
                    qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
                except Exception:
                    pass

            _patch_autopilot(ap_id, {
                "progress_pct": 28.0,
                "assets": [{"kind": a["kind"], "name": a["name"], "status": a["status"], "ref_url": ""} for a in asset_tasks],
                "step_label": f"🖌️ Chặng 2/5: Muse AI đang tự vẽ {len(designed_chars)} Nhân vật & {len(designed_sets)} Bối cảnh...",
            })

            # Chờ các ảnh Nhân vật & Bối cảnh hoàn tất (tối đa 12 phút)
            asset_deadline = time.time() + 720
            saved_tids: set[str] = set()
            while time.time() < asset_deadline:
                if _check_cancelled():
                    _patch_autopilot(ap_id, {"status": "cancelled", "step_label": "🛑 Đã dừng theo yêu cầu."})
                    return
                time.sleep(2.5)
                if not qm.running:
                    try:
                        qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
                    except Exception:
                        pass

                t_ids = [a["task_id"] for a in asset_tasks]
                ph = ",".join("?" for _ in t_ids)
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        rows = conn.execute(f"SELECT id, status, output_file FROM tasks WHERE id IN ({ph})", t_ids).fetchall()
                    finally:
                        conn.close()
                row_map = {str(r[0]): (str(r[1] or ""), str(r[2] or "")) for r in rows}

                done_cnt = 0
                finished_cnt = 0
                for a in asset_tasks:
                    st_v, out_f = row_map.get(a["task_id"], ("queued", ""))
                    a["status"] = st_v
                    if st_v == "done" and out_f and os.path.isfile(out_f) and a["task_id"] not in saved_tids:
                        src_img = Path(out_f)
                        ext = src_img.suffix.lower() if src_img.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".png"
                        database.REFS_DIR.mkdir(parents=True, exist_ok=True)
                        ref_fn = f"{'CHAR' if a['kind'] == 'character' else 'SET'}_{uuid.uuid4().hex[:8]}{ext}"
                        shutil.copy2(str(src_img), str(database.REFS_DIR / ref_fn))
                        a["ref_fn"] = ref_fn
                        a["ref_url"] = f"/api/refs/{ref_fn}"
                        saved_tids.add(a["task_id"])

                        if a["kind"] == "character":
                            cb = _read_char_bank()
                            for c_it in cb:
                                if c_it.get("id") == a["target_id"]:
                                    c_it["ref"] = ref_fn
                                    if c_it.get("wardrobes"):
                                        c_it["wardrobes"][0]["ref"] = ref_fn
                                    break
                            _write_char_bank(cb)
                        else:
                            sb = load_set_bank()
                            for s_it in sb:
                                if s_it.get("id") == a["target_id"]:
                                    s_it["ref"] = ref_fn
                                    break
                            _write_set_bank(sb)

                    if st_v == "done":
                        done_cnt += 1
                        finished_cnt += 1
                    elif st_v in ("failed", "cancelled"):
                        finished_cnt += 1

                pct_now = round(28.0 + 22.0 * (finished_cnt / max(1, len(asset_tasks))), 1)
                _patch_autopilot(ap_id, {
                    "progress_pct": pct_now,
                    "assets": [{"kind": x["kind"], "name": x["name"], "status": x["status"], "ref_url": x.get("ref_url", "")} for x in asset_tasks],
                    "step_label": f"🖌️ Chặng 2/5: Đã vẽ xong {done_cnt}/{len(asset_tasks)} ảnh Nhân vật & Bối cảnh trên Muse...",
                })
                if finished_cnt >= len(asset_tasks):
                    break

            # ------------------------------------------------------------------
            # CHẶNG 3 (50% -> 62%): CHUYỂN KIẾP KỊCH BẢN 1:1 RA NGÔN NGỮ ĐẦU RA & KHÓA @REF VỪA VẼ
            # ------------------------------------------------------------------
            if _check_cancelled():
                _patch_autopilot(ap_id, {"status": "cancelled", "step_label": "🛑 Đã dừng theo yêu cầu."})
                return

            _patch_autopilot(ap_id, {
                "stage": 3,
                "progress_pct": 52.0,
                "step_label": "✨ Chặng 3/5: Đang chuyển thể 1:1 sang Ngôn ngữ Đầu Ra & gắn khóa @ref Nhân vật + Bối cảnh vừa vẽ...",
            })
            kf_with_paths = [
                {**k, "path": str(Path(job_dir) / "keyframes" / k["filename"])}
                for k in public_kfs
                if (Path(job_dir) / "keyframes" / k["filename"]).is_file()
            ]
            orig_len = len(xray.get("original_beats") or []) or 5
            _, remix_res = _transform_rival_into_own_brand(
                xray=xray,
                keyframes=kf_with_paths,
                remix_mode=remix_mode,
                target_lang=target_lang,
                scene_count=orig_len,
                ratio=ratio,
                custom_universe_hint=universe_hint,
                style_tpl=style_tpl,
                role_mapping=role_mapping,
                set_mapping=set_mapping,
                custom_target_lang=custom_target_lang,
            )
            job_record["remix_result"] = remix_res
            _upsert_job(job_record)

            scenes = remix_res.get("scenes") or []
            final_title = remix_res.get("new_title") or job_record["title"]

            # ------------------------------------------------------------------
            # CHẶNG 4 (62% -> 72%): THU GIỌNG ĐỌC AI MỚI KHÓA CHUẨN THỜI GIAN 1:1
            # ------------------------------------------------------------------
            if _check_cancelled():
                _patch_autopilot(ap_id, {"status": "cancelled", "step_label": "🛑 Đã dừng theo yêu cầu."})
                return

            if voice_mode == "original":
                step_voice_label = f"🎙️ Chặng 4/5: Đang tách & chuẩn hóa Voice gốc từ video đối thủ ({len(scenes)} cảnh)..."
            elif voice_mode == "mute":
                step_voice_label = f"🔇 Chặng 4/5: Đang tạo timeline im lặng theo cấu trúc 1:1 ({len(scenes)} cảnh)..."
            else:
                step_voice_label = f"🎙️ Chặng 4/5: Đang thu Giọng đọc bản xứ & căn khóa 1:1 từng ô 10s ({len(scenes)} cảnh)..."

            _patch_autopilot(ap_id, {
                "stage": 4,
                "title": final_title,
                "progress_pct": 63.0,
                "step_label": step_voice_label,
            })
            gem_keys, _ = _collect_gemini_keys_and_model()
            adv = hhd_pro_upgrades.load_adv_config()
            gw_cfg = {"base_url": adv.get("custom_base_url") or "", "api_keys": adv.get("custom_api_keys") or []}
            if voice_mode == "original":
                tts_res = _extract_original_voice_track(
                    media_path=media_for_audio,
                    scenes=scenes,
                    title_hint=final_title,
                )
            elif voice_mode == "tts":
                tts_res = _synthesize_time_locked_1to1_voice(
                    scenes=scenes,
                    voice_spec=voice_spec,
                    base_speed=voice_speed,
                    title_hint=final_title,
                    gem_keys=gem_keys,
                    gw_cfg=gw_cfg,
                )
            else:
                tts_res = _create_silent_voice_track(scenes, final_title)
            voice_file = Path(str(tts_res["path"])).resolve()
            with hhd_extensions._granted_media_lock:
                hhd_extensions._granted_media_files.add(voice_file)

            # Chuẩn bị kiểu phụ đề + font chống lỗi ô vuông
            sub_preset_key = style_tpl.get("default_sub_preset", "tiktok_gold") if style_tpl else "tiktok_gold"
            sub_style = dict(SUBTITLE_PRESETS.get(sub_preset_key) or SUBTITLE_PRESETS["tiktok_gold"])
            eff_lang = _normalize_lang_code(str(remix_res.get("target_lang") or target_lang))
            safe_font = (_LANG_BY_CODE.get(eff_lang) or {}).get("sub_font", "")
            if safe_font:
                sub_style["font_family"] = safe_font

            # ------------------------------------------------------------------
            # CHẶNG 5 (72% -> 100%): TỰ SẢN XUẤT VIDEO & DỰNG RA FILE MP4 HOÀN CHỈNH
            # ------------------------------------------------------------------
            if prod_engine in ("voiceslide_hybrid", "voiceslide_slide"):
                import httpx
                pmode = "slide" if prod_engine == "voiceslide_slide" else "hybrid"
                srt_1to1 = _build_1to1_srt_string(scenes)
                vs_req = {
                    "title": final_title,
                    "voice_path": str(voice_file),
                    "production_mode": pmode,
                    "video_workflow": "direct_t2v",
                    "video_clip_dur": 10,
                    "hybrid_hook_sec": 20.0,
                    "sec_per_slide": 10.0,
                    "gen_mode": "grid_2x2",
                    "ratio": ratio,
                    "template_id": template_id,
                    "selected_char_ids": list(role_mapping.values()),
                    "selected_set_ids": list(set_mapping.values()),
                    "script_text": srt_1to1,
                    "burn_subtitles": burn_subs,
                    "subtitle_style": sub_style,
                    "auto_render_on_images_done": True,
                    "auto_run": True,
                }
                async def _post_vs():
                    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 5273))
                    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
                        r = await client.post("/api/hhd/voice-slide/create", json=vs_req, timeout=45.0)
                        data = r.json()
                        if r.status_code >= 400:
                            raise RuntimeError(data.get("detail") or f"Voice-Slide lỗi HTTP {r.status_code}")
                        return data
                vs_out = asyncio.run(_post_vs())
                _patch_autopilot(ap_id, {
                    "stage": 5,
                    "status": "handed_to_voiceslide",
                    "progress_pct": 100.0,
                    "vs_project_id": (vs_out.get("project") or {}).get("id", ""),
                    "step_label": f"🚀 Đã tạo xong Nhân vật, Bối cảnh, Voice 1:1 ({tts_res['duration']}s) & đang dựng MP4 bên Xưởng Voice → Video & Slide!",
                })
                return

            # MẶC ĐỊNH ĐỈNH CAO: QUAY FULL VIDEO MUSE 1:1 TỪNG CẢNH + TỰ GHÉP VOICE + LUT + PHỤ ĐỀ RA MP4!
            vid_batch_id = f"batch_apvid_{uuid.uuid4().hex[:8]}"
            vid_batch_dir = VIDEOS_OUT_DIR / f"Clips_{re.sub(r'[^0-9A-Za-z_-]+', '_', final_title)[:28]}_{vid_batch_id[-5:]}"
            vid_batch_dir.mkdir(parents=True, exist_ok=True)
            now_v = database.now_iso()
            video_task_ids: List[str] = []
            use_chain = (len(scenes) <= 6)  # <= 6 cảnh chạy nối Frame-Chain; > 6 cảnh chạy đa luồng khóa @CHAR_ref + @SET_ref siêu tốc!

            with database._db_lock:
                conn = database.get_conn()
                try:
                    conn.execute(
                        """
                        INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                        VALUES (?, 'video', 10, ?, 5, 45, ?, ?, 0, ?)
                        """,
                        (vid_batch_id, ratio, str(vid_batch_dir), now_v, f"[1Click Video] {final_title[:32]}"),
                    )
                    prev_tid: Optional[str] = None
                    for idx, sc in enumerate(scenes, start=1):
                        tid = f"task_{uuid.uuid4().hex[:10]}"
                        seq_no = server._next_task_seq(conn)
                        pred = prev_tid if use_chain else None
                        conn.execute(
                            """
                            INSERT INTO tasks (
                                id, batch_id, seq, prompt, refs_json, status, attempts,
                                created_at, updated_at, archived, scene_no, predecessor_id, continuity_offset
                            )
                            VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0, ?, ?, 0.25)
                            """,
                            (
                                tid,
                                vid_batch_id,
                                seq_no,
                                sc["compiled_prompt"],
                                json.dumps(sc.get("compiled_refs") or [], ensure_ascii=False),
                                now_v,
                                now_v,
                                idx if use_chain else None,
                                pred,
                            ),
                        )
                        video_task_ids.append(tid)
                        prev_tid = tid
                    conn.commit()
                finally:
                    conn.close()

            if not qm.running:
                try:
                    qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
                except Exception:
                    pass

            _patch_autopilot(ap_id, {
                "stage": 5,
                "progress_pct": 74.0,
                "total_clips": len(video_task_ids),
                "done_clips": 0,
                "step_label": f"🎬 Chặng 5/5: Muse AI đang quay {len(video_task_ids)} phân cảnh video 10s (đã khóa mặt Nhân vật & Bối cảnh mới)...",
            })

            vid_deadline = time.time() + max(2400, len(video_task_ids) * 420)
            ordered_clips: List[Path] = []
            while time.time() < vid_deadline:
                if _check_cancelled():
                    _patch_autopilot(ap_id, {"status": "cancelled", "step_label": "🛑 Đã dừng theo yêu cầu."})
                    return
                time.sleep(3.5)
                if not qm.running:
                    try:
                        qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
                    except Exception:
                        pass

                ph = ",".join("?" for _ in video_task_ids)
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        rows = conn.execute(f"SELECT id, status, output_file FROM tasks WHERE id IN ({ph})", video_task_ids).fetchall()
                    finally:
                        conn.close()
                rmap = {str(r[0]): (str(r[1] or ""), str(r[2] or "")) for r in rows}

                done_v = sum(1 for tid in video_task_ids if rmap.get(tid, ("", ""))[0] == "done")
                fin_v = sum(1 for tid in video_task_ids if rmap.get(tid, ("", ""))[0] in ("done", "failed", "cancelled"))
                pct_v = round(74.0 + 20.0 * (fin_v / max(1, len(video_task_ids))), 1)

                _patch_autopilot(ap_id, {
                    "progress_pct": pct_v,
                    "done_clips": done_v,
                    "total_clips": len(video_task_ids),
                    "step_label": f"🎬 Chặng 5/5: Đã quay xong {done_v}/{len(video_task_ids)} cảnh video 10s trên Muse AI...",
                })
                if fin_v >= len(video_task_ids):
                    for tid in video_task_ids:
                        st_c, out_c = rmap.get(tid, ("", ""))
                        if st_c == "done" and out_c and os.path.isfile(out_c):
                            ordered_clips.append(Path(out_c))
                    break

            if not ordered_clips:
                raise RuntimeError("Không có phân cảnh video nào hoàn tất trên Muse (hãy kiểm tra phiên đăng nhập của tài khoản Muse trong tab ♙ Tài khoản).")

            _patch_autopilot(ap_id, {
                "progress_pct": 96.0,
                "step_label": "🎞️ Hậu kỳ Master: Đang ghép nối cảnh + Lồng Voice 1:1 + Áp Màu Phim FFmpeg LUT + Đốt Phụ đề Karaoke...",
            })
            matched_scenes = scenes[:len(ordered_clips)]
            final_mp4 = _assemble_autopilot_master_mp4(
                clip_paths=ordered_clips,
                voice_mp3=voice_file,
                scenes=matched_scenes,
                style_tpl=style_tpl,
                ratio=ratio,
                burn_subs=burn_subs,
                sub_style=sub_style,
                title=final_title,
                work_dir=job_dir,
            )

            with hhd_extensions._granted_media_lock:
                hhd_extensions._granted_media_files.add(final_mp4.resolve())

            # Ghi vào Thư viện ứng dụng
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
                                f"lib_{uuid.uuid4().hex[:10]}",
                                video_task_ids[0],
                                vid_batch_id,
                                f"[1-Click Clone 1:1] {final_title}",
                                str(final_mp4),
                                database.now_iso(),
                            ),
                        )
                        conn.commit()
                    finally:
                        conn.close()
            except Exception:
                pass

            _patch_autopilot(ap_id, {
                "status": "done",
                "stage": 5,
                "progress_pct": 100.0,
                "final_video": str(final_mp4.resolve()),
                "final_folder": str(final_mp4.parent.resolve()),
                "step_label": f"✅ HOÀN TẤT 100%! Đã xuất thành phẩm MP4 tại: {final_mp4.name}",
            })
        except Exception as exc:
            _patch_autopilot(ap_id, {
                "status": "failed",
                "error": str(exc),
                "step_label": f"❌ Tạm dừng do lỗi: {exc}",
            })

    @app.get("/api/hhd/rival-remix/autopilot")
    async def api_list_autopilots():
        return {"ok": True, "autopilots": _read_autopilots()}

    @app.get("/api/hhd/rival-remix/autopilot/{ap_id}")
    async def api_get_autopilot(ap_id: str):
        found = next((x for x in _read_autopilots() if str(x.get("ap_id") or "") == ap_id), None)
        if not found:
            raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình 1-Click Auto-Pilot.")
        return {"ok": True, "autopilot": found}

    @app.post("/api/hhd/rival-remix/autopilot/{ap_id}/cancel")
    async def api_cancel_autopilot(ap_id: str):
        ev = _autopilot_cancel_flags.get(ap_id)
        if ev:
            ev.set()
        updated = _patch_autopilot(ap_id, {"status": "cancelled", "step_label": "🛑 Đã gửi lệnh dừng dây chuyền 1-Click."})
        return {"ok": True, "autopilot": updated}

    def _ensure_muse_account_enabled() -> None:
        from backend import database
        with database._db_lock:
            conn = database.get_conn()
            try:
                acc_cnt = conn.execute("SELECT COUNT(*) FROM accounts WHERE enabled = 1 AND archived = 0").fetchone()[0]
            finally:
                conn.close()
        if int(acc_cnt or 0) < 1:
            raise HTTPException(
                status_code=409,
                detail="⚠️ Chưa có tài khoản Muse nào đang Bật trong bản Phim Trường (Ổ I:)! Hãy vào tab '♙ Tài khoản' nạp & bật ít nhất 1 nick Muse trước khi bấm 1-Click Ra Video.",
            )

    def _create_one_click_record(body: Dict[str, Any]) -> Dict[str, Any]:
        ap_id = f"ap_{int(time.time())}_{uuid.uuid4().hex[:5]}"
        _autopilot_cancel_flags[ap_id] = threading.Event()
        ap_obj = {
            "ap_id": ap_id,
            "status": "running",
            "stage": 1,
            "progress_pct": 2.0,
            "title": "Đang khởi tạo 1-Click Ra Video...",
            "prod_engine": str(body.get("prod_engine") or "full_muse_1to1"),
            "target_lang": str(body.get("target_lang") or "vi"),
            "template_id": str(body.get("template_id") or ""),
            "step_label": "🚀 Đang khởi động Siêu Dây Chuyền 1-Click (Giải phẫu -> Vẽ Nhân vật & Bối cảnh -> Thu Voice -> Quay & Xuất MP4)...",
            "assets": [],
            "done_clips": 0,
            "total_clips": 0,
            "final_video": "",
            "final_folder": "",
            "vs_project_id": "",
            "job_id": "",
            "error": "",
            "created_at": time.strftime("%H:%M:%S %d/%m/%Y"),
            "updated_at": time.strftime("%H:%M:%S %d/%m/%Y"),
        }
        items = _read_autopilots()
        items.insert(0, ap_obj)
        _write_autopilots(items)
        return ap_obj

    @app.post("/api/hhd/rival-remix/one-click-video")
    async def api_start_one_click_video(request: Request):
        body = await request.json()
        source_type = str(body.get("source_type") or "url").strip().lower()
        if source_type == "text":
            source_type = "script"
        if source_type not in ("url", "file", "script"):
            raise HTTPException(status_code=400, detail=f"source_type không hợp lệ: {source_type}")
        url = str(body.get("url") or "").strip()
        uploaded_path = str(body.get("uploaded_path") or "").strip()
        raw_script = str(body.get("raw_script") or body.get("script_text") or "").strip()
        body["source_type"] = source_type
        body["raw_script"] = raw_script

        if source_type == "url" and not url:
            raise HTTPException(status_code=400, detail="Vui lòng dán Link Video đối thủ vào ô Link trước khi bấm 1-Click Ra Video!")
        if source_type == "file" and not uploaded_path:
            raise HTTPException(status_code=400, detail="Vui lòng chọn tệp Video/Audio từ máy tính trước!")
        if source_type == "script" and not raw_script:
            raise HTTPException(status_code=400, detail="Vui lòng dán kịch bản/SRT vào ô văn bản trước!")

        _ensure_muse_account_enabled()
        ap_obj = _create_one_click_record(body)
        threading.Thread(target=_run_1click_autopilot_bg, args=(ap_obj["ap_id"], dict(body)), daemon=True).start()
        return {"ok": True, "autopilot": ap_obj}

    _batch_jobs: Dict[str, Dict[str, Any]] = {}
    _batch_lock = threading.RLock()

    def _run_batch_autopilot_bg(batch_id: str, urls: List[str], base_body: Dict[str, Any]) -> None:
        for idx, item_url in enumerate(urls, start=1):
            with _batch_lock:
                b = _batch_jobs.get(batch_id)
                if not b or b.get("cancelled"):
                    if b:
                        b["status"] = "cancelled"
                    return
                b["current_index"] = idx
                b["current_url"] = item_url

            item_body = dict(base_body)
            item_body["source_type"] = "url"
            item_body["url"] = item_url
            ap_obj = _create_one_click_record(item_body)
            ap_id = ap_obj["ap_id"]
            with _batch_lock:
                b = _batch_jobs.get(batch_id)
                if b:
                    b["current_ap_id"] = ap_id
                    b["items"].append({"index": idx, "url": item_url, "ap_id": ap_id, "status": "running", "final_video": ""})

            _run_1click_autopilot_bg(ap_id, item_body)
            done_ap = next((x for x in _read_autopilots() if x.get("ap_id") == ap_id), {})
            st = str(done_ap.get("status") or "failed")
            with _batch_lock:
                b = _batch_jobs.get(batch_id)
                if b:
                    for it in b["items"]:
                        if it["ap_id"] == ap_id:
                            it["status"] = st
                            it["final_video"] = str(done_ap.get("final_video") or "")
                            it["title"] = str(done_ap.get("title") or "")
                            it["error"] = str(done_ap.get("error") or "")
                    if st == "done":
                        b["done_count"] += 1
                    else:
                        b["failed_count"] += 1

        with _batch_lock:
            b = _batch_jobs.get(batch_id)
            if b and b["status"] == "running":
                b["status"] = "done"

    @app.post("/api/hhd/rival-remix/one-click-batch")
    async def api_start_one_click_batch(request: Request):
        body = await request.json()
        raw_urls = body.get("urls") or []
        if isinstance(raw_urls, str):
            urls = [u.strip() for u in raw_urls.splitlines() if u.strip()]
        elif isinstance(raw_urls, list):
            urls = [str(u).strip() for u in raw_urls if str(u).strip()]
        else:
            urls = []
        if not urls:
            raise HTTPException(status_code=400, detail="Vui lòng nhập ít nhất 1 Link Video (mỗi dòng 1 link) để chạy hàng loạt!")

        _ensure_muse_account_enabled()
        batch_id = f"batch_{int(time.time())}_{uuid.uuid4().hex[:5]}"
        batch_obj = {
            "batch_id": batch_id,
            "status": "running",
            "cancelled": False,
            "total": len(urls),
            "done_count": 0,
            "failed_count": 0,
            "current_index": 0,
            "current_url": "",
            "current_ap_id": "",
            "items": [],
            "created_at": time.strftime("%H:%M:%S %d/%m/%Y"),
        }
        with _batch_lock:
            _batch_jobs[batch_id] = batch_obj
        threading.Thread(target=_run_batch_autopilot_bg, args=(batch_id, urls, dict(body)), daemon=True).start()
        return {"ok": True, "batch": batch_obj}

    @app.get("/api/hhd/rival-remix/batch/{batch_id}")
    async def api_get_one_click_batch(batch_id: str):
        with _batch_lock:
            b = _batch_jobs.get(batch_id)
            if not b:
                raise HTTPException(status_code=404, detail="Không tìm thấy lô Batch này.")
            return {"ok": True, "batch": dict(b)}

    @app.post("/api/hhd/rival-remix/batch/{batch_id}/cancel")
    async def api_cancel_one_click_batch(batch_id: str):
        with _batch_lock:
            b = _batch_jobs.get(batch_id)
            if not b:
                raise HTTPException(status_code=404, detail="Không tìm thấy lô Batch này.")
            b["cancelled"] = True
            cur_ap = str(b.get("current_ap_id") or "")
        if cur_ap and cur_ap in _autopilot_cancel_flags:
            _autopilot_cancel_flags[cur_ap].set()
        return {"ok": True, "batch": dict(b)}

    app.state.hhd_rr_helpers = {
        "design_cast_sets": _design_cast_and_sets_for_style,
        "assemble_mp4": _assemble_autopilot_master_mp4,
    }
    app.state.hhd_rival_remix_registered = True
