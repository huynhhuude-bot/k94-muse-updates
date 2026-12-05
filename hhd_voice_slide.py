# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Xưởng Tạo Video Slide Ảnh Tự Động Từ Voice Có Sẵn (Phương án B: 1-Click + Storyboard Editor)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Tính năng cốt lõi:
  1. Nhận file Voice có sẵn (.mp3, .wav, .m4a, .aac, .ogg, .flac) + tùy chọn Nhạc nền (BGM) & Kịch bản/SRT.
  2. Phân tích giọng đọc tự động (hỗ trợ cả file Voice dài 30-60+ phút nhờ tự chia chunk thông minh & chống lỗi từng chunk):
     - Tầng 1: Gemini Multimodal Audio (nghe trực tiếp giọng đọc qua Pool Key / Cài đặt) -> tách câu + mốc giây + viết Prompt vẽ ảnh tiếng Anh sát từng câu nói.
     - Tầng 2: Kết hợp file SRT / lời thoại có sẵn + AI chuyển thể Prompt hình ảnh.
     - Tầng 3: Dự phòng Offline FFmpeg silencedetect chia nhịp tự động khi chưa nhập API Key.
  3. Theo dõi % tiến độ thực tế (0.0% -> 100.0%) & Nhịp tim hệ thống (Heartbeat) theo thời gian thực để biết chính xác tác vụ đang chạy mượt hay bị dừng.
  4. Chống khóa file Windows NTFS ([WinError 5] Access is denied) bằng bộ đệm RAM đồng bộ RLock + ghi file nguyên tử đa nhịp thử lại.
"""

import os
import re
import copy
import json
import time
import uuid
import shutil
import base64
import hashlib
import asyncio
import mimetypes
import unicodedata
import threading
import subprocess
import urllib.request
import urllib.parse
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import FastAPI, Request, UploadFile, File, HTTPException

from hhd_core import DATA_DIR as _CORE_DATA_DIR, OUTPUTS_DIR as _CORE_OUTPUTS_DIR

_APP_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
_DATA_DIR = _CORE_DATA_DIR
_VS_PROJECTS_FILE = _DATA_DIR / "voice_slide_projects.json"
_VS_OUT_ROOT = _CORE_OUTPUTS_DIR / "VoiceSlide_HHD"
_STYLE_FILE = _DATA_DIR / "style_templates.json"
_CHAR_BANK_FILE = _DATA_DIR / "character_bank.json"
_FFMPEG_BIN_DIR = _APP_DIR / "ffmpeg" / "bin"

_DATA_DIR.mkdir(parents=True, exist_ok=True)
_VS_OUT_ROOT.mkdir(parents=True, exist_ok=True)

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_vs_lock = threading.RLock()
_projects_cache: Optional[List[Dict[str, Any]]] = None
_projects_cache_file: Optional[Path] = None

_render_locks: Dict[str, threading.Lock] = {}
_render_locks_guard = threading.Lock()

_ACTIVE_IMAGE_STATUSES = (
    "queued",
    "running",
    "connecting_account",
    "opening_chat",
    "sending",
    "generating",
    "downloading",
    "merging",
)

_PHASE_WEIGHTS = {
    "queued": 0.03,
    "connecting_account": 0.15,
    "opening_chat": 0.25,
    "sending": 0.40,
    "generating": 0.68,
    "downloading": 0.90,
    "merging": 0.95,
    "done": 1.0,
}


def _get_proj_render_lock(vs_id: str) -> threading.Lock:
    with _render_locks_guard:
        if vs_id not in _render_locks:
            _render_locks[vs_id] = threading.Lock()
        return _render_locks[vs_id]


def _get_bin(name: str) -> str:
    cand = _FFMPEG_BIN_DIR / f"{name}.exe"
    if cand.exists():
        return str(cand)
    cand2 = _APP_DIR / "pro_engine" / f"{name}.exe"
    if cand2.exists():
        return str(cand2)
    return name


def _safe_filename(text: str, default: str = "VoiceSlide_K94") -> str:
    s = re.sub(r'[\\/:*?"<>|]+', "_", (text or "").strip())
    s = re.sub(r"\s+", "_", s).strip("._")
    return s[:70] if s else default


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
            timeout=25,
        ).decode("utf-8", errors="ignore").strip()
        val = float(out)
        return val if val > 0 else 0.0
    except Exception:
        return 0.0


def _voice_fingerprint(file_path: str) -> str:
    """Create a fast stable identity for an uploaded voice file."""
    path = Path(file_path)
    size = path.stat().st_size
    digest = hashlib.sha256()
    digest.update(str(size).encode("ascii"))
    with path.open("rb") as handle:
        digest.update(handle.read(1024 * 1024))
        if size > 1024 * 1024:
            handle.seek(max(0, size - 1024 * 1024))
            digest.update(handle.read(1024 * 1024))
    return digest.hexdigest()


def _find_existing_voice_project(source_path: str) -> Optional[Dict[str, Any]]:
    """Reuse a prior project instead of creating duplicate voice jobs."""
    try:
        fingerprint = _voice_fingerprint(source_path)
    except (OSError, ValueError):
        return None
    matches: List[Dict[str, Any]] = []
    for project in _read_projects():
        existing_fp = str(project.get("voice_fingerprint") or "")
        if not existing_fp:
            existing_path = str(project.get("voice_path") or "")
            try:
                existing_fp = _voice_fingerprint(existing_path) if existing_path else ""
            except (OSError, ValueError):
                existing_fp = ""
        if existing_fp == fingerprint:
            matches.append(project)
    if not matches:
        return None
    matches.sort(
        key=lambda item: (
            str(item.get("status") or "") == "done"
            and bool(item.get("final_video"))
            and os.path.isfile(str(item.get("final_video"))),
            str(item.get("updated_at") or ""),
        ),
        reverse=True,
    )
    return matches[0]


def _ensure_cache_loaded_locked() -> List[Dict[str, Any]]:
    global _projects_cache, _projects_cache_file
    if _projects_cache is not None and _projects_cache_file == _VS_PROJECTS_FILE:
        return _projects_cache
    loaded: List[Dict[str, Any]] = []
    if _VS_PROJECTS_FILE.exists():
        for _ in range(4):
            try:
                raw = _VS_PROJECTS_FILE.read_text(encoding="utf-8")
                d = json.loads(raw)
                if isinstance(d, list):
                    loaded = d
                break
            except Exception:
                time.sleep(0.03)
    _projects_cache = loaded
    _projects_cache_file = _VS_PROJECTS_FILE
    return _projects_cache


def _flush_cache_to_disk_locked() -> None:
    """Ghi xuống đĩa chống 100% lỗi [WinError 5] Access is denied trên Windows NTFS."""
    items = (_projects_cache or [])[:80]
    payload = json.dumps(items, ensure_ascii=False, indent=2)
    _VS_PROJECTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = _VS_PROJECTS_FILE.with_name(f"{_VS_PROJECTS_FILE.stem}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp_path.write_text(payload, encoding="utf-8")
        replaced = False
        for attempt in range(8):
            try:
                os.replace(tmp_path, _VS_PROJECTS_FILE)
                replaced = True
                break
            except (PermissionError, OSError):
                time.sleep(0.035 * (attempt + 1))
        if not replaced:
            # Fallback ghi trực tiếp dưới khóa RLock nếu trình diệt virus đang giữ handle rename
            _VS_PROJECTS_FILE.write_text(payload, encoding="utf-8")
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass


def _read_projects() -> List[Dict[str, Any]]:
    with _vs_lock:
        return copy.deepcopy(_ensure_cache_loaded_locked())


def _write_projects(items: List[Dict[str, Any]]) -> None:
    global _projects_cache, _projects_cache_file
    with _vs_lock:
        _projects_cache = copy.deepcopy(items[:80])
        _projects_cache_file = _VS_PROJECTS_FILE
        _flush_cache_to_disk_locked()


def _get_project(vs_id: str) -> Optional[Dict[str, Any]]:
    with _vs_lock:
        for it in _ensure_cache_loaded_locked():
            if it.get("id") == vs_id:
                return copy.deepcopy(it)
    return None


def _update_project(vs_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _vs_lock:
        items = _ensure_cache_loaded_locked()
        updated = None
        for it in items:
            if it.get("id") == vs_id:
                it.update(patch)
                it["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                updated = copy.deepcopy(it)
                break
        if updated is not None:
            _flush_cache_to_disk_locked()
        return updated


def _is_slide_ready(sl: Dict[str, Any]) -> bool:
    m_type = str(sl.get("media_type") or "image").lower()
    if m_type == "video":
        vp = str(sl.get("video_path") or "")
        if vp and os.path.isfile(vp) and os.path.getsize(vp) >= 4096:
            return True
    ip = str(sl.get("image_path") or "")
    if m_type != "video" and ip and os.path.isfile(ip):
        return True
    return False


def _recompute_project_media_counts(it: Dict[str, Any]) -> None:
    slides = it.get("slides") or []
    total_vid = sum(1 for s in slides if str(s.get("media_type") or "image").lower() == "video")
    total_img = len(slides) - total_vid
    done_vid = sum(
        1
        for s in slides
        if str(s.get("media_type") or "image").lower() == "video"
        and s.get("video_path")
        and os.path.isfile(str(s.get("video_path")))
    )
    done_img_all = sum(1 for s in slides if s.get("image_path") and os.path.isfile(str(s.get("image_path"))))
    done_effective = sum(1 for s in slides if _is_slide_ready(s))
    it["total_slides"] = len(slides)
    it["total_video_scenes"] = total_vid
    it["total_image_scenes"] = total_img
    it["done_videos"] = done_vid
    it["done_images"] = done_img_all
    it["done_slides"] = done_effective


def _mutate_slide(vs_id: str, slide_idx: int, slide_patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _vs_lock:
        items = _ensure_cache_loaded_locked()
        updated = None
        for it in items:
            if it.get("id") == vs_id:
                slides = it.get("slides") or []
                for sl in slides:
                    if int(sl.get("index") or 0) == slide_idx:
                        sl.update(slide_patch)
                        break
                _recompute_project_media_counts(it)
                it["heartbeat_ts"] = round(time.time(), 2)
                it["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                updated = copy.deepcopy(it)
                break
        if updated is not None:
            _flush_cache_to_disk_locked()
        return updated


class _StepHeartbeatTicker:
    """Cập nhật nhịp tim (heartbeat_ts) và nhích nhẹ % tiến độ thực tế mỗi 1.5s khi chạy tác vụ FFmpeg / AI nặng."""

    def __init__(self, vs_id: str, pct_start: float, pct_max: float, expected_sec: float = 20.0, label_prefix: str = ""):
        self.vs_id = vs_id
        self.pct_start = float(pct_start)
        self.pct_max = max(float(pct_start), float(pct_max))
        self.expected_sec = max(3.0, float(expected_sec))
        self.label_prefix = label_prefix
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def __enter__(self):
        t0 = time.time()

        def _loop():
            while not self._stop.wait(1.5):
                elapsed = time.time() - t0
                # Tiệm cận mượt từ pct_start lên sát pct_max dựa trên thời gian thực đã xử lý
                ratio = 1.0 - (1.0 / (1.0 + elapsed / (self.expected_sec * 0.65)))
                cur_pct = round(self.pct_start + (self.pct_max - self.pct_start) * min(0.95, ratio), 1)
                patch: Dict[str, Any] = {
                    "progress_pct": cur_pct,
                    "heartbeat_ts": round(time.time(), 2),
                }
                if self.label_prefix:
                    patch["step_label"] = f"{self.label_prefix} (đang xử lý {int(elapsed)}s...)"
                _update_project(self.vs_id, patch)

        _update_project(self.vs_id, {
            "progress_pct": round(self.pct_start, 1),
            "heartbeat_ts": round(time.time(), 2),
            **({"step_label": self.label_prefix} if self.label_prefix else {}),
        })
        self._thread = threading.Thread(target=_loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)


def _load_style_and_chars(template_id: str, char_ids: List[str]) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
    from hhd_core.film_studio import load_enriched_style_templates, resolve_character_ref_and_outfit

    style_tpl = None
    if template_id:
        try:
            style_tpl = next(
                (t for t in load_enriched_style_templates() if t.get("template_id") == template_id),
                None,
            )
        except Exception:
            pass

    selected_chars: List[Dict[str, Any]] = []
    if char_ids and _CHAR_BANK_FILE.exists():
        try:
            all_c = json.loads(_CHAR_BANK_FILE.read_text(encoding="utf-8"))
            c_set = set(char_ids)
            for c in all_c:
                if c.get("id") in c_set:
                    eff_ref, eff_outfit = resolve_character_ref_and_outfit(c)
                    c_copy = dict(c)
                    c_copy["ref"] = eff_ref
                    c_copy["clothing"] = eff_outfit
                    selected_chars.append(c_copy)
        except Exception:
            pass

    return style_tpl, selected_chars


STAGE_LIGHTING_PRESETS: Dict[str, Dict[str, str]] = {
    "arena_360": {
        "label": "⭕ Sân Khấu Arena 360° Giữa Khán Giả (Vòng LED · Camera Bay)",
        "prompt": (
            "Premium circular 360-degree arena stage surrounded by an enthusiastic live audience on every side, the locked lead singer alone at the visual center. "
            "Concentric LED rings in the floor and overhead kinetic light halo, radial runway spokes, synchronized audience light sticks, sweeping white-and-gold spotlights and subtle stage haze. "
            "Cinematic orbiting Steadicam, overhead crane reveals and intimate center-stage close-ups; preserve the singer's exact identity and costume, no text or logos"
        ),
    },
    "mirror_water_stage": {
        "label": "🌊 Sân Khấu Mặt Nước Phản Chiếu (Gương Nước · Sương · Ánh Trăng)",
        "prompt": (
            "Dreamlike shallow-water performance stage with a perfectly reflective black mirror surface, the locked lead singer performing safely on a hidden dry platform. "
            "Silver moonlight, soft blue volumetric beams, low rolling mist, delicate ripples and floating points of light reflected beneath the performer. "
            "Elegant slow dolly and crane shots, symmetrical cinematic compositions, pristine face and wardrobe continuity, no dangerous splashing, no text or logos"
        ),
    },
    "luxury_ballroom": {
        "label": "✨ Đại Sảnh Ballroom Hoàng Gia (Đèn Chùm · Cầu Thang · Dàn Nhạc)",
        "prompt": (
            "Opulent royal ballroom music stage with monumental crystal chandeliers, sweeping marble staircase, gilded architectural details and a tasteful live string ensemble in the distant background. "
            "The locked lead singer remains the dominant foreground subject under warm champagne spotlight and soft candle bokeh. "
            "Graceful dolly movement, grand wide establishing shots and refined close-ups, luxurious cinematic atmosphere, no text or logos"
        ),
    },
    "industrial_warehouse": {
        "label": "🏭 Sân Khấu Nhà Kho Công Nghiệp (Khung Thép · Đèn Strobe · Khói)",
        "prompt": (
            "Raw high-fashion industrial warehouse performance stage with exposed steel trusses, concrete textures, suspended tube lights and a distant wall of practical spotlights. "
            "The locked lead singer performs at center stage through controlled haze, sharp white backlight and selective red accents. "
            "Punchy handheld-gimbal energy, dramatic silhouettes and low-angle hero shots while keeping the singer's face clearly visible and anatomically correct; no text or logos"
        ),
    },
    "tropical_beach_festival": {
        "label": "🌴 Sân Khấu Lễ Hội Biển Nhiệt Đới (Hoàng Hôn · Đuốc · Pháo Hoa)",
        "prompt": (
            "Spectacular tropical beach festival stage at sunset, ocean horizon behind the locked lead singer, elegant palm silhouettes, safe decorative fire bowls and warm string lights. "
            "Golden-hour sky transitions into vivid twilight with tasteful fireworks over the water and a joyful crowd kept in the distant background. "
            "Sweeping drone-to-crane reveal, breezy fabric movement and radiant warm rim light, preserve exact singer identity, no text or logos"
        ),
    },
    "retro_disco_tv": {
        "label": "🪩 Sân Khấu Disco Retro TV (Sàn Caro · Cầu Gương · Màu 70s/80s)",
        "prompt": (
            "Stylized premium retro television music stage inspired by 1970s and 1980s disco, illuminated checkerboard dance floor, giant mirror ball, curved chrome arches and practical starburst lights. "
            "The locked lead singer is the clear central star in flattering amber, magenta and cyan lighting with tasteful analog lens bloom. "
            "Rhythmic dolly zooms, symmetrical wide shots and energetic medium performance shots, polished modern image quality, no text, no channel logos"
        ),
    },
    "dance_crew_stage": {
        "label": "💃 Sân Khấu Ca Nhạc & Dàn Vũ Công (Vũ Đạo Đồng Bộ · LED · Spotlight)",
        "prompt": (
            "High-energy professional live music stage led by the locked lead singer at center foreground, backed by a coordinated ensemble of 6-10 professional dancers in clearly secondary supporting roles. "
            "Synchronized formation choreography, clean spacing, dynamic level changes and beat-matched dance moves; dancers remain behind or flanking the singer and never block, replace, imitate, or alter the lead singer's face, body, costume, or identity. "
            "Large LED wall with abstract motion graphics, moving-head spotlights, volumetric beams, tasteful stage haze, glossy reflective floor and energetic concert rim lighting. "
            "Cinematic music-video coverage alternates wide formation shots, medium lead-singer performance shots, low-angle hero shots and smooth crane or gimbal movement; no text, no logos, anatomically correct performers"
        ),
    },
    "concert_laser": {
        "label": "🎆 Đại Nhạc Hội Concert (Đèn Beam Laser · Khói Sân Khấu · Pháo Sáng)",
        "prompt": (
            "Grand live concert arena stage, sweeping volumetric laser light beams, dramatic warm gold and magenta spotlights, "
            "atmospheric stage mist, glowing crowd bokeh lights, cold sparkler fountains erupting on chorus drops"
        ),
    },
    "tet_spring_fest": {
        "label": "🌸 Sân Khấu Lễ Hội Xuân / Tết Rực Rỡ (Đèn Lồng · Hoa Mai Đào · Pháo Hoa)",
        "prompt": (
            "Festive Vietnamese Lunar New Year spring celebration stage, glowing red and golden silk lanterns, "
            "drifting yellow apricot and pink peach blossom petals, warm golden bokeh lights, dazzling celebratory fireworks in the night sky"
        ),
    },
    "acoustic_lounge": {
        "label": "🕯️ Phòng Trà Acoustic Ấm Áp (Micro Cổ Điển · Đèn Vàng Bokeh)",
        "prompt": (
            "Intimate luxury acoustic music lounge stage, classic vintage brass condenser microphone on stand, "
            "warm amber tungsten key light, creamy golden fairy-light bokeh, soft romantic haze"
        ),
    },
    "drone_sky_stage": {
        "label": "🛸 Sân Khấu Đêm & Đại Tiệc Drone Light Show 3D Trên Bầu Trời",
        "prompt": (
            "Spectacular open-air waterfront night stage beneath a vast starry sky illuminated by thousands of synchronized glowing 3D LED drones "
            "forming luminous celestial formations, shimmering neon reflections on water, cinematic rim lighting"
        ),
    },
    "neon_cyber_club": {
        "label": "⚡ Sân Khấu Cyberpunk Neon & Màn LED Tương Lai",
        "prompt": (
            "Futuristic cyberpunk neon concert stage, giant holographic LED backdrop, electric cyan and hot-pink rim lighting, "
            "glossy wet reflective floor, rhythmic neon light pulses and lens flares"
        ),
    },
    "ancient_lantern": {
        "label": "🏮 Cổ Trang Hoa Đăng & Trăng Đêm Lãng Mạn",
        "prompt": (
            "Poetic ancient East-Asian moonlit riverside pavilion, hundreds of glowing lotus lanterns floating on misty water, "
            "silver moonlight and warm lantern rim light, drifting blossom petals in gentle night breeze"
        ),
    },
    "sunset_rooftop": {
        "label": "🌅 Ngoại Cảnh Hoàng Hôn & Phố Đêm Điện Ảnh",
        "prompt": (
            "Cinematic panoramic city rooftop at golden-hour sunset transitioning into shimmering twilight city bokeh, "
            "anamorphic sun flare, gentle evening wind moving hair and outfit"
        ),
    },
    "story_intercut": {
        "label": "🎬 MV Điện Ảnh: Đan Xen Ca Sĩ Hát & Phim Ngắn Theo Lời Nhạc",
        "prompt": (
            "High-budget cinematic narrative music video alternating between emotional spotlight vocal performance "
            "and atmospheric real-life story scenes matching the song's lyrics, rich anamorphic lighting"
        ),
    },
}


def _resolve_stage_lighting_desc(preset_id: str) -> str:
    key = str(preset_id or "").strip().lower()
    if key and key in STAGE_LIGHTING_PRESETS:
        return STAGE_LIGHTING_PRESETS[key]["prompt"]
    return ""


def _build_auto_singer_wardrobe_spec(
    style_tpl: Optional[Dict[str, Any]],
    stage_lighting_preset: str = "",
    custom_clothing: str = "",
    song_hint: str = "",
) -> str:
    """
    Tự động thiết kế trang phục biểu diễn Ca Sĩ đồng bộ 100% với Style Phim Trường (76+ Style) + Sân Khấu + Chủ đề bài hát
    (thay thế hoàn toàn quần áo mặc ở nhà trong ảnh thẻ / selfie gốc của người dùng!).
    """
    explicit = (custom_clothing or "").strip()
    if explicit:
        return explicit

    st_name = _strip_accents((style_tpl or {}).get("name") or "")
    st_cat = str((style_tpl or {}).get("category") or "").lower()
    st_lock = _strip_accents((style_tpl or {}).get("style_lock_text") or "")
    preset = str(stage_lighting_preset or "").strip().lower()
    hint_norm = _strip_accents(song_hint or "")

    # 1. Cổ trang / Kiếm hiệp / Cung đấu / Tiên hiệp / Hoa đăng cổ đại
    if preset == "ancient_lantern" or any(k in st_name for k in ("co trang", "kiem hiep", "cung dau", "tien hiep", "thuy mac", "xuyen khong")):
        return (
            "luxurious flowing ancient royal embroidered silk robes with ornate golden/jade trims and traditional sash, "
            "tailored to the singer's exact gender and rendered in the scene's visual style"
        )
    # 2. Sử thi Việt Nam / Tranh Đông Hồ
    if any(k in st_name for k in ("su thi", "dong ho")):
        return (
            "regal traditional Vietnamese ceremonial brocade attire with golden lotus/dragon embroidery, "
            "tailored to the singer's exact gender"
        )
    # 3. Lễ hội Xuân / Tết Việt Nam
    if preset == "tet_spring_fest" or any(k in hint_norm for k in ("tet ", "xuan ", "giao thua", "nam moi")):
        return (
            "festive luxury Vietnamese Lunar New Year stage attire (bespoke crimson-and-gold embroidered brocade Ao Dai Cach Tan "
            "or festive velvet spring blazer ensemble tailored to the singer's exact gender)"
        )
    # 4. Hoài niệm thập niên 90 Việt Nam / Hồng Kông
    if any(k in st_name for k in ("thap nien 90", "retro 90", "hong kong")):
        return (
            "nostalgic 1990s vintage romantic cinema fashion (classic retro tailored blazer/vest over silk/vintage shirt "
            "matching 1990s Asian cinema aesthetics, tailored to the singer's exact gender)"
        )
    # 5. Cyberpunk / Sci-Fi / Tương lai Neon / Game AAA UE5
    if preset == "neon_cyber_club" or any(k in st_name for k in ("cyberpunk", "sci-fi", "unreal engine", "neon", "glassmorphism")):
        return (
            "futuristic high-fashion cyberpunk techwear stage jacket with glowing neon cyan-and-magenta accents and metallic trims, "
            "tailored to the singer's exact gender"
        )
    # 6. Kinh dị / Hắc ám / Gothic / Dark Fantasy
    if st_cat == "horror" or any(k in st_name for k in ("gothic", "dark fantasy", "hac am", "kinh di")):
        return (
            "dramatic dark-gothic obsidian velvet couture stage long-coat with silver filigree accents, "
            "tailored to the singer's exact gender"
        )
    # 7. Hoạt hình 3D Pixar / Anime / Ghibli / Manhwa / Spider-Verse / Người que / Claymation / LEGO
    if st_cat in ("anim_art", "stickman") or any(k in st_lock for k in ("pixar", "anime", "ghibli", "2d", "claymation", "lego", "felt")):
        return (
            "iconic star-performer stage outfit (sleek stylized concert jacket & signature stage accessories tailored to the singer's exact gender, "
            "rendered seamlessly in the exact art style of this visual universe)"
        )
    # 8. Phòng trà Acoustic / Nhạc trữ tình Bolero / Chữa lành
    if preset == "acoustic_lounge" or any(k in hint_norm for k in ("hoa sim", "bolero", "dem khuya", "phong tra", "tinh ca", "mua dem")):
        return (
            "refined luxury acoustic lounge stage attire (bespoke deep-velvet tailored suit blazer over a silk dress shirt "
            "or timeless elegant evening concert wear tailored to the singer's exact gender)"
        )
    # 9. Ngoại cảnh Hoàng hôn / Phố đêm điện ảnh
    if preset == "sunset_rooftop":
        return (
            "stylish modern cinematic designer trench coat & luxury smart-evening fashion tailored to the singer's exact gender"
        )
    # 10. Mặc định: Đại nhạc hội Concert / Drone Light Show Sân khấu lớn
    return (
        "high-fashion bespoke pop-star concert stage costume (tailored metallic/sequined designer stage blazer & luxury concert ensemble "
        "gleaming under stage spotlights, tailored to the singer's exact gender)"
    )


def _enrich_chars_with_auto_mv_wardrobe(
    chars: List[Dict[str, Any]],
    singer_muse_mode: bool,
    style_tpl: Optional[Dict[str, Any]],
    stage_lighting_preset: str,
    song_hint: str = "",
    locked_wardrobe: str = "",
    locked_wardrobe_2: str = "",
) -> List[Dict[str, Any]]:
    """Tạo bản sao danh sách nhân vật trong RAM có gắn sẵn trang phục biểu diễn khớp Style (hỗ trợ cả Đơn Ca & Song Ca Nam-Nữ)."""
    if not singer_muse_mode or not chars:
        return chars
    is_duet = len(chars) >= 2
    out_chars: List[Dict[str, Any]] = []
    for idx_c, c in enumerate(chars):
        c_copy = dict(c)
        if not (c_copy.get("clothing") or "").strip():
            if idx_c == 0 and locked_wardrobe and locked_wardrobe.strip():
                c_copy["clothing"] = locked_wardrobe.strip()
            elif idx_c == 1 and locked_wardrobe_2 and locked_wardrobe_2.strip():
                c_copy["clothing"] = locked_wardrobe_2.strip()
            else:
                base_w = _build_auto_singer_wardrobe_spec(style_tpl, stage_lighting_preset, "", song_hint)
                if is_duet:
                    c_copy["clothing"] = f"Coordinated duet stage attire matching this person's gender — {base_w}"
                else:
                    c_copy["clothing"] = base_w
        out_chars.append(c_copy)
    return out_chars


def _compose_master_stage_look_prompt(
    singers: Any,
    ratio: str,
    style_tpl: Optional[Dict[str, Any]],
    stage_lighting_preset: str = "",
) -> str:
    """Tạo prompt vẽ 'Ảnh Mẫu Ca Sĩ Mặc Đồ Sân Khấu Chuẩn (Master Stage Look)' cho cả Đơn Ca (1 người) & Song Ca (Đôi Nam-Nữ)."""
    from hhd_core.film_studio import compile_studio_locks

    char_list = singers if isinstance(singers, list) else ([singers] if isinstance(singers, dict) else [])
    if not char_list:
        char_list = [{"name": "Lead Singer", "clothing": ""}]

    stage_txt = _resolve_stage_lighting_desc(stage_lighting_preset)
    compiled = compile_studio_locks(
        style_tpl=style_tpl,
        characters=char_list,
        standing_sets=None,
        media_kind="image",
        include_char_refs=True,
    )
    orient = "vertical 9:16 portrait" if ratio == "9:16" else "horizontal 16:9 widescreen"

    if len(char_list) >= 2:
        c1, c2 = char_list[0], char_list[1]
        n1 = (c1.get("name") or "Singer 1").strip()
        n2 = (c2.get("name") or "Singer 2").strip()
        w1 = (c1.get("clothing") or "").strip() or _build_auto_singer_wardrobe_spec(style_tpl, stage_lighting_preset)
        w2 = (c2.get("clothing") or "").strip() or w1
        parts: List[str] = [
            f"MASTER DUET SINGER & COUPLE STAGE WARDROBE REFERENCE SHEET ({orient}): Clear, high-resolution cinematic waist-up side-by-side portrait of the two duet singers: {n1} (on the left) and {n2} (on the right).",
            f"EXACT DUAL FACIAL IDENTITY LOCK: {n1} (left) MUST preserve 100% of the exact facial features, gender, age, and hairstyle from Attached Photo #1 ({c1.get('ref') or '#1'}); "
            f"{n2} (right) MUST preserve 100% of the exact facial features, gender, age, and hairstyle from Attached Photo #2 ({c2.get('ref') or '#2'}).",
            f"COORDINATED DUET STAGE WARDROBE RESTYLING: Completely replace casual everyday shirts and room backgrounds from both selfies — dress {n1} in [{w1}] and dress {n2} in harmonious complementary stage attire [{w2}] matching each singer's exact gender and unified color palette.",
        ]
        if compiled["prefix"]:
            parts.append(compiled["prefix"])
        if stage_txt:
            parts.append(f"STAGE ENVIRONMENT & KEY LIGHTING: {stage_txt}, flattering rim light and soft optical bokeh.")
        parts.append(
            "Both singers stand gracefully side-by-side with warm, poised expressions and lips gently closed, sharp focus on both faces and complete upper-body duet stage costumes. Exactly two characters, no text, no captions, no watermark."
        )
        if compiled["suffix"]:
            parts.append(compiled["suffix"])
        raw_full = " ".join(p for p in parts if p)
    try:
        from hhd_core import prompt_master
        cleaned_full, _ = prompt_master.lint_and_fix_prompt_conflicts(raw_full, singer_muse_mode=bool(locals().get("singer_muse_mode", False)))
        return cleaned_full or raw_full
    except Exception:
        return raw_full

    lead_char = char_list[0]
    lead_name = (lead_char.get("name") or "the lead singer").strip()
    lead_outfit = (lead_char.get("clothing") or "").strip() or _build_auto_singer_wardrobe_spec(
        style_tpl, stage_lighting_preset
    )
    parts = [
        f"MASTER SINGER & STAGE WARDROBE REFERENCE SHEET ({orient}): Clear, high-resolution cinematic waist-up three-quarter portrait of {lead_name}.",
        "EXACT FACIAL IDENTITY LOCK: Preserve 100% of the exact facial structure, eyes, eyebrows, nose, lips, jawline, skin tone, exact gender, age, and hairstyle from the attached reference photo (#1).",
        f"COMPLETE STAGE WARDROBE RESTYLING: Completely replace any casual home shirt, everyday clothes, and room background from photo #1 — dress {lead_name} in this exact signature stage outfit with crisp, clear, repeatable tailoring, fabric texture, colors, and details: {lead_outfit}.",
    ]
    if compiled["prefix"]:
        parts.append(compiled["prefix"])
    if stage_txt:
        parts.append(f"STAGE ENVIRONMENT & KEY LIGHTING: {stage_txt}, flattering rim light and soft optical bokeh.")
    parts.append(
        "Poised, charismatic singer expression with lips gently closed, sharp focus on both facial features and complete upper-body costume design so all subsequent MV scenes can match this exact look. Single character only, no text, no captions, no watermark."
    )
    if compiled["suffix"]:
        parts.append(compiled["suffix"])
    raw_full = " ".join(p for p in parts if p)
    try:
        from hhd_core import prompt_master
        cleaned_full, _ = prompt_master.lint_and_fix_prompt_conflicts(raw_full, singer_muse_mode=bool(locals().get("singer_muse_mode", False)))
        return cleaned_full or raw_full
    except Exception:
        return raw_full


def _collect_char_refs_with_master(
    sl_chars: List[Dict[str, Any]],
    proj: Dict[str, Any],
    extra_refs: Optional[List[str]] = None,
    limit: int = 8,
) -> Tuple[List[str], str]:
    """
    Trả về (danh_sách_file_refs, tên_file_master_stage_ref_hợp_lệ):
      - Đơn ca (1 người): [Mặt thật #1, Mẫu đồ sân khấu #2]
      - Song ca cảnh hát riêng 1 người: [Mặt thật người hát #1, Mẫu đồ sân khấu #2]
      - Song ca cảnh hòa giọng 2 người: [Mặt thật Nam #1, Mặt thật Nữ #2, Mẫu đồ sân khấu đôi #3]
    """
    from backend import database

    out: List[str] = []
    master_ref = str(proj.get("master_stage_ref") or "").strip()
    valid_master = ""
    if master_ref and (database.REFS_DIR / master_ref).is_file():
        valid_master = master_ref

    for c in (sl_chars or []):
        r_name = str(c.get("ref") or "").strip()
        if r_name and r_name not in out:
            out.append(r_name)

    if sl_chars and valid_master and valid_master not in out:
        out.append(valid_master)

    for ex in (extra_refs or []):
        ex_s = str(ex or "").strip()
        if ex_s and ex_s not in out:
            out.append(ex_s)

    return out[:limit], valid_master


def _build_singer_lock_clause(
    chars: List[Dict[str, Any]],
    style_tpl: Optional[Dict[str, Any]],
    stage_lighting_preset: str,
    master_stage_ref: str = "",
    is_duet_project: bool = False,
) -> str:
    """Sinh câu khóa mặt & trang phục chính xác cho cảnh Đơn ca (1 người) hoặc Song ca (1 người hát lẻ vs 2 người hòa giọng)."""
    if not chars:
        return ""
    if len(chars) >= 2:
        c1, c2 = chars[0], chars[1]
        n1, r1 = (c1.get("name") or "Singer 1").strip(), (c1.get("ref") or "#1").strip()
        n2, r2 = (c2.get("name") or "Singer 2").strip(), (c2.get("ref") or "#2").strip()
        w1 = (c1.get("clothing") or "").strip() or _build_auto_singer_wardrobe_spec(style_tpl, stage_lighting_preset)
        w2 = (c2.get("clothing") or "").strip() or w1
        ms_note = (
            f" and matching their coordinated duet stage costumes in Attached Stage Sheet ({master_stage_ref})"
            if master_stage_ref
            else ""
        )
        return (
            f"DUET TWO-SINGER IDENTITY & STAGE WARDROBE LOCK: Feature BOTH duet singers together in this shot — "
            f"{n1} ({c1.get('tag') or 'SINGER_1'}, matching Attached Portrait #1 `{r1}` in exact face, gender, age, and hairstyle, wearing {w1}) AND "
            f"{n2} ({c2.get('tag') or 'SINGER_2'}, matching Attached Portrait #2 `{r2}` in exact face, gender, age, and hairstyle, wearing {w2}){ms_note}!"
        )

    lead_c = chars[0]
    lead_name = (lead_c.get("name") or "Lead Singer").strip()
    lead_tag = (lead_c.get("tag") or "SINGER").strip()
    lead_ref = (lead_c.get("ref") or "#1").strip()
    eff_outfit = (lead_c.get("clothing") or "").strip() or _build_auto_singer_wardrobe_spec(style_tpl, stage_lighting_preset)
    solo_guard = (
        f" SOLO PERFORMER FRAMING: Feature ONLY {lead_name} as the single performer in this shot (do NOT include the other duet partner in this frame)."
        if is_duet_project
        else ""
    )
    if master_stage_ref:
        return (
            f"DUAL-ANCHOR SINGER FACE & STAGE WARDROBE LOCK: Attached Image #1 (`{lead_ref}`) locks 100% of {lead_name} ({lead_tag})'s exact real facial features, gender, age, and hairstyle; "
            f"Attached Stage Sheet (`{master_stage_ref}`) locks {lead_name}'s exact stage outfit, colors, and embroidery ({eff_outfit}).{solo_guard}"
        )
    return (
        f"SINGER FACE LOCK + STAGE WARDROBE TRANSFORMATION: Feature {lead_name} ({lead_tag}, matching Attached Portrait #1 `{lead_ref}` in exact face, gender, age, and hairstyle), "
        f"dressed in {eff_outfit} (replacing any casual home shirt or room background from the reference photo).{solo_guard}"
    )


def _compose_full_image_prompt(
    raw_prompt: str,
    ratio: str,
    style_tpl: Optional[Dict[str, Any]],
    chars: List[Dict[str, Any]],
    subtitle: str = "",
    standing_sets: Optional[List[Dict[str, Any]]] = None,
    singer_muse_mode: bool = False,
    stage_lighting_preset: str = "",
    master_stage_ref: str = "",
    is_duet_project: bool = False,
) -> str:
    from hhd_core.film_studio import compile_studio_locks

    compiled = compile_studio_locks(
        style_tpl=style_tpl,
        characters=chars if not singer_muse_mode else None,
        standing_sets=standing_sets,
        media_kind="image",
        include_char_refs=not singer_muse_mode,
    )
    parts: List[str] = []
    if compiled["prefix"]:
        parts.append(compiled["prefix"])
    if singer_muse_mode and chars:
        parts.append(_build_singer_lock_clause(chars, style_tpl, stage_lighting_preset, master_stage_ref, is_duet_project))
    stage_lighting_txt = _resolve_stage_lighting_desc(stage_lighting_preset) if singer_muse_mode else ""
    if stage_lighting_txt:
        parts.append(f"MV STAGE & LIGHTING ATMOSPHERE: {stage_lighting_txt}.")
    parts.append(_sanitize_muse_english_prompt(raw_prompt, singer_muse_mode=singer_muse_mode))
    clean_sub = re.sub(r"\s+", " ", (subtitle or "").strip())
    if singer_muse_mode:
        if clean_sub:
            parts.append(
                f'MUSIC VIDEO LYRIC EMOTION & PERFORMANCE: Expressive cinematic MV framing capturing the mood of the sung lyric: "{clean_sub[:260]}".'
            )
        else:
            parts.append(
                "INSTRUMENTAL MUSIC SECTION: Atmospheric stage lighting and visual spectacle (singer lips gently relaxed/closed, no singing)."
            )
    elif clean_sub:
        parts.append(
            f'SPOKEN VOICEOVER CONTEXT TO DRAMATIZE (illustrate the concrete real-life situation, objects, and emotion of this spoken line; '
            f'NEVER show a podcast host or studio microphone): "{clean_sub[:260]}".'
        )
    orient = "vertical 9:16 portrait composition" if ratio == "9:16" else "horizontal 16:9 widescreen cinematic composition"
    parts.append(f"Single clean high-resolution illustration/photograph in {orient}, no text, no captions, no speech bubbles, no watermark.")
    if compiled["suffix"]:
        parts.append(compiled["suffix"])
    raw_full = " ".join(p for p in parts if p)
    try:
        from hhd_core import prompt_master
        cleaned_full, _ = prompt_master.lint_and_fix_prompt_conflicts(raw_full, singer_muse_mode=bool(locals().get("singer_muse_mode", False)))
        return cleaned_full or raw_full
    except Exception:
        return raw_full


_CAMERA_MOTIONS = (
    "Slow cinematic dolly-in with shallow depth of field and atmospheric light rays",
    "Smooth horizontal tracking camera movement following expressive character action",
    "Gentle crane push-in revealing rich environmental depth and emotion",
    "Steady cinematic medium-to-close framing with natural environmental motion and lighting shifts",
)

_CJK_NOISE_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")


def _sanitize_muse_english_prompt(text: str, singer_muse_mode: bool = False) -> str:
    """Làm sạch ký tự CJK lạ lọt vào prompt tiếng Anh & làm mềm từ khóa dễ chạm bộ lọc từ chối của Meta Muse."""
    s = str(text or "").strip()
    if not s:
        return ""
    try:
        from hhd_core import prompt_master
        s = prompt_master.soften_sensitive_terms(_CJK_NOISE_RE.sub(" ", s))
    except Exception:
        s = _CJK_NOISE_RE.sub(" ", s)
    s = re.sub(r"\bexplosive\b", "vibrant high-energy", s, flags=re.IGNORECASE)
    s = re.sub(r"\bexplosion(?:s)?\b", "radiant light burst", s, flags=re.IGNORECASE)
    if singer_muse_mode:
        s = re.sub(r"\bextreme\s+close-?up\b", "cinematic medium close-up", s, flags=re.IGNORECASE)
        s = re.sub(r"\btight\s+close-?up\s+on\s+(?:his|her|their)\s+face\b", "expressive medium portrait framing", s, flags=re.IGNORECASE)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def _build_default_motion_prompt(
    raw_prompt: str,
    subtitle: str = "",
    clip_dur: int = 10,
    scene_idx: int = 1,
) -> str:
    base = (raw_prompt or "").strip().rstrip(".")
    clean_sub = re.sub(r"\s+", " ", (subtitle or "").strip())
    if not base:
        base = (
            f'Concrete real-life visual scene dramatizing: "{clean_sub[:220]}"'
            if clean_sub
            else "Dramatic cinematic storytelling scene with rich lighting and emotion"
        )
    # Nếu prompt đã có sẵn mốc giây (0-3s / 0–2s...) thì giữ nguyên
    if re.search(r"\b0\s*[-–]\s*[2345]\s*s", base, re.IGNORECASE):
        return base
    cam = _CAMERA_MOTIONS[(max(1, scene_idx) - 1) % len(_CAMERA_MOTIONS)]
    sub_hint = f' matching the spoken moment "{clean_sub[:160]}"' if clean_sub else ""
    if int(clip_dur) <= 5:
        return (
            f"{base}. Camera & Motion (5s): {cam}; "
            f"0–2s: Establish specific setting, props, and character posture{sub_hint}; "
            "2–5s: Clear physical action, emotional reaction, and environmental motion settling into a clean end frame."
        )
    return (
        f"{base}. Camera & Motion (10s): {cam}; "
        f"0–3s: Establish specific setting, props, and initial character action{sub_hint}; "
        "3–7s: Expressive physical interaction, emotional turning point, and camera tracking advancing the exact situation; "
        "7–10s: Settle smoothly into a composed cinematic frame reflecting the emotional outcome."
    )


def _compose_full_video_prompt(
    raw_video_prompt: str,
    raw_image_prompt: str,
    ratio: str,
    clip_dur: int,
    style_tpl: Optional[Dict[str, Any]],
    chars: List[Dict[str, Any]],
    scene_idx: int = 1,
    use_i2v_first_frame: bool = False,
    chain_continuity: bool = False,
    subtitle: str = "",
    singer_muse_mode: bool = False,
    stage_lighting_preset: str = "",
    key_reason: str = "",
    master_stage_ref: str = "",
    is_duet_project: bool = False,
) -> str:
    dur_val = 5 if int(clip_dur or 10) <= 5 else 10
    orient = "vertical 9:16 portrait" if ratio == "9:16" else "horizontal 16:9 widescreen"
    parts: List[str] = [
        f"Create an exact {dur_val}-second high-resolution cinematic {'music video' if singer_muse_mode else 'video'} clip in {orient} ({ratio}) aspect ratio."
    ]
    if singer_muse_mode and chars and not use_i2v_first_frame:
        parts.append(_build_singer_lock_clause(chars, style_tpl, stage_lighting_preset, master_stage_ref, is_duet_project))
    if use_i2v_first_frame:
        if singer_muse_mode and chars:
            names_joined = " and ".join((c.get("name") or "singer").strip() for c in chars[:2])
            parts.append(
                f"FIRST-FRAME I2V + SINGER IDENTITY ANCHOR: Use Attached Image #1 as the exact starting frame of this scene, "
                f"and keep {names_joined}'s facial appearance and stage costume 100% consistent with the attached singer reference portraits throughout all head turns and camera motion."
            )
        else:
            parts.append(
                "FIRST-FRAME IMAGE-TO-VIDEO ANCHOR: Use the first attached image as the exact starting frame. "
                "Maintain consistent character appearance, hairstyle, wardrobe, lighting, and environment from that image, "
                "bringing the scene smoothly to life with natural physics and cinematic camera movement."
            )
    elif chain_continuity:
        parts.append(
            "CHARACTER & STYLE CONTINUITY: Keep consistent character appearance, hairstyle, clothing, and visual art style "
            "from the attached reference frame, while immediately enacting the NEW camera angle, lighting pulse, and action of THIS scene."
        )

    from hhd_core.film_studio import compile_studio_locks

    compiled = compile_studio_locks(
        style_tpl=style_tpl,
        characters=(chars if (not use_i2v_first_frame and not singer_muse_mode) else None),
        standing_sets=None,
        media_kind="video",
        include_char_refs=(not use_i2v_first_frame and not singer_muse_mode),
    )
    if compiled["prefix"]:
        parts.append(compiled["prefix"])

    stage_lighting_txt = _resolve_stage_lighting_desc(stage_lighting_preset) if singer_muse_mode else ""
    if stage_lighting_txt:
        drop_boost = (
            " Vibrant high-energy chorus lighting surge with dynamic sweeping spotlight beams, lens flares, and rich atmospheric particles synced to the beat!"
            if key_reason in ("drop", "climax")
            else " Rhythmic concert lighting pulses, cinematic rim light, and rich bokeh depth."
        )
        parts.append(f"MV STAGE & LIGHTING CHOREOGRAPHY: {stage_lighting_txt}.{drop_boost}")

    clean_sub = re.sub(r"\s+", " ", (subtitle or "").strip())
    sanitized_img_p = _sanitize_muse_english_prompt(raw_image_prompt, singer_muse_mode=singer_muse_mode)
    sanitized_vid_p = _sanitize_muse_english_prompt(raw_video_prompt, singer_muse_mode=singer_muse_mode)
    core_motion = sanitized_vid_p or _build_default_motion_prompt(
        sanitized_img_p, clean_sub, clip_dur=dur_val, scene_idx=scene_idx
    )
    parts.append(core_motion)

    if singer_muse_mode:
        if clean_sub and chars:
            parts.append(
                f'LIVE SINGER MV VOCAL PERFORMANCE: The singer performs and sings passionately to the music beat with natural, rhythmic singing mouth movements, '
                f'expressive facial emotion, soulful eyes, and graceful head/body sway matching the lyric mood: "{clean_sub[:240]}". '
                "Dynamic professional MV camera movement (smooth dolly/orbit/tracking) and vibrant stage lighting. Zero burnt-in text, no subtitles, no watermarks."
            )
        else:
            parts.append(
                "INSTRUMENTAL / CINEMATIC MV B-ROLL RULE: Pure musical beat / atmospheric visual cutaway — if any person appears, keep lips gently relaxed/closed "
                "(NO singing mouth movement), emphasizing soulful eyes, dramatic silhouette, rhythmic stage lighting, and sweeping camera motion. "
                "Zero burnt-in text, no subtitles, no watermarks."
            )
    else:
        if clean_sub:
            parts.append(
                f'VOICEOVER MEANING TO ENACT VISUALLY: "{clean_sub[:260]}" — concretely dramatize the real-life actions, objects, and emotions '
                "spoken in this exact line (NEVER depict a podcast host, studio mic, or talking head)."
            )
        parts.append(
            "VOICEOVER NARRATION RULE: Characters act out the situation with natural emotion, expressive eyes, and physical body language, "
            "keeping natural facial expressions (avoid direct-to-camera talking-head monologue). "
            "Silent visual B-roll without burnt-in subtitles, no text overlays, no watermarks."
        )
    if compiled["suffix"]:
        parts.append(compiled["suffix"])
    raw_full = " ".join(p for p in parts if p)
    try:
        from hhd_core import prompt_master
        cleaned_full, _ = prompt_master.lint_and_fix_prompt_conflicts(raw_full, singer_muse_mode=bool(locals().get("singer_muse_mode", False)))
        return cleaned_full or raw_full
    except Exception:
        return raw_full


# ==============================================================================
# BỘ TĂNG TỐC TURBO CHO VIDEO DÀI (>15–60+ PHÚT) & COMBO 3 CHẾ ĐỘ VOICE -> VIDEO:
#   1. Smart Hook & Beat Pacing (Tự chỉnh nhịp chuẩn 5s/10s cho Full Video & Hybrid)
#   2. 2x2 Storyboard Grid Turbo (Vẽ gộp 4 cảnh trong 1 lượt gửi Muse -> Tự cắt 4 ảnh Full HD)
#   3. Hardware GPU Encoder (RTX NVENC / Intel QSV / AMD AMF) + Đa luồng + Render Cuốn Chiếu Ngầm
# ==============================================================================

_cached_hw_encoder: Optional[Tuple[str, List[str], int]] = None
_hw_enc_lock = threading.Lock()
_prewarm_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="hhd_vs_prewarm")
_prewarmed_keys: Set[str] = set()
_prewarmed_guard = threading.Lock()


def _effective_sec_at(
    pos_sec: float,
    total_dur: float,
    sec_per_slide: float,
    production_mode: str = "slide",
    video_clip_dur: int = 10,
    hybrid_hook_sec: float = 30.0,
    music_mv_mode: bool = False,
) -> float:
    """Tính nhịp giây/cảnh tại thời điểm pos_sec theo Chế độ sản xuất (slide / hybrid / full_video) & MV Beat-Sync."""
    p_mode = (production_mode or "slide").strip().lower()
    clip_d = 5.0 if int(video_clip_dur or 10) <= 5 else 10.0

    if p_mode == "full_video":
        if sec_per_slide and sec_per_slide > 0.5:
            return max(3.5, min(13.5, float(sec_per_slide)))
        return 4.6 if clip_d <= 5.0 else (7.8 if music_mv_mode else 8.8)

    if p_mode == "hybrid":
        eff_hook = min(max(10.0, float(hybrid_hook_sec or 30.0)), max(12.0, total_dur * 0.45))
        if pos_sec < eff_hook:
            return 4.6 if clip_d <= 5.0 else (7.5 if music_mv_mode else 8.0)

    if sec_per_slide and sec_per_slide > 0.5:
        return max(3.0, min(45.0, float(sec_per_slide)))
    if music_mv_mode:
        # Nhịp MV Ca nhạc chuẩn 2 ô nhịp (2 bars ~ 4.8s - 5.6s ở 90-130 BPM)
        return 5.0 if total_dur <= 420.0 else 6.5
    if total_dur <= 360.0:
        return 6.5
    if total_dur <= 900.0:
        return 6.5 if pos_sec < 120.0 else 12.0
    # Video dài > 15 phút: 3 phút đầu nhịp dồn dập 6.5s (Hook), phút 3-10 nhịp 14s, từ phút 10+ giãn nhịp 20s
    if pos_sec < 180.0:
        return 6.5
    if pos_sec < 600.0:
        return 14.0
    return 20.0


def _estimate_slide_count(
    total_dur: float,
    sec_per_slide: float,
    production_mode: str = "slide",
    video_clip_dur: int = 10,
    hybrid_hook_sec: float = 30.0,
    music_mv_mode: bool = False,
) -> int:
    if total_dur <= 0:
        return 1
    p_mode = (production_mode or "slide").strip().lower()
    if sec_per_slide and sec_per_slide > 0.5 and p_mode == "slide":
        return max(1, int(round(total_dur / max(3.0, float(sec_per_slide)))))
    pos = 0.0
    cnt = 0
    while pos < total_dur - 1.0:
        pos += _effective_sec_at(pos, total_dur, sec_per_slide, p_mode, video_clip_dur, hybrid_hook_sec, music_mv_mode)
        cnt += 1
    return max(1, cnt)


def _compose_grid_2x2_prompt(
    group_slides: List[Dict[str, Any]],
    ratio: str,
    style_tpl: Optional[Dict[str, Any]],
    chars: List[Dict[str, Any]],
    singer_muse_mode: bool = False,
    stage_lighting_preset: str = "",
    master_stage_ref: str = "",
) -> str:
    """Ghép tối đa 4 phân cảnh thành 1 lệnh vẽ bảng 2x2 sắc nét đồng nhất 100% mặt ca sĩ & trang phục sân khấu."""
    header_parts: List[str] = []
    if style_tpl:
        if style_tpl.get("style_lock_enabled") and style_tpl.get("style_lock_text"):
            header_parts.append(f"STYLE LOCK: {style_tpl['style_lock_text'].strip()}")
        if style_tpl.get("char_lock_enabled") and style_tpl.get("char_lock_text") and not singer_muse_mode:
            header_parts.append(f"CHARACTER LOCK: {style_tpl['char_lock_text'].strip()}")

    if singer_muse_mode and chars:
        if len(chars) >= 2:
            c1, c2 = chars[0], chars[1]
            header_parts.append(
                f"DUET MULTI-SINGER & WARDROBE LOCK: Attached Portrait `{c1.get('ref')}` = {c1.get('name')} ({c1.get('tag')}, wearing {c1.get('clothing')}); "
                f"Attached Portrait `{c2.get('ref')}` = {c2.get('name')} ({c2.get('tag')}, wearing {c2.get('clothing')})"
                + (f"; Attached Couple Stage Sheet `{master_stage_ref}` locks both stage outfits!" if master_stage_ref else "!")
                + " Strictly place ONLY the specified singer(s) in each quadrant!"
            )
        else:
            lead_c = chars[0]
            lead_name = (lead_c.get("name") or "Lead Singer").strip()
            lead_ref = (lead_c.get("ref") or "#1").strip()
            lead_outfit = (lead_c.get("clothing") or "").strip() or _build_auto_singer_wardrobe_spec(style_tpl, stage_lighting_preset)
            if master_stage_ref:
                header_parts.append(
                    f"DUAL-ANCHOR SINGER & WARDROBE LOCK ACROSS ALL SINGER PANELS: Reference Image #1 ({lead_ref}) locks 100% of {lead_name}'s exact real face, eyes, gender, age, and hairstyle; "
                    f"Reference Image #2 ({master_stage_ref}) locks 100% of {lead_name}'s exact stage costume, colors, and embroidery ({lead_outfit})!"
                )
            else:
                header_parts.append(
                    f"SINGER IDENTITY & STAGE WARDROBE LOCK: Keep 100% of {lead_name}'s exact real face, gender, age, and hairstyle from Reference Image #1 ({lead_ref}), "
                    f"dressed identically across all singer panels in: {lead_outfit} (completely replacing any casual shirt from #1)!"
                )
        st_txt = _resolve_stage_lighting_desc(stage_lighting_preset)
        if st_txt:
            header_parts.append(f"UNIFIED MV STAGE & LIGHTING: {st_txt}.")
    elif chars:
        specs = [
            f"{c['name']} ({c['tag']}) = {c['ref']}" + (f" [{c['clothing']}]" if c.get("clothing") else "")
            for c in chars
            if c.get("name") and c.get("ref")
        ]
        if specs:
            header_parts.append(
                "CHARACTER REFERENCES: "
                + "; ".join(specs)
                + ". Keep exact facial identity and outfit consistency across all 4 panels."
            )

    padded = list(group_slides[:4])
    while len(padded) < 4:
        padded.append(padded[-1])

    orient = "vertical 9:16 portrait" if ratio == "9:16" else "horizontal 16:9 widescreen"
    slot_names = [
        "Panel 1 (Top-Left quadrant)",
        "Panel 2 (Top-Right quadrant)",
        "Panel 3 (Bottom-Left quadrant)",
        "Panel 4 (Bottom-Right quadrant)",
    ]
    panel_lines = []
    for idx_slot, sl in enumerate(padded):
        raw_p = _sanitize_muse_english_prompt((sl.get("prompt") or "Cinematic storytelling scene").strip(), singer_muse_mode=singer_muse_mode)
        sub_s = re.sub(r"\s+", " ", (sl.get("subtitle") or "").strip())
        if singer_muse_mode and chars:
            q_chars = _match_chars_for_slides([sl], chars)
            if len(q_chars) >= 2:
                n_both = f"{q_chars[0].get('name')} & {q_chars[1].get('name')}"
                act_tag = f'[DUET TWO-SHOT featuring BOTH {n_both} in their locked stage costumes, {"singing together in harmony" if sub_s else "standing gracefully with lips closed"}] '
            elif len(q_chars) == 1:
                solo_n = (q_chars[0].get("name") or "Singer").strip()
                only_guard = " ONLY (solo shot, no other singer)" if len(chars) >= 2 else ""
                act_tag = f'[Featuring {solo_n}{only_guard} matching exact Portrait `{q_chars[0].get("ref")}` & locked Stage Costume, {"singing passionately" if sub_s else "lips gently closed in poised gaze"}] '
            else:
                act_tag = "[Pure stage/scenery cutaway ONLY — NO person/singer in this panel] "
            panel_lines.append(f"{slot_names[idx_slot]}: {act_tag}{raw_p}")
        elif sub_s:
            panel_lines.append(f'{slot_names[idx_slot]}: {raw_p} (dramatizing spoken meaning: "{sub_s[:140]}")')
        else:
            panel_lines.append(f"{slot_names[idx_slot]}: {raw_p}")

    grid_instruction = (
        f"Generate ONE high-resolution {orient} image divided cleanly into an exact 2x2 grid of 4 equal rectangular panels "
        f"(2 columns by 2 rows, edge-to-edge full-bleed panels with NO outer margins, NO thick borders, NO text, NO numbers, NO labels, NO watermarks). "
        + (" ".join(header_parts) + " " if header_parts else "")
        + "Each quadrant depicts a distinct sequential moment: "
        + " | ".join(panel_lines)
    )
    if style_tpl and style_tpl.get("negative_enabled") and style_tpl.get("negative_text"):
        grid_instruction += f" Avoid: {style_tpl['negative_text'].strip()}."
    return grid_instruction


def _split_grid_2x2_to_slides(
    grid_img_path: str,
    slides_dir: Path,
    slot_to_slide_indices: Dict[int, List[int]],
    ratio: str,
) -> Dict[int, str]:
    """Cắt ảnh 2x2 từ Muse thành 4 bức ảnh Full HD độc lập, tự gọt sạch viền rãnh ở giữa & làm nét."""
    from PIL import Image, ImageFilter

    slides_dir.mkdir(parents=True, exist_ok=True)
    target_w, target_h = (1080, 1920) if ratio == "9:16" else (1920, 1080)
    out_map: Dict[int, str] = {}

    with Image.open(grid_img_path) as im:
        im_rgb = im.convert("RGB")
        W, H = im_rgb.size
        half_w = W / 2.0
        half_h = H / 2.0
        # Tự gọt nhẹ 1.8% mép rãnh chia ô ở giữa và 0.8% mép ngoài để triệt tiêu hoàn toàn vạch kẻ khung (nếu có)
        in_x = max(2.0, half_w * 0.022)
        in_y = max(2.0, half_h * 0.022)
        out_x = max(1.0, half_w * 0.008)
        out_y = max(1.0, half_h * 0.008)

        boxes = {
            0: (int(round(out_x)), int(round(out_y)), int(round(half_w - in_x)), int(round(half_h - in_y))),
            1: (int(round(half_w + in_x)), int(round(out_y)), int(round(W - out_x)), int(round(half_h - in_y))),
            2: (int(round(out_x)), int(round(half_h + in_y)), int(round(half_w - in_x)), int(round(H - out_y))),
            3: (int(round(half_w + in_x)), int(round(half_h + in_y)), int(round(W - out_x)), int(round(H - out_y))),
        }

        resample_lanczos = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
        uid = uuid.uuid4().hex[:6]

        for slot_i, slide_idxs in slot_to_slide_indices.items():
            if not slide_idxs:
                continue
            bx = boxes.get(slot_i, boxes[0])
            quad = im_rgb.crop(bx)
            # Căn chuẩn tỷ lệ đích (cover crop) rồi upscale sắc nét lên Full HD
            qw, qh = quad.size
            target_ar = target_w / float(target_h)
            cur_ar = qw / float(max(1, qh))
            if abs(cur_ar - target_ar) > 0.03:
                if cur_ar > target_ar:
                    new_w = int(round(qh * target_ar))
                    left = max(0, (qw - new_w) // 2)
                    quad = quad.crop((left, 0, left + new_w, qh))
                else:
                    new_h = int(round(qw / target_ar))
                    top = max(0, (qh - new_h) // 2)
                    quad = quad.crop((0, top, qw, top + new_h))

            resized = quad.resize((target_w, target_h), resample_lanczos)
            sharpened = resized.filter(ImageFilter.UnsharpMask(radius=1.1, percent=110, threshold=3))

            for s_idx in slide_idxs:
                dest = slides_dir / f"slide_{int(s_idx):03d}_g{slot_i}_{uid}.jpg"
                sharpened.save(str(dest), format="JPEG", quality=94, subsampling=0)
                out_map[int(s_idx)] = str(dest)

    return out_map


def _detect_fast_h264_encoder() -> Tuple[str, List[str], int]:
    """Tự động phát hiện GPU NVIDIA NVENC / Intel QSV / AMD AMF để dựng video nhanh gấp 8-12 lần."""
    global _cached_hw_encoder
    with _hw_enc_lock:
        if _cached_hw_encoder is not None:
            return _cached_hw_encoder

        ffmpeg = _get_bin("ffmpeg")
        candidates = [
            ("h264_nvenc", ["-c:v", "h264_nvenc", "-preset", "p2", "-cq", "21", "-b:v", "0", "-pix_fmt", "yuv420p"], 4),
            ("h264_qsv", ["-c:v", "h264_qsv", "-global_quality", "21", "-pix_fmt", "nv12"], 4),
            ("h264_amf", ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "21", "-qp_p", "21"], 4),
        ]
        for enc_name, enc_args, workers in candidates:
            try:
                p = subprocess.run(
                    [
                        ffmpeg, "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1:r=30",
                        "-frames:v", "1",
                        *enc_args,
                        "-f", "null", "-",
                    ],
                    capture_output=True,
                    creationflags=_CREATE_NO_WINDOW,
                    timeout=6,
                )
                if p.returncode == 0:
                    _cached_hw_encoder = (enc_name, enc_args, workers)
                    return _cached_hw_encoder
            except Exception:
                continue

        cpu_workers = min(8, max(2, (os.cpu_count() or 4) // 2))
        _cached_hw_encoder = (
            "libx264",
            ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p"],
            cpu_workers,
        )
        return _cached_hw_encoder


# ==============================================================================
# XƯỞNG ĐỒNG BỘ NHÂN VẬT THÔNG MINH (PHƯƠNG ÁN 2: UPLOAD TRỰC TIẾP + AI AUTO-CAST TỪ VOICE)
# ==============================================================================

_char_bank_lock = threading.RLock()
_autocast_jobs: Dict[str, Dict[str, Any]] = {}
_autocast_lock = threading.RLock()

_PURE_SCENERY_HINTS = (
    "no people", "nobody", "empty room", "empty street", "exterior shot of house",
    "landscape only", "scenery only", "aerial view of city", "close-up of a letter",
    "close-up of a clock", "close-up of documents", "uninhabited",
)


def _strip_accents(s: str) -> str:
    txt = unicodedata.normalize("NFD", str(s or "")).replace("đ", "d").replace("Đ", "D")
    return "".join(ch for ch in txt if unicodedata.category(ch) != "Mn").lower()


def _slug_char_tag(raw: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "_", _strip_accents(raw)).strip("_").upper()
    return clean[:20] if clean else f"CHAR_{uuid.uuid4().hex[:4].upper()}"


def _read_char_bank() -> List[Dict[str, Any]]:
    with _char_bank_lock:
        if not _CHAR_BANK_FILE.exists():
            return []
        try:
            data = json.loads(_CHAR_BANK_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def _write_char_bank(chars: List[Dict[str, Any]]) -> None:
    with _char_bank_lock:
        _DATA_DIR.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(chars, ensure_ascii=False, indent=2)
        for attempt in range(6):
            tmp = _CHAR_BANK_FILE.with_name(f"character_bank.{os.getpid()}.{attempt}.tmp")
            try:
                tmp.write_text(payload, encoding="utf-8")
                os.replace(tmp, _CHAR_BANK_FILE)
                return
            except PermissionError:
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass
                time.sleep(0.05 * (attempt + 1))
        _CHAR_BANK_FILE.write_text(payload, encoding="utf-8")


def _match_chars_for_slides(target_slides: List[Dict[str, Any]], selected_chars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Chọn lọc chính xác các nhân vật thực sự xuất hiện trong cảnh (hoặc cụm 4 cảnh 2x2):
      1. Ưu tiên char_tags đã được AI hoặc người dùng gắn trên từng slide.
      2. Quét tên / biệt danh / tag không dấu trong prompt & phụ đề.
      3. Nếu cảnh là phong cảnh/đồ vật thuần túy (char_tags == [] rõ ràng hoặc có từ khóa không người) -> trả [] để không nhét nhầm mặt người!
      4. Nếu cảnh có con người nhưng không nêu tên riêng -> dùng dàn nhân vật chính đã chọn (tối đa 6 ảnh).
    """
    valid_chars = [c for c in (selected_chars or []) if c.get("ref")]
    if not valid_chars or not target_slides:
        return []

    by_tag = {str(c.get("tag") or "").upper(): c for c in valid_chars if c.get("tag")}
    by_id = {str(c.get("id") or ""): c for c in valid_chars if c.get("id")}

    matched_ids: List[str] = []
    any_untagged_human_slide = False

    for sl in target_slides:
        explicit_tags = sl.get("char_tags")
        if isinstance(explicit_tags, list):
            local_explicit_hit = False
            for t in explicit_tags:
                t_str = str(t or "").strip()
                c_found = by_id.get(t_str) or by_tag.get(t_str.upper()) or by_tag.get(_slug_char_tag(t_str))
                if c_found and c_found["id"] not in matched_ids:
                    matched_ids.append(c_found["id"])
                    local_explicit_hit = True
            # Nếu AI trả mảng có phần tử (VD: ["SINGER"], ["LEAD"]) nhưng lệch tên TAG thực tế -> gán thẳng vào nhân vật chính #1!
            if explicit_tags and not local_explicit_hit and valid_chars:
                first_cid = valid_chars[0]["id"]
                if first_cid not in matched_ids:
                    matched_ids.append(first_cid)
            # Chỉ khi explicit_tags == [] rỗng thực sự (cảnh đại cảnh không người) mới bỏ qua nhân vật
            continue

        combined_norm = _strip_accents(f"{sl.get('prompt') or ''} {sl.get('subtitle') or ''}")
        if any(h in combined_norm for h in _PURE_SCENERY_HINTS):
            continue

        local_hit = False
        for c in valid_chars:
            c_name_norm = _strip_accents(c.get("name") or "")
            c_tag_norm = _strip_accents(c.get("tag") or "").replace("_", " ")
            tokens = [tok for tok in re.split(r"[\s,/()-]+", c_name_norm) if len(tok) >= 3]
            if (c_name_norm and len(c_name_norm) >= 2 and c_name_norm in combined_norm) or (
                c_tag_norm and len(c_tag_norm) >= 3 and c_tag_norm in combined_norm
            ) or any(re.search(rf"\b{re.escape(tok)}\b", combined_norm) for tok in tokens):
                if c["id"] not in matched_ids:
                    matched_ids.append(c["id"])
                local_hit = True

        if not local_hit:
            any_untagged_human_slide = True

    if matched_ids:
        id_set = set(matched_ids)
        return [c for c in valid_chars if c["id"] in id_set][:6]

    if any_untagged_human_slide:
        return valid_chars[:6]

    return []


def _enqueue_portrait_tasks_for_chars(
    char_entries: List[Dict[str, Any]],
    style_desc: str,
    ratio: str,
) -> int:
    """Đẩy các lệnh vẽ chân dung nhân vật chuẩn tham chiếu vào Muse Image chạy song song."""
    from backend import database, server, muse_worker

    if not char_entries:
        return 0

    portraits_dir = _VS_OUT_ROOT / "_cast_portraits"
    portraits_dir.mkdir(parents=True, exist_ok=True)
    now = database.now_iso()
    batch_id = f"batch_cast_{uuid.uuid4().hex[:8]}"
    use_ratio = ratio if ratio in ("9:16", "16:9") else "9:16"

    with database._db_lock:
        conn = database.get_conn()
        try:
            conn.execute(
                """
                INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                VALUES (?, 'image', NULL, ?, 4, 4, ?, ?, 0, ?)
                """,
                (batch_id, use_ratio, str(portraits_dir), now, "[VoiceSlide] Chân Dung Nhân Vật Mẫu"),
            )
            for idx, ch in enumerate(char_entries, start=1):
                p_prompt = (
                    ch.get("_portrait_prompt")
                    or f"Clear half-body character reference portrait of {ch.get('name')}: {ch.get('clothing') or 'distinctive expressive face and outfit'}"
                )
                full_p = (
                    f"{p_prompt}. Visual style: {style_desc}. "
                    "Clean softly-lit cinematic background, sharp focus on face, eyes, hairstyle, age, and signature outfit, "
                    "single character only, front three-quarter view, NO text, NO letters, NO watermark, NO split screen."
                )
                tid = f"task_{uuid.uuid4().hex[:10]}"
                seq_no = server._next_task_seq(conn)
                conn.execute(
                    """
                    INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived, scene_no)
                    VALUES (?, ?, ?, ?, '[]', 'queued', 0, ?, ?, 0, ?)
                    """,
                    (tid, batch_id, seq_no, full_p, now, now, idx),
                )
                ch["gen_task_id"] = tid
                ch["gen_status"] = "generating"
                ch.pop("_portrait_prompt", None)
            conn.commit()
        finally:
            conn.close()

    qm = muse_worker.queue_manager
    if not qm.running:
        try:
            qm.start({"scope": "image"})
        except Exception:
            pass
    return len(char_entries)


def _extract_story_cast_audio_sample(voice_path: str, out_mp3: Path) -> bool:
    """
    Trích mẫu âm thanh thông minh phục vụ nhận diện nhân vật toàn câu chuyện:
      - Nếu file <= 115s: lấy trọn đầu-cuối (tối đa 110s).
      - Nếu file > 115s: lấy ghép 3 lát cắt Mở đầu (45s) + Giữa truyện (30s) + Cao trào (25s)
        để AI nghe được đầy đủ mọi nhân vật xuất hiện xuyên suốt từ đầu tới cuối file Voice!
    """
    ffmpeg = _get_bin("ffmpeg")
    dur = _probe_duration(voice_path)
    if dur > 115.0:
        mid_st = max(46.0, round(dur * 0.44, 1))
        end_st = max(mid_st + 31.0, round(dur * 0.78, 1))
        if end_st + 10.0 < dur:
            flt = (
                f"[0:a]atrim=start=0:duration=45,asetpts=PTS-STARTPTS[a0];"
                f"[0:a]atrim=start={mid_st}:duration=30,asetpts=PTS-STARTPTS[a1];"
                f"[0:a]atrim=start={end_st}:duration=25,asetpts=PTS-STARTPTS[a2];"
                f"[a0][a1][a2]concat=n=3:v=0:a=1[aout]"
            )
            try:
                subprocess.run(
                    [
                        ffmpeg, "-y", "-i", voice_path,
                        "-filter_complex", flt, "-map", "[aout]",
                        "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
                        str(out_mp3),
                    ],
                    capture_output=True,
                    creationflags=_CREATE_NO_WINDOW,
                    timeout=55,
                )
                if out_mp3.exists() and out_mp3.stat().st_size > 2048:
                    return True
            except Exception:
                pass
    try:
        subprocess.run(
            [
                ffmpeg, "-y", "-ss", "0", "-t", "105",
                "-i", voice_path,
                "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
                str(out_mp3),
            ],
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=45,
        )
    except Exception:
        pass
    return out_mp3.exists() and out_mp3.stat().st_size > 1024


def _run_autocast_from_voice_bg(
    cast_id: str,
    voice_path: str,
    script_text: str,
    story_hint: str,
    title: str,
    template_id: str,
    ratio: str,
    max_chars: int,
    draft_session_id: str = "",
) -> None:
    """Nghe thông minh file Voice (Mở đầu + Giữa + Cao trào) -> AI tự quyết định số nhân vật phù hợp (1..6) -> tự vẽ bộ chân dung mẫu trên Muse!"""
    import hhd_pro_upgrades
    from backend import ai_service, database

    def _upd_job(patch: Dict[str, Any]) -> None:
        with _autocast_lock:
            if cast_id in _autocast_jobs:
                _autocast_jobs[cast_id].update(patch)
                _autocast_jobs[cast_id]["heartbeat_ts"] = round(time.time(), 2)

    try:
        style_tpl, _ = _load_style_and_chars(template_id, [])
        style_desc = (
            (style_tpl.get("style_lock_text") or "").strip()
            if style_tpl
            else "Photorealistic cinematic film still, natural skin texture, rich dramatic lighting"
        )
        raw_req_count = int(max_chars or 0)
        auto_detect_count = raw_req_count <= 0
        cap_chars = 6 if auto_detect_count else max(1, min(6, raw_req_count))

        _upd_job({
            "status": "extracting",
            "progress_pct": 15.0,
            "step_label": (
                "🤖 AI đang nghe phân tích toàn bộ mạch Voice để tự xác định số lượng nhân vật phù hợp nhất..."
                if auto_detect_count
                else f"AI đang nghe giọng đọc & trích xuất {cap_chars} nhân vật chính..."
            ),
        })

        extracted_cast: List[Dict[str, Any]] = []
        cast_summary_vi = ""
        gem_keys, gem_model = _collect_available_gemini_keys()

        count_instruction = (
            "Automatically determine the EXACT natural number of recurring main human characters that actually appear and matter in this story "
            "(choose between 1 and 6 characters strictly matching the story: e.g. 1 if solo protagonist/monologue, 2 if a duo story, "
            "3-5 if a family/group drama; NEVER invent filler characters that do not exist in the story, and do NOT omit key recurring characters)."
            if auto_detect_count
            else f"Identify the top {cap_chars} most important recurring human characters in this story (up to {cap_chars} characters)."
        )
        json_schema_prompt = (
            "Do NOT call any tools or generate any media files — reply ONLY in raw JSON text.\n"
            f"You are an expert Casting Director for narrated stories. {count_instruction}\n"
            "Return ONLY valid JSON with schema:\n"
            '{"recommended_count": 3, '
            '"cast_summary_vi": "1 câu tiếng Việt ngắn gọn nêu rõ số nhân vật phát hiện được và vai trò (VD: Phát hiện 3 nhân vật chính: Người Chồng, Người Vợ và Đứa Con)", '
            '"characters": [{"name": "Character Name/Role (in the story language)", "tag": "SHORT_TAG", '
            '"clothing": "Age, ethnicity, hair, facial traits, and signature outfit in English", '
            '"char_sheet": "Detailed single-character half-body reference description in English, clean neutral background, no text"}]}'
        )

        # Cách 1: Nếu có file Voice & có Gemini Key -> trích mẫu âm thanh Mở đầu + Giữa + Cao trào để AI nghe trực tiếp
        if voice_path and os.path.isfile(voice_path) and gem_keys and not script_text.strip():
            sample_dir = _VS_OUT_ROOT / "_cast_samples"
            sample_dir.mkdir(parents=True, exist_ok=True)
            sample_mp3 = sample_dir / f"sample_{cast_id}.mp3"
            if _extract_story_cast_audio_sample(voice_path, sample_mp3):
                mdl = (gem_model or "gemini-2.5-flash").replace("models/", "")
                if "1.5" in mdl:
                    mdl = "gemini-2.5-flash"
                b64_aud = base64.b64encode(sample_mp3.read_bytes()).decode("ascii")
                gen_cfg: Dict[str, Any] = {
                    "temperature": 0.35,
                    "maxOutputTokens": 8192,
                    "responseMimeType": "application/json",
                }
                if "2.5" in mdl or "thinking" in mdl:
                    gen_cfg["thinkingConfig"] = {"thinkingBudget": 512}
                body = {
                    "systemInstruction": {"parts": [{"text": json_schema_prompt}]},
                    "contents": [{
                        "role": "user",
                        "parts": [
                            {"inline_data": {"mime_type": "audio/mp3", "data": b64_aud}},
                            {"text": json.dumps({
                                "title": title,
                                "story_hint": story_hint,
                                "visual_style": style_desc,
                                "count_mode": "auto_detect_exact_cast" if auto_detect_count else f"max_{cap_chars}",
                            }, ensure_ascii=False)},
                        ],
                    }],
                    "generationConfig": gen_cfg,
                }
                payload_b = json.dumps(body, ensure_ascii=False).encode("utf-8")
                for k in gem_keys:
                    try:
                        url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(mdl)}:generateContent?key={urllib.parse.quote(k)}"
                        req = urllib.request.Request(url, data=payload_b, headers={"Content-Type": "application/json"}, method="POST")
                        with urllib.request.urlopen(req, timeout=95) as resp:
                            raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
                        parts = (((raw.get("candidates") or [{}])[0].get("content") or {}).get("parts")) or []
                        txt = "\n".join(
                            p.get("text", "")
                            for p in parts
                            if isinstance(p, dict) and not p.get("thought") and p.get("text")
                        ).strip()
                        parsed = ai_service._extract_json(txt)
                        if isinstance(parsed, dict) and isinstance(parsed.get("characters"), list) and parsed["characters"]:
                            rec_n = int(parsed.get("recommended_count") or len(parsed["characters"]))
                            lim = max(1, min(6, rec_n)) if auto_detect_count else cap_chars
                            extracted_cast = parsed["characters"][:lim]
                            cast_summary_vi = str(parsed.get("cast_summary_vi") or "").strip()
                            break
                    except Exception:
                        continue
                try:
                    sample_mp3.unlink(missing_ok=True)
                except Exception:
                    pass

        # Cách 2: Bóc băng lời thoại trực tiếp từ file Voice (nếu chưa có script_text & chưa có Gemini Key) rồi dùng AI / Meta Muse LLM!
        if not extracted_cast:
            auto_transcript = script_text.strip()
            if not auto_transcript and voice_path and os.path.isfile(voice_path):
                _upd_job({
                    "progress_pct": 24.0,
                    "step_label": "🎙 Đang bóc tách lời thoại thực tế từ file Voice để nhận diện đúng nhân vật...",
                })
                auto_transcript = _transcribe_story_cast_preview_free(voice_path)
            context_txt = "\n".join(
                x
                for x in [
                    f"Story Hint: {story_hint}" if story_hint else "",
                    f"Spoken Voiceover Transcript:\n{auto_transcript[:8000]}" if auto_transcript else f"Title: {title}",
                ]
                if x.strip()
            )
            if context_txt.strip():
                try:
                    llm_out = hhd_pro_upgrades.call_ai_any(json_schema_prompt, context_txt, json_mode=True)
                    parsed = ai_service._extract_json(llm_out)
                    if isinstance(parsed, dict) and isinstance(parsed.get("characters"), list) and parsed["characters"]:
                        rec_n = int(parsed.get("recommended_count") or len(parsed["characters"]))
                        lim = max(1, min(6, rec_n)) if auto_detect_count else cap_chars
                        extracted_cast = parsed["characters"][:lim]
                        cast_summary_vi = str(parsed.get("cast_summary_vi") or "").strip()
                except Exception:
                    pass

        # Dự phòng thông minh nếu chưa cấu hình API Key & chưa đăng nhập Muse
        if not extracted_cast:
            base_topic = story_hint or title or "Story"
            fallback_n = 2 if auto_detect_count else cap_chars
            extracted_cast = [
                {
                    "name": "Nhân vật chính (Narrator / Lead)",
                    "tag": "MAIN_LEAD",
                    "clothing": "30-year-old expressive protagonist, natural warm casual attire",
                    "char_sheet": f"Half-body cinematic portrait of the 30-year-old main protagonist from '{base_topic}', expressive eyes, natural everyday clothing",
                },
                {
                    "name": "Nhân vật đối trọng #2 (Family / Partner)",
                    "tag": "SECOND_LEAD",
                    "clothing": "55-year-old mature family figure, silver-streaked hair, classic cardigan",
                    "char_sheet": f"Half-body cinematic portrait of a 55-year-old mature family character from '{base_topic}', dignified expression, classic cardigan",
                },
            ][:fallback_n]

        now_iso = database.now_iso()
        new_bank_items: List[Dict[str, Any]] = []
        created_ids: List[str] = []
        created_names: List[str] = []
        for idx, raw_c in enumerate(extracted_cast, start=1):
            c_name = str(raw_c.get("name") or f"Nhân vật #{idx}").strip()
            c_tag = _slug_char_tag(raw_c.get("tag") or c_name)
            c_cloth = str(raw_c.get("clothing") or "Consistent signature outfit").strip()
            c_id = f"char_{uuid.uuid4().hex[:8]}"
            item = {
                "id": c_id,
                "name": c_name,
                "tag": c_tag,
                "ref": "",
                "clothing": c_cloth,
                "voice_note": f"Auto-Cast: {title[:35]}",
                "draft_session_id": draft_session_id,
                "project_id": "",
                "created_at": now_iso,
                "_portrait_prompt": str(raw_c.get("char_sheet") or raw_c.get("portrait_prompt") or "").strip(),
            }
            new_bank_items.append(item)
            created_ids.append(c_id)
            created_names.append(c_name)

        if not cast_summary_vi:
            cast_summary_vi = f"AI đề xuất {len(created_ids)} nhân vật: {', '.join(created_names)}"

        _upd_job({
            "status": "generating_portraits",
            "progress_pct": 42.0,
            "total_count": len(created_ids),
            "cast_summary_vi": cast_summary_vi,
            "step_label": f"🤖 {cast_summary_vi} — Đang gửi Muse vẽ bộ chân dung mẫu...",
        })

        _enqueue_portrait_tasks_for_chars(new_bank_items, style_desc, ratio)

        bank = _read_char_bank()
        bank = new_bank_items + bank
        _write_char_bank(bank)

        _upd_job({
            "status": "generating_portraits",
            "progress_pct": 48.0,
            "char_ids": created_ids,
            "total_count": len(created_ids),
            "done_count": 0,
            "cast_summary_vi": cast_summary_vi,
            "step_label": f"🎨 AI chọn {len(created_ids)} nhân vật ({', '.join(created_names[:4])}) · Đang vẽ chân dung mẫu (0/{len(created_ids)})...",
        })
    except Exception as e:
        _upd_job({
            "status": "failed",
            "error": str(e),
            "step_label": f"⚠️ Lỗi tự tạo nhân vật: {e}",
        })


# ==============================================================================
# BƯỚC 1: PHÂN TÍCH FILE VOICE -> DANH SÁCH SLIDE CÓ TIMESTAMP + PROMPT ẢNH
# ==============================================================================

def _detect_silence_midpoints(audio_path: str) -> List[float]:
    ffmpeg = _get_bin("ffmpeg")
    try:
        proc = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-i", audio_path,
                "-af", "silencedetect=noise=-34dB:d=0.32",
                "-f", "null", "-",
            ],
            capture_output=True,
            text=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=180,
        )
        txt = (proc.stderr or "") + "\n" + (proc.stdout or "")
        starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", txt)]
        ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", txt)]
        mids: List[float] = []
        for i, st in enumerate(starts):
            en = ends[i] if i < len(ends) else st + 0.35
            mids.append(round((st + en) / 2.0, 2))
        return sorted(set(mids))
    except Exception:
        return []


_MV_SECTION_TAG_RE = re.compile(
    r"[\[\(【（]\s*(?:intro|outro|interlude|instrumental|music|solo|guitar\s*solo|piano\s*solo|synth\s*solo|"
    r"beat\s*drop|drop|chorus|pre-?chorus|verse\s*\d*|bridge|hook|refrain|ad-?lib|vocal\s*chop|"
    r"nhạc\s*dạo(?:\s*đầu)?|dạo\s*đầu|giang\s*tấu|gian\s*tấu|nhạc\s*nền|nhạc\s*không\s*lời|không\s*lời|"
    r"điệp\s*khúc|đoạn\s*\d+|kết\s*bài|nhạc\s*kết|tiếng\s*nhạc|hòa\s*tấu|độc\s*tấu)[^\]\)】）]*[\]\)】）]",
    re.IGNORECASE,
)

_MV_PURE_NON_LYRIC_RE = re.compile(
    r"^(?:nhạc\s*dạo(?:\s*đầu|\s*giữa)?|dạo\s*đầu|giang\s*tấu|gian\s*tấu|đoạn\s*giang\s*tấu|"
    r"nhạc\s*không\s*lời|không\s*lời|khúc\s*dạo|nhạc\s*kết|kết\s*bài|hòa\s*tấu|độc\s*tấu|"
    r"instrumental(?:\s*(?:intro|interlude|outro|break|solo|music))?|music(?:\s*(?:playing|intro|interlude|outro|only))?|"
    r"intro|outro|interlude|beat\s*drop|bass\s*drop|guitar\s*solo|piano\s*solo|drum\s*solo|no\s*lyrics?|no\s*vocals?|"
    r"silence|im\s*lặng|[♪♫♬🎵🎶~\-—_.\s…]+)$",
    re.IGNORECASE,
)


def _clean_music_mv_lyric_line(raw_sub: str) -> str:
    """
    Làm sạch lời bài hát cho Chế độ MV Ca Nhạc:
      - Gỡ bỏ mọi nhãn cấu trúc bài hát ([Intro], [Giang tấu], (Instrumental), [Chorus], [Verse 1], ♪...).
      - Nếu phân đoạn thực chất là Intro / Giang tấu / Drop / Outro không có lời hát -> trả về "" để tuyệt đối không đốt chữ thừa!
    """
    s = str(raw_sub or "").strip()
    if not s:
        return ""
    s = _MV_SECTION_TAG_RE.sub(" ", s)
    s = re.sub(r"[♪♫♬🎵🎶]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" \t\r\n-–—~|/")
    if not s:
        return ""
    if _MV_PURE_NON_LYRIC_RE.match(s):
        return ""
    norm_low = _strip_accents(s).strip()
    if norm_low in (
        "nhac dao", "nhac dao dau", "dao dau", "giang tau", "gian tau", "doan giang tau",
        "nhac khong loi", "khong loi", "doan nhac khong loi", "beat drop", "bass drop",
        "instrumental", "music", "intro", "interlude", "outro", "music playing", "no vocals", "no lyrics",
    ):
        return ""
    # Chặn các ký tự nhiễu 1 âm tiết rời rạc do trống/nhạc cụ gây ảo giác STT
    alnum_only = re.sub(r"[^0-9a-zA-ZÀ-ỹ]+", "", s)
    if len(alnum_only) <= 1:
        return ""
    return s


def _strip_song_section_headers_from_script(raw_script: str) -> str:
    """Loại bỏ các dòng tiêu đề [Intro], [Verse 1], [Chorus], [Giang tấu], [Outro] khi người dùng dán Lyrics thô."""
    if not raw_script or not raw_script.strip():
        return ""
    cleaned_lines: List[str] = []
    for ln in raw_script.splitlines():
        stripped = ln.strip()
        if not stripped:
            cleaned_lines.append("")
            continue
        # Giữ nguyên dòng timestamp SRT (00:00:05,000 --> 00:00:10,000) hoặc số thứ tự cue SRT
        if "-->" in stripped or stripped.isdigit():
            cleaned_lines.append(ln)
            continue
        after = _MV_SECTION_TAG_RE.sub("", stripped).strip(" :.-–—")
        if not after or _MV_PURE_NON_LYRIC_RE.match(after):
            continue
        cleaned_lines.append(after)
    return "\n".join(cleaned_lines).strip()


def _detect_music_beats_and_drops(audio_path: str) -> Tuple[List[float], List[float]]:
    """
    DSP phân tích sóng âm dải trầm (Kick Drum & Sub-Bass 32Hz–185Hz) bằng FFmpeg PCM 4kHz:
      - `beat_times`: Danh sách mốc giây phách mạnh (Drum Kick / Downbeat Onsets) để cắt chuyển cảnh khớp phách nhạc.
      - `drop_times`: Danh sách mốc giây bùng nổ năng lượng (Bass Drop / Điệp khúc Chorus) để tự gán cảnh Cao trào / Quay Video.
    """
    import array as _array
    import math as _math

    if not audio_path or not os.path.isfile(audio_path):
        return [], []

    ffmpeg = _get_bin("ffmpeg")
    sr = 4000
    try:
        proc = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error",
                "-i", audio_path,
                "-vn",
                "-af", "highpass=f=32,lowpass=f=185",
                "-ac", "1", "-ar", str(sr),
                "-f", "s16le", "pipe:1",
            ],
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=90,
        )
        raw_pcm = proc.stdout or b""
    except Exception:
        return [], []

    n_samples = len(raw_pcm) // 2
    if n_samples < sr:
        return [], []

    samples = _array.array("h")
    samples.frombytes(raw_pcm[: n_samples * 2])

    hop = 200  # 50ms / frame (20 frames/giây)
    n_frames = n_samples // hop
    if n_frames < 10:
        return [], []

    rms_env: List[float] = []
    for i in range(n_frames):
        base = i * hop
        chunk = samples[base : base + hop]
        acc = 0.0
        for v in chunk:
            acc += float(v) * float(v)
        rms_env.append(_math.sqrt(acc / hop))

    # 1. Phát hiện Onset Phách Trống / Bass Kick (Positive Spectral/Energy Flux)
    flux: List[float] = [0.0] * n_frames
    for i in range(1, n_frames):
        diff = rms_env[i] - rms_env[i - 1]
        if diff > 0:
            flux[i] = diff

    beat_times: List[float] = []
    win_half = 8  # Cửa sổ lân cận ±0.4s
    min_gap_frames = 8  # Tối thiểu 0.40s giữa 2 phách mạnh (<= 150 BPM)
    last_beat_f = -min_gap_frames
    global_mean_flux = (sum(flux) / max(1, n_frames)) or 1.0

    for i in range(2, n_frames - 2):
        val = flux[i]
        if val < global_mean_flux * 0.85:
            continue
        if val < flux[i - 1] or val < flux[i + 1]:
            continue
        lo = max(0, i - win_half)
        hi = min(n_frames, i + win_half + 1)
        local_avg = sum(flux[lo:hi]) / max(1, hi - lo)
        if val >= max(local_avg * 1.42, global_mean_flux * 1.15) and (i - last_beat_f) >= min_gap_frames:
            beat_times.append(round(i * 0.05, 2))
            last_beat_f = i

    # 2. Phát hiện điểm bùng nổ Bass Drop / Điệp khúc (so sánh cửa sổ 3.5s sau với 3.5s buildup trước)
    sorted_rms = sorted(rms_env)
    mean_rms = (sum(rms_env) / max(1, n_frames)) if rms_env else 0.0
    p75_rms = sorted_rms[int(len(sorted_rms) * 0.75)] if sorted_rms else mean_rms
    ref_floor = max(mean_rms, p75_rms * 0.5)
    drop_times: List[float] = []
    w_drop = 70  # 3.5 giây (70 * 50ms)
    last_drop_sec = -10.0

    if n_frames > w_drop * 2 and ref_floor > 0.5:
        candidates_drop: List[Tuple[float, float]] = []
        for i in range(w_drop, n_frames - w_drop, 4):
            prev_e = sum(rms_env[i - w_drop : i]) / w_drop
            next_e = sum(rms_env[i : i + w_drop]) / w_drop
            t_sec = round(i * 0.05, 2)
            if next_e >= ref_floor * 1.12 and next_e >= max(ref_floor * 0.25, prev_e) * 1.26:
                ratio_jump = next_e / max(1.0, prev_e)
                candidates_drop.append((t_sec, ratio_jump))
        # Chọn chính xác đỉnh bước nhảy năng lượng lớn nhất trong mỗi cụm 8 giây
        i_c = 0
        while i_c < len(candidates_drop):
            cluster = [candidates_drop[i_c]]
            j_c = i_c + 1
            while j_c < len(candidates_drop) and (candidates_drop[j_c][0] - cluster[0][0]) < 5.0:
                cluster.append(candidates_drop[j_c])
                j_c += 1
            best_t, _ = max(cluster, key=lambda x: x[1])
            if best_t - last_drop_sec >= 8.0:
                nearest_b = min(beat_times, key=lambda b: abs(b - best_t)) if beat_times else best_t
                snap_t = nearest_b if abs(nearest_b - best_t) <= 0.45 else best_t
                drop_times.append(round(snap_t, 2))
                last_drop_sec = snap_t
            i_c = j_c

    return beat_times, drop_times


def _split_audio_into_analysis_chunks(
    vs_id: str,
    audio_path: str,
    total_dur: float,
    work_dir: Path,
    mids: List[float],
    max_chunk_sec: float = 95.0,
) -> List[Tuple[Path, float, float]]:
    """Chia file Voice dài thành các đoạn MP3 nhẹ (16kHz mono 48kbps ~360KB/phút) cắt đúng nhịp nghỉ."""
    ffmpeg = _get_bin("ffmpeg")
    chunks_dir = work_dir / "_audio_chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)

    if total_dur <= max_chunk_sec + 15.0:
        out_mp3 = chunks_dir / "chunk_000.mp3"
        subprocess.run(
            [
                ffmpeg, "-y", "-i", audio_path,
                "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
                str(out_mp3),
            ],
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=120,
        )
        return [(out_mp3 if out_mp3.exists() else Path(audio_path), 0.0, total_dur)]

    cut_points = [0.0]
    cur = 0.0
    while cur + max_chunk_sec < total_dur - 10.0:
        ideal = cur + max_chunk_sec
        best = None
        for m in mids:
            if ideal - 25.0 <= m <= ideal + 25.0:
                if best is None or abs(m - ideal) < abs(best - ideal):
                    best = m
        nxt = best if best is not None else round(ideal, 2)
        if nxt <= cur + 15.0:
            nxt = round(ideal, 2)
        cut_points.append(nxt)
        cur = nxt
    cut_points.append(total_dur)

    n_parts = len(cut_points) - 1
    result: List[Tuple[Path, float, float]] = []
    for idx in range(n_parts):
        st = cut_points[idx]
        en = cut_points[idx + 1]
        dur = max(1.0, en - st)
        pct = round(4.0 + ((idx + 1) / max(1, n_parts)) * 4.0, 1)
        _update_project(vs_id, {
            "progress_pct": pct,
            "heartbeat_ts": round(time.time(), 2),
            "step_label": f"Bước 1/3: Đang chuẩn bị đoạn âm thanh {idx + 1}/{n_parts} ({int(st)}s–{int(en)}s)...",
        })
        out_mp3 = chunks_dir / f"chunk_{idx:03d}.mp3"
        subprocess.run(
            [
                ffmpeg, "-y",
                "-ss", f"{st:.2f}",
                "-t", f"{dur:.2f}",
                "-i", audio_path,
                "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k",
                str(out_mp3),
            ],
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=120,
        )
        if out_mp3.exists():
            result.append((out_mp3, st, en))
    return result


def _collect_available_gemini_keys() -> Tuple[List[str], str]:
    """Lấy danh sách toàn bộ Gemini API Key từ Key Pool, Cài đặt chung và Prompt Profiles."""
    import hhd_pro_upgrades
    from backend import database

    cfg = hhd_pro_upgrades.load_adv_config()
    keys = list(cfg.get("gemini_key_pool") or [])
    model = (cfg.get("gemini_pool_model") or "gemini-2.5-flash").strip()

    st = database.get_settings_dict()
    saved_k = (st.get("_decrypted_api_key") or "").strip()
    if saved_k and (st.get("ai_provider") or "gemini") == "gemini" and saved_k not in keys:
        keys.append(saved_k)

    if not keys:
        try:
            with database._db_lock:
                conn = database.get_conn()
                try:
                    rows = conn.execute(
                        "SELECT provider, model, encrypted_key FROM prompt_ai_profiles"
                    ).fetchall()
                    for r in rows:
                        if (r[0] or "gemini") == "gemini" and r[2]:
                            dec = (database.decrypt_secret(r[2]) or "").strip()
                            if dec and dec not in keys:
                                keys.append(dec)
                finally:
                    conn.close()
        except Exception:
            pass

    return keys, model


def _call_gemini_multimodal_audio(
    audio_chunk_path: Path,
    chunk_dur: float,
    sec_per_slide: float,
    ratio: str,
    style_desc: str,
    char_desc: str,
    story_hint: str,
    script_hint: str,
    production_mode: str = "slide",
    music_mv_mode: bool = False,
    beat_anchors: Optional[List[float]] = None,
    drop_peaks: Optional[List[float]] = None,
    singer_muse_mode: bool = False,
    stage_lighting_preset: str = "",
    lead_singer_info: Optional[Dict[str, Any]] = None,
    all_singers_info: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    import io as _io
    from PIL import Image as _PILImage
    from backend import ai_service, database

    keys, model = _collect_available_gemini_keys()
    if not keys:
        raise RuntimeError("Chưa có Gemini API Key để phân tích trực tiếp âm thanh.")

    mdl = (model or "gemini-2.5-flash").strip()
    if mdl.startswith("models/"):
        mdl = mdl[len("models/"):]
    if "1.5" in mdl:
        mdl = "gemini-2.5-flash"

    expected_cnt = max(1, int(round(chunk_dur / max(3.0, sec_per_slide))))
    mime = mimetypes.guess_type(str(audio_chunk_path))[0] or "audio/mpeg"
    if audio_chunk_path.suffix.lower() == ".mp3":
        mime = "audio/mp3"
    b64_audio = base64.b64encode(audio_chunk_path.read_bytes()).decode("ascii")
    stage_desc_txt = _resolve_stage_lighting_desc(stage_lighting_preset)

    singers_list = list(all_singers_info) if all_singers_info else ([lead_singer_info] if lead_singer_info else [])
    is_duet_mv = bool(singer_muse_mode and len(singers_list) >= 2)

    lead_tag_ex = str((singers_list[0] if singers_list else {}).get("tag") or "LEAD_SINGER").strip()
    lead_name_ex = str((singers_list[0] if singers_list else {}).get("name") or "the lead singer").strip()
    lead_outfit_ex = str((singers_list[0] if singers_list else {}).get("clothing") or "").strip() or _build_auto_singer_wardrobe_spec(
        None, stage_lighting_preset, "", story_hint
    )

    singer_img_parts: List[Dict[str, Any]] = []
    if singer_muse_mode and singers_list:
        for idx_s, s_info in enumerate(singers_list[:2], start=1):
            if not s_info or not s_info.get("ref"):
                continue
            ref_fp = database.REFS_DIR / str(s_info["ref"])
            if ref_fp.is_file():
                try:
                    with _PILImage.open(ref_fp) as im_s:
                        im_rgb = im_s.convert("RGB")
                        im_rgb.thumbnail((512, 512))
                        buf = _io.BytesIO()
                        im_rgb.save(buf, format="JPEG", quality=82)
                        singer_img_parts.append(
                            {
                                "text": f"[Attached Singer Reference Photo #{idx_s}: Name='{s_info.get('name')}', TAG='{s_info.get('tag')}', LockedStageWardrobe='{s_info.get('clothing') or lead_outfit_ex}']"
                            }
                        )
                        singer_img_parts.append(
                            {
                                "inline_data": {
                                    "mime_type": "image/jpeg",
                                    "data": base64.b64encode(buf.getvalue()).decode("ascii"),
                                }
                            }
                        )
                except Exception:
                    pass

    if music_mv_mode and singer_muse_mode and is_duet_mv:
        s1, s2 = singers_list[0], singers_list[1]
        t1, n1, w1 = str(s1.get("tag") or "SINGER_1"), str(s1.get("name") or "Singer 1"), str(s1.get("clothing") or lead_outfit_ex)
        t2, n2, w2 = str(s2.get("tag") or "SINGER_2"), str(s2.get("name") or "Singer 2"), str(s2.get("clothing") or lead_outfit_ex)
        sys_prompt = (
            "You are an elite Duet Music Video (MV) Director, Vocal Diarization Specialist & Cinematographer for K94 Media. "
            "Listen carefully to the attached DUET SONG audio (distinguishing MALE vocal timbre vs FEMALE vocal timbre vs BOTH singing together in harmony, plus instrumental sections) and look at the TWO attached Singer Reference Photos (#1 and #2)!\n"
            f"Target roughly {sec_per_slide:.1f} seconds per MV cut (~{expected_cnt} scenes for this {chunk_dur:.1f}s section), cutting cleanly whenever the active singer switches (e.g., Male verse -> Female response -> Duet harmony chorus) and snapping cuts onto musical downbeats.\n"
            "CRITICAL DUET VOCAL MATCHING & WARDROBE RULES:\n"
            f"1. TWO LOCKED SINGERS (LOOK AT ATTACHED PHOTOS #1 & #2 TO IDENTIFY EACH SINGER'S EXACT GENDER, AGE, FACE & HAIRSTYLE):\n"
            f"   - Singer #1: Name `{n1}`, TAG `{t1}`, Stage Outfit: `{w1}`\n"
            f"   - Singer #2: Name `{n2}`, TAG `{t2}`, Stage Outfit: `{w2}`\n"
            "   Match the vocal gender/register heard in the audio (male baritone/tenor voice vs female soprano/alto voice) to the corresponding male or female singer photo above!\n"
            "2. STRICT SOLO vs DUET ASSIGNMENT PER SCENE (`char_tags`):\n"
            f'   - When ONLY `{n1}`\'s voice is singing: set `"char_tags": ["{t1}"]` and feature ONLY `{n1}` singing passionately in medium / three-quarter framing (NEVER show `{n2}` lip-syncing `{n1}`\'s solo vocals!).\n'
            f'   - When ONLY `{n2}`\'s voice is singing: set `"char_tags": ["{t2}"]` and feature ONLY `{n2}` singing passionately in medium / three-quarter framing (NEVER show `{n1}` lip-syncing `{n2}`\'s solo vocals!).\n'
            f'   - When BOTH voices sing together in Duet Harmony / Chorus (or romantic call-and-response overlap): set `"char_tags": ["{t1}", "{t2}"]` and direct a cinematic DUET TWO-SHOT featuring BOTH `{n1}` and `{n2}` standing together on stage, exchanging soulful glances and singing in harmony!\n'
            '   - On ~15% of cuts or pure Intro/Interlude/Outro (`"subtitle": ""` EMPTY STRING on non-vocal instrumental sections!): intercut atmospheric stage spectacle (`"char_tags": []`, "No singer visible") OR show one/both singers standing gracefully with LIPS GENTLY CLOSED (zero singing mouth movement during instrumentals).\n'
            "3. Set `is_climax: true` on Duet Chorus hooks and `detected_drop_peaks_sec`. Use graceful medium / medium-wide / orbital camera angles (avoid extreme macro eye close-ups).\n"
            "Return ONLY valid JSON:\n"
            "{\n"
            '  "slides": [\n'
            "    {\n"
            '      "start": 0.0,\n'
            '      "end": 7.5,\n'
            '      "subtitle": "Exact sung lyrics ONLY, or \\"\\" if Intro/Interlude/Outro instrumental",\n'
            f'      "char_tags": ["{t1}"],\n'
            '      "is_climax": false,\n'
            f'      "prompt": "Cinematic English MV shot matching the exact active singer(s) (`{t1}`, `{t2}`, or both), locked stage outfits, stage_lighting, and lyric mood. NO text.",\n'
            '      "video_prompt": "Smooth 10s camera & stage choreography (0-3s..., 3-7s..., 7-10s...) matching solo or duet vocal performance, no text."\n'
            "    }\n"
            "  ]\n"
            "}"
        )
    elif music_mv_mode and singer_muse_mode:
        sys_prompt = (
            "You are an elite V-Pop / K-Pop / Global Music Video (MV) Director, Stage Lighting Designer & Cinematographer for K94 Media. "
            "Listen carefully to the attached SONG audio (lead vocals, rhythm, drum kicks, and bass drops) and direct a multi-angle SINGER PERFORMANCE MUSIC VIDEO covering 0.0s to the end. "
            f"Target roughly {sec_per_slide:.1f} seconds per MV cut (~{expected_cnt} scenes for this {chunk_dur:.1f}s section), snapping cuts onto musical bar downbeats and `detected_beat_anchors_sec`.\n"
            "CRITICAL SINGER IDENTITY, WARDROBE STYLING & MV DIRECTION RULES:\n"
            f"1. EXACT SINGER FACE LOCK + STAGE WARDROBE RESTYLING (TAG: `{lead_tag_ex}`, Name: `{lead_name_ex}`): Look at the attached reference photo! Keep 100% of that exact person's real gender (male vs female — use matching he/his or she/her pronouns!), age, face, and hairstyle, BUT DO NOT copy the casual everyday shirt/clothes from their selfie! Instead, dress `{lead_name_ex}` consistently across ALL scenes in this style-matched stage outfit: `{lead_outfit_ex}` (adapt silhouette naturally to their exact gender and `visual_style`)!\n"
            "2. INTRO / GIANG TẤU / INSTRUMENTAL = NO SINGING & EMPTY SUBTITLE: Whenever a segment is instrumental (Intro, Interlude/Giang tấu, Solo, Beat Drop without vocals, Outro), set `\"subtitle\": \"\"` (EMPTY STRING) and direct NON-SINGING visuals: either the Lead Singer (`char_tags`: "
            f'["{lead_tag_ex}"]'
            ") walking into the spotlight / standing in silhouette with lips gently closed and soulful gaze, OR a pure wide stage/laser/Drone Light Show spectacle (`char_tags`: `[]` with 'No singer visible').\n"
            "3. VOCAL SEGMENTS = MULTI-CAMERA SINGER PERFORMANCE (~80%) + CINEMATIC CUTAWAYS (~20%): Transcribe ONLY the exact sung lyrics into `subtitle` (no `[Verse]`/`[Chorus]` tags). Across vocal scenes:\n"
            f'   - For ~80% of vocal cuts: put `["{lead_tag_ex}"]` in `char_tags` and feature the Lead Singer (`{lead_name_ex}`, matching their exact gender & face from the attached photo!) actively SINGING with passionate, natural rhythmic mouth phrasing, expressive eyes, stage/condenser microphone, and dynamic camera work (Verse = intimate shallow-DOF close-up/medium shot; Chorus/Drop = sweeping orbital arc / crane hero shot with explosive stage lighting beams, sparks, rim light)!\n'
            "   - For ~20% of vocal cuts (about 1 in every 5 cuts): intercut a pure atmospheric B-roll / wide stage spectacle / poetic visual metaphor shot (`char_tags`: `[]`, 'No singer visible') to add rich MV pacing!\n"
            "4. Set `is_climax: true` on Chorus hooks and `detected_drop_peaks_sec`.\n"
            "Return ONLY valid JSON:\n"
            "{\n"
            '  "slides": [\n'
            "    {\n"
            '      "start": 0.0,\n'
            '      "end": 7.5,\n'
            '      "subtitle": "Exact sung lyrics ONLY, or \\"\\" if Intro/Interlude/Outro instrumental",\n'
            f'      "char_tags": ["{lead_tag_ex}"],\n'
            '      "is_climax": false,\n'
            '      "prompt": "Detailed cinematic English MV shot matching the attached singer photo (exact gender/face/hair), stage_lighting, visual_style, and lyric emotion. NO text/letters.",\n'
            '      "video_prompt": "Dynamic MV camera & lighting choreography (0-3s..., 3-7s..., 7-10s...): lead singer singing passionately on vocal cuts (or mouth closed on instrumental cuts), sweeping spotlight/bokeh/stage atmosphere, no text."\n'
            "    }\n"
            "  ]\n"
            "}"
        )
    elif music_mv_mode:
        sys_prompt = (
            "You are an elite AI Music Video (MV) Director & Beat-Sync Choreographer for K94 Media. "
            "Listen carefully to the attached SONG / MUSIC audio (both singing vocals and instrumental beat/drums) and split it into sequential MV scenes covering the ENTIRE audio from 0.0 seconds to the end. "
            f"Target roughly {sec_per_slide:.1f} seconds per MV cut (~{expected_cnt} scenes for this {chunk_dur:.1f}s section), snapping scene `start`/`end` cuts directly onto musical bar downbeats, drum fills, and vocal phrase boundaries (use `detected_beat_anchors` when close).\n"
            "CRITICAL MUSIC VIDEO & LYRICS RULES:\n"
            "1. ZERO FILLER TEXT ON INTRO / INTERLUDE / OUTRO: Whenever a segment is purely instrumental (Intro, Instrumental Interlude / Giang tấu, Guitar/Synth Solo, Bass Drop without singing, or Outro), you MUST set `\"subtitle\": \"\"` (EMPTY STRING)! NEVER write `[Music]`, `[Intro]`, `[Instrumental]`, `[Nhạc dạo]`, `[Giang tấu]`, `♪`, or guessed non-existent words!\n"
            "2. CLEAN LYRICS ONLY: When there IS clear singing/rap in a segment, transcribe ONLY the exact sung lyrics in the song's original language into `subtitle` (no section labels like `[Verse]` or `[Chorus]`).\n"
            "3. CHORUS & BASS DROP CLIMAX: Set `is_climax: true` on high-energy Chorus hooks and Bass Drop moments (especially near `detected_drop_peaks`).\n"
            "4. MV CINEMATOGRAPHY: Write `prompt` and `video_prompt` as breathtaking, rhythmic Music Video visuals matching `visual_style`, the lyric emotion, or the instrumental beat drop energy (dynamic camera movement, lighting pulses, zero lip-sync/mouth closed if human, NEVER show a recording studio mic or podcast host unless requested).\n"
            "5. If `characters` are provided, include their name & outfit when they appear and list their TAGs in `char_tags` ([] for pure scenery/formation shots).\n"
            "Return ONLY valid JSON with this exact schema:\n"
            "{\n"
            '  "slides": [\n'
            "    {\n"
            '      "start": 0.0,\n'
            '      "end": 5.2,\n'
            '      "subtitle": "Exact sung lyrics ONLY, or empty string \\"\\" if Intro/Interlude/Drop/Outro instrumental",\n'
            '      "char_tags": [],\n'
            '      "is_climax": false,\n'
            '      "prompt": "Detailed cinematic English MV visual scene matching the music mood/lyrics and visual_style. NO text/letters.",\n'
            '      "video_prompt": "Rhythmic Beat-Sync English motion prompt (0-3s..., 3-7s..., 7-10s...) matching the music tempo & beat drop, no lip-sync, no text."\n'
            "    }\n"
            "  ]\n"
            "}"
        )
    else:
        sys_prompt = (
            "You are an elite AI Film & Storyboard Director for K94 Media. "
            "Listen carefully to the attached voiceover audio and split it into sequential visual scenes covering the ENTIRE audio from 0.0 seconds to the end. "
            f"Target roughly {sec_per_slide:.1f} seconds per scene (~{expected_cnt} scenes for this {chunk_dur:.1f}s audio), cutting at natural spoken phrases or sentences. "
            "STRICT VISUAL ALIGNMENT RULES:\n"
            "1. Every single scene's `prompt` and `video_prompt` MUST concretely and literally dramatize the exact real-life situation, human behavior, physical objects, visual metaphors, and emotion spoken in `subtitle` of that exact timestamp window.\n"
            "2. NEVER depict a podcast host, narrator talking to camera, studio microphone, or generic person standing idle unless the spoken words explicitly describe a recording studio.\n"
            "3. If `characters` are provided, mention the exact character name & outfit in `prompt` and `video_prompt` whenever they appear in that scene, and list their TAGs in `char_tags` (use [] if no character appears in a pure scenery/object shot).\n"
            "4. Set `is_climax` to true ONLY for the ~20-30% most dramatic, action-packed, or emotionally intense turning-point moments.\n"
            "Return ONLY valid JSON with this exact schema:\n"
            "{\n"
            '  "slides": [\n'
            "    {\n"
            '      "start": 0.0,\n'
            '      "end": 6.5,\n'
            '      "subtitle": "Exact spoken words heard in this segment (keep the original spoken language)",\n'
            '      "char_tags": ["TAG_1"],\n'
            '      "is_climax": false,\n'
            '      "prompt": "Detailed photorealistic/cinematic English visual scene directly dramatizing the exact spoken words, actions, props, setting, camera angle, and lighting. NO text/letters.",\n'
            '      "video_prompt": "Cinematic English motion prompt with camera movement (dolly/pan/tracking) and time beats (0-3s..., 3-7s..., 7-10s...) enacting the exact spoken situation, expressive non-speaking acting (mouth closed, no lip-sync), no text."\n'
            "    }\n"
            "  ]\n"
            "}"
        )

    user_meta: Dict[str, Any] = {
        "audio_duration_seconds": round(chunk_dur, 2),
        "target_seconds_per_scene": sec_per_slide,
        "target_scene_count": expected_cnt,
        "production_mode": production_mode,
        "music_mv_mode": music_mv_mode,
        "singer_muse_mode": singer_muse_mode,
        "stage_lighting": stage_desc_txt,
        "aspect_ratio": ratio,
        "visual_style": style_desc,
        "characters": char_desc,
        "context_hint": story_hint,
    }
    if music_mv_mode and beat_anchors:
        user_meta["detected_beat_anchors_sec"] = beat_anchors[:160]
    if music_mv_mode and drop_peaks:
        user_meta["detected_drop_peaks_sec"] = drop_peaks[:25]
    if script_hint:
        user_meta["reference_script_or_srt"] = script_hint[:5000]

    gen_cfg: Dict[str, Any] = {
        "temperature": 0.45,
        "maxOutputTokens": 65536,
        "responseMimeType": "application/json",
    }
    if "2.5" in mdl or "3." in mdl:
        gen_cfg["thinkingConfig"] = {"thinkingBudget": 1024}

    user_parts: List[Dict[str, Any]] = []
    if singer_img_parts:
        user_parts.extend(singer_img_parts)
    user_parts.append({"inline_data": {"mime_type": mime, "data": b64_audio}})
    user_parts.append({"text": json.dumps(user_meta, ensure_ascii=False)})

    body = {
        "systemInstruction": {"parts": [{"text": sys_prompt}]},
        "contents": [
            {
                "role": "user",
                "parts": user_parts,
            }
        ],
        "generationConfig": gen_cfg,
    }
    payload_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")

    last_err: Optional[Exception] = None
    for k in keys:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(mdl)}:generateContent?key={urllib.parse.quote(k)}"
        try:
            req = urllib.request.Request(url, data=payload_bytes, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=150) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
            cands = raw.get("candidates") or []
            if not cands:
                raise RuntimeError("Gemini không trả về candidates.")
            parts = ((cands[0].get("content") or {}).get("parts")) or []
            txt = "\n".join(
                p.get("text", "")
                for p in parts
                if isinstance(p, dict) and p.get("text") and not p.get("thought")
            ).strip()
            parsed = ai_service._extract_json(txt)
            if isinstance(parsed, dict) and isinstance(parsed.get("slides"), list) and parsed["slides"]:
                return parsed["slides"]
        except Exception as e:
            last_err = e
            continue

    if last_err:
        raise last_err
    raise RuntimeError("Không phân tích được audio qua Gemini.")


_FREE_STT_PUB_KEY = "AIzaSyBOti4mM-6x9WDnZIjIeyEU21OpBXqWBgw"


def _transcribe_audio_slice_free(
    audio_path: str,
    start_sec: float,
    end_sec: float,
    tmp_dir: Path,
    seg_idx: int = 0,
    preferred_langs: Tuple[str, ...] = ("vi-VN", "en-US"),
) -> str:
    """Bóc tách lời thoại miễn phí không cần API Key cho lát cắt [start_sec, end_sec] (tự chia nhỏ <= 13s nếu dài)."""
    ffmpeg = _get_bin("ffmpeg")
    total_slice = max(0.6, float(end_sec) - float(start_sec))
    # Chia thành các mẩu <= 12.5s để đạt độ chính xác nhận diện >94%
    sub_ranges: List[Tuple[float, float]] = []
    cur_t = float(start_sec)
    while cur_t < float(end_sec) - 0.35:
        nxt_t = min(float(end_sec), cur_t + 12.0 if (float(end_sec) - cur_t) > 13.5 else float(end_sec))
        sub_ranges.append((cur_t, nxt_t))
        cur_t = nxt_t

    collected: List[str] = []
    for sub_i, (s0, s1) in enumerate(sub_ranges):
        dur = max(0.5, s1 - s0)
        flac_f = tmp_dir / f"stt_{seg_idx:04d}_{sub_i}.flac"
        try:
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{s0:.2f}", "-t", f"{dur:.2f}",
                    "-i", str(audio_path),
                    "-vn", "-ac", "1", "-ar", "16000",
                    str(flac_f),
                ],
                capture_output=True,
                creationflags=_CREATE_NO_WINDOW,
                timeout=30,
            )
            if not (flac_f.exists() and flac_f.stat().st_size > 256):
                continue
            raw_b = flac_f.read_bytes()
        except Exception:
            continue
        finally:
            try:
                flac_f.unlink(missing_ok=True)
            except Exception:
                pass

        seg_txt = ""
        for lang_code in preferred_langs:
            url = f"http://www.google.com/speech-api/v2/recognize?output=json&lang={urllib.parse.quote(lang_code)}&key={_FREE_STT_PUB_KEY}"
            try:
                req = urllib.request.Request(url, data=raw_b, headers={"Content-Type": "audio/x-flac; rate=16000"}, method="POST")
                with urllib.request.urlopen(req, timeout=16) as resp:
                    resp_raw = resp.read().decode("utf-8", errors="ignore")
                pieces: List[str] = []
                for ln in resp_raw.splitlines():
                    ln = ln.strip()
                    if not ln:
                        continue
                    obj = json.loads(ln)
                    for r_item in obj.get("result") or []:
                        alts = r_item.get("alternative") or []
                        if alts and alts[0].get("transcript"):
                            pieces.append(str(alts[0]["transcript"]).strip())
                cand = " ".join(pieces).strip()
                if cand:
                    seg_txt = cand
                    break
            except Exception:
                continue
        if seg_txt:
            collected.append(seg_txt)

    return re.sub(r"\s+", " ", " ".join(collected)).strip()


def _transcribe_story_cast_preview_free(voice_path: str) -> str:
    """Bóc nhanh 3 lát cắt Mở đầu + Giữa + Cao trào (~90s) để AI nhận diện chính xác dàn nhân vật trong truyện."""
    import tempfile as _tempfile

    dur = _probe_duration(voice_path)
    if dur <= 0.5:
        return ""
    if dur <= 75.0:
        slices = [(0.0, dur)]
    else:
        mid_st = max(26.0, round(dur * 0.45, 1))
        end_st = max(mid_st + 25.0, round(dur * 0.78, 1))
        slices = [
            (0.0, min(dur, 28.0)),
            (mid_st, min(dur, mid_st + 24.0)),
            (min(end_st, max(0.0, dur - 22.0)), dur),
        ]
    with _tempfile.TemporaryDirectory(prefix="k94_cast_stt_") as td:
        td_path = Path(td)
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = [
                (idx, ex.submit(_transcribe_audio_slice_free, voice_path, s0, s1, td_path, idx))
                for idx, (s0, s1) in enumerate(slices)
            ]
            parts = []
            for idx, f in futs:
                try:
                    t_val = f.result(timeout=45)
                    if t_val:
                        parts.append(t_val)
                except Exception:
                    pass
    return "\n".join(parts).strip()


def _build_silence_cuts_for_range(
    st_sec: float,
    en_sec: float,
    eff_total: float,
    sec_per_slide: float,
    mids: List[float],
    production_mode: str,
    video_clip_dur: int,
    hybrid_hook_sec: float,
    music_mv_mode: bool = False,
) -> List[float]:
    cuts = [round(st_sec, 2)]
    cur = st_sec
    while True:
        step_s = _effective_sec_at(cur, eff_total, sec_per_slide, production_mode, video_clip_dur, hybrid_hook_sec, music_mv_mode)
        if cur + step_s >= en_sec - 1.8:
            break
        ideal = cur + step_s
        tol = min(2.2, max(1.2, step_s * 0.22)) if music_mv_mode else min(3.5, max(2.0, step_s * 0.25))
        best = None
        for m in mids:
            if cur + 2.2 <= m <= ideal + tol and m < en_sec - 1.5:
                if best is None or abs(m - ideal) < abs(best - ideal):
                    best = m
        nxt = best if best is not None else round(ideal, 2)
        if nxt <= cur + 2.0:
            nxt = round(ideal, 2)
        cuts.append(nxt)
        cur = nxt
    cuts.append(round(en_sec, 2))
    return cuts


def _convert_spoken_slides_with_ai(
    vs_id: str,
    draft_slides: List[Dict[str, Any]],
    ratio: str,
    style_desc: str,
    char_desc: str,
    story_hint: str,
    pct_start: float = 10.0,
    pct_end: float = 24.5,
    singer_muse_mode: bool = False,
    stage_lighting_preset: str = "",
) -> int:
    """
    Chuyển danh sách câu thoại đã bóc từ Voice/SRT thành kịch bản hình ảnh & chuyển động sát 100% từng câu nói!
    Tự động chạy qua Key Pool / 9Router hoặc dùng thẳng Meta Muse Text LLM miễn phí nếu chưa có API Key.
    """
    import hhd_pro_upgrades
    from backend import ai_service

    if not draft_slides:
        return 0

    batch_sz = 12
    total_batches = max(1, (len(draft_slides) + batch_sz - 1) // batch_sz)
    enriched_count = 0
    stage_desc_txt = _resolve_stage_lighting_desc(stage_lighting_preset)

    if singer_muse_mode:
        sys_p = (
            "CRITICAL INSTRUCTION: Do NOT call any tools. Reply immediately in plain text JSON ONLY.\n"
            "You are a Music Video (MV) Director & Stage Lighting Choreographer. Convert each numbered song segment below into:\n"
            "  - `scene`: Detailed English MV visual shot combining `stage_lighting`, `visual_style`, and the emotion of `spoken`.\n"
            "  - `motion`: Dynamic 10s English MV camera & lighting breakdown (`0-3s: ... 3-7s: ... 7-10s: ...`).\n"
            "  - `climax`: true on intense Chorus / Drop hooks.\n"
            "  - `char_tags`: list of lead singer TAGs (`[]` on pure wide spectacle/B-roll cuts).\n"
            "STRICT SINGER MV RULES:\n"
            "1. When `spoken` has lyrics: ~75% of cuts show the Lead Singer (`characters`) actively SINGING with passionate natural mouth articulation, expressive eyes, stage/condenser mic or charismatic performance gestures under volumetric stage lights (varying close-up, medium angle, and sweeping orbital hero shot); ~25% of cuts (every 4th cut) are breathtaking wide stage/story/sky cutaways!\n"
            "2. When `spoken` is EMPTY (`\"\"` — Intro / Interlude / Outro): NEVER show singing! Show atmospheric stage lighting, silhouette, soulful eyes with lips closed, or visual spectacle.\n"
            "3. Output ONLY raw valid JSON:\n"
            '{"items":[{"idx":1,"climax":false,"char_tags":[],"scene":"...","motion":"0-3s: ... 3-7s: ... 7-10s: ..."}]}'
        )
    else:
        sys_p = (
            "CRITICAL INSTRUCTION: Do NOT call any tools. Do NOT create or render any media files. Reply immediately in plain text JSON ONLY.\n"
            "You are an expert Screenplay & Visual Storyboard Director. Convert each numbered spoken voiceover segment below into:\n"
            "  - `scene`: Concrete, literal English visual scene description directly dramatizing the EXACT real-life human situation, actions, physical props, visual metaphors, setting, and emotion spoken in `spoken`.\n"
            "  - `motion`: Cinematic English 10s camera & character action breakdown (`0-3s: ... 3-7s: ... 7-10s: ...`) enacting that exact spoken moment with expressive non-speaking acting (mouth closed, NO lip-sync).\n"
            "  - `climax`: true ONLY for the ~20-25% most intense emotional/dramatic turning points.\n"
            "  - `char_tags`: list of character TAGs appearing in this scene (if `characters` is provided; [] if pure scenery).\n"
            "STRICT RULES:\n"
            "1. NEVER depict a podcast host, narrator talking to camera, studio microphone, or generic person standing idle unless `spoken` explicitly describes a studio.\n"
            "2. Every single scene MUST visually match what `spoken` is saying in that exact segment (e.g. if `spoken` talks about leaving pressure outside the front door and hugging family inside -> show the character pausing outside the door, removing work stress, opening the door into warm light, and embracing family).\n"
            "3. Output ONLY a single raw valid JSON object (no markdown fences):\n"
            '{"items":[{"idx":1,"climax":false,"char_tags":[],"scene":"...","motion":"0-3s: ... 3-7s: ... 7-10s: ..."}]}'
        )

    for b_idx in range(total_batches):
        sub_list = draft_slides[b_idx * batch_sz : (b_idx + 1) * batch_sz]
        if not singer_muse_mode and not any((d.get("subtitle") or "").strip() for d in sub_list):
            continue
        pct_s = pct_start + (b_idx / total_batches) * (pct_end - pct_start)
        pct_e = pct_start + ((b_idx + 1) / total_batches) * (pct_end - pct_start)
        with _StepHeartbeatTicker(
            vs_id,
            pct_s,
            pct_e,
            expected_sec=24.0,
            label_prefix=f"Bước 1/3: Đạo diễn {'MV Ca Sĩ' if singer_muse_mode else 'AI'} đang dựng cảnh bám sát từng nhịp (lô {b_idx + 1}/{total_batches})",
        ):
            try:
                usr_p = json.dumps(
                    {
                        "aspect_ratio": ratio,
                        "visual_style": style_desc,
                        "stage_lighting": stage_desc_txt,
                        "characters": char_desc,
                        "story_context": story_hint,
                        "segments": [
                            {
                                "idx": i + 1,
                                "start": d["start"],
                                "end": d["end"],
                                "spoken": d["subtitle"],
                            }
                            for i, d in enumerate(sub_list)
                        ],
                    },
                    ensure_ascii=False,
                )
                llm_out = hhd_pro_upgrades.call_ai_any(sys_p, usr_p, json_mode=True)
                parsed = ai_service._extract_json(llm_out)
                if isinstance(parsed, dict):
                    arr = parsed.get("items") or parsed.get("scenes") or parsed.get("slides")
                    if isinstance(arr, list):
                        for k_i, sc_item in enumerate(arr[: len(sub_list)]):
                            if not isinstance(sc_item, dict):
                                continue
                            target_i = k_i
                            raw_idx = sc_item.get("idx")
                            if isinstance(raw_idx, int) and 1 <= raw_idx <= len(sub_list):
                                target_i = raw_idx - 1
                            sc_txt = str(sc_item.get("scene") or sc_item.get("prompt") or "").strip()
                            mo_txt = str(sc_item.get("motion") or sc_item.get("video_prompt") or "").strip()
                            if sc_txt:
                                sub_list[target_i]["prompt"] = sc_txt
                                enriched_count += 1
                            if mo_txt:
                                sub_list[target_i]["video_prompt"] = mo_txt
                            if "climax" in sc_item or "is_climax" in sc_item:
                                sub_list[target_i]["is_climax"] = bool(sc_item.get("climax", sc_item.get("is_climax")))
                            if isinstance(sc_item.get("char_tags"), list):
                                sub_list[target_i]["char_tags"] = sc_item["char_tags"]
                    elif isinstance(parsed.get("prompts"), list):
                        for k_i, p_str in enumerate(parsed["prompts"][: len(sub_list)]):
                            if str(p_str).strip():
                                sub_list[k_i]["prompt"] = str(p_str).strip()
                                enriched_count += 1
            except Exception:
                pass

    for idx_d, d in enumerate(draft_slides):
        if not (d.get("prompt") or "").strip():
            sub_clean = (d.get("subtitle") or "").strip()
            if singer_muse_mode:
                mv_angles = (
                    "Intimate shallow-DOF close-up of the lead singer passionately singing into a stage microphone under glowing rim light and bokeh",
                    "Dynamic medium concert performance shot of the singer singing with expressive emotion, volumetric spotlight beams and drifting mist",
                    "Sweeping orbital hero shot of the singer performing at center stage amidst dazzling stage lighting pulses and golden sparks",
                    "Atmospheric wide cinematic MV cutaway capturing the poetic mood and lighting spectacle of the song",
                )
                ang = mv_angles[idx_d % len(mv_angles)]
                if idx_d % 4 == 3:
                    d["char_tags"] = []
                if sub_clean:
                    d["prompt"] = f'{ang}, matching the emotion of "{sub_clean}", {stage_desc_txt}, {style_desc} (no text)'
                else:
                    d["prompt"] = f"Atmospheric non-singing instrumental stage reveal with silhouette, sweeping volumetric light beams, {stage_desc_txt}, {style_desc} (mouth closed, no text)"
            elif sub_clean:
                d["prompt"] = (
                    f'Concrete cinematic real-life scene directly dramatizing the spoken situation and emotion of: "{sub_clean}", '
                    f"{style_desc}, expressive human action and storytelling environment (no podcast host, no text)"
                )
            else:
                d["prompt"] = f"Dramatic cinematic storytelling scene, {style_desc}, expressive emotion and rich atmosphere"

    return enriched_count


def _build_local_silence_window_slides(
    st_sec: float,
    en_sec: float,
    sec_per_slide: float,
    mids: List[float],
    ratio: str,
    style_desc: str,
    char_desc: str,
    topic: str,
    use_text_llm: bool = True,
    total_dur: float = 0.0,
    production_mode: str = "slide",
    video_clip_dur: int = 10,
    hybrid_hook_sec: float = 30.0,
    audio_path: str = "",
    music_mv_mode: bool = False,
    singer_muse_mode: bool = False,
    stage_lighting_preset: str = "",
) -> List[Dict[str, Any]]:
    """Tách đoạn [st_sec, en_sec] theo các khoảng lặng giọng đọc / phách nhạc, tự động bóc lời thoại & dựng cảnh khớp từng câu!"""
    import tempfile as _tempfile

    eff_total = total_dur if total_dur > 0 else en_sec
    cuts = _build_silence_cuts_for_range(
        st_sec, en_sec, eff_total, sec_per_slide, mids, production_mode, video_clip_dur, hybrid_hook_sec, music_mv_mode
    )
    n_slides = max(1, len(cuts) - 1)

    subtitles: List[str] = [""] * n_slides
    if audio_path and os.path.isfile(audio_path):
        with _tempfile.TemporaryDirectory(prefix="k94_vs_stt_") as td:
            td_path = Path(td)
            with ThreadPoolExecutor(max_workers=6) as ex:
                futs = {
                    ex.submit(_transcribe_audio_slice_free, audio_path, cuts[i], cuts[i + 1], td_path, i): i
                    for i in range(n_slides)
                }
                for fut in as_completed(futs):
                    i_idx = futs[fut]
                    try:
                        raw_s = fut.result(timeout=45) or ""
                    except Exception:
                        raw_s = ""
                    if music_mv_mode:
                        raw_s = _clean_music_mv_lyric_line(raw_s)
                        # Chặn ảo giác STT 1 từ ngắn trên nền trống/nhạc dạo không lời
                        if len(raw_s.split()) <= 1 and len(raw_s) <= 4:
                            raw_s = ""
                    subtitles[i_idx] = raw_s

    draft_out: List[Dict[str, Any]] = []
    for i in range(n_slides):
        draft_out.append({
            "start": cuts[i],
            "end": cuts[i + 1],
            "subtitle": subtitles[i],
            "prompt": "",
            "video_prompt": "",
            "is_climax": False,
        })

    if use_text_llm and (singer_muse_mode or any(s.strip() for s in subtitles)):
        _convert_spoken_slides_with_ai(
            vs_id="",
            draft_slides=draft_out,
            ratio=ratio,
            style_desc=style_desc,
            char_desc=char_desc,
            story_hint=topic,
            pct_start=10.0,
            pct_end=24.0,
            singer_muse_mode=singer_muse_mode,
            stage_lighting_preset=stage_lighting_preset,
        )
    else:
        shots = [
            "wide establishing cinematic shot",
            "medium expressive character action shot",
            "dramatic over-the-shoulder perspective",
            "close-up emotional detail shot",
            "atmospheric environmental shot with warm lighting",
            "cinematic two-shot showing dramatic emotion",
        ]
        for i, d in enumerate(draft_out):
            if d["subtitle"]:
                d["prompt"] = (
                    f'Concrete real-life cinematic scene dramatizing the spoken line: "{d["subtitle"]}", '
                    f"{shots[i % len(shots)]}, {style_desc} (no podcast host, no text)"
                )
            else:
                d["prompt"] = f"Dramatic cinematic storytelling scene, {shots[i % len(shots)]}, {style_desc}"
    return draft_out


def _analyze_from_script_or_fallback(
    vs_id: str,
    audio_path: str,
    total_dur: float,
    sec_per_slide: float,
    mids: List[float],
    ratio: str,
    style_desc: str,
    char_desc: str,
    story_hint: str,
    script_text: str,
    production_mode: str = "slide",
    video_clip_dur: int = 10,
    hybrid_hook_sec: float = 30.0,
    music_mv_mode: bool = False,
    singer_muse_mode: bool = False,
    stage_lighting_preset: str = "",
) -> Tuple[List[Dict[str, Any]], str]:
    import tempfile as _tempfile
    import hhd_extensions

    clean_hint = (story_hint or "").strip()
    # Không dùng tên file hệ thống kiểu MiniMax_2026-..._Podcast_Host làm chủ đề gây lệch cảnh!
    stem_raw = Path(audio_path).stem if audio_path else ""
    if not clean_hint and stem_raw and not re.search(r"(minimax|podcast_host|elevenlabs|tts_|voice_source|audio_\d)", stem_raw, re.I):
        clean_hint = stem_raw.replace("_", " ")

    eff_script = _strip_song_section_headers_from_script(script_text) if music_mv_mode else script_text.strip()
    if eff_script:
        cues = hhd_extensions.parse_srt_or_vtt(eff_script)
        est_cnt = _estimate_slide_count(total_dur, sec_per_slide, production_mode, video_clip_dur, hybrid_hook_sec, music_mv_mode)
        avg_sec = max(4, int(round(total_dur / max(1, est_cnt))))
        grouped = hhd_extensions.group_cues_into_scenes(cues, scene_duration=avg_sec)
        if grouped:
            max_end = max(float(g.get("end") or 0.0) for g in grouped) or total_dur
            scale = total_dur / max_end if max_end > 0 else 1.0
            draft_slides = []
            for g in grouped:
                spoken_line = str(g.get("dialogue") or g.get("text") or "").strip()
                if music_mv_mode:
                    spoken_line = _clean_music_mv_lyric_line(spoken_line)
                draft_slides.append({
                    "start": round(float(g["start"]) * scale, 2),
                    "end": round(float(g["end"]) * scale, 2),
                    "subtitle": spoken_line,
                    "prompt": "",
                    "video_prompt": "",
                    "is_climax": False,
                })
            _convert_spoken_slides_with_ai(
                vs_id=vs_id,
                draft_slides=draft_slides,
                ratio=ratio,
                style_desc=style_desc,
                char_desc=char_desc,
                story_hint=clean_hint,
                pct_start=6.0,
                pct_end=24.5,
                singer_muse_mode=singer_muse_mode,
                stage_lighting_preset=stage_lighting_preset,
            )
            return draft_slides, "script_ai"

    # Không có script_text & không có Gemini Key -> BÓC BĂNG GIỌNG ĐỌC / LỜI HÁT TRỰC TIẾP TỪ FILE AUDIO + ĐẠO DIỄN AI / META MUSE!
    cuts_all = _build_silence_cuts_for_range(
        0.0, total_dur, total_dur, sec_per_slide, mids, production_mode, video_clip_dur, hybrid_hook_sec, music_mv_mode
    )
    n_total = max(1, len(cuts_all) - 1)
    draft_voice_slides: List[Dict[str, Any]] = [
        {
            "start": cuts_all[i],
            "end": cuts_all[i + 1],
            "subtitle": "",
            "prompt": "",
            "video_prompt": "",
            "is_climax": False,
        }
        for i in range(n_total)
    ]

    stt_hits = 0
    if audio_path and os.path.isfile(audio_path):
        with _tempfile.TemporaryDirectory(prefix="k94_full_stt_") as td:
            td_path = Path(td)
            done_stt = 0
            with ThreadPoolExecutor(max_workers=6) as ex:
                futs = {
                    ex.submit(_transcribe_audio_slice_free, audio_path, cuts_all[i], cuts_all[i + 1], td_path, i): i
                    for i in range(n_total)
                }
                for fut in as_completed(futs):
                    i_idx = futs[fut]
                    done_stt += 1
                    try:
                        txt_seg = (fut.result(timeout=45) or "").strip()
                    except Exception:
                        txt_seg = ""
                    if music_mv_mode:
                        txt_seg = _clean_music_mv_lyric_line(txt_seg)
                        if len(txt_seg.split()) <= 1 and len(txt_seg) <= 4:
                            txt_seg = ""
                    if txt_seg:
                        draft_voice_slides[i_idx]["subtitle"] = txt_seg
                        stt_hits += 1
                    pct_cur = round(5.0 + (done_stt / max(1, n_total)) * 7.0, 1)
                    _update_project(vs_id, {
                        "progress_pct": pct_cur,
                        "heartbeat_ts": round(time.time(), 2),
                        "step_label": (
                            f"Bước 1/3: Đang nghe nhạc, lọc đoạn Intro/Giang tấu & bóc Lyrics ({done_stt}/{n_total} phách)..."
                            if music_mv_mode
                            else f"Bước 1/3: Đang nghe & bóc tách lời thoại từng câu trong file Voice ({done_stt}/{n_total} đoạn)..."
                        ),
                    })

    if stt_hits > 0 or singer_muse_mode:
        enriched = _convert_spoken_slides_with_ai(
            vs_id=vs_id,
            draft_slides=draft_voice_slides,
            ratio=ratio,
            style_desc=style_desc,
            char_desc=char_desc,
            story_hint=clean_hint,
            pct_start=12.0,
            pct_end=24.5,
            singer_muse_mode=singer_muse_mode,
            stage_lighting_preset=stage_lighting_preset,
        )
        return draft_voice_slides, ("voice_stt_ai" if enriched > 0 else "voice_stt_direct")

    # Chỉ khi file âm thanh hoàn toàn không có tiếng người nói (nhạc không lời) mới dùng chia nhịp cảnh nhạc
    fallback_topic = clean_hint or "Emotional cinematic story"
    shots = [
        "wide establishing cinematic shot",
        "medium expressive character shot",
        "dramatic over-the-shoulder perspective",
        "close-up emotional detail shot",
        "atmospheric environmental shot with warm lighting",
        "cinematic two-shot showing dramatic emotion",
    ]
    for i, d in enumerate(draft_voice_slides):
        d["prompt"] = f"Dramatic cinematic scene illustrating '{fallback_topic}', {shots[i % len(shots)]}, {style_desc}"
    return draft_voice_slides, "silence_storyboard"


_CLIMAX_KEYWORDS = (
    "bat ngo", "kinh hoang", "bang hoang", "khoc", "nuoc mat", "het len", "chay", "no tung",
    "bi mat", "su that", "phan boi", " quyet dinh", "cuoi cung", "dinh diem", "nguy hiem",
    "cuu", "chet", "song lai", "vach tran", "sung so", "vo oa", "run ray", "gian du",
    "suddenly", "shock", "scream", "tears", "crying", "explosion", "run", "chase", "reveal",
    "truth", "betray", "climax", "danger", "dramatic", "confront", "storm", "fire", "collapse",
)


def _score_climax_intensity(item: Dict[str, Any]) -> float:
    score = 3.0 if item.get("is_climax") else 0.0
    txt = _strip_accents(f"{item.get('subtitle') or ''} {item.get('prompt') or ''}")
    for kw in _CLIMAX_KEYWORDS:
        if kw in txt:
            score += 1.2
    raw_sub = str(item.get("subtitle") or "")
    if "!" in raw_sub or "?" in raw_sub:
        score += 0.6
    return score


def _split_long_segment_evenly(seg: Dict[str, Any], max_dur: float, target_dur: float) -> List[Dict[str, Any]]:
    dur = float(seg["end"]) - float(seg["start"])
    if dur <= max_dur or target_dur <= 1.5:
        return [seg]
    n_parts = max(2, int(round(dur / target_dur)))
    if dur / n_parts > max_dur:
        n_parts += 1
    st0 = float(seg["start"])
    en0 = float(seg["end"])
    step = (en0 - st0) / n_parts

    # Chia lời thoại tự nhiên theo dấu câu hoặc theo số từ để phụ đề khớp từng nhịp
    sub = str(seg.get("subtitle") or "").strip()
    sub_parts: List[str] = [""] * n_parts
    if sub:
        words = sub.split()
        if len(words) >= n_parts:
            w_step = len(words) / float(n_parts)
            for i in range(n_parts):
                a = int(round(i * w_step))
                b = len(words) if i == n_parts - 1 else int(round((i + 1) * w_step))
                sub_parts[i] = " ".join(words[a:b]).strip()
        else:
            sub_parts[0] = sub

    angle_variants = (
        "establishing medium-wide angle",
        "closer emotional tracking angle continuing seamlessly",
        "dramatic close-up detail perspective continuing the action",
        "atmospheric reverse angle settling the scene",
    )
    out: List[Dict[str, Any]] = []
    base_p = str(seg.get("prompt") or "").strip().rstrip(".")
    base_vp = str(seg.get("video_prompt") or "").strip()
    for i in range(n_parts):
        p_st = round(st0 + i * step, 2)
        p_en = round(en0 if i == n_parts - 1 else (st0 + (i + 1) * step), 2)
        ang = angle_variants[i % len(angle_variants)]
        part_sub = sub_parts[i]
        if i == 0:
            new_p = base_p
        elif part_sub:
            new_p = f'{base_p}, {ang}, specifically dramatizing: "{part_sub}"'
        else:
            new_p = f"{base_p}, {ang}"
        out.append({
            "start": p_st,
            "end": p_en,
            "subtitle": part_sub,
            "prompt": new_p,
            "video_prompt": base_vp if i == 0 else "",
            "char_tags": seg.get("char_tags"),
            "is_climax": bool(seg.get("is_climax")),
            "_force_media_type": seg.get("_force_media_type"),
            "_key_reason": seg.get("_key_reason", ""),
        })
    return out


def _normalize_slides_timeline(
    raw_slides: List[Dict[str, Any]],
    total_dur: float,
    ratio: str,
    style_tpl: Optional[Dict[str, Any]],
    chars: List[Dict[str, Any]],
    production_mode: str = "slide",
    video_clip_dur: int = 10,
    hybrid_hook_sec: float = 30.0,
    video_workflow: str = "direct_t2v",
    music_mv_mode: bool = False,
    beat_times: Optional[List[float]] = None,
    drop_times: Optional[List[float]] = None,
    singer_muse_mode: bool = False,
    stage_lighting_preset: str = "",
) -> List[Dict[str, Any]]:
    p_mode = (production_mode or "slide").strip().lower()
    clip_dur = 5 if int(video_clip_dur or 10) <= 5 else 10
    v_wf = (video_workflow or "direct_t2v").strip().lower()

    if not raw_slides:
        raw_slides = [{"start": 0.0, "end": total_dur, "subtitle": "", "prompt": "Cinematic atmospheric scene"}]

    cleaned: List[Dict[str, Any]] = []
    for item in raw_slides:
        try:
            st = max(0.0, float(item.get("start") or 0.0))
            en = max(st + 0.5, float(item.get("end") or (st + 5.0)))
        except Exception:
            st, en = 0.0, 5.0
        raw_ct = item.get("char_tags")
        ct_val: Optional[List[str]] = (
            [str(x).strip().upper() for x in raw_ct if str(x).strip()]
            if isinstance(raw_ct, list)
            else None
        )
        sub_txt = str(item.get("subtitle") or "").strip()
        if music_mv_mode:
            sub_txt = _clean_music_mv_lyric_line(sub_txt)
        cleaned.append({
            "start": st,
            "end": en,
            "subtitle": sub_txt,
            "prompt": str(item.get("prompt") or "").strip() or "Cinematic storytelling illustration, atmospheric lighting",
            "video_prompt": str(item.get("video_prompt") or item.get("motion_prompt") or "").strip(),
            "char_tags": ct_val,
            "is_climax": bool(item.get("is_climax")),
        })

    cleaned.sort(key=lambda x: x["start"])

    raw_end = cleaned[-1]["end"]
    if raw_end > 0 and abs(raw_end - total_dur) > max(2.5, total_dur * 0.12):
        factor = total_dur / raw_end
        for c in cleaned:
            c["start"] *= factor
            c["end"] *= factor

    min_seg_sec = 3.2 if p_mode == "full_video" else 2.0
    merged: List[Dict[str, Any]] = []
    for idx, c in enumerate(cleaned):
        st = 0.0 if idx == 0 else merged[-1]["end"]
        en = total_dur if idx == len(cleaned) - 1 else min(total_dur, max(st + 0.5, c["end"]))
        # Trong Chế độ MV Ca nhạc: KHÔNG gộp chung đoạn Nhạc dạo với đoạn có hát, và KHÔNG gộp 2 câu của 2 ca sĩ khác nhau trong bài Song ca!
        can_merge_mv = True
        if music_mv_mode and merged:
            prev_has_sub = bool(merged[-1]["subtitle"])
            cur_has_sub = bool(c["subtitle"])
            if prev_has_sub != cur_has_sub and (en - st) >= 1.6:
                can_merge_mv = False
            elif prev_has_sub and cur_has_sub and isinstance(merged[-1].get("char_tags"), list) and isinstance(c.get("char_tags"), list):
                if set(merged[-1]["char_tags"]) != set(c["char_tags"]) and (en - st) >= 1.8:
                    can_merge_mv = False
        if merged and (en - st) < min_seg_sec and can_merge_mv:
            merged[-1]["end"] = en
            if c["subtitle"]:
                merged[-1]["subtitle"] = (merged[-1]["subtitle"] + " " + c["subtitle"]).strip()
            c_prm = (c.get("prompt") or "").strip()
            if c_prm and c_prm.lower() not in (merged[-1].get("prompt") or "").lower():
                merged[-1]["prompt"] = f"{merged[-1]['prompt'].rstrip('.')} — transitioning into: {c_prm}"
            c_vp = (c.get("video_prompt") or "").strip()
            if c_vp and not (merged[-1].get("video_prompt") or "").strip():
                merged[-1]["video_prompt"] = c_vp
            if c.get("is_climax"):
                merged[-1]["is_climax"] = True
            if isinstance(c["char_tags"], list):
                prev_ct = merged[-1].get("char_tags")
                base_ct = list(prev_ct) if isinstance(prev_ct, list) else []
                for tg in c["char_tags"]:
                    if tg not in base_ct:
                        base_ct.append(tg)
                merged[-1]["char_tags"] = base_ct
        else:
            merged.append({
                "start": round(st, 2),
                "end": round(en, 2),
                "subtitle": c["subtitle"],
                "prompt": c["prompt"],
                "video_prompt": c.get("video_prompt") or "",
                "char_tags": c["char_tags"],
                "is_climax": bool(c.get("is_climax")),
            })

    if merged:
        merged[0]["start"] = 0.0
        merged[-1]["end"] = round(total_dur, 2)
        if merged[-1]["end"] <= merged[-1]["start"]:
            merged[-1]["start"] = max(0.0, round(total_dur - 2.0, 2))

    # Căn khớp ranh giới chuyển cảnh vào đúng Phách Trống / Bass Kick (Beat-Snap) khi bật Chế độ MV Ca Nhạc
    if music_mv_mode and beat_times and len(merged) >= 2:
        for i in range(len(merged) - 1):
            cur_cut = merged[i]["end"]
            prev_st = merged[i]["start"]
            next_en = merged[i + 1]["end"]
            # Dung sai ±0.32s ở đoạn không lời, ±0.22s ở đoạn có lời để vừa bắt đúng tiếng trống vừa không cắt lẹm chữ hát
            tol_b = 0.32 if (not merged[i]["subtitle"] or not merged[i + 1]["subtitle"]) else 0.22
            near_b = min(beat_times, key=lambda b: abs(b - cur_cut))
            if abs(near_b - cur_cut) <= tol_b and (near_b - prev_st) >= 1.5 and (next_en - near_b) >= 1.5:
                snapped = round(near_b, 2)
                merged[i]["end"] = snapped
                merged[i + 1]["start"] = snapped

    # Gán vai trò cảnh (Hook / Bass Drop / Cao trào / Nhạc dạo) và quyết định media_type ("video" vs "image")
    eff_hook_sec = min(max(10.0, float(hybrid_hook_sec or 30.0)), max(10.0, total_dur * 0.45))
    scores: List[float] = []
    drop_hit_flags: List[bool] = []
    for m in merged:
        sc_val = _score_climax_intensity(m)
        is_drop_hit = False
        if music_mv_mode and drop_times:
            # Nếu phân cảnh chứa hoặc bắt đầu sát điểm bùng nổ Bass Drop / Điệp khúc -> ưu tiên tối đa quay Video!
            if any((m["start"] - 0.6) <= dt <= (m["end"] + 0.4) for dt in drop_times):
                sc_val += 3.5
                is_drop_hit = True
        scores.append(sc_val)
        drop_hit_flags.append(is_drop_hit)

    if p_mode == "full_video":
        for i, m in enumerate(merged):
            m["_force_media_type"] = "video"
            if drop_hit_flags[i]:
                m["_key_reason"] = "drop"
            elif music_mv_mode and not m["subtitle"]:
                m["_key_reason"] = "instrumental"
            elif m["start"] < min(20.0, total_dur * 0.3):
                m["_key_reason"] = "hook"
            elif scores[i] >= 2.0:
                m["_key_reason"] = "climax"
            else:
                m["_key_reason"] = ""
    elif p_mode == "hybrid":
        body_indices: List[int] = []
        for i, m in enumerate(merged):
            if m["start"] < eff_hook_sec or i == 0:
                m["_force_media_type"] = "video"
                m["_key_reason"] = "drop" if drop_hit_flags[i] else ("instrumental" if (music_mv_mode and not m["subtitle"]) else "hook")
            else:
                m["_force_media_type"] = "image"
                m["_key_reason"] = "instrumental" if (music_mv_mode and not m["subtitle"]) else ""
                body_indices.append(i)

        # Chọn thêm ~25% cảnh Cao trào / Bass Drop đắt giá nhất phần thân bài để quay Video thật!
        if body_indices:
            ratio_climax = 0.26 if music_mv_mode else 0.22
            target_climax_cnt = max(1, int(round(len(body_indices) * ratio_climax)))
            ranked_body = sorted(
                body_indices,
                key=lambda bi: (scores[bi], 1 if bi == len(merged) - 1 and total_dur >= 45.0 else 0, -(bi % 4)),
                reverse=True,
            )
            chosen_climax = set(ranked_body[:target_climax_cnt])
            if total_dur >= 60.0:
                chosen_climax.add(body_indices[-1])
            for bi in chosen_climax:
                merged[bi]["_force_media_type"] = "video"
                if drop_hit_flags[bi]:
                    merged[bi]["_key_reason"] = "drop"
                elif bi == len(merged) - 1 and scores[bi] < 1.5:
                    merged[bi]["_key_reason"] = "finale"
                else:
                    merged[bi]["_key_reason"] = "climax"
    else:
        # Chế độ Slide ảnh: mặc định tất cả là "image", gắn sẵn huy hiệu Drop / Nhạc dạo / Cao trào cho người dùng dễ theo dõi!
        for i, m in enumerate(merged):
            m["_force_media_type"] = "image"
            if drop_hit_flags[i]:
                m["_key_reason"] = "drop"
            elif music_mv_mode and not m["subtitle"]:
                m["_key_reason"] = "instrumental"
            elif i == 0:
                m["_key_reason"] = "hook"
            elif scores[i] >= 2.2:
                m["_key_reason"] = "climax"
            else:
                m["_key_reason"] = ""

    # Tự động chia nhỏ các cảnh Video quá dài (>13.8s với clip 10s hoặc >7.8s với clip 5s) để không bị co giãn quá mức
    max_vid_seg = 7.8 if clip_dur <= 5 else 13.8
    ideal_vid_seg = 4.8 if clip_dur <= 5 else 8.8
    refined: List[Dict[str, Any]] = []
    for m in merged:
        if m.get("_force_media_type") == "video" and (m["end"] - m["start"]) > max_vid_seg:
            refined.extend(_split_long_segment_evenly(m, max_vid_seg, ideal_vid_seg))
        else:
            refined.append(m)

    if refined:
        refined[0]["start"] = 0.0
        refined[-1]["end"] = round(total_dur, 2)

    use_i2v_flag = v_wf == "storyboard_i2v"
    use_chain_flag = v_wf == "frame_chain"

    final_slides: List[Dict[str, Any]] = []
    for idx, m in enumerate(refined, start=1):
        dur = round(max(1.0, m["end"] - m["start"]), 2)
        m_type = str(m.get("_force_media_type") or ("video" if p_mode == "full_video" else "image"))
        key_reason = str(m.get("_key_reason") or "")
        slide_draft: Dict[str, Any] = {
            "index": idx,
            "start": round(m["start"], 2),
            "end": round(m["end"], 2),
            "duration": dur,
            "subtitle": m["subtitle"],
            "prompt": m["prompt"],
            "char_tags": m.get("char_tags"),
            "media_type": m_type,
            "is_key_scene": bool(key_reason),
            "key_reason": key_reason,
        }
        matched_c = _match_chars_for_slides([slide_draft], chars)
        # BẢO HIỂM KHÓA CỨNG CA SĨ TRONG CHẾ ĐỘ MV CA SĨ:
        # Mọi cảnh có lời hát (hoặc cảnh nhạc dạo có bóng dáng ca sĩ, không ghi 'no singer visible') BẮT BUỘC phải gắn ảnh tham chiếu Ca Sĩ!
        if singer_muse_mode and chars and not matched_c:
            prm_low = (m.get("prompt") or "").lower()
            is_pure_no_singer = any(
                kw in prm_low
                for kw in ("no singer", "no people", "nobody", "empty stage", "pure spectacle", "aerial shot of city")
            )
            if not is_pure_no_singer:
                matched_c = list(chars[:2])
        is_duet_proj_flag = bool(singer_muse_mode and len(chars) >= 2)
        slide_draft["char_tags"] = [c["tag"] for c in matched_c if c.get("tag")] if chars else (m.get("char_tags") or [])
        slide_draft["full_prompt"] = _compose_full_image_prompt(
            m["prompt"],
            ratio,
            style_tpl,
            matched_c,
            subtitle=m["subtitle"],
            singer_muse_mode=singer_muse_mode,
            stage_lighting_preset=stage_lighting_preset,
            is_duet_project=is_duet_proj_flag,
        )

        eff_clip_dur = 5 if (clip_dur <= 5 or dur <= 5.8) else 10
        v_prm = (m.get("video_prompt") or "").strip() or _build_default_motion_prompt(
            m["prompt"], m["subtitle"], clip_dur=eff_clip_dur, scene_idx=idx
        )
        slide_draft["video_prompt"] = v_prm
        slide_draft["video_clip_dur"] = eff_clip_dur
        slide_draft["video_mode"] = "i2v" if use_i2v_flag else ("chain" if use_chain_flag else "t2v")
        slide_draft["chain_from_idx"] = (idx - 1) if (use_chain_flag and idx > 1 and m_type == "video") else 0
        slide_draft["full_video_prompt"] = _compose_full_video_prompt(
            raw_video_prompt=v_prm,
            raw_image_prompt=m["prompt"],
            ratio=ratio,
            clip_dur=eff_clip_dur,
            style_tpl=style_tpl,
            chars=matched_c,
            scene_idx=idx,
            use_i2v_first_frame=use_i2v_flag,
            chain_continuity=(use_chain_flag and idx > 1),
            subtitle=m["subtitle"],
            singer_muse_mode=singer_muse_mode,
            stage_lighting_preset=stage_lighting_preset,
            key_reason=key_reason,
            is_duet_project=is_duet_proj_flag,
        )
        slide_draft.update({
            "image_task_id": "",
            "image_status": "pending",
            "image_path": "",
            "video_task_id": "",
            "video_status": "pending",
            "video_path": "",
            "video_error": "",
            "error": "",
        })
        final_slides.append(slide_draft)
    return final_slides


def analyze_project_voice(proj: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], str]:
    vs_id = str(proj["id"])
    voice_path = str(proj.get("voice_path") or "")
    total_dur = float(proj.get("voice_duration") or _probe_duration(voice_path))
    raw_sps = proj.get("sec_per_slide")
    sec_per_slide = 0.0 if (raw_sps is not None and float(raw_sps) <= 0.5) else max(3.0, min(45.0, float(raw_sps or 6.0)))
    production_mode = str(proj.get("production_mode") or "slide").strip().lower()
    video_clip_dur = 5 if int(proj.get("video_clip_dur") or 10) <= 5 else 10
    hybrid_hook_sec = float(proj.get("hybrid_hook_sec") or 30.0)
    video_workflow = str(proj.get("video_workflow") or "direct_t2v").strip().lower()
    music_mv_mode = bool(proj.get("music_mv_mode", False))
    singer_muse_mode = bool(proj.get("singer_muse_mode", False))
    stage_lighting_preset = str(proj.get("stage_lighting_preset") or "").strip()
    ratio = proj.get("ratio") or "9:16"
    story_hint = str(proj.get("story_hint") or proj.get("title") or "").strip()
    script_text = str(proj.get("script_text") or "").strip()
    if music_mv_mode and script_text:
        script_text = _strip_song_section_headers_from_script(script_text)

    style_tpl, raw_chars = _load_style_and_chars(proj.get("template_id") or "", proj.get("selected_char_ids") or [])
    chars = _enrich_chars_with_auto_mv_wardrobe(
        raw_chars,
        singer_muse_mode=singer_muse_mode,
        style_tpl=style_tpl,
        stage_lighting_preset=stage_lighting_preset,
        song_hint=story_hint,
        locked_wardrobe=str(proj.get("auto_singer_wardrobe") or ""),
    )
    if singer_muse_mode and chars and not (raw_chars[0].get("clothing") or "").strip():
        _update_project(vs_id, {"auto_singer_wardrobe": chars[0].get("clothing") or ""})
    style_desc = (style_tpl.get("style_lock_text") or "") if style_tpl else "Photorealistic cinematic storytelling, rich lighting, high detail"
    char_desc = "; ".join(
        f"TAG={c.get('tag') or 'CHAR'} | Name={c['name']} | StageWardrobe={c.get('clothing') or 'consistent outfit'}"
        for c in chars
        if c.get("name")
    )

    proj_dir = Path(proj["project_dir"])
    proj_dir.mkdir(parents=True, exist_ok=True)

    # Bước 1A: Quét khoảng lặng âm thanh & DSP Phách Trống / Bass Drop (1% -> 4.5%)
    beat_times: List[float] = []
    drop_times: List[float] = []
    with _StepHeartbeatTicker(
        vs_id,
        1.0,
        4.5,
        expected_sec=max(4.0, total_dur / 100.0),
        label_prefix=(
            "Bước 1/3: 🎵 Đang quét dải trầm Kick/Bass bắt phách nhạc & nhận diện đoạn Intro/Drop"
            if music_mv_mode
            else "Bước 1/3: Đang quét sóng âm & nhận diện nhịp ngắt câu trong file Voice"
        ),
    ):
        mids = _detect_silence_midpoints(voice_path)
        if music_mv_mode:
            beat_times, drop_times = _detect_music_beats_and_drops(voice_path)
            if beat_times:
                # Kết hợp cả khoảng nghỉ lẫn phách trống mạnh để bộ cắt cảnh bám chuẩn nhịp bài hát
                mids = sorted(set(mids + beat_times))
            _update_project(vs_id, {
                "detected_beats_count": len(beat_times),
                "detected_drops_count": len(drop_times),
            })

    # Kiểm tra trước xem có Gemini API Key không để không tốn công cắt MP3 nếu chạy chế độ Script/Offline
    gem_keys, _ = _collect_available_gemini_keys()
    if gem_keys:
        chunks = _split_audio_into_analysis_chunks(vs_id, voice_path, total_dur, proj_dir, mids)
        if chunks:
            combined_raw: List[Dict[str, Any]] = []
            gemini_ok_chunks = 0
            n_ch = len(chunks)
            for idx, (ch_file, st_offset, en_offset) in enumerate(chunks):
                pct_s = 8.0 + (idx / n_ch) * 16.5
                pct_e = 8.0 + ((idx + 1) / n_ch) * 16.5
                ch_dur = max(1.0, en_offset - st_offset)
                local_beats = [round(b - st_offset, 2) for b in beat_times if st_offset <= b <= en_offset] if music_mv_mode else None
                local_drops = [round(d - st_offset, 2) for d in drop_times if st_offset <= d <= en_offset] if music_mv_mode else None
                with _StepHeartbeatTicker(
                    vs_id,
                    pct_s,
                    pct_e,
                    expected_sec=22.0,
                    label_prefix=(
                        f"Bước 1/3: 🎵 Đạo diễn MV Gemini đang bắt phách nhạc & lọc đoạn không lời ({idx + 1}/{n_ch}: {int(st_offset)}s–{int(en_offset)}s)"
                        if music_mv_mode
                        else f"Bước 1/3: Gemini AI đang nghe & tách nhịp Ảnh/Video đoạn {idx + 1}/{n_ch} ({int(st_offset)}s–{int(en_offset)}s)"
                    ),
                ):
                    try:
                        chunk_eff_sps = _effective_sec_at(
                            (st_offset + en_offset) / 2.0,
                            total_dur,
                            sec_per_slide,
                            production_mode,
                            video_clip_dur,
                            hybrid_hook_sec,
                            music_mv_mode,
                        )
                        ch_slides = _call_gemini_multimodal_audio(
                            audio_chunk_path=ch_file,
                            chunk_dur=ch_dur,
                            sec_per_slide=chunk_eff_sps,
                            ratio=ratio,
                            style_desc=style_desc,
                            char_desc=char_desc,
                            story_hint=story_hint,
                            script_hint=script_text if n_ch == 1 else "",
                            production_mode=production_mode,
                            music_mv_mode=music_mv_mode,
                            beat_anchors=local_beats,
                            drop_peaks=local_drops,
                            singer_muse_mode=singer_muse_mode,
                            stage_lighting_preset=stage_lighting_preset,
                            lead_singer_info=chars[0] if chars else None,
                            all_singers_info=chars if chars else None,
                        )
                        for s in ch_slides:
                            combined_raw.append({
                                "start": float(s.get("start") or 0.0) + st_offset,
                                "end": float(s.get("end") or ch_dur) + st_offset,
                                "subtitle": s.get("subtitle") or "",
                                "prompt": s.get("prompt") or "",
                                "video_prompt": s.get("video_prompt") or s.get("motion_prompt") or "",
                                "is_climax": bool(s.get("is_climax")),
                                "char_tags": s.get("char_tags") if isinstance(s.get("char_tags"), list) else None,
                            })
                        gemini_ok_chunks += 1
                    except Exception:
                        # Nếu 1 đoạn trong bài dài bị nghẽn mạng Gemini, tự bóc lời thoại trực tiếp từ đoạn âm thanh đó + AI/Muse để không bao giờ lệch nội dung!
                        fb_part = _build_local_silence_window_slides(
                            st_sec=st_offset,
                            en_sec=en_offset,
                            sec_per_slide=sec_per_slide,
                            mids=mids,
                            ratio=ratio,
                            style_desc=style_desc,
                            char_desc=char_desc,
                            topic=story_hint or "",
                            use_text_llm=True,
                            total_dur=total_dur,
                            production_mode=production_mode,
                            video_clip_dur=video_clip_dur,
                            hybrid_hook_sec=hybrid_hook_sec,
                            audio_path=voice_path,
                            music_mv_mode=music_mv_mode,
                            singer_muse_mode=singer_muse_mode,
                            stage_lighting_preset=stage_lighting_preset,
                        )
                        combined_raw.extend(fb_part)

            if combined_raw and gemini_ok_chunks > 0:
                return (
                    _normalize_slides_timeline(
                        combined_raw,
                        total_dur,
                        ratio,
                        style_tpl,
                        chars,
                        production_mode=production_mode,
                        video_clip_dur=video_clip_dur,
                        hybrid_hook_sec=hybrid_hook_sec,
                        video_workflow=video_workflow,
                        music_mv_mode=music_mv_mode,
                        beat_times=beat_times,
                        drop_times=drop_times,
                        singer_muse_mode=singer_muse_mode,
                        stage_lighting_preset=stage_lighting_preset,
                    ),
                    "gemini_mv_audio" if music_mv_mode else "gemini_audio",
                )

    fb_raw, mode_used = _analyze_from_script_or_fallback(
        vs_id=vs_id,
        audio_path=voice_path,
        total_dur=total_dur,
        sec_per_slide=sec_per_slide,
        mids=mids,
        ratio=ratio,
        style_desc=style_desc,
        char_desc=char_desc,
        story_hint=story_hint,
        script_text=script_text,
        production_mode=production_mode,
        video_clip_dur=video_clip_dur,
        hybrid_hook_sec=hybrid_hook_sec,
        music_mv_mode=music_mv_mode,
        singer_muse_mode=singer_muse_mode,
        stage_lighting_preset=stage_lighting_preset,
    )
    return (
        _normalize_slides_timeline(
            fb_raw,
            total_dur,
            ratio,
            style_tpl,
            chars,
            production_mode=production_mode,
            video_clip_dur=video_clip_dur,
            hybrid_hook_sec=hybrid_hook_sec,
            video_workflow=video_workflow,
            music_mv_mode=music_mv_mode,
            beat_times=beat_times,
            drop_times=drop_times,
            singer_muse_mode=singer_muse_mode,
            stage_lighting_preset=stage_lighting_preset,
        ),
        mode_used,
    )


# ==============================================================================
# BƯỚC 2: ĐỘNG CƠ ĐẨY HÀNG ĐỢI KÉP MUSE IMAGE + MUSE VIDEO (SLIDE / HYBRID / FULL VIDEO / I2V)
# ==============================================================================

_auto_scope_switch_memory: Dict[str, float] = {}


def _count_live_muse_accounts() -> Tuple[int, int]:
    from backend import database

    with database._db_lock:
        conn = database.get_conn()
        try:
            total_en = conn.execute(
                "SELECT COUNT(*) FROM accounts WHERE archived = 0 AND enabled = 1"
            ).fetchone()[0]
            live_cnt = conn.execute(
                "SELECT COUNT(*) FROM accounts WHERE archived = 0 AND enabled = 1 "
                "AND lower(coalesce(auth_status,'')) NOT IN ('expired','unauthorized','logged_out')"
            ).fetchone()[0]
            return int(total_en or 0), int(live_cnt or 0)
        finally:
            conn.close()


def _ensure_muse_queue_scope(preferred_kind: str) -> None:
    """Kích hoạt hoặc chuyển scope hàng đợi Muse ('image' / 'video') mượt mà không cần thao tác tay."""
    from backend import database, muse_worker

    qm = muse_worker.queue_manager
    want = "video" if str(preferred_kind).lower() == "video" else "image"

    try:
        import hhd_pro_upgrades
        if hasattr(hhd_pro_upgrades, "_account_cooldown_until"):
            hhd_pro_upgrades._account_cooldown_until.clear()
    except Exception:
        pass

    if not qm.running:
        try:
            qm.retry_only = False
            qm._target_batch_ids = None
            qm._target_project_id = None
            qm.start({"scope": want, "retry_only": False, "batch_ids": [], "project_id": None})
        except Exception:
            pass
        return

    cur_scope = str(getattr(qm, "scope", "") or "").lower()
    qm.retry_only = False
    qm._target_batch_ids = None
    qm._target_project_id = None
    if cur_scope == want:
        return

    # Nếu Queue đang bật ở scope cũ nhưng thực tế không còn task nào của scope cũ đang chờ/chạy -> đổi mượt sang scope mới!
    active_cnt = len(getattr(qm, "active_tasks", set()) or set())
    if active_cnt == 0 and cur_scope in ("image", "video"):
        try:
            with database._db_lock:
                conn = database.get_conn()
                try:
                    rem_old = conn.execute(
                        """
                        SELECT COUNT(*) FROM tasks t
                        JOIN batches b ON b.id = t.batch_id
                        WHERE t.archived = 0 AND t.status = 'queued' AND b.kind = ?
                        """,
                        (cur_scope,),
                    ).fetchone()[0]
                finally:
                    conn.close()
            if int(rem_old or 0) == 0:
                qm.scope = want
        except Exception:
            pass


def enqueue_master_stage_look(
    vs_id: str,
    auto_continue_media: bool = True,
    next_action: str = "",
    target_indices: Optional[List[int]] = None,
) -> Optional[str]:
    """
    Giải pháp 1 (95% Consistency): Đẩy 1 lệnh Muse Image ưu tiên tạo 'Ảnh Mẫu Ca Sĩ Mặc Đồ Sân Khấu Chuẩn'
    từ ảnh chân dung gốc, lưu thành `master_stage_ref` để ghim kép [Mặt gốc #1 + Mẫu đồ sân khấu #2] cho toàn bộ MV!
    """
    from backend import database, server

    proj = _get_project(vs_id)
    if not proj:
        return None

    style_tpl, raw_chars = _load_style_and_chars(proj.get("template_id") or "", proj.get("selected_char_ids") or [])
    s_muse = bool(proj.get("singer_muse_mode", False))
    s_preset = str(proj.get("stage_lighting_preset") or "")
    chars = _enrich_chars_with_auto_mv_wardrobe(
        raw_chars,
        singer_muse_mode=s_muse,
        style_tpl=style_tpl,
        stage_lighting_preset=s_preset,
        song_hint=str(proj.get("story_hint") or proj.get("title") or ""),
        locked_wardrobe=str(proj.get("auto_singer_wardrobe") or ""),
    )
    if not chars or not chars[0].get("ref"):
        return None

    valid_singers = [
        c for c in chars[:2]
        if c.get("ref") and (database.REFS_DIR / str(c["ref"])).is_file()
    ]
    if not valid_singers:
        return None

    ms_refs = [str(c["ref"]) for c in valid_singers]
    names_lbl = " & ".join(str(c.get("name") or "Ca Sĩ") for c in valid_singers)
    ratio = proj.get("ratio") or "9:16"
    master_dir = Path(proj["project_dir"]) / "master_look"
    master_dir.mkdir(parents=True, exist_ok=True)
    prompt_txt = _compose_master_stage_look_prompt(valid_singers, ratio, style_tpl, s_preset)

    now = database.now_iso()
    batch_id = f"batch_mslook_{uuid.uuid4().hex[:8]}"
    tid = f"task_{uuid.uuid4().hex[:10]}"

    with database._db_lock:
        conn = database.get_conn()
        try:
            conn.execute(
                """
                INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                VALUES (?, 'image', NULL, ?, 2, 4, ?, ?, 0, ?)
                """,
                (batch_id, ratio, str(master_dir), now, f"[MasterStageLook] {proj.get('title')}"),
            )
            seq_no = server._next_task_seq(conn)
            conn.execute(
                """
                INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived, scene_no)
                VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0, 1)
                """,
                (tid, batch_id, seq_no, prompt_txt, json.dumps(ms_refs, ensure_ascii=False), now, now),
            )
            conn.commit()
        finally:
            conn.close()

    eff_action = next_action or ("auto_all" if auto_continue_media else "")
    upd_patch: Dict[str, Any] = {
        "master_stage_task_id": tid,
        "master_stage_status": "generating",
        "master_stage_auto_continue": bool(eff_action),
        "master_stage_next_action": eff_action,
        "master_stage_target_indices": list(target_indices) if target_indices else [],
        "auto_singer_wardrobe": valid_singers[0].get("clothing") or proj.get("auto_singer_wardrobe") or "",
        "heartbeat_ts": round(time.time(), 2),
        "queue_running": True,
    }
    if eff_action:
        upd_patch["status"] = "generating_images"
        upd_patch["progress_pct"] = max(24.5, float(proj.get("progress_pct") or 24.5))
        upd_patch["step_label"] = (
            f"Bước 2A/3: 👗 Muse Image đang tạo 'Ảnh Mẫu Trang Phục Sân Khấu Chuẩn' cho {names_lbl} (khóa đồng bộ 95% xuyên suốt MV)..."
        )
    else:
        upd_patch["step_label"] = f"👗 Đang vẽ lại Ảnh Mẫu Trang Phục Sân Khấu mới cho {names_lbl} trên Muse Image..."

    _update_project(vs_id, upd_patch)
    _ensure_muse_queue_scope("image")
    return tid


def enqueue_slide_images(
    vs_id: str,
    target_indices: Optional[List[int]] = None,
    gen_mode_override: Optional[str] = None,
    keep_project_status: bool = False,
) -> int:
    from backend import database, server

    proj = _get_project(vs_id)
    if not proj:
        return 0

    slides = proj.get("slides") or []
    if not slides:
        return 0

    style_tpl, raw_chars = _load_style_and_chars(proj.get("template_id") or "", proj.get("selected_char_ids") or [])
    chars = _enrich_chars_with_auto_mv_wardrobe(
        raw_chars,
        singer_muse_mode=bool(proj.get("singer_muse_mode", False)),
        style_tpl=style_tpl,
        stage_lighting_preset=str(proj.get("stage_lighting_preset") or ""),
        song_hint=str(proj.get("story_hint") or proj.get("title") or ""),
        locked_wardrobe=str(proj.get("auto_singer_wardrobe") or ""),
    )
    from hhd_core.film_studio import load_sets_by_ids
    proj_sets = load_sets_by_ids(proj.get("selected_set_ids"))
    set_refs_extra = [s["ref"] for s in proj_sets if s.get("ref")]
    ratio = proj.get("ratio") or "9:16"
    proj_dir = Path(proj["project_dir"]) / "slides"
    proj_dir.mkdir(parents=True, exist_ok=True)

    raw_mode = (gen_mode_override or proj.get("gen_mode") or "grid_2x2").strip().lower()
    # Nếu người dùng bấm vẽ lại thủ công đúng 1 slide đơn lẻ -> vẽ riêng 1:1 sắc nét
    use_grid_2x2 = (raw_mode == "grid_2x2") and not (target_indices and len(target_indices) == 1)

    target_set = set(int(x) for x in target_indices) if target_indices is not None else None
    to_enqueue: List[Dict[str, Any]] = []
    for sl in slides:
        idx = int(sl.get("index") or 0)
        if target_set is not None:
            if idx in target_set:
                to_enqueue.append(sl)
        else:
            has_img = sl.get("image_path") and os.path.isfile(str(sl.get("image_path")))
            if not has_img and sl.get("image_status") not in ("queued", "generating", "sending", "opening_chat", "downloading"):
                to_enqueue.append(sl)

    if not to_enqueue:
        return 0

    now = database.now_iso()
    batch_id = f"batch_vs_{uuid.uuid4().hex[:8]}"
    # idx -> (task_id, grid_slot_or_none)
    enqueued_map: Dict[int, Tuple[str, Optional[int]]] = {}
    muse_task_count = 0

    with database._db_lock:
        conn = database.get_conn()
        try:
            conn.execute(
                """
                INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                VALUES (?, 'image', NULL, ?, 4, 4, ?, ?, 0, ?)
                """,
                (batch_id, ratio, str(proj_dir), now, f"[VoiceSlide-Img] {proj.get('title')}"),
            )

            s_muse_flag = bool(proj.get("singer_muse_mode", False))
            s_preset_val = str(proj.get("stage_lighting_preset") or "")
            is_duet_p = bool(s_muse_flag and len(chars) >= 2)
            if use_grid_2x2 and len(to_enqueue) >= 2:
                # Chia thành các nhóm 4 phân cảnh / 1 lượt tạo ảnh 2x2 trên Muse (tăng tốc gấp 4 lần + đính kèm Dual-Anchor Mặt Gốc #1 + Mẫu Đồ Sân Khấu #2!)
                for g_start in range(0, len(to_enqueue), 4):
                    grp = to_enqueue[g_start : g_start + 4]
                    if len(grp) == 1:
                        sl = grp[0]
                        idx = int(sl["index"])
                        sl_chars = _match_chars_for_slides([sl], chars)
                        sl_refs, valid_ms_ref = _collect_char_refs_with_master(sl_chars, proj, extra_refs=set_refs_extra, limit=8)
                        full_p = _compose_full_image_prompt(
                            sl.get("prompt") or "",
                            ratio,
                            style_tpl,
                            sl_chars,
                            subtitle=sl.get("subtitle") or "",
                            standing_sets=proj_sets,
                            singer_muse_mode=s_muse_flag,
                            stage_lighting_preset=s_preset_val,
                            master_stage_ref=valid_ms_ref,
                            is_duet_project=is_duet_p,
                        )
                        sl["full_prompt"] = full_p
                        tid = f"task_{uuid.uuid4().hex[:10]}"
                        seq_no = server._next_task_seq(conn)
                        conn.execute(
                            """
                            INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived, scene_no)
                            VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0, ?)
                            """,
                            (tid, batch_id, seq_no, full_p, json.dumps(sl_refs, ensure_ascii=False), now, now, idx),
                        )
                        enqueued_map[idx] = (tid, None)
                        muse_task_count += 1
                    else:
                        grp_chars = _match_chars_for_slides(grp, chars)
                        grp_refs, grp_ms_ref = _collect_char_refs_with_master(grp_chars, proj, extra_refs=set_refs_extra, limit=8)
                        grid_p = _compose_grid_2x2_prompt(
                            grp,
                            ratio,
                            style_tpl,
                            chars if is_duet_p else grp_chars,
                            singer_muse_mode=s_muse_flag,
                            stage_lighting_preset=s_preset_val,
                            master_stage_ref=grp_ms_ref,
                        )
                        tid = f"task_{uuid.uuid4().hex[:10]}"
                        seq_no = server._next_task_seq(conn)
                        first_idx = int(grp[0]["index"])
                        conn.execute(
                            """
                            INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived, scene_no)
                            VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0, ?)
                            """,
                            (tid, batch_id, seq_no, grid_p, json.dumps(grp_refs, ensure_ascii=False), now, now, first_idx),
                        )
                        for slot_i, sl in enumerate(grp):
                            idx = int(sl["index"])
                            sl_chars = _match_chars_for_slides([sl], chars)
                            _, sl_ms_ref = _collect_char_refs_with_master(sl_chars, proj, limit=8)
                            sl["full_prompt"] = _compose_full_image_prompt(
                                sl.get("prompt") or "",
                                ratio,
                                style_tpl,
                                sl_chars,
                                subtitle=sl.get("subtitle") or "",
                                singer_muse_mode=s_muse_flag,
                                stage_lighting_preset=s_preset_val,
                                master_stage_ref=sl_ms_ref,
                                is_duet_project=is_duet_p,
                            )
                            enqueued_map[idx] = (tid, slot_i)
                        muse_task_count += 1
            else:
                for sl in to_enqueue:
                    idx = int(sl["index"])
                    sl_chars = _match_chars_for_slides([sl], chars)
                    sl_refs, valid_ms_ref = _collect_char_refs_with_master(sl_chars, proj, extra_refs=set_refs_extra, limit=8)
                    full_p = _compose_full_image_prompt(
                        sl.get("prompt") or "",
                        ratio,
                        style_tpl,
                        sl_chars,
                        subtitle=sl.get("subtitle") or "",
                        standing_sets=proj_sets,
                        singer_muse_mode=s_muse_flag,
                        stage_lighting_preset=s_preset_val,
                        master_stage_ref=valid_ms_ref,
                        is_duet_project=is_duet_p,
                    )
                    sl["full_prompt"] = full_p
                    tid = f"task_{uuid.uuid4().hex[:10]}"
                    seq_no = server._next_task_seq(conn)
                    conn.execute(
                        """
                        INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived, scene_no)
                        VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0, ?)
                        """,
                        (tid, batch_id, seq_no, full_p, json.dumps(sl_refs, ensure_ascii=False), now, now, idx),
                    )
                    enqueued_map[idx] = (tid, None)
                    muse_task_count += 1

            conn.commit()
        finally:
            conn.close()

    for sl in slides:
        idx = int(sl["index"])
        if idx in enqueued_map:
            tid, slot_i = enqueued_map[idx]
            sl["image_task_id"] = tid
            sl["grid_slot"] = slot_i
            sl["image_status"] = "queued"
            sl["error"] = ""
            if target_set is not None and len(target_set) == 1:
                sl["image_path"] = ""

    proj_tmp = dict(proj)
    proj_tmp["slides"] = slides
    _recompute_project_media_counts(proj_tmp)
    done_cnt = int(proj_tmp.get("done_slides") or 0)
    total_cnt = max(1, len(slides))
    pct = round(25.0 + (done_cnt / total_cnt) * 57.0, 1)
    mode_tag = (
        f"2x2 Grid Turbo ({muse_task_count} lượt gộp cho {len(enqueued_map)} ảnh)"
        if use_grid_2x2 and len(to_enqueue) >= 2
        else f"{muse_task_count} lệnh ảnh"
    )
    patch_data: Dict[str, Any] = {
        "slides": slides,
        "gen_mode": raw_mode,
        "image_batch_id": batch_id,
        "progress_pct": pct,
        "heartbeat_ts": round(time.time(), 2),
        "done_slides": proj_tmp["done_slides"],
        "done_images": proj_tmp["done_images"],
        "done_videos": proj_tmp["done_videos"],
        "total_video_scenes": proj_tmp["total_video_scenes"],
        "total_image_scenes": proj_tmp["total_image_scenes"],
        "total_slides": len(slides),
    }
    if not keep_project_status:
        patch_data["status"] = "generating_images"
        patch_data["running_slides"] = 0
        patch_data["step_label"] = f"Bước 2/3: Đã nạp {mode_tag} vào Muse Image đa luồng ({done_cnt}/{len(slides)} cảnh xong)..."

    _update_project(vs_id, patch_data)
    _ensure_muse_queue_scope("image")
    return len(enqueued_map)


def _extract_video_end_frame_to_refs(
    video_file: str,
    proj_id: str,
    scene_idx: int,
    offset_sec: float = 0.25,
) -> str:
    """Trích xuất khung hình cuối sắc nét từ clip Video cảnh trước lưu vào REFS_DIR để làm tham chiếu nối chuỗi."""
    from backend import database

    if not video_file or not os.path.isfile(video_file) or os.path.getsize(video_file) < 4096:
        return ""
    database.REFS_DIR.mkdir(parents=True, exist_ok=True)
    safe_pid = re.sub(r"[^a-zA-Z0-9_]+", "", str(proj_id or "vs"))[-12:]
    out_name = f"end_frame_{safe_pid}_s{int(scene_idx):03d}_{uuid.uuid4().hex[:6]}.jpg"
    out_path = database.REFS_DIR / out_name
    ffmpeg = _get_bin("ffmpeg")
    off = max(0.08, min(1.0, float(offset_sec or 0.25)))

    try:
        subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-sseof", f"-{off:.2f}",
                "-i", str(video_file),
                "-frames:v", "1", "-q:v", "2",
                str(out_path),
            ],
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=20,
        )
    except Exception:
        pass

    if not (out_path.exists() and out_path.stat().st_size > 1024):
        dur = _probe_duration(str(video_file))
        seek_t = max(0.0, dur - off) if dur > 0.2 else 0.0
        try:
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{seek_t:.2f}",
                    "-i", str(video_file),
                    "-frames:v", "1", "-q:v", "2",
                    str(out_path),
                ],
                capture_output=True,
                creationflags=_CREATE_NO_WINDOW,
                timeout=20,
            )
        except Exception:
            pass

    return out_name if (out_path.exists() and out_path.stat().st_size > 1024) else ""


def _copy_scene_image_to_refs(img_file: str, proj_id: str, scene_idx: int) -> str:
    """Sao chép ảnh của cảnh trước vào REFS_DIR làm khung tham chiếu nối tiếp khi cảnh trước là Ảnh tĩnh."""
    from backend import database

    if not img_file or not os.path.isfile(img_file) or os.path.getsize(img_file) < 512:
        return ""
    database.REFS_DIR.mkdir(parents=True, exist_ok=True)
    ext = os.path.splitext(img_file)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    safe_pid = re.sub(r"[^a-zA-Z0-9_]+", "", str(proj_id or "vs"))[-12:]
    out_name = f"chain_ref_{safe_pid}_s{int(scene_idx):03d}_{uuid.uuid4().hex[:6]}{ext}"
    out_path = database.REFS_DIR / out_name
    try:
        shutil.copy2(img_file, out_path)
        return out_name if out_path.exists() else ""
    except Exception:
        return ""


def enqueue_slide_videos(
    vs_id: str,
    target_indices: Optional[List[int]] = None,
    use_i2v: Optional[bool] = None,
    clip_dur_override: Optional[int] = None,
    chain_frames: Optional[bool] = None,
    force_regenerate: bool = False,
) -> Dict[str, int]:
    """
    Đẩy các cảnh Video vào Muse Video (5s hoặc 10s):
      - Hỗ trợ I2V (Image-to-Video): lấy chính ảnh của cảnh đó làm First-Frame! Nếu cảnh chưa có ảnh, tự xếp hàng vẽ ảnh trước rồi tự động quay I2V ngay khi ảnh tải xong!
      - Hỗ trợ Direct T2V: đính kèm ảnh nhân vật tham chiếu từ Character Bank quay thẳng Video!
      - Hỗ trợ Frame-Chaining (Nối Chuỗi Frame Cuối): tự động lấy Frame cuối của video cảnh trước làm tham chiếu mở đầu cho cảnh tiếp theo + giữ kèm ảnh chân dung Nhân vật đồng bộ!
    """
    from backend import database, server

    proj = _get_project(vs_id)
    if not proj:
        return {"video_enqueued": 0, "waiting_image": 0}

    slides = proj.get("slides") or []
    if not slides:
        return {"video_enqueued": 0, "waiting_image": 0}

    style_tpl, raw_chars = _load_style_and_chars(proj.get("template_id") or "", proj.get("selected_char_ids") or [])
    chars = _enrich_chars_with_auto_mv_wardrobe(
        raw_chars,
        singer_muse_mode=bool(proj.get("singer_muse_mode", False)),
        style_tpl=style_tpl,
        stage_lighting_preset=str(proj.get("stage_lighting_preset") or ""),
        song_hint=str(proj.get("story_hint") or proj.get("title") or ""),
        locked_wardrobe=str(proj.get("auto_singer_wardrobe") or ""),
    )
    from hhd_core.film_studio import load_sets_by_ids
    vid_proj_sets = load_sets_by_ids(proj.get("selected_set_ids"))
    vid_set_refs = [s["ref"] for s in vid_proj_sets if s.get("ref")]
    ratio = proj.get("ratio") or "9:16"
    videos_dir = Path(proj["project_dir"]) / "videos"
    videos_dir.mkdir(parents=True, exist_ok=True)

    wf = str(proj.get("video_workflow") or "direct_t2v").strip().lower()
    eff_i2v = bool(use_i2v) if use_i2v is not None else (wf == "storyboard_i2v" and not chain_frames)
    eff_chain = bool(chain_frames) if chain_frames is not None else (wf == "frame_chain" and not eff_i2v)
    proj_clip_dur = 5 if int(clip_dur_override or proj.get("video_clip_dur") or 10) <= 5 else 10

    slide_by_idx: Dict[int, Dict[str, Any]] = {int(s.get("index") or 0): s for s in slides}
    target_set = set(int(x) for x in target_indices) if target_indices is not None else None
    candidates: List[Dict[str, Any]] = []
    for sl in sorted(slides, key=lambda s: int(s.get("index") or 0)):
        idx = int(sl.get("index") or 0)
        if target_set is not None:
            if idx in target_set:
                sl["media_type"] = "video"
                candidates.append(sl)
        else:
            if str(sl.get("media_type") or "image").lower() != "video":
                continue
            has_vid = bool(sl.get("video_path") and os.path.isfile(str(sl.get("video_path"))) and os.path.getsize(str(sl.get("video_path"))) >= 4096)
            if (force_regenerate or not has_vid) and sl.get("video_status") not in _ACTIVE_IMAGE_STATUSES:
                candidates.append(sl)

    if not candidates:
        return {"video_enqueued": 0, "waiting_image": 0}

    need_first_frame_indices: List[int] = []
    ready_for_video_slides: List[Dict[str, Any]] = []

    for sl in candidates:
        idx = int(sl["index"])
        has_img = bool(sl.get("image_path") and os.path.isfile(str(sl.get("image_path"))))
        if eff_i2v and not has_img:
            sl["video_mode"] = "i2v"
            sl["chain_from_idx"] = 0
            sl["video_status"] = "waiting_image"
            sl["video_error"] = ""
            if force_regenerate or target_set is not None:
                sl["video_path"] = ""
            need_first_frame_indices.append(idx)
        else:
            ready_for_video_slides.append(sl)

    ready_for_video_slides.sort(key=lambda s: int(s.get("index") or 0))

    now = database.now_iso()
    # idx -> (tid, full_vp, dur_val, v_mode_str, chain_from_idx)
    enqueued_vid_map: Dict[int, Tuple[str, str, int, str, int]] = {}
    vid_batch_ids: List[str] = []

    if ready_for_video_slides:
        # Nếu chạy Nối Chuỗi (eff_chain), giữ nguyên 1 danh sách tuần tự theo thời gian để không bị đứt mạch giữa cảnh 5s & 10s!
        if eff_chain:
            by_dur: Dict[int, List[Dict[str, Any]]] = {proj_clip_dur: ready_for_video_slides}
        else:
            by_dur = {5: [], 10: []}
            for sl in ready_for_video_slides:
                seg_d = float(sl.get("duration") or 8.0)
                c_dur = 5 if (proj_clip_dur <= 5 or (seg_d <= 5.6 and clip_dur_override is None)) else 10
                by_dur[c_dur].append(sl)

        # Lấy trạng thái các video_task_id hiện hành trong SQLite để nối đuôi mượt nếu cảnh trước đang quay dở
        live_task_status_map: Dict[str, str] = {}
        if eff_chain:
            prev_task_candidates = [
                str(s.get("video_task_id") or "").strip()
                for s in slides
                if str(s.get("video_task_id") or "").strip()
            ]
            if prev_task_candidates:
                with database._db_lock:
                    conn_chk = database.get_conn()
                    try:
                        q_marks = ",".join("?" for _ in prev_task_candidates)
                        for r_id, r_st in conn_chk.execute(
                            f"SELECT id, status FROM tasks WHERE archived = 0 AND id IN ({q_marks})",
                            tuple(prev_task_candidates),
                        ).fetchall():
                            live_task_status_map[str(r_id)] = str(r_st or "")
                    finally:
                        conn_chk.close()

        # Trích sẵn frame cuối từ các video cảnh trước đã hoàn tất trên ổ đĩa (ngoài lock SQLite để siêu mượt)
        extracted_disk_refs: Dict[int, Tuple[str, int]] = {}
        enqueued_idx_set = {int(s["index"]) for s in ready_for_video_slides}
        if eff_chain:
            for sl in ready_for_video_slides:
                idx = int(sl["index"])
                if idx <= 1 or (idx - 1) in enqueued_idx_set:
                    continue
                prev_sl = slide_by_idx.get(idx - 1)
                if not prev_sl:
                    continue
                prev_vpath = str(prev_sl.get("video_path") or "")
                prev_ipath = str(prev_sl.get("image_path") or "")
                if prev_vpath and os.path.isfile(prev_vpath) and os.path.getsize(prev_vpath) >= 4096:
                    ef_ref = _extract_video_end_frame_to_refs(prev_vpath, vs_id, idx - 1, offset_sec=0.25)
                    if ef_ref:
                        extracted_disk_refs[idx] = (ef_ref, idx - 1)
                elif prev_ipath and os.path.isfile(prev_ipath):
                    im_ref = _copy_scene_image_to_refs(prev_ipath, vs_id, idx - 1)
                    if im_ref:
                        extracted_disk_refs[idx] = (im_ref, idx - 1)

        with database._db_lock:
            conn = database.get_conn()
            try:
                for dur_val, grp_slides in by_dur.items():
                    if not grp_slides:
                        continue
                    v_batch_id = f"batch_vsvid_{uuid.uuid4().hex[:8]}"
                    vid_batch_ids.append(v_batch_id)
                    batch_label = (
                        f"[Voice->Chain {dur_val}s] {proj.get('title')}"
                        if eff_chain
                        else f"[Voice->Video {dur_val}s] {proj.get('title')}"
                    )
                    conn.execute(
                        """
                        INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                        VALUES (?, 'video', ?, ?, ?, 45, ?, ?, 0, ?)
                        """,
                        (v_batch_id, dur_val, ratio, 1 if eff_chain else 2, str(videos_dir), now, batch_label),
                    )
                    prev_tid: Optional[str] = None
                    prev_idx: int = -999
                    for sl in grp_slides:
                        idx = int(sl["index"])
                        sl_chars = _match_chars_for_slides([sl], chars)
                        char_refs, valid_ms_ref = _collect_char_refs_with_master(sl_chars, proj, extra_refs=vid_set_refs, limit=7)
                        has_img = bool(sl.get("image_path") and os.path.isfile(str(sl.get("image_path"))))
                        use_this_i2v = bool(eff_i2v and has_img)

                        pred_task_id: Optional[str] = None
                        start_img_val: Optional[str] = None
                        chain_from_idx: int = 0

                        if use_this_i2v:
                            start_img_val = str(Path(str(sl["image_path"])).resolve())
                            task_refs = char_refs[:6]
                            v_mode_str = "i2v"
                            has_chain_continuity = False
                        elif eff_chain:
                            v_mode_str = "chain"
                            prev_sl_immediate = slide_by_idx.get(idx - 1)
                            prev_live_tid = str((prev_sl_immediate or {}).get("video_task_id") or "").strip()
                            prev_live_st = live_task_status_map.get(prev_live_tid, "")

                            if prev_tid and (idx == prev_idx + 1 or (target_set is not None and idx not in extracted_disk_refs)):
                                # Nối trực tiếp từ cảnh liền trước vừa xếp vào hàng đợi chuỗi
                                pred_task_id = prev_tid
                                task_refs = char_refs[:7]
                                chain_from_idx = prev_idx
                                has_chain_continuity = True
                            elif idx in extracted_disk_refs:
                                # Cảnh liền trước đã có sẵn Video/Ảnh trên ổ đĩa -> gắn ngay Frame cuối làm Ảnh #1 + chân dung nhân vật!
                                disk_ref_name, src_scene_idx = extracted_disk_refs[idx]
                                task_refs = [disk_ref_name, *char_refs[:7]][:8]
                                chain_from_idx = src_scene_idx
                                has_chain_continuity = True
                            elif prev_live_tid and prev_live_st in (
                                "queued", "running", "connecting_account", "opening_chat", "sending", "generating", "downloading", "done"
                            ):
                                # Cảnh liền trước đang quay trực tiếp trên Muse -> tự chờ cảnh đó xong để chụp Frame cuối!
                                pred_task_id = prev_live_tid
                                task_refs = char_refs[:7]
                                chain_from_idx = idx - 1
                                has_chain_continuity = True
                            else:
                                # Cảnh mở đầu của chuỗi (ví dụ Cảnh #1): nếu Cảnh #1 đã có ảnh sẵn thì lấy làm khung mở màn, kèm nhân vật mẫu
                                if has_img:
                                    start_img_val = str(Path(str(sl["image_path"])).resolve())
                                    task_refs = char_refs[:7]
                                else:
                                    task_refs = char_refs[:8]
                                chain_from_idx = 0
                                has_chain_continuity = False
                        else:
                            task_refs = char_refs[:8]
                            v_mode_str = "t2v"
                            has_chain_continuity = False

                        raw_vp = (sl.get("video_prompt") or "").strip() or _build_default_motion_prompt(
                            sl.get("prompt") or "", sl.get("subtitle") or "", clip_dur=dur_val, scene_idx=idx
                        )
                        full_vp = _compose_full_video_prompt(
                            raw_video_prompt=raw_vp,
                            raw_image_prompt=sl.get("prompt") or "",
                            ratio=ratio,
                            clip_dur=dur_val,
                            style_tpl=style_tpl,
                            chars=sl_chars,
                            scene_idx=idx,
                            use_i2v_first_frame=use_this_i2v,
                            chain_continuity=has_chain_continuity,
                            subtitle=sl.get("subtitle") or "",
                            singer_muse_mode=bool(proj.get("singer_muse_mode", False)),
                            stage_lighting_preset=str(proj.get("stage_lighting_preset") or ""),
                            key_reason=str(sl.get("key_reason") or ""),
                            master_stage_ref=valid_ms_ref,
                            is_duet_project=bool(proj.get("singer_muse_mode", False) and len(chars) >= 2),
                        )
                        tid = f"task_{uuid.uuid4().hex[:10]}"
                        seq_no = server._next_task_seq(conn)
                        conn.execute(
                            """
                            INSERT INTO tasks (
                                id, batch_id, seq, prompt, refs_json, status, attempts,
                                created_at, updated_at, archived, scene_no, predecessor_id, continuity_offset, start_image
                            )
                            VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0, ?, ?, ?, ?)
                            """,
                            (
                                tid,
                                v_batch_id,
                                seq_no,
                                full_vp,
                                json.dumps(task_refs, ensure_ascii=False),
                                now,
                                now,
                                idx,
                                pred_task_id,
                                0.25 if pred_task_id else 0.3,
                                start_img_val,
                            ),
                        )
                        enqueued_vid_map[idx] = (tid, full_vp, dur_val, v_mode_str, chain_from_idx)
                        prev_tid = tid
                        prev_idx = idx
                conn.commit()
            finally:
                conn.close()

    for sl in slides:
        idx = int(sl["index"])
        if idx in enqueued_vid_map:
            tid, full_vp, dur_val, v_mode_str, chain_from_idx = enqueued_vid_map[idx]
            sl["media_type"] = "video"
            sl["video_task_id"] = tid
            sl["full_video_prompt"] = full_vp
            sl["video_clip_dur"] = dur_val
            sl["video_mode"] = v_mode_str
            sl["chain_from_idx"] = chain_from_idx
            sl["video_status"] = "queued"
            sl["video_error"] = ""
            if force_regenerate or target_set is not None:
                sl["video_path"] = ""

    proj_tmp = dict(proj)
    proj_tmp["slides"] = slides
    _recompute_project_media_counts(proj_tmp)
    total_cnt = max(1, len(slides))
    pct = round(25.0 + (int(proj_tmp["done_slides"]) / total_cnt) * 57.0, 1)

    other_imgs_still_running = any(
        not (s.get("image_path") and os.path.isfile(str(s.get("image_path"))))
        and (s.get("image_status") in _ACTIVE_IMAGE_STATUSES or s.get("video_status") == "waiting_image")
        for s in slides
    )
    next_status = "generating_images" if (need_first_frame_indices or other_imgs_still_running) else "generating_videos"
    mode_desc = (
        "🔗 Nối Chuỗi Frame Cuối (đồng bộ nhân vật & bối cảnh)"
        if eff_chain
        else ("🎯 Khóa Mặt I2V từ ảnh" if eff_i2v else "Direct Video đa luồng")
    )
    step_msg = (
        f"Bước 2/3: 🎯 Đang vẽ 2x2 ảnh khóa mặt & trang phục trước rồi tự động chuyển sang quay Video I2V..."
        if (need_first_frame_indices or other_imgs_still_running)
        else f"Bước 2/3: Đã nạp {len(enqueued_vid_map)} cảnh quay Muse Video ({mode_desc})..."
    )

    patch_proj: Dict[str, Any] = {
        "slides": slides,
        "status": next_status,
        "progress_pct": pct,
        "heartbeat_ts": round(time.time(), 2),
        "done_slides": proj_tmp["done_slides"],
        "done_images": proj_tmp["done_images"],
        "done_videos": proj_tmp["done_videos"],
        "total_video_scenes": proj_tmp["total_video_scenes"],
        "total_image_scenes": proj_tmp["total_image_scenes"],
        "total_slides": len(slides),
        "step_label": step_msg,
    }
    if vid_batch_ids:
        patch_proj["video_batch_id"] = vid_batch_ids[-1]
    _update_project(vs_id, patch_proj)
    _auto_scope_switch_memory.pop(vs_id, None)

    # Nếu có các cảnh I2V chưa có ảnh gốc -> đẩy vào Muse Image vẽ ảnh trước!
    if need_first_frame_indices:
        need_img_not_active = [
            i
            for i in need_first_frame_indices
            if next((s for s in slides if int(s["index"]) == i), {}).get("image_status") not in _ACTIVE_IMAGE_STATUSES
        ]
        if need_img_not_active:
            enqueue_slide_images(vs_id, target_indices=need_img_not_active, keep_project_status=False)
        else:
            _ensure_muse_queue_scope("image")
    elif other_imgs_still_running:
        # Giữ nguyên scope 'image' cho tới khi các bảng ảnh 2x2 còn lại vẽ xong hết rồi mới nhảy sang 'video' hàng loạt!
        _ensure_muse_queue_scope("image")
    elif enqueued_vid_map:
        _ensure_muse_queue_scope("video")

    return {"video_enqueued": len(enqueued_vid_map), "waiting_image": len(need_first_frame_indices)}


def enqueue_project_media_auto(vs_id: str) -> Dict[str, int]:
    """Điều phối tự động toàn bộ Ảnh & Video của dự án (hỗ trợ cả Slide, Hybrid, Full Video & I2V)."""
    proj = _get_project(vs_id)
    if not proj:
        return {"images": 0, "videos": 0, "waiting_image": 0}

    slides = proj.get("slides") or []
    wf = str(proj.get("video_workflow") or "direct_t2v").strip().lower()
    use_i2v = wf == "storyboard_i2v"

    img_indices: List[int] = []
    vid_indices: List[int] = []
    for sl in slides:
        idx = int(sl.get("index") or 0)
        m_type = str(sl.get("media_type") or "image").lower()
        has_img = bool(sl.get("image_path") and os.path.isfile(str(sl.get("image_path"))))
        has_vid = bool(sl.get("video_path") and os.path.isfile(str(sl.get("video_path"))) and os.path.getsize(str(sl.get("video_path"))) >= 4096)

        if m_type == "video":
            if not has_vid and sl.get("video_status") not in _ACTIVE_IMAGE_STATUSES:
                vid_indices.append(idx)
                if use_i2v and not has_img and sl.get("image_status") not in _ACTIVE_IMAGE_STATUSES:
                    img_indices.append(idx)
        else:
            if not has_img and sl.get("image_status") not in _ACTIVE_IMAGE_STATUSES:
                img_indices.append(idx)

    # Nếu vừa có cảnh Ảnh thường vừa có cảnh I2V cần ảnh khóa mặt -> gộp chung 1 mẻ 2x2 Grid Turbo cực nhanh!
    img_cnt = 0
    vid_res = {"video_enqueued": 0, "waiting_image": 0}

    if img_indices:
        # Đánh dấu trước các cảnh I2V đang chờ ảnh để Watcher tự đẩy quay Video ngay khi ảnh cắt xong!
        if use_i2v and vid_indices:
            with _vs_lock:
                items = _ensure_cache_loaded_locked()
                for it in items:
                    if it.get("id") == vs_id:
                        vid_set = set(vid_indices)
                        for s in it.get("slides") or []:
                            if int(s.get("index") or 0) in vid_set:
                                has_i = bool(s.get("image_path") and os.path.isfile(str(s.get("image_path"))))
                                if not has_i:
                                    s["video_mode"] = "i2v"
                                    s["video_status"] = "waiting_image"
                        _flush_cache_to_disk_locked()
                        break
        img_cnt = enqueue_slide_images(vs_id, target_indices=img_indices)

    # Các cảnh Video quay trực tiếp (T2V / Chain) hoặc cảnh I2V đã có sẵn ảnh -> nạp vào hàng đợi Video luôn!
    ready_vid_now = [
        i
        for i in vid_indices
        if (not use_i2v)
        or bool(
            next((s for s in (_get_project(vs_id) or {}).get("slides", []) if int(s["index"]) == i), {}).get("image_path")
        )
    ]
    if ready_vid_now:
        vid_res = enqueue_slide_videos(
            vs_id,
            target_indices=ready_vid_now,
            use_i2v=use_i2v,
            chain_frames=(wf == "frame_chain" and not use_i2v),
        )
        # Nếu vẫn còn ảnh đang cần vẽ trước (Hybrid), ưu tiên scope 'image' chạy xong trước rồi tự chuyển sang 'video'
        if img_cnt > 0:
            _update_project(vs_id, {
                "status": "generating_images",
                "step_label": (
                    f"Bước 2/3: Đang chạy Hybrid — Vẽ nhanh {img_cnt} ảnh trước rồi tự động quay tiếp {vid_res['video_enqueued']} cảnh Video Muse!"
                ),
            })
            _ensure_muse_queue_scope("image")

    return {
        "images": img_cnt,
        "videos": vid_res["video_enqueued"],
        "waiting_image": len(vid_indices) - len(ready_vid_now),
    }


# ==============================================================================
# BƯỚC 3: XƯỞNG PHỤ ĐỀ ĐỘNG CHUẨN CAPCUT/TIKTOK (LIBASS PRO) + KEN BURNS + STREAM-COPY
# ==============================================================================

from hhd_core.subtitle_studio import (
    BUNDLED_FONTS_DIR as _BUNDLED_FONTS_DIR,
    SUB_DEFAULTS_FILE as _SUB_DEFAULTS_FILE,
    SUBTITLE_PRESETS,
    DEFAULT_SUBTITLE_STYLE,
    read_saved_subtitle_defaults as _read_saved_subtitle_defaults,
    write_saved_subtitle_defaults as _write_saved_subtitle_defaults,
    normalize_subtitle_style as _normalize_subtitle_style,
    ensure_cache_fonts_dir as _ensure_cache_fonts_dir,
    resolve_speaker_primary_hex as _resolve_speaker_primary_hex,
    write_srt_subtitles as _write_srt_subtitles,
    write_ass_subtitles as _write_ass_subtitles,
    write_single_clip_ass as _write_single_clip_ass,
    build_clip_sub_signature as _build_clip_sub_signature,
)


def _render_single_slide_clip(
    img_path: str,
    frames: int,
    fps: int,
    ratio: str,
    slide_idx: int,
    motion_mode: str,
    transition_mode: str,
    cache_dir: Path,
    subtitle_text: str = "",
    burn_subs: bool = False,
    subtitle_style: Optional[Dict[str, Any]] = None,
    clip_abs_start: float = 0.0,
    total_movie_dur: float = 0.0,
    project_title: str = "",
    speaker_primary_hex: Optional[str] = None,
    studio_grade_vf: str = "",
) -> Path:
    w, h = (1080, 1920) if ratio == "9:16" else (1920, 1080)
    frames = max(fps, int(frames))
    dur_sec = frames / float(fps)
    sub_sig = _build_clip_sub_signature(
        burn_subs, subtitle_text, subtitle_style, clip_abs_start, total_movie_dur, project_title, speaker_primary_hex
    )

    stat = os.stat(img_path)
    enc_name, enc_args, _ = _detect_fast_h264_encoder()
    sig_raw = (
        f"IMG_SMOOTH3X_PROSUB|{img_path}|{stat.st_mtime_ns}|{stat.st_size}|{frames}|{fps}|{w}x{h}|"
        f"{motion_mode}|{transition_mode}|s{slide_idx % 4}|grade:{studio_grade_vf}|sub:{sub_sig}|enc:{enc_name}"
    )
    sig = hashlib.sha1(sig_raw.encode("utf-8")).hexdigest()[:14]
    out_clip = cache_dir / f"seg_{slide_idx:03d}_{sig}.mp4"
    if out_clip.exists() and out_clip.stat().st_size > 2048:
        return out_clip

    ffmpeg = _get_bin("ffmpeg")
    fade_filters = ""
    if transition_mode == "fade" and dur_sec >= 0.8:
        fd = min(0.25, round(dur_sec * 0.15, 2))
        fade_out_st = max(0.0, round(dur_sec - fd, 3))
        fade_filters = f",fade=t=in:st=0:d={fd},fade=t=out:st={fade_out_st}:d={fd}"
    elif transition_mode == "beat_flash" and slide_idx > 1 and dur_sec >= 0.8:
        fade_filters = ",eq=brightness=0.065:contrast=1.06:saturation=1.08:enable='between(t,0,0.11)'"

    ass_filter = ""
    sub_file_name = f"sub_{slide_idx:03d}_{sig}.ass"
    sub_file_path = cache_dir / sub_file_name
    if _write_single_clip_ass(
        subtitle_text=subtitle_text,
        dur_sec=dur_sec,
        ass_path=sub_file_path,
        ratio=ratio,
        burn_subs=burn_subs,
        subtitle_style=subtitle_style,
        clip_abs_start=clip_abs_start,
        total_movie_dur=total_movie_dur,
        project_title=project_title,
        speaker_primary_hex=speaker_primary_hex,
    ):
        fonts_opt = _ensure_cache_fonts_dir(cache_dir)
        ass_filter = f",ass={sub_file_name}{fonts_opt}"

    abs_img = str(Path(img_path).resolve())
    abs_out = str(out_clip.resolve())

    if motion_mode == "static":
        vf = (
            f"scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},setsar=1,fps={fps},format=yuv420p{studio_grade_vf}{fade_filters}{ass_filter}"
        )
        base_in = [ffmpeg, "-y", "-threads", "2", "-loop", "-1" if False else "1", "-i", abs_img, "-frames:v", str(frames), "-vf", vf]
    else:
        # Phóng trước 1 khung ảnh đầu vào lên 3.0x (3240x5760) để khử 100% hiện tượng giật bước pixel nguyên (integer rounding jitter) của zoompan!
        sw = int(round(w * 3.0))
        sh = int(round(h * 3.0))
        denom = max(1, frames - 1)
        variant = (slide_idx - 1) % 4 if motion_mode == "ken_burns" else 0

        if variant == 0:
            z_expr = f"1.0+0.12*(on/{denom})"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif variant == 1:
            z_expr = f"1.12-0.12*(on/{denom})"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif variant == 2:
            z_expr = "1.10"
            x_expr = f"(iw-iw/zoom)*(on/{denom})"
            y_expr = "ih/2-(ih/zoom/2)"
        else:
            z_expr = "1.10"
            x_expr = f"(iw-iw/zoom)*(1-on/{denom})"
            y_expr = "ih/2-(ih/zoom/2)"

        vf = (
            f"scale={sw}:{sh}:force_original_aspect_ratio=increase,"
            f"crop={sw}:{sh},setsar=1,"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={w}x{h}:fps={fps},"
            f"format=yuv420p{studio_grade_vf}{fade_filters}{ass_filter}"
        )
        base_in = [ffmpeg, "-y", "-threads", "2", "-i", abs_img, "-vf", vf, "-frames:v", str(frames)]

    cmd = [*base_in, *enc_args, "-r", str(fps), "-an", abs_out]
    proc = subprocess.run(
        cmd,
        cwd=str(cache_dir.resolve()),
        capture_output=True,
        text=True,
        creationflags=_CREATE_NO_WINDOW,
        timeout=180,
    )
    if (proc.returncode != 0 or not out_clip.exists()) and enc_name != "libx264":
        # Dự phòng tức thì sang CPU nếu phiên GPU NVENC đang bận
        fb_cmd = [*base_in, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(fps), "-an", abs_out]
        proc = subprocess.run(
            fb_cmd,
            cwd=str(cache_dir.resolve()),
            capture_output=True,
            text=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=180,
        )

    if proc.returncode != 0 or not out_clip.exists():
        raise RuntimeError(f"Lỗi FFmpeg dựng slide #{slide_idx}: {(proc.stderr or '')[-300:]}")
    return out_clip


def _render_single_video_scene_clip(
    vid_path: str,
    frames: int,
    fps: int,
    ratio: str,
    slide_idx: int,
    transition_mode: str,
    cache_dir: Path,
    subtitle_text: str = "",
    burn_subs: bool = False,
    subtitle_style: Optional[Dict[str, Any]] = None,
    clip_abs_start: float = 0.0,
    total_movie_dur: float = 0.0,
    project_title: str = "",
    speaker_primary_hex: Optional[str] = None,
    studio_grade_vf: str = "",
) -> Path:
    """
    Chuẩn hóa clip Video Muse khớp tuyệt đối 100% số khung hình `frames` của câu Voice,
    đồng nhất kích thước Full HD (1080x1920 / 1920x1080), 30fps, nhuộm màu Phim Trường, đốt phụ đề ASS động và tắt tiếng gốc (-an)
    để ghép chung mượt mà với cả cảnh Ảnh Slide bằng Stream-Copy!
    """
    w, h = (1080, 1920) if ratio == "9:16" else (1920, 1080)
    frames = max(fps, int(frames))
    target_dur = frames / float(fps)
    sub_sig = _build_clip_sub_signature(
        burn_subs, subtitle_text, subtitle_style, clip_abs_start, total_movie_dur, project_title, speaker_primary_hex
    )

    stat = os.stat(vid_path)
    enc_name, enc_args, _ = _detect_fast_h264_encoder()
    sig_raw = (
        f"VID_PROSUB|{vid_path}|{stat.st_mtime_ns}|{stat.st_size}|{frames}|{fps}|{w}x{h}|"
        f"{transition_mode}|grade:{studio_grade_vf}|sub:{sub_sig}|enc:{enc_name}"
    )
    sig = hashlib.sha1(sig_raw.encode("utf-8")).hexdigest()[:14]
    out_clip = cache_dir / f"seg_{slide_idx:03d}_{sig}.mp4"
    if out_clip.exists() and out_clip.stat().st_size > 2048:
        return out_clip

    ffmpeg = _get_bin("ffmpeg")
    src_dur = _probe_duration(vid_path)
    if src_dur <= 0.4:
        src_dur = 10.0

    fade_filters = ""
    if transition_mode == "fade" and target_dur >= 0.8:
        fd = min(0.25, round(target_dur * 0.15, 2))
        fade_out_st = max(0.0, round(target_dur - fd, 3))
        fade_filters = f",fade=t=in:st=0:d={fd},fade=t=out:st={fade_out_st}:d={fd}"
    elif transition_mode == "beat_flash" and slide_idx > 1 and target_dur >= 0.8:
        fade_filters = ",eq=brightness=0.065:contrast=1.06:saturation=1.08:enable='between(t,0,0.11)'"

    ass_filter = ""
    sub_file_name = f"sub_v_{slide_idx:03d}_{sig}.ass"
    sub_file_path = cache_dir / sub_file_name
    if _write_single_clip_ass(
        subtitle_text=subtitle_text,
        dur_sec=target_dur,
        ass_path=sub_file_path,
        ratio=ratio,
        burn_subs=burn_subs,
        subtitle_style=subtitle_style,
        clip_abs_start=clip_abs_start,
        total_movie_dur=total_movie_dur,
        project_title=project_title,
        speaker_primary_hex=speaker_primary_hex,
    ):
        fonts_opt = _ensure_cache_fonts_dir(cache_dir)
        ass_filter = f",ass={sub_file_name}{fonts_opt}"

    abs_vid = str(Path(vid_path).resolve())
    abs_out = str(out_clip.resolve())

    dur_ratio = target_dur / max(0.5, src_dur)
    if dur_ratio > 1.65:
        pts_factor = 1.16
        in_args = ["-stream_loop", "-1", "-i", abs_vid]
    else:
        pts_factor = max(0.74, round(dur_ratio * 1.03, 4))
        in_args = ["-i", abs_vid]

    vf = (
        f"setpts={pts_factor}*PTS,"
        f"scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},setsar=1,fps={fps},"
        f"format=yuv420p{studio_grade_vf}{fade_filters}{ass_filter}"
    )
    base_in = [ffmpeg, "-y", "-threads", "2", *in_args, "-vf", vf, "-frames:v", str(frames)]
    cmd = [*base_in, *enc_args, "-r", str(fps), "-an", abs_out]

    proc = subprocess.run(
        cmd,
        cwd=str(cache_dir.resolve()),
        capture_output=True,
        text=True,
        creationflags=_CREATE_NO_WINDOW,
        timeout=240,
    )
    if (proc.returncode != 0 or not out_clip.exists()) and enc_name != "libx264":
        fb_cmd = [*base_in, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(fps), "-an", abs_out]
        proc = subprocess.run(
            fb_cmd,
            cwd=str(cache_dir.resolve()),
            capture_output=True,
            text=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=240,
        )

    if proc.returncode != 0 or not out_clip.exists():
        raise RuntimeError(f"Lỗi FFmpeg chuẩn hóa clip Video #{slide_idx}: {(proc.stderr or '')[-300:]}")
    return out_clip


def _schedule_prewarm_slide(proj: Dict[str, Any], slide_obj: Dict[str, Any], total_slides_len: int) -> None:
    """Dựng sẵn clip Video chuẩn hóa hoặc Ken Burns ngầm ngay khi media vừa tải xong (Streaming Pre-Render)!"""
    m_type = str(slide_obj.get("media_type") or "image").lower()
    vid_p = str(slide_obj.get("video_path") or "")
    img_p = str(slide_obj.get("image_path") or "")
    use_vid = bool(m_type == "video" and vid_p and os.path.isfile(vid_p) and os.path.getsize(vid_p) >= 4096)
    use_img = bool(not use_vid and img_p and os.path.isfile(img_p))
    if not use_vid and not use_img:
        return

    idx = int(slide_obj.get("index") or 1)
    proj_dir_str = str(proj.get("project_dir") or "")
    if not proj_dir_str:
        return

    fps = 30
    st_t = float(slide_obj.get("start") or 0.0)
    total_dur = float(proj.get("voice_duration") or 0.0)
    en_t = (total_dur or float(slide_obj.get("end") or (st_t + 6.0))) if idx == total_slides_len else float(slide_obj.get("end") or (st_t + 6.0))
    seg_frames = max(fps, int(round(en_t * fps)) - int(round(st_t * fps)))
    ratio = proj.get("ratio") or "9:16"
    motion_mode = proj.get("motion_mode") or "ken_burns"
    transition_mode = proj.get("transition_mode") or "fade"
    burn_subs = bool(proj.get("burn_subtitles", True))
    sub_style = _normalize_subtitle_style(proj.get("subtitle_style"))
    sub_txt = str(slide_obj.get("subtitle") or "")
    proj_title = str(proj.get("title") or "")
    _, proj_chars = _load_style_and_chars(proj.get("template_id") or "", proj.get("selected_char_ids") or [])
    proj_char_tags = [str(c.get("tag") or "") for c in proj_chars]
    spk_hex = _resolve_speaker_primary_hex(slide_obj.get("char_tags"), proj_char_tags, sub_style)
    sub_sig = _build_clip_sub_signature(burn_subs, sub_txt, sub_style, st_t, total_dur, proj_title, spk_hex)

    src_sig = f"V:{vid_p}" if use_vid else f"I:{img_p}|{motion_mode}"
    pw_key = f"{proj.get('id')}|{idx}|{src_sig}|{seg_frames}|{transition_mode}|{sub_sig}"
    with _prewarmed_guard:
        if pw_key in _prewarmed_keys:
            return
        if len(_prewarmed_keys) > 4000:
            _prewarmed_keys.clear()
        _prewarmed_keys.add(pw_key)

    cache_dir = Path(proj_dir_str) / "_clip_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    def _job() -> None:
        try:
            if use_vid:
                _render_single_video_scene_clip(
                    vid_path=vid_p,
                    frames=seg_frames,
                    fps=fps,
                    ratio=ratio,
                    slide_idx=idx,
                    transition_mode=transition_mode,
                    cache_dir=cache_dir,
                    subtitle_text=sub_txt,
                    burn_subs=burn_subs,
                    subtitle_style=sub_style,
                    clip_abs_start=st_t,
                    total_movie_dur=total_dur,
                    project_title=proj_title,
                    speaker_primary_hex=spk_hex,
                )
            else:
                _render_single_slide_clip(
                    img_path=img_p,
                    frames=seg_frames,
                    fps=fps,
                    ratio=ratio,
                    slide_idx=idx,
                    motion_mode=motion_mode,
                    transition_mode=transition_mode,
                    cache_dir=cache_dir,
                    subtitle_text=sub_txt,
                    burn_subs=burn_subs,
                    subtitle_style=sub_style,
                    clip_abs_start=st_t,
                    total_movie_dur=total_dur,
                    project_title=proj_title,
                    speaker_primary_hex=spk_hex,
                )
        except Exception:
            pass

    try:
        _prewarm_executor.submit(_job)
    except Exception:
        pass


def render_voice_slide_movie(vs_id: str, options: Optional[Dict[str, Any]] = None) -> str:
    from backend import database
    import hhd_pro_upgrades

    lock = _get_proj_render_lock(vs_id)
    if not lock.acquire(blocking=False):
        raise RuntimeError("Dự án này đang được dựng MP4, vui lòng đợi vài giây...")

    try:
        proj = _get_project(vs_id)
        if not proj:
            raise RuntimeError("Không tìm thấy dự án Voice -> Video.")

        if options:
            patch_opts: Dict[str, Any] = {}
            for k in ("motion_mode", "transition_mode", "burn_subtitles", "bgm_volume"):
                if k in options and options[k] is not None:
                    patch_opts[k] = options[k]
            if isinstance(options.get("subtitle_style"), dict):
                patch_opts["subtitle_style"] = _normalize_subtitle_style(
                    options["subtitle_style"],
                    base_style=proj.get("subtitle_style"),
                )
            if patch_opts:
                proj = _update_project(vs_id, patch_opts) or proj

        slides = proj.get("slides") or []
        any_valid_media = [
            s
            for s in slides
            if (s.get("video_path") and os.path.isfile(str(s.get("video_path"))) and os.path.getsize(str(s.get("video_path"))) >= 4096)
            or (s.get("image_path") and os.path.isfile(str(s.get("image_path"))))
        ]
        if not any_valid_media:
            raise RuntimeError("Chưa có cảnh Ảnh hoặc Video nào hoàn tất để dựng MP4.")

        voice_path = str(proj.get("voice_path") or "")
        if not voice_path or not os.path.isfile(voice_path):
            raise RuntimeError("Không tìm thấy file Voice gốc của dự án.")

        proj_dir = Path(proj["project_dir"])
        cache_dir = proj_dir / "_clip_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)

        fps = 30
        ratio = proj.get("ratio") or "9:16"
        motion_mode = proj.get("motion_mode") or "ken_burns"
        transition_mode = proj.get("transition_mode") or "fade"
        burn_subs = bool(proj.get("burn_subtitles", True))
        bgm_path = str(proj.get("bgm_path") or "")
        bgm_vol = max(0.02, min(0.60, float(proj.get("bgm_volume") or 0.12)))
        total_dur = float(proj.get("voice_duration") or _probe_duration(voice_path))

        enc_name, enc_args, enc_workers = _detect_fast_h264_encoder()
        hw_label = "GPU NVIDIA NVENC" if enc_name == "h264_nvenc" else (enc_name.upper() if enc_name != "libx264" else f"Đa nhân CPU ({enc_workers} luồng)")

        _update_project(vs_id, {
            "status": "rendering_video",
            "progress_pct": 82.0,
            "heartbeat_ts": round(time.time(), 2),
            "step_label": f"Bước 3/3: Khởi động tăng tốc phần cứng {hw_label} dựng & đồng bộ {len(slides)} phân cảnh...",
        })

        # Chọn nguồn media thực tế cho từng cảnh (ưu tiên Video thật nếu media_type=='video' & đã có video_path; dự phòng sang ảnh hoặc cảnh lân cận)
        first_fallback_kind = "video" if (
            any_valid_media[0].get("video_path") and os.path.isfile(str(any_valid_media[0].get("video_path")))
        ) else "image"
        first_fallback_path = (
            str(any_valid_media[0]["video_path"]) if first_fallback_kind == "video" else str(any_valid_media[0]["image_path"])
        )

        effective_slides: List[Dict[str, Any]] = []
        last_kind = first_fallback_kind
        last_path = first_fallback_path
        used_vid_count = 0
        used_img_count = 0

        for s in slides:
            m_type = str(s.get("media_type") or "image").lower()
            vp = str(s.get("video_path") or "")
            ip = str(s.get("image_path") or "")
            has_v = bool(vp and os.path.isfile(vp) and os.path.getsize(vp) >= 4096)
            has_i = bool(ip and os.path.isfile(ip))

            s_copy = dict(s)
            if m_type == "video" and has_v:
                s_copy["_eff_kind"] = "video"
                s_copy["_eff_path"] = vp
                last_kind, last_path = "video", vp
                used_vid_count += 1
            elif has_i:
                s_copy["_eff_kind"] = "image"
                s_copy["_eff_path"] = ip
                last_kind, last_path = "image", ip
                used_img_count += 1
            elif has_v:
                s_copy["_eff_kind"] = "video"
                s_copy["_eff_path"] = vp
                last_kind, last_path = "video", vp
                used_vid_count += 1
            else:
                s_copy["_eff_kind"] = last_kind
                s_copy["_eff_path"] = last_path
                if last_kind == "video":
                    used_vid_count += 1
                else:
                    used_img_count += 1
            effective_slides.append(s_copy)

        sub_style = _normalize_subtitle_style(proj.get("subtitle_style"), base_style=_read_saved_subtitle_defaults())
        proj_title = str(proj.get("title") or "")
        proj_style_tpl, proj_chars = _load_style_and_chars(proj.get("template_id") or "", proj.get("selected_char_ids") or [])
        from hhd_core.film_studio import build_ffmpeg_studio_grade_filter
        proj_grade_vf = build_ffmpeg_studio_grade_filter(proj_style_tpl, ratio)
        proj_char_tags = [str(c.get("tag") or "") for c in proj_chars]
        singer_lipsync = bool(proj.get("singer_lipsync", False))

        # Nếu bật "🎤 Nhép môi Ca Sĩ Offline GPU" trên dự án Voice -> Video:
        # Tự động chạy GPU Lip-Sync cho các cảnh có lời hát (subtitle != '') và có khuôn mặt Ca Sĩ (bỏ qua cảnh đại cảnh Drone/B-Roll không người)!
        if singer_lipsync:
            try:
                from hhd_core.lipsync_studio import try_lipsync_scene_clip_for_voiceslide
                ls_candidates = [
                    (idx_s, s_it)
                    for idx_s, s_it in enumerate(effective_slides, start=1)
                    if str(s_it.get("subtitle") or "").strip()
                ]
                for c_pos, (idx_s, s_it) in enumerate(ls_candidates, start=1):
                    st_s = float(s_it.get("start") or 0.0)
                    en_s = total_dur if idx_s == len(effective_slides) else float(s_it.get("end") or (st_s + 5.0))
                    _update_project(vs_id, {
                        "progress_pct": round(80.5 + 3.5 * (c_pos / max(1, len(ls_candidates))), 1),
                        "heartbeat_ts": round(time.time(), 2),
                        "step_label": f"Bước 3/3: 🎤 GPU RTX đang nhép môi Ca Sĩ cảnh #{idx_s} ({c_pos}/{len(ls_candidates)})...",
                    })
                    synced_vid = try_lipsync_scene_clip_for_voiceslide(
                        source_media_path=str(s_it["_eff_path"]),
                        is_static_image=(s_it.get("_eff_kind") != "video"),
                        master_audio_path=voice_path,
                        start_sec=st_s,
                        end_sec=en_s,
                        ratio=ratio,
                        work_dir=cache_dir,
                        slide_idx=idx_s,
                    )
                    if synced_vid:
                        s_it["_eff_kind"] = "video"
                        s_it["_eff_path"] = synced_vid
            except Exception:
                pass

        n_eff = max(1, len(effective_slides))
        render_specs: List[Tuple[int, Dict[str, Any], int, float]] = []
        cum_frames = 0
        for idx, s in enumerate(effective_slides, start=1):
            abs_st_sec = round(cum_frames / float(fps), 3)
            end_t = total_dur if idx == len(effective_slides) else float(s.get("end") or (cum_frames / fps + 5.0))
            target_cum_frames = max(cum_frames + fps, int(round(end_t * fps)))
            seg_frames = target_cum_frames - cum_frames
            cum_frames = target_cum_frames
            render_specs.append((idx, s, seg_frames, abs_st_sec))

        clip_map: Dict[int, Path] = {}
        completed_clips = 0

        def _render_worker(spec: Tuple[int, Dict[str, Any], int, float]) -> Tuple[int, Path]:
            s_idx, s_item, s_frames, s_abs_start = spec
            spk_hex = _resolve_speaker_primary_hex(s_item.get("char_tags"), proj_char_tags, sub_style)
            if s_item.get("_eff_kind") == "video":
                cp = _render_single_video_scene_clip(
                    vid_path=str(s_item["_eff_path"]),
                    frames=s_frames,
                    fps=fps,
                    ratio=ratio,
                    slide_idx=s_idx,
                    transition_mode=transition_mode,
                    cache_dir=cache_dir,
                    subtitle_text=str(s_item.get("subtitle") or ""),
                    burn_subs=burn_subs,
                    subtitle_style=sub_style,
                    clip_abs_start=s_abs_start,
                    total_movie_dur=total_dur,
                    project_title=proj_title,
                    speaker_primary_hex=spk_hex,
                    studio_grade_vf=proj_grade_vf,
                )
            else:
                cp = _render_single_slide_clip(
                    img_path=str(s_item["_eff_path"]),
                    frames=s_frames,
                    fps=fps,
                    ratio=ratio,
                    slide_idx=s_idx,
                    motion_mode=motion_mode,
                    transition_mode=transition_mode,
                    cache_dir=cache_dir,
                    subtitle_text=str(s_item.get("subtitle") or ""),
                    burn_subs=burn_subs,
                    subtitle_style=sub_style,
                    clip_abs_start=s_abs_start,
                    total_movie_dur=total_dur,
                    project_title=proj_title,
                    speaker_primary_hex=spk_hex,
                    studio_grade_vf=proj_grade_vf,
                )
            return s_idx, cp

        with ThreadPoolExecutor(max_workers=enc_workers) as pool:
            futures = [pool.submit(_render_worker, sp) for sp in render_specs]
            for fut in as_completed(futures):
                s_idx, cp = fut.result()
                clip_map[s_idx] = cp
                completed_clips += 1
                cur_pct = round(82.0 + (completed_clips / n_eff) * 13.5, 1)
                _update_project(vs_id, {
                    "progress_pct": cur_pct,
                    "heartbeat_ts": round(time.time(), 2),
                    "step_label": f"Bước 3/3: Tăng tốc {hw_label} đã dựng {completed_clips}/{n_eff} cảnh ({int(completed_clips * 100 / n_eff)}%)...",
                })

        clip_paths: List[Path] = [clip_map[i] for i in range(1, len(render_specs) + 1)]

        concat_txt = proj_dir / "slides_concat.txt"
        concat_lines = []
        for cp in clip_paths:
            escaped_cp = str(cp.resolve()).replace("'", "'\\''")
            concat_lines.append(f"file '{escaped_cp}'")
        concat_txt.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        safe_title = _safe_filename(proj.get("title") or "VoiceVideo_K94")
        try:
            _write_srt_subtitles(effective_slides, proj_dir / f"{safe_title}.srt", sub_style)
            _write_ass_subtitles(
                effective_slides,
                proj_dir / f"{safe_title}.ass",
                ratio,
                subtitle_style=sub_style,
                project_title=proj_title,
                total_duration=total_dur,
                proj_char_tags=proj_char_tags,
            )
        except Exception:
            pass
        final_mp4 = proj_dir / f"{safe_title}_{int(time.time()) % 100000}.mp4"
        ffmpeg = _get_bin("ffmpeg")

        use_bgm = bool(bgm_path and os.path.isfile(bgm_path))
        base_mux_cmd: List[str] = [
            ffmpeg, "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_txt.resolve()),
            "-i", str(Path(voice_path).resolve()),
        ]
        if use_bgm:
            base_mux_cmd.extend(["-stream_loop", "-1", "-i", str(Path(bgm_path).resolve())])
            base_mux_cmd.extend([
                "-filter_complex",
                f"[1:a]aresample=44100,volume=1.0[va];"
                f"[2:a]aresample=44100,volume={bgm_vol:.3f}[ba];"
                f"[va][ba]amix=inputs=2:duration=first:dropout_transition=2[aout]",
                "-map", "0:v:0", "-map", "[aout]",
            ])
        else:
            base_mux_cmd.extend(["-map", "0:v:0", "-map", "1:a:0"])

        is_mv = bool(proj.get("music_mv_mode", False))
        aud_bitrate = "320k" if is_mv else "192k"
        aud_rate_args = ["-ar", "48000"] if is_mv else []
        # TẤT CẢ phụ đề & khung hình đã đồng nhất 100% -> Ghép nối tức thì bằng Stream Copy (-c:v copy)!
        mux_copy_cmd = [
            *base_mux_cmd,
            "-c:v", "copy",
            "-c:a", "aac", *aud_rate_args, "-b:a", aud_bitrate,
            "-t", f"{total_dur:.2f}",
            "-movflags", "+faststart",
            str(final_mp4.resolve()),
        ]

        with _StepHeartbeatTicker(
            vs_id,
            95.5,
            99.5,
            expected_sec=max(4.0, total_dur / 120.0),
            label_prefix="Bước 3/3: Đang ghép siêu tốc Stream-Copy & lồng Voice chuẩn xác 100%",
        ):
            proc = subprocess.run(
                mux_copy_cmd,
                cwd=str(proj_dir.resolve()),
                capture_output=True,
                text=True,
                creationflags=_CREATE_NO_WINDOW,
                timeout=600,
            )
            if proc.returncode != 0 or not final_mp4.exists():
                fb_mux_cmd = [
                    *base_mux_cmd,
                    *enc_args,
                    "-c:a", "aac", "-b:a", "192k",
                    "-t", f"{total_dur:.2f}",
                    "-movflags", "+faststart",
                    str(final_mp4.resolve()),
                ]
                proc = subprocess.run(
                    fb_mux_cmd,
                    cwd=str(proj_dir.resolve()),
                    capture_output=True,
                    text=True,
                    creationflags=_CREATE_NO_WINDOW,
                    timeout=1800,
                )

        if proc.returncode != 0 or not final_mp4.exists():
            raise RuntimeError(f"Lỗi FFmpeg xuất phim cuối cùng: {(proc.stderr or '')[-350:]}")

        out_dur = round(_probe_duration(str(final_mp4)), 2)
        summary_mix = (
            f"{used_vid_count} Video + {used_img_count} Ảnh"
            if used_vid_count > 0 and used_img_count > 0
            else (f"{used_vid_count} clip Video Muse" if used_vid_count > 0 else f"{used_img_count} ảnh Slide")
        )

        try:
            with database._db_lock:
                conn = database.get_conn()
                try:
                    conn.execute(
                        """
                        INSERT INTO library_items (id, task_id, batch_id, seq, kind, prompt, output_file, created_at, archived)
                        VALUES (?, ?, 'hhd_postprod', 1, 'video', ?, ?, ?, 0)
                        """,
                        (
                            f"lib_vs_{uuid.uuid4().hex[:8]}",
                            f"vs_{vs_id}_{int(time.time()) % 10000}",
                            f"[Voice → Video AI · {summary_mix} · {out_dur}s] {proj.get('title')}",
                            str(final_mp4),
                            database.now_iso(),
                        ),
                    )
                    conn.commit()
                finally:
                    conn.close()
        except Exception:
            pass

        old_final = str(proj.get("final_video") or "")
        _update_project(vs_id, {
            "status": "done",
            "progress_pct": 100.0,
            "heartbeat_ts": round(time.time(), 2),
            "step_label": f"✅ HOÀN TẤT 100% ({summary_mix} · {out_dur}s khớp tuyệt đối từng nhịp Voice)!",
            "final_video": str(final_mp4),
            "final_duration": out_dur,
            "error": "",
        })

        if old_final and old_final != str(final_mp4) and os.path.isfile(old_final):
            try:
                os.remove(old_final)
            except Exception:
                pass

        # Tự động dọn file đệm trung gian (_clip_cache, _audio_chunks) nếu bật trong Cài đặt Dung lượng
        try:
            from hhd_core.storage_backup import get_storage_policy, clean_project_temp_dir
            if get_storage_policy().get("auto_clean_temp_after_render", True):
                clean_project_temp_dir(work_dir)
        except Exception:
            pass

        database.log_event(
            f"[Voice → Video] 🎉 Xuất thành công phim '{proj.get('title')}' ({out_dur}s · {summary_mix}): {final_mp4.name}",
            "info",
        )
        hhd_pro_upgrades.send_notification_bg(
            f"🎬 VOICE → VIDEO AI HOÀN TẤT: '{proj.get('title')}'\n"
            f"• Thành phần: {summary_mix} ({out_dur} giây)\n"
            f"• File xuất: {final_mp4}",
            {"project_id": vs_id, "file": str(final_mp4), "duration": out_dur},
        )
        return str(final_mp4)
    except Exception as e:
        _update_project(vs_id, {
            "status": "ready_to_render",
            "heartbeat_ts": round(time.time(), 2),
            "step_label": f"⚠️ Lỗi dựng MP4: {e}",
            "error": str(e),
        })
        raise
    finally:
        lock.release()


# ==============================================================================
# LUỒNG THEO DÕI NGẦM & DÂY CHUYỀN TỰ ĐỘNG (ẢNH + VIDEO + I2V CHAINING)
# ==============================================================================

def _run_voice_analysis_bg(vs_id: str, auto_run: bool) -> None:
    proj = _get_project(vs_id)
    if not proj:
        return
    try:
        p_mode = str(proj.get("production_mode") or "slide").lower()
        mode_title = (
            "Full Video Muse"
            if p_mode == "full_video"
            else ("Hybrid Thông Minh (Hook/Cao trào Video + Slide)" if p_mode == "hybrid" else "Ảnh Slide Turbo")
        )
        now_ts = round(time.time(), 2)
        _update_project(vs_id, {
            "status": "analyzing",
            "progress_pct": 1.0,
            "started_ts": proj.get("started_ts") or now_ts,
            "heartbeat_ts": now_ts,
            "step_label": f"Bước 1/3: Bắt đầu nghe Voice & tách phân cảnh [{mode_title}]...",
            "error": "",
        })
        slides, mode_used = analyze_project_voice(proj)
        mode_labels = {
            "gemini_mv_audio": "🎵 Đạo diễn MV Gemini Beat-Sync & Lọc Intro/Giang tấu",
            "gemini_audio": "Gemini AI nghe trực tiếp Audio",
            "voice_stt_ai": "Bóc băng Voice từng câu + Đạo diễn AI / Muse",
            "voice_stt_direct": "Bóc băng Voice từng câu tự động",
            "script_ai": "Kịch bản / Lyrics kết hợp AI",
            "silence_storyboard": "Tách phách nhạc / nhịp tự động",
        }
        vid_cnt = sum(1 for s in slides if str(s.get("media_type") or "image").lower() == "video")
        img_cnt = len(slides) - vid_cnt
        mix_info = (
            f"{vid_cnt} cảnh Video + {img_cnt} cảnh Ảnh"
            if vid_cnt > 0 and img_cnt > 0
            else (f"{vid_cnt} cảnh Video Muse" if vid_cnt > 0 else f"{img_cnt} cảnh Ảnh Slide")
        )
        updated = _update_project(vs_id, {
            "slides": slides,
            "total_slides": len(slides),
            "total_video_scenes": vid_cnt,
            "total_image_scenes": img_cnt,
            "done_slides": 0,
            "done_images": 0,
            "done_videos": 0,
            "running_slides": 0,
            "analysis_mode": mode_used,
            "status": "storyboard_ready",
            "progress_pct": 25.0,
            "heartbeat_ts": round(time.time(), 2),
            "step_label": f"Đã tách xong {len(slides)} phân cảnh ({mix_info} · {mode_labels.get(mode_used, mode_used)}). Duyệt bảng dưới hoặc bấm Chạy ngay!",
        })
        if auto_run and updated:
            try:
                want_master_look = bool(updated.get("use_master_stage_look", updated.get("singer_muse_mode", False)))
                has_master_already = bool(updated.get("master_stage_ref"))
                if want_master_look and not has_master_already and (updated.get("selected_char_ids") or []):
                    ms_tid = enqueue_master_stage_look(vs_id, auto_continue_media=True)
                    if not ms_tid:
                        enqueue_project_media_auto(vs_id)
                else:
                    enqueue_project_media_auto(vs_id)
            except Exception as eq_err:
                cur_p = _get_project(vs_id) or updated
                _update_project(vs_id, {
                    "status": "ready_to_render" if (cur_p.get("done_slides") or 0) > 0 else "storyboard_ready",
                    "heartbeat_ts": round(time.time(), 2),
                    "step_label": f"⚠️ Đã tách xong phân cảnh — bấm 'Chạy Tự Động Cảnh Thiếu' để tiếp tục ({eq_err})",
                    "error": str(eq_err),
                })
    except Exception as e:
        _update_project(vs_id, {
            "status": "failed",
            "heartbeat_ts": round(time.time(), 2),
            "step_label": f"Lỗi phân tích Voice: {e}",
            "error": str(e),
        })


def _sync_cast_portraits_progress(database_mod: Any) -> None:
    """Theo dõi các task vẽ chân dung nhân vật (Auto-Cast / Regen), tự lưu vào REFS_DIR ngay khi vẽ xong."""
    bank = _read_char_bank()
    pending_chars = [c for c in bank if c.get("gen_task_id") and c.get("gen_status") not in ("ready", "failed")]
    if not pending_chars and not any(j.get("status") == "generating_portraits" for j in _autocast_jobs.values()):
        return

    tids = list({str(c.get("gen_task_id")) for c in pending_chars if c.get("gen_task_id")})
    t_map: Dict[str, Tuple[str, str, str]] = {}
    if tids:
        with database_mod._db_lock:
            conn = database_mod.get_conn()
            try:
                ph = ",".join("?" for _ in tids)
                rows = conn.execute(
                    f"SELECT id, status, output_file, error FROM tasks WHERE id IN ({ph})",
                    tids,
                ).fetchall()
                t_map = {r[0]: (r[1] or "", r[2] or "", r[3] or "") for r in rows}
            finally:
                conn.close()

    bank_changed = False
    for c in bank:
        tid = str(c.get("gen_task_id") or "")
        if not tid or tid not in t_map:
            continue
        t_st, out_f, t_err = t_map[tid]
        if t_st == "done" and out_f and os.path.isfile(out_f):
            ext = os.path.splitext(out_f)[1].lower() or ".png"
            tag = _slug_char_tag(c.get("tag") or c.get("name") or "CHAR")
            ref_name = f"{tag}_{uuid.uuid4().hex[:6]}{ext}"
            database_mod.REFS_DIR.mkdir(parents=True, exist_ok=True)
            shutil.copy2(out_f, database_mod.REFS_DIR / ref_name)
            c["ref"] = ref_name
            c["gen_status"] = "ready"
            c["gen_task_id"] = ""
            c["gen_error"] = ""
            bank_changed = True
        elif t_st in ("failed", "needs_review", "cancelled"):
            c["gen_status"] = "failed"
            c["gen_task_id"] = ""
            c["gen_error"] = (t_err or "Lỗi tạo chân dung")[:120]
            bank_changed = True

    if bank_changed:
        _write_char_bank(bank)

    # Cập nhật tiến trình % cho các job Auto-Cast đang mở
    char_by_id = {str(c.get("id")): c for c in bank}
    with _autocast_lock:
        for job in _autocast_jobs.values():
            if job.get("status") != "generating_portraits":
                continue
            c_ids = job.get("char_ids") or []
            if not c_ids:
                continue
            done_c = sum(1 for cid in c_ids if (char_by_id.get(cid) or {}).get("ref"))
            fail_c = sum(1 for cid in c_ids if (char_by_id.get(cid) or {}).get("gen_status") == "failed")
            total_c = max(1, len(c_ids))
            job["done_count"] = done_c
            job["heartbeat_ts"] = round(time.time(), 2)
            job["progress_pct"] = round(48.0 + ((done_c + fail_c) / total_c) * 52.0, 1)
            if done_c + fail_c >= total_c:
                job["status"] = "done" if done_c > 0 else "failed"
                job["progress_pct"] = 100.0 if done_c > 0 else job["progress_pct"]
                cs_note = f" ({job['cast_summary_vi']})" if job.get("cast_summary_vi") else ""
                job["step_label"] = (
                    f"✅ Đã vẽ xong {done_c}/{total_c} ảnh chân dung nhân vật đồng bộ{cs_note}!"
                    if done_c > 0
                    else "⚠️ Không vẽ được ảnh chân dung — kiểm tra lại tài khoản Muse!"
                )
            else:
                job["step_label"] = f"🎨 Muse đang vẽ chân dung mẫu ({done_c}/{total_c} nhân vật hoàn tất)..."


def _voice_slide_watcher_loop() -> None:
    from backend import database, muse_worker

    while True:
        time.sleep(2.5)
        try:
            _sync_cast_portraits_progress(database)
            projects = _read_projects()
            qm = muse_worker.queue_manager
            for proj in projects:
                vs_id = proj.get("id") or ""
                st = proj.get("status") or ""
                slides = proj.get("slides") or []
                if not vs_id:
                    continue

                # Bước 0: Theo dõi task tạo 'Ảnh Mẫu Ca Sĩ Mặc Đồ Sân Khấu Chuẩn (Master Stage Look)' trước khi đổ hàng loạt cảnh MV!
                ms_tid = str(proj.get("master_stage_task_id") or "").strip()
                if ms_tid and proj.get("master_stage_status") == "generating":
                    ms_row = None
                    with database._db_lock:
                        conn_ms = database.get_conn()
                        try:
                            ms_row = conn_ms.execute(
                                "SELECT status, output_file, error FROM tasks WHERE id = ?",
                                (ms_tid,),
                            ).fetchone()
                        finally:
                            conn_ms.close()
                    if ms_row:
                        ms_st, ms_out, ms_err = (ms_row[0] or "", ms_row[1] or "", ms_row[2] or "")
                        next_act = str(proj.get("master_stage_next_action") or ("auto_all" if proj.get("master_stage_auto_continue") else "")).strip()
                        next_targets = [int(x) for x in (proj.get("master_stage_target_indices") or []) if str(x).isdigit()]

                        def _run_post_master_action() -> None:
                            if next_act == "auto_all":
                                enqueue_project_media_auto(vs_id)
                            elif next_act in ("retry_i2v", "retry_t2v") and next_targets:
                                enqueue_slide_videos(
                                    vs_id=vs_id,
                                    target_indices=next_targets,
                                    use_i2v=(next_act == "retry_i2v"),
                                    force_regenerate=True,
                                )

                        if ms_st == "done" and ms_out and os.path.isfile(ms_out):
                            ext_ms = os.path.splitext(ms_out)[1].lower() or ".jpg"
                            if ext_ms not in (".jpg", ".jpeg", ".png", ".webp"):
                                ext_ms = ".jpg"
                            database.REFS_DIR.mkdir(parents=True, exist_ok=True)
                            ms_ref_name = f"MASTER_STAGE_{vs_id}_{uuid.uuid4().hex[:6]}{ext_ms}"
                            shutil.copy2(ms_out, database.REFS_DIR / ms_ref_name)
                            _update_project(vs_id, {
                                "master_stage_ref": ms_ref_name,
                                "master_stage_status": "done",
                                "master_stage_task_id": "",
                                "master_stage_auto_continue": False,
                                "master_stage_next_action": "",
                                "master_stage_target_indices": [],
                                "heartbeat_ts": round(time.time(), 2),
                                "step_label": "✅ Đã khóa xong Ảnh Mẫu Trang Phục Sân Khấu Chuẩn! Đang nạp cảnh MV đồng bộ kép...",
                            })
                            if next_act:
                                try:
                                    _run_post_master_action()
                                except Exception:
                                    pass
                            continue
                        elif ms_st in ("failed", "needs_review", "cancelled"):
                            _update_project(vs_id, {
                                "master_stage_status": "failed",
                                "master_stage_task_id": "",
                                "master_stage_auto_continue": False,
                                "master_stage_next_action": "",
                                "master_stage_target_indices": [],
                                "master_stage_error": (ms_err or "Không vẽ được mẫu đồ sân khấu")[:120],
                                "heartbeat_ts": round(time.time(), 2),
                            })
                            if next_act:
                                try:
                                    _run_post_master_action()
                                except Exception:
                                    pass
                            continue
                        else:
                            # Đảm bảo hàng đợi image vẫn đang sống khi đang vẽ Master Stage Look
                            if not qm.running:
                                _ensure_muse_queue_scope("image")
                            _update_project(vs_id, {"heartbeat_ts": round(time.time(), 2)})
                            if next_act:
                                continue

                if not slides:
                    continue

                tracked_img_tids = [s.get("image_task_id") for s in slides if s.get("image_task_id")]
                tracked_vid_tids = [s.get("video_task_id") for s in slides if s.get("video_task_id")]
                all_tracked_tids = list({t for t in (tracked_img_tids + tracked_vid_tids) if t})
                if not all_tracked_tids and not any(s.get("video_status") == "waiting_image" for s in slides):
                    continue

                t_map: Dict[str, Tuple[str, str, str]] = {}
                if all_tracked_tids:
                    with database._db_lock:
                        conn = database.get_conn()
                        try:
                            ph = ",".join("?" for _ in all_tracked_tids)
                            rows = conn.execute(
                                f"SELECT id, status, output_file, error FROM tasks WHERE id IN ({ph})",
                                all_tracked_tids,
                            ).fetchall()
                            t_map = {r[0]: (r[1] or "", r[2] or "", r[3] or "") for r in rows}
                        finally:
                            conn.close()

                changed = False

                # Bước A: Xử lý cắt tự động ảnh 2x2 Grid Turbo thành 4 ảnh Full HD riêng biệt ngay khi tải xong
                grid_pending_by_tid: Dict[str, Tuple[str, Dict[int, List[int]]]] = {}
                for sl in slides:
                    tid = sl.get("image_task_id") or ""
                    g_slot = sl.get("grid_slot")
                    has_ready_img = bool(sl.get("image_path") and os.path.isfile(str(sl.get("image_path"))))
                    if tid and g_slot is not None and not has_ready_img and tid in t_map:
                        t_st, out_f, _ = t_map[tid]
                        if t_st == "done" and out_f and os.path.isfile(out_f):
                            if tid not in grid_pending_by_tid:
                                grid_pending_by_tid[tid] = (out_f, {})
                            grid_pending_by_tid[tid][1].setdefault(int(g_slot), []).append(int(sl["index"]))

                if grid_pending_by_tid:
                    slides_dir = Path(proj["project_dir"]) / "slides"
                    ratio_val = proj.get("ratio") or "9:16"
                    for tid, (grid_file, slot_dict) in grid_pending_by_tid.items():
                        try:
                            split_paths = _split_grid_2x2_to_slides(grid_file, slides_dir, slot_dict, ratio_val)
                            for sl in slides:
                                s_idx = int(sl["index"])
                                if sl.get("image_task_id") == tid and s_idx in split_paths:
                                    sl["image_path"] = split_paths[s_idx]
                                    sl["image_status"] = "done"
                                    sl["error"] = ""
                                    changed = True
                        except Exception as split_err:
                            for sl in slides:
                                if sl.get("image_task_id") == tid:
                                    sl["image_status"] = "failed"
                                    sl["error"] = f"Lỗi tách bảng 2x2: {split_err}"[:140]
                                    changed = True

                # Bước B: Cập nhật trạng thái từng slide (cả Image lẫn Video) & kích hoạt nối tiếp I2V!
                active_img_tids: Set[str] = set()
                running_img_tids: Set[str] = set()
                active_vid_tids: Set[str] = set()
                running_vid_tids: Set[str] = set()
                i2v_ready_to_fire: List[int] = []

                weighted_sum = 0.0
                total_len = len(slides)

                for sl in slides:
                    # 1. Đồng bộ Image Task
                    itid = sl.get("image_task_id") or ""
                    g_slot = sl.get("grid_slot")
                    if itid and itid in t_map:
                        t_st, out_f, t_err = t_map[itid]
                        if t_st == "done" and out_f and os.path.isfile(out_f):
                            if g_slot is None:
                                if sl.get("image_path") != out_f or sl.get("image_status") != "done":
                                    sl["image_path"] = out_f
                                    sl["image_status"] = "done"
                                    sl["error"] = ""
                                    changed = True
                        elif t_st in _ACTIVE_IMAGE_STATUSES:
                            active_img_tids.add(itid)
                            if t_st != "queued":
                                running_img_tids.add(itid)
                            if sl.get("image_status") != t_st:
                                sl["image_status"] = t_st
                                changed = True
                        elif t_st in ("failed", "needs_review", "cancelled"):
                            if not (sl.get("image_path") and os.path.isfile(str(sl.get("image_path")))):
                                if sl.get("image_status") != "failed" or sl.get("error") != t_err:
                                    sl["image_status"] = "failed"
                                    sl["error"] = (t_err or "Lỗi tạo ảnh")[:140]
                                    if sl.get("video_status") == "waiting_image":
                                        sl["video_status"] = "failed"
                                        sl["video_error"] = "Chưa có ảnh gốc để quay I2V"
                                    changed = True

                    # 2. Nếu cảnh đang ở trạng thái waiting_image (I2V 2 bước) và vừa có ảnh -> đưa vào danh sách bắn sang Muse Video!
                    has_img_now = bool(sl.get("image_path") and os.path.isfile(str(sl.get("image_path"))))
                    if sl.get("video_status") == "waiting_image" and has_img_now:
                        i2v_ready_to_fire.append(int(sl["index"]))

                    # 3. Đồng bộ Video Task
                    vtid = sl.get("video_task_id") or ""
                    if vtid and vtid in t_map:
                        v_st, v_out, v_err = t_map[vtid]
                        if v_st == "done" and v_out and os.path.isfile(v_out) and os.path.getsize(v_out) >= 4096:
                            if sl.get("video_path") != v_out or sl.get("video_status") != "done":
                                sl["video_path"] = v_out
                                sl["video_status"] = "done"
                                sl["video_error"] = ""
                                changed = True
                        elif v_st in _ACTIVE_IMAGE_STATUSES:
                            active_vid_tids.add(vtid)
                            if v_st != "queued":
                                running_vid_tids.add(vtid)
                            if sl.get("video_status") != v_st:
                                sl["video_status"] = v_st
                                changed = True
                        elif v_st in ("failed", "needs_review", "cancelled"):
                            has_vid_ok = bool(sl.get("video_path") and os.path.isfile(str(sl.get("video_path"))) and os.path.getsize(str(sl.get("video_path"))) >= 4096)
                            if not has_vid_ok:
                                if sl.get("video_status") != "failed" or sl.get("video_error") != v_err:
                                    sl["video_status"] = "failed"
                                    sl["video_error"] = (v_err or "Lỗi quay video")[:140]
                                    changed = True

                    # 4. Tính trọng số tiến độ % tổng & chạy dựng ngầm Pre-Warm!
                    m_type = str(sl.get("media_type") or "image").lower()
                    if _is_slide_ready(sl):
                        weighted_sum += 1.0
                        _schedule_prewarm_slide(proj, sl, total_len)
                    elif m_type == "video":
                        v_st_cur = str(sl.get("video_status") or "")
                        if v_st_cur == "waiting_image":
                            weighted_sum += 0.35 * _PHASE_WEIGHTS.get(str(sl.get("image_status") or ""), 0.0)
                        elif has_img_now and sl.get("video_mode") == "i2v":
                            weighted_sum += 0.35 + 0.65 * _PHASE_WEIGHTS.get(v_st_cur, 0.0)
                        else:
                            weighted_sum += _PHASE_WEIGHTS.get(v_st_cur, 0.0)
                    else:
                        weighted_sum += _PHASE_WEIGHTS.get(str(sl.get("image_status") or ""), 0.0)

                # Nếu có cảnh I2V vừa vẽ xong ảnh khóa mặt -> lưu cập nhật ảnh rồi đẩy ngay sang Muse Video!
                if i2v_ready_to_fire:
                    proj_tmp_save = dict(proj)
                    proj_tmp_save["slides"] = slides
                    _recompute_project_media_counts(proj_tmp_save)
                    _update_project(vs_id, {
                        "slides": slides,
                        "done_slides": proj_tmp_save["done_slides"],
                        "done_images": proj_tmp_save["done_images"],
                        "done_videos": proj_tmp_save["done_videos"],
                        "heartbeat_ts": round(time.time(), 2),
                    })
                    enqueue_slide_videos(vs_id, target_indices=i2v_ready_to_fire, use_i2v=True)
                    continue

                # Tự động chuyển pha hàng đợi từ 'image' -> 'video' ngay lập tức khi xong hết ảnh của dự án Hybrid / Storyboard I2V!
                waiting_i2v_now = sum(1 for s in slides if s.get("video_status") == "waiting_image")
                if len(active_img_tids) == 0 and waiting_i2v_now == 0 and len(active_vid_tids) > 0:
                    last_sw = _auto_scope_switch_memory.get(vs_id, 0.0)
                    cur_qm_scope = str(getattr(qm, "scope", "") or "").lower()
                    cooldown_sec = 0.0 if last_sw == 0.0 else 18.0
                    if (not qm.running or cur_qm_scope != "video") and (time.time() - last_sw >= cooldown_sec):
                        _, live_cnt_check = _count_live_muse_accounts()
                        if live_cnt_check > 0:
                            _auto_scope_switch_memory[vs_id] = time.time()
                            _ensure_muse_queue_scope("video")

                proj_counts = dict(proj)
                proj_counts["slides"] = slides
                _recompute_project_media_counts(proj_counts)
                done_cnt = int(proj_counts["done_slides"])
                done_img_cnt = int(proj_counts["done_images"])
                done_vid_cnt = int(proj_counts["done_videos"])
                total_vid_cnt = int(proj_counts["total_video_scenes"])
                total_img_cnt = int(proj_counts["total_image_scenes"])

                waiting_i2v_cnt = sum(1 for s in slides if s.get("video_status") == "waiting_image")
                still_queued_or_running = len(active_img_tids) + len(active_vid_tids) + waiting_i2v_cnt
                actively_running_now = len(running_img_tids) + len(running_vid_tids)
                total_cnt = max(1, total_len)
                computed_pct = round(25.0 + (weighted_sum / total_cnt) * 57.0, 1)

                if st in ("generating_images", "generating_videos"):
                    is_queue_alive = bool(qm.running or actively_running_now > 0)
                    cur_stage_status = (
                        "generating_videos"
                        if (len(active_img_tids) == 0 and len(active_vid_tids) > 0)
                        else ("generating_images" if len(active_img_tids) > 0 else st)
                    )
                    patch: Dict[str, Any] = {
                        "status": cur_stage_status,
                        "slides": slides,
                        "done_slides": done_cnt,
                        "done_images": done_img_cnt,
                        "done_videos": done_vid_cnt,
                        "total_video_scenes": total_vid_cnt,
                        "total_image_scenes": total_img_cnt,
                        "running_slides": actively_running_now,
                        "total_slides": total_len,
                        "progress_pct": computed_pct,
                        "queue_running": is_queue_alive,
                    }
                    if is_queue_alive or changed:
                        patch["heartbeat_ts"] = round(time.time(), 2)

                    if still_queued_or_running > 0:
                        if is_queue_alive:
                            if len(active_img_tids) > 0:
                                mode_badge = " · ⚡2x2 Grid Turbo" if (proj.get("gen_mode") == "grid_2x2") else ""
                                vid_tail = f" · Chờ quay {total_vid_cnt - done_vid_cnt} Video" if total_vid_cnt > 0 else ""
                                patch["step_label"] = (
                                    f"Bước 2/3: Đang vẽ ảnh Muse{mode_badge} ({done_img_cnt} ảnh xong · "
                                    f"{len(running_img_tids)} luồng đang vẽ{vid_tail})"
                                )
                            else:
                                patch["step_label"] = (
                                    f"Bước 2/3: Đang quay Video Muse ({done_vid_cnt}/{total_vid_cnt} Video xong · "
                                    f"{len(running_vid_tids)} luồng đang quay · {max(0, len(active_vid_tids) - len(running_vid_tids))} cảnh chờ)"
                                )
                        else:
                            total_enabled_cnt, live_acc_cnt = _count_live_muse_accounts()
                            target_kind_lbl = "Video" if len(active_vid_tids) > 0 and len(active_img_tids) == 0 else "Ảnh/Video"
                            if total_enabled_cnt == 0:
                                patch["step_label"] = (
                                    f"⚠️ Tạm dừng do toàn bộ tài khoản Muse đang bị TẮT (0 nick bật). "
                                    f"Hãy vào tab 'Tài khoản' bật lại nick sống rồi bấm '▶ Tiếp tục chạy hàng đợi'!"
                                )
                            elif live_acc_cnt == 0:
                                patch["step_label"] = (
                                    f"⚠️ Tạm dừng do các tài khoản Muse đang bật đều báo hết phiên đăng nhập (expired). "
                                    f"Hãy vào tab 'Tài khoản' bấm Kiểm tra / Đăng nhập lại rồi bấm '▶ Tiếp tục'!"
                                )
                            else:
                                patch["step_label"] = (
                                    f"⚠️ Hàng đợi {target_kind_lbl} đang tạm dừng ({done_cnt}/{total_len} cảnh hoàn tất). "
                                    f"Bấm '▶ Tiếp tục chạy hàng đợi' để chạy tiếp trên {live_acc_cnt} nick đang sống!"
                                )
                        _update_project(vs_id, patch)
                    else:
                        missing_after = total_len - done_cnt
                        if done_cnt > 0 and missing_after == 0 and proj.get("auto_render_on_images_done", True):
                            patch["status"] = "rendering_video"
                            patch["progress_pct"] = 82.0
                            patch["heartbeat_ts"] = round(time.time(), 2)
                            patch["step_label"] = f"Đã hoàn tất trọn vẹn {done_cnt}/{total_len} phân cảnh! Đang tự động ghép & xuất phim MP4..."
                            _update_project(vs_id, patch)
                            threading.Thread(
                                target=lambda pid=vs_id: _safe_bg_render(pid),
                                daemon=True,
                            ).start()
                        elif done_cnt > 0 and missing_after > 0:
                            patch["status"] = "ready_to_render"
                            patch["heartbeat_ts"] = round(time.time(), 2)
                            patch["step_label"] = (
                                f"⚠️ Đã xong {done_cnt}/{total_len} cảnh (còn thiếu {missing_after} cảnh do nick hết hạn/lỗi). "
                                f"Bấm '⚡ Chạy Bù {missing_after} Cảnh Thiếu' hoặc xuất MP4 ngay!"
                            )
                            _update_project(vs_id, patch)
                        else:
                            patch["status"] = "ready_to_render" if done_cnt > 0 else "storyboard_ready"
                            patch["heartbeat_ts"] = round(time.time(), 2)
                            patch["step_label"] = (
                                f"Đã hoàn tất {done_cnt}/{total_len} phân cảnh. Kiểm tra bảng bên dưới rồi bấm '🎬 Xuất Video MP4'!"
                                if done_cnt > 0
                                else "Chưa có phân cảnh nào hoàn tất — hãy kiểm tra tài khoản Muse rồi bấm chạy lại."
                            )
                            _update_project(vs_id, patch)
                elif changed:
                    _update_project(vs_id, {
                        "slides": slides,
                        "done_slides": done_cnt,
                        "done_images": done_img_cnt,
                        "done_videos": done_vid_cnt,
                        "total_video_scenes": total_vid_cnt,
                        "total_image_scenes": total_img_cnt,
                        "running_slides": actively_running_now,
                        "total_slides": total_len,
                        "heartbeat_ts": round(time.time(), 2),
                    })
        except Exception:
            pass


def _safe_bg_render(vs_id: str) -> None:
    try:
        render_voice_slide_movie(vs_id)
    except Exception:
        pass


# ==============================================================================
# ĐĂNG KÝ REST API ROUTES CHO TAB "VOICE -> VIDEO SLIDE"
# ==============================================================================

def register_voice_slide(app: FastAPI) -> None:
    if getattr(app.state, "hhd_voice_slide_registered", False):
        return
    app.state.hhd_voice_slide_registered = True

    threading.Thread(target=_voice_slide_watcher_loop, daemon=True).start()

    @app.get("/api/hhd/voice-slide")
    async def api_vs_list():
        return {"ok": True, "server_ts": round(time.time(), 2), "projects": _read_projects()}

    @app.post("/api/hhd/voice-slide/upload-media")
    async def api_vs_upload_media(file: UploadFile = File(...)):
        ext = os.path.splitext(file.filename or "")[1].lower() or ".mp3"
        safe_stem = _safe_filename(os.path.splitext(file.filename or "voice")[0], "voice")
        staging_dir = _VS_OUT_ROOT / "_uploads"
        staging_dir.mkdir(parents=True, exist_ok=True)
        dest = staging_dir / f"{safe_stem}_{uuid.uuid4().hex[:6]}{ext}"
        with open(dest, "wb") as f:
            while chunk := await file.read(1024 * 1024):
                f.write(chunk)
        dur = round(_probe_duration(str(dest)), 2)
        return {
            "ok": True,
            "file": {
                "path": str(dest),
                "name": file.filename or dest.name,
                "duration": dur,
            },
        }

    @app.post("/api/hhd/voice-slide/create")
    async def api_vs_create(request: Request):
        import hhd_extensions

        body = await request.json()
        raw_voice = (body.get("voice_path") or "").strip()
        if not raw_voice:
            raise HTTPException(status_code=400, detail="Vui lòng chọn file Voice (.mp3 / .wav / .m4a) trước!")

        src_voice = hhd_extensions._resolve_allowed_file(raw_voice)
        dur = round(_probe_duration(str(src_voice)), 2)
        if dur < 1.0:
            raise HTTPException(status_code=400, detail="Không đọc được thời lượng file Voice (file quá ngắn hoặc lỗi định dạng).")

        existing_project = _find_existing_voice_project(str(src_voice))
        if existing_project:
            return {
                "ok": True,
                "duplicate_reused": True,
                "message": "Voice file already has a project; reusing it instead of creating a duplicate.",
                "project": existing_project,
            }

        vs_id = uuid.uuid4().hex[:10]
        title = (body.get("title") or "").strip() or _safe_filename(src_voice.stem, f"VoiceSlide_{time.strftime('%H%M')}")
        proj_dir = _VS_OUT_ROOT / f"{_safe_filename(title)}_{vs_id}"
        proj_dir.mkdir(parents=True, exist_ok=True)

        local_voice = proj_dir / f"voice_source{src_voice.suffix.lower() or '.mp3'}"
        if src_voice.resolve() != local_voice.resolve():
            shutil.copy2(src_voice, local_voice)

        local_bgm_str = ""
        raw_bgm = (body.get("bgm_path") or "").strip()
        if raw_bgm:
            src_bgm = hhd_extensions._resolve_allowed_file(raw_bgm)
            local_bgm = proj_dir / f"bgm_source{src_bgm.suffix.lower() or '.mp3'}"
            if src_bgm.resolve() != local_bgm.resolve():
                shutil.copy2(src_bgm, local_bgm)
            local_bgm_str = str(local_bgm)

        auto_run = bool(body.get("auto_run", True))
        raw_sps = body.get("sec_per_slide")
        sec_per_slide = 0.0 if (raw_sps is not None and float(raw_sps) <= 0.5) else max(3.0, min(45.0, float(raw_sps or 0.0)))
        gen_mode = "single" if str(body.get("gen_mode") or "").strip().lower() == "single" else "grid_2x2"
        raw_pmode = str(body.get("production_mode") or "slide").strip().lower()
        production_mode = raw_pmode if raw_pmode in ("slide", "hybrid", "full_video") else "slide"
        raw_vwf = str(body.get("video_workflow") or "direct_t2v").strip().lower()
        video_workflow = raw_vwf if raw_vwf in ("direct_t2v", "storyboard_i2v", "frame_chain") else "direct_t2v"
        video_clip_dur = 5 if int(body.get("video_clip_dur") or 10) <= 5 else 10
        hybrid_hook_sec = max(10.0, min(120.0, float(body.get("hybrid_hook_sec") or 30.0)))
        music_mv_mode = bool(body.get("music_mv_mode", False))
        singer_muse_mode = bool(body.get("singer_muse_mode", False))
        stage_lighting_preset = str(body.get("stage_lighting_preset") or "").strip()
        from_singer_mv_studio = bool(body.get("from_singer_mv_studio", False))
        singer_lipsync = bool(body.get("singer_lipsync", False))
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"
        now_ts = round(time.time(), 2)
        est_total = _estimate_slide_count(dur, sec_per_slide, production_mode, video_clip_dur, hybrid_hook_sec, music_mv_mode)

        default_trans = "beat_flash" if music_mv_mode else "fade"
        proj = {
            "id": vs_id,
            "title": title,
            "project_dir": str(proj_dir),
            "voice_path": str(local_voice),
            "voice_name": src_voice.name,
            "voice_duration": dur,
            "voice_fingerprint": _voice_fingerprint(str(src_voice)),
            "bgm_path": local_bgm_str,
            "bgm_volume": max(0.02, min(0.60, float(body.get("bgm_volume") or 0.12))),
            "music_mv_mode": music_mv_mode,
            "singer_muse_mode": singer_muse_mode,
            "stage_lighting_preset": stage_lighting_preset,
            "from_singer_mv_studio": from_singer_mv_studio,
            "singer_lipsync": singer_lipsync,
            "production_mode": production_mode,
            "video_workflow": video_workflow,
            "video_clip_dur": video_clip_dur,
            "hybrid_hook_sec": hybrid_hook_sec,
            "sec_per_slide": sec_per_slide,
            "gen_mode": gen_mode,
            "ratio": ratio,
            "template_id": (body.get("template_id") or "").strip(),
            "selected_char_ids": body.get("selected_char_ids") or [],
            "selected_set_ids": body.get("selected_set_ids") or [],
            "story_hint": (body.get("story_hint") or "").strip(),
            "script_text": (body.get("script_text") or "").strip(),
            "motion_mode": body.get("motion_mode") or "ken_burns",
            "transition_mode": body.get("transition_mode") or default_trans,
            "burn_subtitles": bool(body.get("burn_subtitles", True)),
            "subtitle_style": _normalize_subtitle_style(
                body.get("subtitle_style") if isinstance(body.get("subtitle_style"), dict) else None,
                base_style=_read_saved_subtitle_defaults(),
            ),
            "auto_render_on_images_done": bool(body.get("auto_render_on_images_done", True)),
            "auto_run": auto_run,
            "status": "analyzing",
            "progress_pct": 1.0,
            "started_ts": now_ts,
            "heartbeat_ts": now_ts,
            "queue_running": True,
            "step_label": "Bước 1/3: Đang khởi tạo phân tích file Voice...",
            "done_slides": 0,
            "done_images": 0,
            "done_videos": 0,
            "total_video_scenes": est_total if production_mode == "full_video" else 0,
            "total_image_scenes": 0 if production_mode == "full_video" else est_total,
            "running_slides": 0,
            "total_slides": est_total,
            "slides": [],
            "final_video": "",
            "final_duration": 0,
            "error": "",
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }

        sel_cids_set = set(str(x) for x in (proj.get("selected_char_ids") or []) if x)
        if sel_cids_set:
            bank_now = _read_char_bank()
            bank_dirty = False
            for c_it in bank_now:
                if str(c_it.get("id") or "") in sel_cids_set:
                    c_it["project_id"] = vs_id
                    bank_dirty = True
            if bank_dirty:
                _write_char_bank(bank_now)

        items = _read_projects()
        items.insert(0, proj)
        _write_projects(items)

        threading.Thread(target=_run_voice_analysis_bg, args=(vs_id, auto_run), daemon=True).start()
        return {"ok": True, "project": proj}

    @app.post("/api/hhd/voice-slide/{vs_id}/retry-analyze")
    async def api_vs_retry_analyze(vs_id: str, request: Request):
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        auto_run = bool(body.get("auto_run", proj.get("auto_run", True)))
        patch_fields = {}
        if "sec_per_slide" in body and body["sec_per_slide"] is not None:
            raw_s = float(body["sec_per_slide"])
            patch_fields["sec_per_slide"] = 0.0 if raw_s <= 0.5 else max(3.0, min(45.0, raw_s))
        if "gen_mode" in body and body["gen_mode"]:
            patch_fields["gen_mode"] = "single" if str(body["gen_mode"]).lower() == "single" else "grid_2x2"
        if "production_mode" in body and str(body["production_mode"]).lower() in ("slide", "hybrid", "full_video"):
            patch_fields["production_mode"] = str(body["production_mode"]).lower()
        if "video_workflow" in body and str(body["video_workflow"]).lower() in ("direct_t2v", "storyboard_i2v", "frame_chain"):
            patch_fields["video_workflow"] = str(body["video_workflow"]).lower()
        if "video_clip_dur" in body and body["video_clip_dur"] is not None:
            patch_fields["video_clip_dur"] = 5 if int(body["video_clip_dur"]) <= 5 else 10
        if "hybrid_hook_sec" in body and body["hybrid_hook_sec"] is not None:
            patch_fields["hybrid_hook_sec"] = max(10.0, min(120.0, float(body["hybrid_hook_sec"])))
        if "music_mv_mode" in body and body["music_mv_mode"] is not None:
            patch_fields["music_mv_mode"] = bool(body["music_mv_mode"])
        if patch_fields:
            _update_project(vs_id, patch_fields)
        now_ts = round(time.time(), 2)
        _update_project(vs_id, {
            "status": "analyzing",
            "progress_pct": 1.0,
            "started_ts": now_ts,
            "heartbeat_ts": now_ts,
            "error": "",
            "step_label": "Bước 1/3: Đang chạy lại phân tích file Voice...",
        })
        threading.Thread(target=_run_voice_analysis_bg, args=(vs_id, auto_run), daemon=True).start()
        return {"ok": True, "project": _get_project(vs_id)}

    @app.post("/api/hhd/voice-slide/{vs_id}/resume-queue")
    async def api_vs_resume_queue(vs_id: str):
        from backend import database

        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")

        with database._db_lock:
            conn = database.get_conn()
            try:
                enabled_accs = conn.execute(
                    "SELECT name, auth_status FROM accounts WHERE archived = 0 AND enabled = 1"
                ).fetchall()
            finally:
                conn.close()

        if not enabled_accs:
            raise HTTPException(
                status_code=400,
                detail="Chưa có tài khoản Muse nào được Bật! Hãy vào tab '♙ Tài khoản' bật ít nhất 1 nick Muse đã đăng nhập.",
            )
        valid_accs = [
            r[0]
            for r in enabled_accs
            if str(r[1] or "").lower() in ("valid", "live", "ok", "active", "hoạt động", "unknown")
        ]
        if not valid_accs:
            exp_names = ", ".join(str(r[0]) for r in enabled_accs[:3])
            raise HTTPException(
                status_code=400,
                detail=f"Tất cả tài khoản Muse đang bật ({exp_names}) đều đã hết phiên đăng nhập (expired)! Hãy sang tab '♙ Tài khoản' bấm Đăng nhập lại hoặc nạp Cookie mới trước.",
            )

        slides = proj.get("slides") or []
        need_img = any(
            (str(s.get("media_type") or "image").lower() != "video" or s.get("video_status") == "waiting_image")
            and not (s.get("image_path") and os.path.isfile(str(s.get("image_path"))))
            and s.get("image_task_id")
            for s in slides
        )
        need_vid = any(
            str(s.get("media_type") or "image").lower() == "video"
            and not (s.get("video_path") and os.path.isfile(str(s.get("video_path"))))
            and s.get("video_task_id")
            for s in slides
        )
        target_scope = "image" if need_img else ("video" if need_vid or proj.get("status") == "generating_videos" else "image")
        _auto_scope_switch_memory.pop(vs_id, None)
        _ensure_muse_queue_scope(target_scope)
        now_ts = round(time.time(), 2)
        resume_patch: Dict[str, Any] = {
            "heartbeat_ts": now_ts,
            "queue_running": True,
            "step_label": f"Bước 2/3: Đã kích hoạt chạy tiếp hàng đợi ({'Ảnh Turbo' if target_scope == 'image' else 'Video Muse'}) trên {len(valid_accs)} nick đang sống...",
        }
        if proj.get("queue_running") is False:
            resume_patch["started_ts"] = now_ts
        _update_project(vs_id, resume_patch)
        return {"ok": True, "scope": target_scope, "project": _get_project(vs_id)}

    def _rewrite_slide_consistent_payload(
        proj: Dict[str, Any],
        slide_idx: int,
        user_instruction: str = "",
        subtitle_override: Optional[str] = None,
        char_tags_override: Optional[List[str]] = None,
        force_scenery_only: bool = False,
    ) -> Dict[str, Any]:
        """
        AI viết lại Prompt & Video Motion Prompt cho 1 phân cảnh đảm bảo 100% ĐỒNG NHẤT:
          - Giữ nguyên Gương mặt Ca Sĩ / Nhân vật đã khóa + Trang phục đồng bộ + Sân khấu + Phong cách 5 lớp
          - Nối mượt mạch cảm xúc & không gian từ Cảnh #(idx-1) sang Cảnh #(idx+1)
          - Tự động khử mọi từ khóa gây từ chối trên Meta Muse (cận mặt quá sát, từ nhạy cảm, ký tự CJK lạ)
        """
        import io as _io
        from PIL import Image as _PILImage
        import hhd_pro_upgrades
        from backend import ai_service, database

        slides = proj.get("slides") or []
        cur_slide = next((s for s in slides if int(s.get("index") or 0) == slide_idx), None)
        if not cur_slide:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy Cảnh #{slide_idx} trong dự án.")

        prev_slide = next((s for s in slides if int(s.get("index") or 0) == slide_idx - 1), None)
        next_slide = next((s for s in slides if int(s.get("index") or 0) == slide_idx + 1), None)

        s_muse = bool(proj.get("singer_muse_mode", False))
        m_mv = bool(proj.get("music_mv_mode", False))
        s_preset = str(proj.get("stage_lighting_preset") or "")
        ratio_val = str(proj.get("ratio") or "9:16")
        c_dur = 5 if int(cur_slide.get("video_clip_dur") or proj.get("video_clip_dur") or 10) <= 5 else 10

        style_tpl, raw_chars = _load_style_and_chars(proj.get("template_id") or "", proj.get("selected_char_ids") or [])
        chars = _enrich_chars_with_auto_mv_wardrobe(
            raw_chars,
            singer_muse_mode=s_muse,
            style_tpl=style_tpl,
            stage_lighting_preset=s_preset,
            song_hint=str(proj.get("story_hint") or proj.get("title") or ""),
            locked_wardrobe=str(proj.get("auto_singer_wardrobe") or ""),
        )
        style_desc = (
            (style_tpl.get("style_lock_text") or "").strip()
            if style_tpl
            else "Photorealistic cinematic film aesthetic, rich dramatic lighting, shallow depth of field"
        )
        stage_desc = _resolve_stage_lighting_desc(s_preset) if s_muse else ""

        eff_sub = (
            str(subtitle_override).strip()
            if subtitle_override is not None
            else str(cur_slide.get("subtitle") or "").strip()
        )
        if m_mv:
            eff_sub = _clean_music_mv_lyric_line(eff_sub)

        if force_scenery_only:
            desired_tags: List[str] = []
        elif isinstance(char_tags_override, list):
            desired_tags = [str(x).strip().upper() for x in char_tags_override if str(x).strip()]
        elif isinstance(cur_slide.get("char_tags"), list):
            desired_tags = [str(x).strip().upper() for x in cur_slide["char_tags"] if str(x).strip()]
        else:
            desired_tags = [str(c.get("tag") or "").upper() for c in chars[:1] if c.get("tag")]

        probe_sl = dict(cur_slide)
        probe_sl["char_tags"] = desired_tags
        probe_sl["subtitle"] = eff_sub
        matched_chars = [] if force_scenery_only else _match_chars_for_slides([probe_sl], chars)
        if desired_tags and not matched_chars and chars and not force_scenery_only:
            matched_chars = [chars[0]]
            desired_tags = [str(chars[0].get("tag") or "SINGER").upper()]

        is_duet_proj = bool(s_muse and len(chars) >= 2)
        lead_c = matched_chars[0] if matched_chars else (chars[0] if chars else None)
        lead_name = (
            " & ".join(str(c.get("name") or "Singer") for c in matched_chars[:2])
            if len(matched_chars) >= 2
            else str((lead_c or {}).get("name") or "the lead singer").strip()
        )
        lead_tag = (
            ",".join(str(c.get("tag") or "SINGER") for c in matched_chars[:2])
            if len(matched_chars) >= 2
            else str((lead_c or {}).get("tag") or "SINGER").strip()
        )
        lead_wardrobe = str((lead_c or {}).get("clothing") or proj.get("auto_singer_wardrobe") or "").strip()
        if s_muse and not lead_wardrobe:
            lead_wardrobe = _build_auto_singer_wardrobe_spec(style_tpl, s_preset, "", str(proj.get("title") or ""))

        prev_err = str(cur_slide.get("video_error") or cur_slide.get("error") or "").strip()
        clean_user_inst = str(user_instruction or "").strip()

        if force_scenery_only or not matched_chars:
            char_rule_txt = "This scene is requested as a PURE ATMOSPHERIC STAGE / SCENERY B-ROLL (`char_tags`: `[]`) — feature NO human/singer, focusing on breathtaking architecture, stage lighting, props, and poetic visual atmosphere matching Neighboring Scenes!"
        elif len(matched_chars) >= 2:
            mc1, mc2 = matched_chars[0], matched_chars[1]
            char_rule_txt = (
                f"DUET TWO-SHOT SCENE: Feature BOTH duet singers together on stage — "
                f"`{mc1.get('name')}` (TAG `{mc1.get('tag')}`, wearing `{mc1.get('clothing') or lead_wardrobe}`) AND "
                f"`{mc2.get('name')}` (TAG `{mc2.get('tag')}`, wearing `{mc2.get('clothing') or lead_wardrobe}`), matching their attached reference portraits!"
            )
        else:
            solo_guard_note = " Feature ONLY this single singer in frame (do NOT include the other duet partner in this solo cut!)." if is_duet_proj else ""
            char_rule_txt = (
                f"Feature `{lead_name}` (TAG `{lead_tag}`, matching the attached reference portrait's exact gender, age, face, and hairstyle) "
                f"wearing the EXACT locked outfit across the MV: `{lead_wardrobe}`!{solo_guard_note}"
            )

        sys_rewrite = (
            "Do NOT call any tools — return ONLY valid raw JSON.\n"
            "You are K94 Media's Master Continuity Cinematographer & Meta Muse Prompt Specialist.\n"
            "Rewrite ONE scene (`prompt` and `video_prompt` in fluent, vivid, 100% pure English — ZERO Chinese/CJK characters, ZERO burnt-in text) "
            "so it renders smoothly on Meta Muse Video with ZERO safety/biometric refusal while maintaining 100% VISUAL & STORY CONTINUITY with the project!\n"
            "STRICT CONTINUITY & MUSE-SAFE RULES:\n"
            f"1. LOCKED CHARACTER & WARDROBE CONTINUITY: {char_rule_txt}\n"
            "2. ANTI-REFUSAL CAMERA FRAMING FOR META MUSE: Avoid extreme biometric facial close-ups, macro eye/skin descriptions, or harsh trigger words ('explosive', 'blood', 'exact real person'). "
            "Instead, direct graceful, artistic **cinematic medium shots, medium-wide three-quarter angles, smooth orbital tracking shots, or crane camera movements** with rich stage depth and bokeh!\n"
            "3. SEAMLESS NEIGHBOR FLOW: Ensure environment, color palette, lighting mood, and camera energy flow naturally from `previous_scene` into THIS scene and onward to `next_scene`.\n"
            "4. AUDIO / LYRIC ALIGNMENT: "
            + (
                (
                    f'Vocal MV scene (`subtitle`: "{eff_sub}"): if singer(s) appear, show `{lead_name}` singing expressively with natural rhythmic phrasing, graceful stage presence, and emotional gestures.'
                    if eff_sub
                    else "Instrumental / Intro / Interlude scene (`subtitle` is empty): NO singing mouth movement! If singer(s) appear, keep lips gently closed in a soulful gaze/walk, OR showcase sweeping stage/lantern/lighting choreography."
                )
                if (s_muse or m_mv)
                else f'Narrated story scene (`subtitle`: "{eff_sub}"): dramatize the concrete action and emotion with mouth closed (no talking lip-sync).'
            )
            + "\n"
            "5. If `user_custom_request` is provided (in Vietnamese or English), fulfill it faithfully while keeping all locked wardrobe, style, and setting rules above!\n"
            "Return ONLY JSON:\n"
            "{\n"
            '  "prompt": "Detailed Muse-safe cinematic English visual scene (60-110 words) with exact locked wardrobe, stage lighting, and visual_style. NO text/letters.",\n'
            f'  "video_prompt": "Smooth {c_dur}s English camera & motion choreography (0-3s..., 3-7s..., 7-{c_dur}s...) matching the scene, zero text overlays.",\n'
            '  "continuity_note_vi": "1 câu tiếng Việt ngắn giải thích đã tối ưu góc máy/ánh sáng gì để vừa khử lỗi Muse vừa giữ đồng nhất 100% trang phục & bối cảnh."\n'
            "}"
        )

        ctx_payload = {
            "project_title": proj.get("title") or "",
            "scene_index": slide_idx,
            "total_scenes": len(slides),
            "timestamp_sec": f"{cur_slide.get('start', 0)}s - {cur_slide.get('end', 0)}s",
            "aspect_ratio": ratio_val,
            "scene_role": cur_slide.get("key_reason") or ("vocal" if eff_sub else "instrumental"),
            "subtitle_or_lyric": eff_sub,
            "locked_visual_style": style_desc,
            "locked_stage_lighting": stage_desc,
            "locked_characters": [
                {"name": c.get("name"), "tag": c.get("tag"), "locked_wardrobe": c.get("clothing") or lead_wardrobe}
                for c in matched_chars
            ],
            "previous_scene_context": (
                {
                    "index": prev_slide.get("index"),
                    "subtitle": prev_slide.get("subtitle") or "",
                    "prompt": (prev_slide.get("prompt") or "")[:280],
                }
                if prev_slide
                else None
            ),
            "current_old_prompt": (cur_slide.get("prompt") or "")[:360],
            "current_old_video_prompt": (cur_slide.get("video_prompt") or "")[:360],
            "previous_muse_error_to_avoid": prev_err[:280],
            "next_scene_context": (
                {
                    "index": next_slide.get("index"),
                    "subtitle": next_slide.get("subtitle") or "",
                    "prompt": (next_slide.get("prompt") or "")[:280],
                }
                if next_slide
                else None
            ),
            "user_custom_request": clean_user_inst,
        }

        new_prompt = ""
        new_vprompt = ""
        note_vi = ""

        gem_keys, gem_model = _collect_available_gemini_keys()
        if gem_keys:
            mdl = (gem_model or "gemini-2.5-flash").replace("models/", "")
            if "1.5" in mdl:
                mdl = "gemini-2.5-flash"
            user_parts: List[Dict[str, Any]] = []
            if not force_scenery_only and matched_chars:
                for mc in matched_chars[:2]:
                    if not mc.get("ref"):
                        continue
                    ref_fp = database.REFS_DIR / str(mc["ref"])
                    if ref_fp.is_file():
                        try:
                            with _PILImage.open(ref_fp) as im_r:
                                im_rgb = im_r.convert("RGB")
                                im_rgb.thumbnail((448, 448))
                                buf = _io.BytesIO()
                                im_rgb.save(buf, format="JPEG", quality=82)
                                user_parts.append({"text": f"[Portrait of {mc.get('name')} ({mc.get('tag')})]"})
                                user_parts.append({
                                    "inline_data": {
                                        "mime_type": "image/jpeg",
                                        "data": base64.b64encode(buf.getvalue()).decode("ascii"),
                                    }
                                })
                        except Exception:
                            pass
            user_parts.append({"text": json.dumps(ctx_payload, ensure_ascii=False)})
            gen_cfg: Dict[str, Any] = {
                "temperature": 0.45,
                "maxOutputTokens": 2048,
                "responseMimeType": "application/json",
            }
            if "2.5" in mdl or "thinking" in mdl:
                gen_cfg["thinkingConfig"] = {"thinkingBudget": 256}
            req_body = json.dumps({
                "systemInstruction": {"parts": [{"text": sys_rewrite}]},
                "contents": [{"role": "user", "parts": user_parts}],
                "generationConfig": gen_cfg,
            }, ensure_ascii=False).encode("utf-8")
            for gk in gem_keys:
                try:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(mdl)}:generateContent?key={urllib.parse.quote(gk)}"
                    req = urllib.request.Request(url, data=req_body, headers={"Content-Type": "application/json"}, method="POST")
                    with urllib.request.urlopen(req, timeout=45) as resp:
                        raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
                    parts_out = (((raw.get("candidates") or [{}])[0].get("content") or {}).get("parts")) or []
                    txt_out = "\n".join(
                        p.get("text", "")
                        for p in parts_out
                        if isinstance(p, dict) and not p.get("thought") and p.get("text")
                    ).strip()
                    parsed = ai_service._extract_json(txt_out)
                    if isinstance(parsed, dict) and parsed.get("prompt"):
                        new_prompt = str(parsed.get("prompt") or "").strip()
                        new_vprompt = str(parsed.get("video_prompt") or "").strip()
                        note_vi = str(parsed.get("continuity_note_vi") or "").strip()
                        break
                except Exception:
                    continue

        if not new_prompt:
            try:
                llm_txt = hhd_pro_upgrades.call_ai_any(
                    sys_rewrite, json.dumps(ctx_payload, ensure_ascii=False), json_mode=True
                )
                parsed = ai_service._extract_json(llm_txt)
                if isinstance(parsed, dict) and parsed.get("prompt"):
                    new_prompt = str(parsed.get("prompt") or "").strip()
                    new_vprompt = str(parsed.get("video_prompt") or "").strip()
                    note_vi = str(parsed.get("continuity_note_vi") or "").strip()
            except Exception:
                pass

        # Dự phòng thông minh 100% Offline nếu đứt mạng / hết hạn Key AI
        if not new_prompt:
            st_env = stage_desc or style_desc
            if force_scenery_only or not matched_chars:
                new_prompt = (
                    f"Wide cinematic atmospheric establishing shot of {st_env}, glowing floating lanterns, volumetric light beams, "
                    f"floating petals and bokeh depth, seamless visual continuity with neighboring scenes, {style_desc}. No people visible, no text."
                )
                new_vprompt = (
                    f"Smooth {c_dur}s crane and orbital camera glide across the illuminated stage environment: "
                    f"0–3s wide sweeping perspective of {st_env}; 3–7s rhythmic lighting rays and drifting atmospheric particles; "
                    f"7–{c_dur}s gentle settle into a luminous cinematic frame, zero text."
                )
                note_vi = "Đã chuyển sang đại cảnh sân khấu & ánh sáng đồng nhất (không vướng bộ lọc cận mặt của Muse)."
            else:
                act_clause = (
                    f'singing passionately with natural expressive phrasing and graceful stage presence matching "{eff_sub[:120]}"'
                    if (s_muse and eff_sub)
                    else "standing gracefully in a poised three-quarter medium shot with soulful eyes and lips gently relaxed"
                )
                new_prompt = (
                    f"Cinematic medium-wide three-quarter shot of {lead_name} wearing {lead_wardrobe}, {act_clause}, "
                    f"surrounded by {st_env}, warm rim lighting and rich optical bokeh, {style_desc}. No text, no watermarks."
                )
                new_vprompt = (
                    f"Smooth {c_dur}s orbital tracking shot in medium-wide framing: "
                    f"0–3s camera glides smoothly around {lead_name} in {lead_wardrobe} amidst {st_env}; "
                    f"3–7s {act_clause} as warm stage lights and atmospheric particles drift naturally; "
                    f"7–{c_dur}s gentle dolly settle maintaining consistent character and lighting continuity, no text."
                )
                note_vi = "Đã đổi sang góc máy trung cảnh 3/4 mượt mà, khóa nguyên trang phục & ánh sáng sân khấu và gỡ bỏ cụm từ gây từ chối trên Muse."

        new_prompt = _sanitize_muse_english_prompt(new_prompt, singer_muse_mode=s_muse)
        new_vprompt = _sanitize_muse_english_prompt(new_vprompt, singer_muse_mode=s_muse)
        if not new_vprompt:
            new_vprompt = _build_default_motion_prompt(new_prompt, eff_sub, clip_dur=c_dur, scene_idx=slide_idx)

        final_tags = [str(c.get("tag") or "").upper() for c in matched_chars if c.get("tag")]
        _, valid_ms_ref = _collect_char_refs_with_master(matched_chars, proj, limit=8)
        full_img_p = _compose_full_image_prompt(
            new_prompt,
            ratio_val,
            style_tpl,
            matched_chars,
            subtitle=eff_sub,
            singer_muse_mode=s_muse,
            stage_lighting_preset=s_preset,
            master_stage_ref=valid_ms_ref,
            is_duet_project=is_duet_proj,
        )
        full_vid_p = _compose_full_video_prompt(
            raw_video_prompt=new_vprompt,
            raw_image_prompt=new_prompt,
            ratio=ratio_val,
            clip_dur=c_dur,
            style_tpl=style_tpl,
            chars=matched_chars,
            scene_idx=slide_idx,
            use_i2v_first_frame=(str(cur_slide.get("video_mode") or "") == "i2v"),
            chain_continuity=(str(cur_slide.get("video_mode") or "") == "chain" and slide_idx > 1),
            subtitle=eff_sub,
            singer_muse_mode=s_muse,
            stage_lighting_preset=s_preset,
            key_reason=str(cur_slide.get("key_reason") or ""),
            master_stage_ref=valid_ms_ref,
            is_duet_project=is_duet_proj,
        )
        return {
            "subtitle": eff_sub,
            "prompt": new_prompt,
            "video_prompt": new_vprompt,
            "char_tags": final_tags,
            "full_prompt": full_img_p,
            "full_video_prompt": full_vid_p,
            "locked_wardrobe": lead_wardrobe,
            "singer_name": lead_name if lead_c else "",
            "singer_tag": lead_tag if lead_c else "",
            "continuity_note_vi": note_vi or "Đã viết lại Prompt giữ nguyên 100% nhân vật, trang phục, ánh sáng & mạch cảnh liền kề.",
        }

    def _trigger_single_slide_regeneration(vs_id: str, slide_idx: int, regen_mode: str = "t2v") -> Dict[str, Any]:
        mode_clean = str(regen_mode or "t2v").strip().lower()
        if mode_clean == "image":
            _mutate_slide(vs_id, slide_idx, {
                "media_type": "image",
                "error": "",
                "image_status": "pending",
            })
            enq = enqueue_slide_images(vs_id, target_indices=[slide_idx])
            return {"kind": "image", "enqueued": enq, "waiting_image": 0}

        use_chain = (mode_clean == "chain" and slide_idx > 1)
        use_i2v = (mode_clean == "i2v")
        _mutate_slide(vs_id, slide_idx, {
            "media_type": "video",
            "video_error": "",
            "error": "",
        })
        res = enqueue_slide_videos(
            vs_id=vs_id,
            target_indices=[slide_idx],
            use_i2v=use_i2v,
            chain_frames=use_chain,
            force_regenerate=True,
        )
        return {"kind": "video", **res}

    @app.patch("/api/hhd/voice-slide/{vs_id}/slides/{slide_idx}")
    async def api_vs_update_slide(vs_id: str, slide_idx: int, request: Request):
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body = await request.json()
        s_muse = bool(proj.get("singer_muse_mode", False))
        s_preset = str(proj.get("stage_lighting_preset") or "")
        style_tpl, raw_chars = _load_style_and_chars(proj.get("template_id") or "", proj.get("selected_char_ids") or [])
        chars = _enrich_chars_with_auto_mv_wardrobe(
            raw_chars,
            singer_muse_mode=s_muse,
            style_tpl=style_tpl,
            stage_lighting_preset=s_preset,
            song_hint=str(proj.get("story_hint") or proj.get("title") or ""),
            locked_wardrobe=str(proj.get("auto_singer_wardrobe") or ""),
        )
        cur_slide = next((s for s in (proj.get("slides") or []) if int(s.get("index") or 0) == slide_idx), {}) or {}
        patch: Dict[str, Any] = {}
        if "subtitle" in body:
            patch["subtitle"] = str(body["subtitle"] or "").strip()
        if "media_type" in body and str(body["media_type"]).lower() in ("image", "video"):
            patch["media_type"] = str(body["media_type"]).lower()
        if "char_tags" in body and isinstance(body["char_tags"], list):
            patch["char_tags"] = [str(x).strip().upper() for x in body["char_tags"] if str(x).strip()]

        raw_p = _sanitize_muse_english_prompt(
            str(body.get("prompt") if "prompt" in body else cur_slide.get("prompt") or "").strip(),
            singer_muse_mode=s_muse,
        )
        raw_vp = _sanitize_muse_english_prompt(
            str(body.get("video_prompt") if "video_prompt" in body else cur_slide.get("video_prompt") or "").strip(),
            singer_muse_mode=s_muse,
        )
        if "prompt" in body and "video_prompt" not in body:
            # Nếu người dùng sửa Prompt gốc mà chưa gõ riêng video_prompt mới -> tự làm mới gợi ý chuyển động theo prompt mới!
            c_dur = int(cur_slide.get("video_clip_dur") or proj.get("video_clip_dur") or 10)
            raw_vp = _build_default_motion_prompt(raw_p, str(patch.get("subtitle") or cur_slide.get("subtitle") or ""), clip_dur=c_dur, scene_idx=slide_idx)
            patch["video_prompt"] = raw_vp
        elif "video_prompt" in body:
            patch["video_prompt"] = raw_vp

        if "prompt" in body or "video_prompt" in body or "char_tags" in body or "subtitle" in body:
            patch["prompt"] = raw_p
            merged_sl = dict(cur_slide)
            merged_sl.update(patch)
            sl_chars = _match_chars_for_slides([merged_sl], chars)
            _, valid_ms_ref = _collect_char_refs_with_master(sl_chars, proj, limit=8)
            is_duet_u = bool(s_muse and len(chars) >= 2)
            ratio_val = proj.get("ratio") or "9:16"
            sub_now = str(merged_sl.get("subtitle") or "")
            patch["full_prompt"] = _compose_full_image_prompt(
                raw_p,
                ratio_val,
                style_tpl,
                sl_chars,
                subtitle=sub_now,
                singer_muse_mode=s_muse,
                stage_lighting_preset=s_preset,
                master_stage_ref=valid_ms_ref,
                is_duet_project=is_duet_u,
            )
            c_dur = int(merged_sl.get("video_clip_dur") or proj.get("video_clip_dur") or 10)
            use_i2v_f = str(merged_sl.get("video_mode") or "") == "i2v"
            patch["full_video_prompt"] = _compose_full_video_prompt(
                raw_video_prompt=raw_vp,
                raw_image_prompt=raw_p,
                ratio=ratio_val,
                clip_dur=c_dur,
                style_tpl=style_tpl,
                chars=sl_chars,
                scene_idx=slide_idx,
                use_i2v_first_frame=use_i2v_f,
                chain_continuity=(str(merged_sl.get("video_mode") or "") == "chain" and slide_idx > 1),
                subtitle=sub_now,
                singer_muse_mode=s_muse,
                stage_lighting_preset=s_preset,
                key_reason=str(merged_sl.get("key_reason") or ""),
                master_stage_ref=valid_ms_ref,
                is_duet_project=is_duet_u,
            )
        updated = _mutate_slide(vs_id, slide_idx, patch)
        if body.get("auto_regenerate"):
            regen_info = _trigger_single_slide_regeneration(vs_id, slide_idx, str(body.get("regen_mode") or "t2v"))
            return {"ok": True, "regenerated": regen_info, "project": _get_project(vs_id)}
        return {"ok": True, "project": updated}

    @app.post("/api/hhd/voice-slide/{vs_id}/slides/{slide_idx}/rewrite-consistent")
    async def api_vs_rewrite_slide_consistent(vs_id: str, slide_idx: int, request: Request):
        """AI viết lại Prompt đồng nhất cho 1 cảnh (tùy chọn xem trước hoặc tự động Lưu & Quay lại ngay trên Muse)."""
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body: Dict[str, Any] = {}
        try:
            body = await request.json()
        except Exception:
            pass

        user_inst = str(body.get("user_instruction") or "").strip()
        sub_ovr = body.get("subtitle") if "subtitle" in body else None
        tags_ovr = body.get("char_tags") if isinstance(body.get("char_tags"), list) else None
        scenery_only = bool(body.get("force_scenery_only", False))
        save_changes = bool(body.get("save_changes", True))
        auto_regen = bool(body.get("auto_regenerate", False))
        regen_mode = str(body.get("regen_mode") or "t2v").strip().lower()

        rewritten = await asyncio.to_thread(
            _rewrite_slide_consistent_payload,
            proj,
            slide_idx,
            user_inst,
            sub_ovr,
            tags_ovr,
            scenery_only,
        )

        if save_changes or auto_regen:
            _mutate_slide(vs_id, slide_idx, {
                "subtitle": rewritten["subtitle"],
                "prompt": rewritten["prompt"],
                "video_prompt": rewritten["video_prompt"],
                "char_tags": rewritten["char_tags"],
                "full_prompt": rewritten["full_prompt"],
                "full_video_prompt": rewritten["full_video_prompt"],
            })

        regen_info = None
        if auto_regen:
            regen_info = _trigger_single_slide_regeneration(vs_id, slide_idx, regen_mode)

        return {
            "ok": True,
            "rewritten": rewritten,
            "regenerated": regen_info,
            "project": _get_project(vs_id),
        }

    @app.post("/api/hhd/voice-slide/{vs_id}/generate-master-look")
    async def api_vs_generate_master_look(vs_id: str, request: Request):
        """Tạo (hoặc vẽ lại) 'Ảnh Mẫu Ca Sĩ Mặc Đồ Sân Khấu Chuẩn' trên Muse Image cho bất kỳ dự án MV nào."""
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body: Dict[str, Any] = {}
        try:
            body = await request.json()
        except Exception:
            pass
        custom_wardrobe = str(body.get("custom_wardrobe") or "").strip()
        if custom_wardrobe:
            _update_project(vs_id, {"auto_singer_wardrobe": custom_wardrobe})
            cids = set(proj.get("selected_char_ids") or [])
            if cids:
                bank = _read_char_bank()
                for c in bank:
                    if c.get("id") in cids:
                        c["clothing"] = custom_wardrobe[:240]
                _write_char_bank(bank)
        auto_cont = bool(body.get("auto_continue", False))
        tid = enqueue_master_stage_look(vs_id, auto_continue_media=auto_cont)
        if not tid:
            raise HTTPException(status_code=400, detail="Dự án chưa gắn Ảnh Chân Dung Ca Sĩ gốc để tạo mẫu đồ sân khấu!")
        return {"ok": True, "task_id": tid, "project": _get_project(vs_id)}

    @app.post("/api/hhd/voice-slide/{vs_id}/retry-failed-consistent")
    async def api_vs_retry_failed_consistent(vs_id: str, request: Request):
        """1-Click: AI tự viết lại đồng nhất toàn bộ các cảnh bị lỗi/thiếu trong MV để khử lỗi Muse rồi đẩy quay bù hàng loạt!"""
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body: Dict[str, Any] = {}
        try:
            body = await request.json()
        except Exception:
            pass

        rewrite_prompts = bool(body.get("rewrite_prompts", True))
        user_inst = str(body.get("user_instruction") or "").strip()
        regen_mode = str(body.get("regen_mode") or "").strip().lower()

        _cleanup_stale_tasks_for_project(vs_id)
        proj = _get_project(vs_id) or proj
        slides = proj.get("slides") or []

        failed_vid_indices: List[int] = []
        failed_img_indices: List[int] = []
        for sl in slides:
            idx = int(sl.get("index") or 0)
            mtype = str(sl.get("media_type") or "image").lower()
            if mtype == "video":
                has_v = bool(sl.get("video_path") and os.path.isfile(str(sl.get("video_path"))) and os.path.getsize(str(sl.get("video_path"))) >= 4096)
                if not has_v and sl.get("video_status") not in _ACTIVE_IMAGE_STATUSES:
                    failed_vid_indices.append(idx)
            else:
                has_i = bool(sl.get("image_path") and os.path.isfile(str(sl.get("image_path"))))
                if not has_i and sl.get("image_status") not in _ACTIVE_IMAGE_STATUSES:
                    failed_img_indices.append(idx)

        target_all = sorted(set(failed_vid_indices + failed_img_indices))
        if not target_all:
            resumed = _try_kickstart_existing_queued_tasks(vs_id)
            if resumed:
                return {"ok": True, "rewritten_count": 0, **resumed, "project": _get_project(vs_id)}
            raise HTTPException(status_code=400, detail="Không còn phân cảnh nào bị lỗi hoặc thiếu trong dự án này!")

        rewritten_cnt = 0
        if rewrite_prompts:
            # Chạy viết lại song song tối đa 4 luồng để xử lý 10-18 cảnh lỗi chỉ trong vài giây!
            def _rw_one(s_idx: int) -> Tuple[int, Optional[Dict[str, Any]]]:
                try:
                    p_snap = _get_project(vs_id) or proj
                    return s_idx, _rewrite_slide_consistent_payload(p_snap, s_idx, user_inst)
                except Exception:
                    return s_idx, None

            def _rw_batch_sync() -> int:
                cnt_ok = 0
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for s_idx, rw in pool.map(_rw_one, target_all):
                        if rw:
                            _mutate_slide(vs_id, s_idx, {
                                "subtitle": rw["subtitle"],
                                "prompt": rw["prompt"],
                                "video_prompt": rw["video_prompt"],
                                "char_tags": rw["char_tags"],
                                "full_prompt": rw["full_prompt"],
                                "full_video_prompt": rw["full_video_prompt"],
                                "video_error": "",
                                "error": "",
                            })
                            cnt_ok += 1
                return cnt_ok

            rewritten_cnt = await asyncio.to_thread(_rw_batch_sync)

        _update_project(vs_id, {"auto_render_on_images_done": True})
        ensure_ms = bool(body.get("ensure_master_look", False))
        cur_p = _get_project(vs_id) or proj
        if (
            ensure_ms
            and failed_vid_indices
            and not cur_p.get("master_stage_ref")
            and (cur_p.get("selected_char_ids") or [])
        ):
            act_code = "retry_i2v" if regen_mode == "i2v" else "retry_t2v"
            ms_tid = enqueue_master_stage_look(
                vs_id,
                auto_continue_media=True,
                next_action=act_code,
                target_indices=failed_vid_indices,
            )
            if ms_tid:
                return {
                    "ok": True,
                    "generating_master_look_first": True,
                    "target_indices": target_all,
                    "rewritten_count": rewritten_cnt,
                    "video_enqueued": 0,
                    "waiting_image": len(failed_vid_indices),
                    "image_enqueued": 1,
                    "project": _get_project(vs_id),
                }

        enq_vid = {"video_enqueued": 0, "waiting_image": 0}
        enq_img = 0
        if failed_vid_indices:
            enq_vid = enqueue_slide_videos(
                vs_id=vs_id,
                target_indices=failed_vid_indices,
                use_i2v=(regen_mode == "i2v") if regen_mode else None,
                chain_frames=(regen_mode == "chain") if regen_mode else None,
                force_regenerate=True,
            )
        if failed_img_indices:
            enq_img = enqueue_slide_images(vs_id=vs_id, target_indices=failed_img_indices)

        return {
            "ok": True,
            "target_indices": target_all,
            "rewritten_count": rewritten_cnt,
            "video_enqueued": enq_vid["video_enqueued"],
            "waiting_image": enq_vid["waiting_image"],
            "image_enqueued": enq_img,
            "project": _get_project(vs_id),
        }

    @app.post("/api/hhd/voice-slide/{vs_id}/sync-cast")
    async def api_vs_sync_cast(vs_id: str, request: Request):
        """Gắn hoặc cập nhật dàn nhân vật tham chiếu cho một dự án đã phân tích xong."""
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body = await request.json()
        char_ids = [str(x) for x in (body.get("selected_char_ids") or []) if str(x).strip()]
        style_tpl, chars = _load_style_and_chars(proj.get("template_id") or "", char_ids)
        ratio = proj.get("ratio") or "9:16"
        slides = proj.get("slides") or []
        for sl in slides:
            idx = int(sl.get("index") or 1)
            sl_probe = dict(sl)
            if not sl_probe.get("char_tags"):
                sl_probe["char_tags"] = None
            matched_c = _match_chars_for_slides([sl_probe], chars)
            sl["char_tags"] = [c["tag"] for c in matched_c if c.get("tag")]
            sub_sl = str(sl.get("subtitle") or "")
            sl["full_prompt"] = _compose_full_image_prompt(sl.get("prompt") or "", ratio, style_tpl, matched_c, subtitle=sub_sl)
            c_dur = int(sl.get("video_clip_dur") or proj.get("video_clip_dur") or 10)
            sl["full_video_prompt"] = _compose_full_video_prompt(
                raw_video_prompt=sl.get("video_prompt") or "",
                raw_image_prompt=sl.get("prompt") or "",
                ratio=ratio,
                clip_dur=c_dur,
                style_tpl=style_tpl,
                chars=matched_c,
                scene_idx=idx,
                use_i2v_first_frame=(str(sl.get("video_mode") or "") == "i2v"),
                chain_continuity=(str(sl.get("video_mode") or "") == "chain" and idx > 1),
                subtitle=sub_sl,
            )
        updated = _update_project(vs_id, {"selected_char_ids": char_ids, "slides": slides})
        return {"ok": True, "project": updated}

    # --------------------------------------------------------------------------
    # API XƯỞNG NHÂN VẬT VOICE -> SLIDE (PHƯƠNG ÁN 2: UPLOAD SẴN + AI AUTO-CAST)
    # --------------------------------------------------------------------------
    @app.get("/api/hhd/voice-slide/cast/status")
    async def api_vs_cast_status(job_id: str = ""):
        bank = _read_char_bank()
        job = None
        with _autocast_lock:
            if job_id and job_id in _autocast_jobs:
                job = dict(_autocast_jobs[job_id])
        return {"ok": True, "server_ts": round(time.time(), 2), "characters": bank, "job": job}

    @app.post("/api/hhd/voice-slide/cast/import-paths")
    async def api_vs_cast_import_paths(request: Request):
        import hhd_extensions
        from backend import database

        body = await request.json()
        raw_files = body.get("files") or []
        draft_session_id = str(body.get("draft_session_id") or "").strip()
        if not raw_files:
            raise HTTPException(status_code=400, detail="Chưa chọn file ảnh nhân vật nào.")

        database.REFS_DIR.mkdir(parents=True, exist_ok=True)
        bank = _read_char_bank()
        added_ids: List[str] = []
        now_iso = database.now_iso()

        for item in raw_files[:8]:
            fpath = item.get("path") if isinstance(item, dict) else str(item)
            src = hhd_extensions._resolve_allowed_file(str(fpath))
            ext = src.suffix.lower() if src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".png"
            base_name = re.sub(r"[_-]+", " ", src.stem).strip() or "Nhân vật"
            tag = _slug_char_tag(base_name)
            ref_name = f"{tag}_{uuid.uuid4().hex[:6]}{ext}"
            shutil.copy2(src, database.REFS_DIR / ref_name)
            cid = f"char_{uuid.uuid4().hex[:8]}"
            c_obj = {
                "id": cid,
                "name": base_name[:40],
                "tag": tag,
                "ref": ref_name,
                "clothing": "",
                "voice_note": "Voice → Video Upload",
                "draft_session_id": draft_session_id,
                "project_id": "",
                "gen_status": "ready",
                "created_at": now_iso,
            }
            bank.insert(0, c_obj)
            added_ids.append(cid)

        _write_char_bank(bank)
        return {"ok": True, "added_ids": added_ids, "characters": bank}

    @app.post("/api/hhd/voice-slide/cast/upload")
    async def api_vs_cast_upload(files: List[UploadFile] = File(...), draft_session_id: str = ""):
        from backend import database

        database.REFS_DIR.mkdir(parents=True, exist_ok=True)
        bank = _read_char_bank()
        added_ids: List[str] = []
        now_iso = database.now_iso()

        for uf in files[:8]:
            orig_name = os.path.splitext(uf.filename or "Nhan_vat")[0]
            ext = os.path.splitext(uf.filename or "")[1].lower()
            if ext not in (".png", ".jpg", ".jpeg", ".webp"):
                ext = ".png"
            clean_name = re.sub(r"[_-]+", " ", orig_name).strip() or "Nhân vật"
            tag = _slug_char_tag(clean_name)
            ref_name = f"{tag}_{uuid.uuid4().hex[:6]}{ext}"
            dest = database.REFS_DIR / ref_name
            with open(dest, "wb") as f:
                while chunk := await uf.read(1024 * 1024):
                    f.write(chunk)
            cid = f"char_{uuid.uuid4().hex[:8]}"
            c_obj = {
                "id": cid,
                "name": clean_name[:40],
                "tag": tag,
                "ref": ref_name,
                "clothing": "",
                "voice_note": "Voice → Video Upload",
                "draft_session_id": str(draft_session_id or "").strip(),
                "project_id": "",
                "gen_status": "ready",
                "created_at": now_iso,
            }
            bank.insert(0, c_obj)
            added_ids.append(cid)

        _write_char_bank(bank)
        return {"ok": True, "added_ids": added_ids, "characters": bank}

    @app.post("/api/hhd/voice-slide/cast/auto-from-voice")
    async def api_vs_cast_auto_from_voice(request: Request):
        import hhd_extensions

        body = await request.json()
        raw_voice = (body.get("voice_path") or "").strip()
        script_text = (body.get("script_text") or "").strip()
        story_hint = (body.get("story_hint") or "").strip()
        title = (body.get("title") or "").strip()
        template_id = (body.get("template_id") or "").strip()
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"
        draft_session_id = (body.get("draft_session_id") or "").strip()
        raw_max_val = body.get("max_chars")
        max_chars = 0 if (raw_max_val is None or int(raw_max_val or 0) <= 0) else max(1, min(6, int(raw_max_val)))

        resolved_voice = ""
        if raw_voice:
            resolved_voice = str(hhd_extensions._resolve_allowed_file(raw_voice))
        elif not script_text and not story_hint and not title:
            raise HTTPException(
                status_code=400,
                detail="Hãy chọn file Voice (hoặc nhập Tên dự án / Gợi ý / Kịch bản) trước để AI trích xuất nhân vật!",
            )

        cast_id = f"cast_{uuid.uuid4().hex[:8]}"
        now_ts = round(time.time(), 2)
        job_obj = {
            "id": cast_id,
            "status": "extracting",
            "progress_pct": 8.0,
            "started_ts": now_ts,
            "heartbeat_ts": now_ts,
            "char_ids": [],
            "total_count": max_chars,
            "done_count": 0,
            "auto_detected": max_chars <= 0,
            "cast_summary_vi": "",
            "step_label": (
                "🤖 AI đang nghe phân tích toàn bộ Voice để tự đưa ra số lượng nhân vật phù hợp..."
                if max_chars <= 0
                else f"Khởi động AI trích xuất {max_chars} nhân vật chính từ câu chuyện..."
            ),
            "error": "",
        }
        with _autocast_lock:
            _autocast_jobs[cast_id] = job_obj

        threading.Thread(
            target=_run_autocast_from_voice_bg,
            args=(cast_id, resolved_voice, script_text, story_hint, title, template_id, ratio, max_chars, draft_session_id),
            daemon=True,
        ).start()
        return {"ok": True, "job": job_obj}

    @app.patch("/api/hhd/voice-slide/cast/{char_id}")
    async def api_vs_cast_update_char(char_id: str, request: Request):
        body = await request.json()
        bank = _read_char_bank()
        found = False
        for c in bank:
            if c.get("id") == char_id:
                if "name" in body and str(body["name"]).strip():
                    c["name"] = str(body["name"]).strip()[:50]
                    c["tag"] = _slug_char_tag(body.get("tag") or c["name"])
                if "clothing" in body:
                    c["clothing"] = str(body["clothing"] or "").strip()[:240]
                found = True
                break
        if not found:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhân vật.")
        _write_char_bank(bank)
        return {"ok": True, "characters": bank}

    @app.post("/api/hhd/voice-slide/cast/{char_id}/replace-image")
    async def api_vs_cast_replace_char_img(char_id: str, file: UploadFile = File(...)):
        from backend import database

        bank = _read_char_bank()
        target = next((c for c in bank if c.get("id") == char_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhân vật.")
        ext = os.path.splitext(file.filename or "")[1].lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
        database.REFS_DIR.mkdir(parents=True, exist_ok=True)
        tag = _slug_char_tag(target.get("tag") or target.get("name") or "CHAR")
        ref_name = f"{tag}_{uuid.uuid4().hex[:6]}{ext}"
        with open(database.REFS_DIR / ref_name, "wb") as f:
            while chunk := await file.read(1024 * 1024):
                f.write(chunk)
        target["ref"] = ref_name
        target["gen_status"] = "ready"
        target["gen_task_id"] = ""
        _write_char_bank(bank)
        return {"ok": True, "characters": bank}

    @app.post("/api/hhd/voice-slide/cast/{char_id}/regen")
    async def api_vs_cast_regen_char(char_id: str, request: Request):
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        bank = _read_char_bank()
        target = next((c for c in bank if c.get("id") == char_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhân vật.")
        if "name" in body and str(body["name"]).strip():
            target["name"] = str(body["name"]).strip()[:50]
            target["tag"] = _slug_char_tag(target["name"])
        if "clothing" in body:
            target["clothing"] = str(body["clothing"] or "").strip()[:240]

        style_tpl, _ = _load_style_and_chars(str(body.get("template_id") or ""), [])
        style_desc = (
            (style_tpl.get("style_lock_text") or "").strip()
            if style_tpl
            else "Photorealistic cinematic film still, natural skin texture, rich dramatic lighting"
        )
        ratio = str(body.get("ratio") or "9:16")
        _enqueue_portrait_tasks_for_chars([target], style_desc, ratio)
        _write_char_bank(bank)
        return {"ok": True, "characters": bank}

    @app.delete("/api/hhd/voice-slide/cast/{char_id}")
    async def api_vs_cast_delete_char(char_id: str):
        bank = [c for c in _read_char_bank() if c.get("id") != char_id]
        _write_char_bank(bank)
        return {"ok": True, "characters": bank}

    def _cleanup_stale_tasks_for_project(vs_id: str) -> None:
        from backend import database, muse_worker

        proj = _get_project(vs_id)
        if not proj:
            return
        qm = muse_worker.queue_manager
        live_active = set(getattr(qm, "active_tasks", set()) or set())
        slides = proj.get("slides") or []
        all_ref_tids = list({
            str(tid)
            for sl in slides
            for tid in (sl.get("image_task_id"), sl.get("video_task_id"))
            if tid
        })
        db_task_map: Dict[str, Tuple[str, int]] = {}
        if all_ref_tids:
            with database._db_lock:
                conn = database.get_conn()
                try:
                    ph_q = ",".join("?" for _ in all_ref_tids)
                    for r_id, r_st, r_arch in conn.execute(
                        f"SELECT id, status, archived FROM tasks WHERE id IN ({ph_q})",
                        all_ref_tids,
                    ).fetchall():
                        db_task_map[str(r_id)] = (str(r_st or ""), int(r_arch or 0))
                finally:
                    conn.close()

        stale_tids: List[str] = []
        changed_slides = False
        for sl in slides:
            has_img = bool(sl.get("image_path") and os.path.isfile(str(sl.get("image_path"))))
            itid = str(sl.get("image_task_id") or "")
            if not has_img and (sl.get("image_status") in _ACTIVE_IMAGE_STATUSES or itid):
                db_info = db_task_map.get(itid) if itid else None
                db_dead = (db_info is None) or (db_info[1] != 0) or (db_info[0] in ("failed", "cancelled", "needs_review"))
                stuck_non_queued = (sl.get("image_status") in _ACTIVE_IMAGE_STATUSES and sl.get("image_status") != "queued" and itid not in live_active)
                if db_dead or stuck_non_queued:
                    if itid and not db_dead:
                        stale_tids.append(itid)
                    sl["image_status"] = "pending"
                    sl["image_task_id"] = ""
                    changed_slides = True

            has_vid = bool(sl.get("video_path") and os.path.isfile(str(sl.get("video_path"))) and os.path.getsize(str(sl.get("video_path"))) >= 4096)
            vtid = str(sl.get("video_task_id") or "")
            if not has_vid and (sl.get("video_status") in _ACTIVE_IMAGE_STATUSES or vtid):
                db_vinfo = db_task_map.get(vtid) if vtid else None
                db_vdead = (db_vinfo is None) or (db_vinfo[1] != 0) or (db_vinfo[0] in ("failed", "cancelled", "needs_review"))
                stuck_vid_non_queued = (sl.get("video_status") in _ACTIVE_IMAGE_STATUSES and sl.get("video_status") != "queued" and vtid not in live_active)
                if db_vdead or stuck_vid_non_queued:
                    if vtid and not db_vdead:
                        stale_tids.append(vtid)
                    sl["video_status"] = "pending"
                    sl["video_task_id"] = ""
                    changed_slides = True

        if stale_tids:
            with database._db_lock:
                conn = database.get_conn()
                try:
                    ph = ",".join("?" for _ in stale_tids)
                    conn.execute(f"UPDATE tasks SET status = 'cancelled', archived = 1 WHERE id IN ({ph})", stale_tids)
                    conn.commit()
                finally:
                    conn.close()
        if changed_slides:
            _update_project(vs_id, {"slides": slides})

    def _try_kickstart_existing_queued_tasks(vs_id: str) -> Optional[Dict[str, Any]]:
        """Nếu dự án đã có sẵn các lệnh 'queued' trong DB nhưng hàng đợi đang tạm dừng (hoặc lệch scope) -> tự động bật chạy ngay!"""
        proj = _get_project(vs_id)
        if not proj:
            return None
        slides = proj.get("slides") or []
        q_imgs = sum(
            1
            for s in slides
            if not (s.get("image_path") and os.path.isfile(str(s.get("image_path"))))
            and s.get("image_task_id")
            and s.get("image_status") in _ACTIVE_IMAGE_STATUSES
        )
        q_vids = sum(
            1
            for s in slides
            if str(s.get("media_type") or "image").lower() == "video"
            and not (s.get("video_path") and os.path.isfile(str(s.get("video_path"))) and os.path.getsize(str(s.get("video_path"))) >= 4096)
            and (s.get("video_task_id") or s.get("video_status") == "waiting_image")
            and (s.get("video_status") in _ACTIVE_IMAGE_STATUSES or s.get("video_status") == "waiting_image")
        )
        if q_imgs == 0 and q_vids == 0:
            return None

        total_en, live_cnt = _count_live_muse_accounts()
        if total_en == 0:
            raise HTTPException(
                status_code=400,
                detail="Chưa có tài khoản Muse nào được Bật! Hãy vào tab '♙ Tài khoản' bật ít nhất 1 nick Muse đã đăng nhập.",
            )
        if live_cnt == 0:
            raise HTTPException(
                status_code=400,
                detail="Các tài khoản Muse đang bật đều báo hết hạn đăng nhập (expired)! Hãy sang tab '♙ Tài khoản' nạp Cookie mới hoặc Đăng nhập lại trước.",
            )

        target_scope = "image" if q_imgs > 0 else "video"
        _auto_scope_switch_memory.pop(vs_id, None)
        _ensure_muse_queue_scope(target_scope)
        now_ts = round(time.time(), 2)
        upd: Dict[str, Any] = {
            "status": "generating_images" if target_scope == "image" else "generating_videos",
            "heartbeat_ts": now_ts,
            "queue_running": True,
            "step_label": f"Bước 2/3: Đã kích hoạt chạy tiếp hàng đợi ({q_imgs} cảnh Ảnh + {q_vids} cảnh Video) trên {live_cnt} nick đang sống...",
        }
        if proj.get("queue_running") is False:
            upd["started_ts"] = now_ts
        _update_project(vs_id, upd)
        return {
            "resumed": True,
            "scope": target_scope,
            "queued_images": q_imgs,
            "queued_videos": q_vids,
            "live_accounts": live_cnt,
        }

    @app.post("/api/hhd/voice-slide/{vs_id}/generate-images")
    async def api_vs_generate_images(vs_id: str, request: Request):
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        indices = body.get("slide_indices")
        gen_mode_req = body.get("gen_mode")
        if "auto_render" in body:
            _update_project(vs_id, {"auto_render_on_images_done": bool(body["auto_render"])})

        if not isinstance(indices, list):
            _cleanup_stale_tasks_for_project(vs_id)

        cnt = enqueue_slide_images(
            vs_id,
            target_indices=indices if isinstance(indices, list) else None,
            gen_mode_override=str(gen_mode_req) if gen_mode_req else None,
        )
        if cnt == 0:
            resumed = _try_kickstart_existing_queued_tasks(vs_id)
            if resumed:
                return {"ok": True, "enqueued": 0, **resumed, "project": _get_project(vs_id)}
            raise HTTPException(status_code=400, detail="Tất cả các cảnh được chọn đều đã có ảnh hoàn tất!")
        return {"ok": True, "enqueued": cnt, "project": _get_project(vs_id)}

    @app.post("/api/hhd/voice-slide/{vs_id}/generate-videos")
    async def api_vs_generate_videos(vs_id: str, request: Request):
        """
        Quay Video trên Muse cho 1 cảnh lẻ (nút I2V / T2V từng cảnh) hoặc hàng loạt cảnh Video:
          - use_i2v = True -> lấy ảnh của cảnh đó làm First-Frame (nếu chưa có ảnh sẽ tự vẽ ảnh trước rồi quay I2V!)
          - use_i2v = False -> quay thẳng Video từ nhân vật mẫu & prompt chuyển động
        """
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass

        indices = body.get("slide_indices")
        use_i2v = body.get("use_i2v")
        clip_dur = body.get("clip_dur")
        chain_frames = body.get("chain_frames")
        force_regen = bool(body.get("force", isinstance(indices, list) and len(indices) == 1))
        if "auto_render" in body:
            _update_project(vs_id, {"auto_render_on_images_done": bool(body["auto_render"])})

        if not isinstance(indices, list):
            _cleanup_stale_tasks_for_project(vs_id)
            # Nếu bấm "Biến toàn bộ cảnh đã có ảnh thành Video I2V" (all_ready_images=True)
            if body.get("all_ready_images"):
                cur_slides = (_get_project(vs_id) or {}).get("slides") or []
                indices = [
                    int(s["index"])
                    for s in cur_slides
                    if s.get("image_path")
                    and os.path.isfile(str(s.get("image_path")))
                    and not (s.get("video_path") and os.path.isfile(str(s.get("video_path"))))
                ]

        res = enqueue_slide_videos(
            vs_id=vs_id,
            target_indices=indices if isinstance(indices, list) else None,
            use_i2v=bool(use_i2v) if use_i2v is not None else None,
            clip_dur_override=int(clip_dur) if clip_dur is not None else None,
            chain_frames=bool(chain_frames) if chain_frames is not None else None,
            force_regenerate=force_regen,
        )
        total_scheduled = res["video_enqueued"] + res["waiting_image"]
        if total_scheduled == 0:
            resumed = _try_kickstart_existing_queued_tasks(vs_id)
            if resumed:
                return {"ok": True, **res, **resumed, "project": _get_project(vs_id)}
            raise HTTPException(status_code=400, detail="Các phân cảnh được chọn đều đã có Video hoàn tất!")
        return {"ok": True, **res, "project": _get_project(vs_id)}

    @app.post("/api/hhd/voice-slide/{vs_id}/run-auto-media")
    async def api_vs_run_auto_media(vs_id: str, request: Request):
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        if "auto_render" in body:
            _update_project(vs_id, {"auto_render_on_images_done": bool(body["auto_render"])})
        _cleanup_stale_tasks_for_project(vs_id)
        res = enqueue_project_media_auto(vs_id)
        if (res["images"] + res["videos"] + res["waiting_image"]) == 0:
            resumed = _try_kickstart_existing_queued_tasks(vs_id)
            if resumed:
                return {"ok": True, **res, **resumed, "project": _get_project(vs_id)}
            raise HTTPException(status_code=400, detail="Tất cả các phân cảnh Ảnh & Video của dự án này đều đã hoàn tất 100%!")
        return {"ok": True, **res, "project": _get_project(vs_id)}

    @app.post("/api/hhd/voice-slide/{vs_id}/slides/{slide_idx}/upload-image")
    async def api_vs_replace_slide_media(vs_id: str, slide_idx: int, file: UploadFile = File(...)):
        """Hỗ trợ thay thế từng cảnh bằng cả Ảnh (.png/.jpg/.webp) HOẶC Video (.mp4/.mov/.webm) từ máy tính!"""
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        ext = os.path.splitext(file.filename or "")[1].lower()
        is_vid = ext in (".mp4", ".mov", ".webm", ".mkv", ".m4v")
        if is_vid:
            videos_dir = Path(proj["project_dir"]) / "videos"
            videos_dir.mkdir(parents=True, exist_ok=True)
            dest = videos_dir / f"custom_video_{slide_idx:03d}_{uuid.uuid4().hex[:6]}{ext}"
            with open(dest, "wb") as f:
                while chunk := await file.read(1024 * 1024):
                    f.write(chunk)
            updated = _mutate_slide(vs_id, slide_idx, {
                "media_type": "video",
                "video_path": str(dest),
                "video_status": "done",
                "video_task_id": "",
                "video_error": "",
            })
            return {"ok": True, "kind": "video", "project": updated}

        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
        slides_dir = Path(proj["project_dir"]) / "slides"
        slides_dir.mkdir(parents=True, exist_ok=True)
        dest = slides_dir / f"custom_slide_{slide_idx:03d}_{uuid.uuid4().hex[:6]}{ext}"
        with open(dest, "wb") as f:
            while chunk := await file.read(1024 * 1024):
                f.write(chunk)
        updated = _mutate_slide(vs_id, slide_idx, {
            "image_path": str(dest),
            "image_status": "done",
            "image_task_id": "",
            "error": "",
        })
        return {"ok": True, "kind": "image", "project": updated}

    @app.post("/api/hhd/voice-slide/{vs_id}/render")
    async def api_vs_render_now(vs_id: str, request: Request):
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        opts = {}
        try:
            opts = await request.json()
        except Exception:
            pass
        try:
            out_mp4 = await asyncio.to_thread(render_voice_slide_movie, vs_id, opts)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"ok": True, "final_video": out_mp4, "project": _get_project(vs_id)}

    @app.post("/api/hhd/voice-slide/cast/delete-selected")
    async def api_vs_cast_delete_selected(request: Request):
        body = await request.json()
        raw_ids = body.get("ids") or []
        id_set = {str(x).strip() for x in raw_ids if str(x).strip()}
        if not id_set:
            raise HTTPException(status_code=400, detail="Chưa chọn ảnh nhân vật nào để xóa.")
        bank = _read_char_bank()
        kept = [c for c in bank if str(c.get("id") or "") not in id_set]
        _write_char_bank(kept)
        return {"ok": True, "deleted": len(bank) - len(kept), "characters": kept}

    @app.post("/api/hhd/voice-slide/{vs_id}/clear-selected-media")
    async def api_vs_clear_selected_media(vs_id: str, request: Request):
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body = await request.json()
        raw_idxs = body.get("slide_indices") or []
        idx_set = {int(x) for x in raw_idxs if str(x).strip().isdigit()}
        if not idx_set:
            raise HTTPException(status_code=400, detail="Chưa tích chọn cảnh nào để xóa ảnh/video.")

        slides = proj.get("slides") or []
        removed_files = 0
        cleared_scenes = 0
        for sl in slides:
            if int(sl.get("index") or 0) in idx_set:
                for key_p in ("image_path", "video_path"):
                    fp = str(sl.get(key_p) or "")
                    if fp and os.path.isfile(fp):
                        try:
                            os.remove(fp)
                            removed_files += 1
                        except Exception:
                            pass
                sl["image_path"] = ""
                sl["status"] = "pending"
                sl["image_status"] = "pending"
                sl["image_task_id"] = ""
                sl["video_path"] = ""
                sl["video_status"] = "pending"
                sl["video_task_id"] = ""
                sl["chain_from_idx"] = 0
                sl["error"] = ""
                sl["video_error"] = ""
                cleared_scenes += 1

        proj_tmp = dict(proj)
        proj_tmp["slides"] = slides
        _recompute_project_media_counts(proj_tmp)
        updated = _update_project(vs_id, {
            "slides": slides,
            "done_slides": proj_tmp["done_slides"],
            "done_images": proj_tmp["done_images"],
            "done_videos": proj_tmp["done_videos"],
            "status": "ready_to_render" if proj_tmp["done_slides"] > 0 else "storyboard_ready",
            "step_label": f"Đã xóa ảnh/video của {cleared_scenes} cảnh đã chọn ({proj_tmp['done_slides']}/{len(slides)} cảnh còn lại).",
        })
        return {
            "ok": True,
            "cleared": cleared_scenes,
            "cleared_scenes": cleared_scenes,
            "deleted_files": removed_files,
            "removed_files": removed_files,
            "project": updated,
        }

    @app.get("/api/hhd/voice-slide/subtitle-defaults")
    async def api_vs_get_subtitle_defaults():
        return {
            "ok": True,
            "defaults": _read_saved_subtitle_defaults(),
            "presets": SUBTITLE_PRESETS,
        }

    @app.post("/api/hhd/voice-slide/subtitle-defaults")
    async def api_vs_save_subtitle_defaults(request: Request):
        body = await request.json()
        raw_st = body.get("subtitle_style") if isinstance(body.get("subtitle_style"), dict) else body
        saved = _write_saved_subtitle_defaults(raw_st if isinstance(raw_st, dict) else {})
        return {"ok": True, "defaults": saved}

    @app.patch("/api/hhd/voice-slide/{vs_id}/subtitle-style")
    async def api_vs_update_subtitle_style(vs_id: str, request: Request):
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        body = await request.json()
        raw_st = body.get("subtitle_style") if isinstance(body.get("subtitle_style"), dict) else body
        merged = _normalize_subtitle_style(
            raw_st if isinstance(raw_st, dict) else {},
            base_style=proj.get("subtitle_style") or _read_saved_subtitle_defaults(),
        )
        patch_data: Dict[str, Any] = {"subtitle_style": merged}
        if "burn_subtitles" in body:
            patch_data["burn_subtitles"] = bool(body["burn_subtitles"])
        if body.get("save_as_default"):
            _write_saved_subtitle_defaults(merged)
        updated = _update_project(vs_id, patch_data)
        return {"ok": True, "subtitle_style": merged, "project": updated}

    @app.get("/api/hhd/voice-slide/{vs_id}/export-subtitles")
    async def api_vs_export_subtitles(vs_id: str, fmt: str = "srt"):
        from fastapi.responses import FileResponse

        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        slides = proj.get("slides") or []
        if not slides:
            raise HTTPException(status_code=400, detail="Dự án chưa có danh sách phân cảnh / phụ đề để xuất.")
        fmt_clean = "ass" if str(fmt or "").strip().lower() == "ass" else "srt"
        proj_dir = Path(proj.get("project_dir") or _VS_OUT_ROOT)
        proj_dir.mkdir(parents=True, exist_ok=True)
        safe_title = _safe_filename(proj.get("title") or "PhuDe_HHD_K94")
        out_path = proj_dir / f"{safe_title}.{fmt_clean}"
        sub_style = _normalize_subtitle_style(proj.get("subtitle_style"), base_style=_read_saved_subtitle_defaults())

        if fmt_clean == "ass":
            _, proj_chars = _load_style_and_chars(proj.get("template_id") or "", proj.get("selected_char_ids") or [])
            proj_char_tags = [str(c.get("tag") or "") for c in proj_chars]
            ok = _write_ass_subtitles(
                slides,
                out_path,
                proj.get("ratio") or "9:16",
                subtitle_style=sub_style,
                project_title=str(proj.get("title") or ""),
                total_duration=float(proj.get("voice_duration") or 0.0),
                proj_char_tags=proj_char_tags,
            )
        else:
            ok = _write_srt_subtitles(slides, out_path, subtitle_style=sub_style)

        if not ok or not out_path.exists():
            raise HTTPException(status_code=400, detail="Dự án chưa có nội dung chữ phụ đề ở các cảnh.")
        return FileResponse(
            str(out_path),
            filename=out_path.name,
            media_type="text/plain; charset=utf-8",
            content_disposition_type="attachment",
        )

    @app.post("/api/hhd/voice-slide/{vs_id}/save-subtitles-as")
    async def api_vs_save_subtitles_as(vs_id: str, request: Request):
        import hhd_extensions

        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        slides = proj.get("slides") or []
        if not slides:
            raise HTTPException(status_code=400, detail="Dự án chưa có danh sách phân cảnh / phụ đề để xuất.")
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        fmt_clean = "ass" if str(body.get("fmt") or "").strip().lower() == "ass" else "srt"
        proj_dir = Path(proj.get("project_dir") or _VS_OUT_ROOT)
        proj_dir.mkdir(parents=True, exist_ok=True)
        safe_title = _safe_filename(proj.get("title") or "PhuDe_HHD_K94")
        out_path = proj_dir / f"{safe_title}.{fmt_clean}"
        sub_style = _normalize_subtitle_style(proj.get("subtitle_style"), base_style=_read_saved_subtitle_defaults())

        if fmt_clean == "ass":
            _, proj_chars = _load_style_and_chars(proj.get("template_id") or "", proj.get("selected_char_ids") or [])
            proj_char_tags = [str(c.get("tag") or "") for c in proj_chars]
            ok = _write_ass_subtitles(
                slides,
                out_path,
                proj.get("ratio") or "9:16",
                subtitle_style=sub_style,
                project_title=str(proj.get("title") or ""),
                total_duration=float(proj.get("voice_duration") or 0.0),
                proj_char_tags=proj_char_tags,
            )
        else:
            ok = _write_srt_subtitles(slides, out_path, subtitle_style=sub_style)

        if not ok or not out_path.exists():
            raise HTTPException(status_code=400, detail="Dự án chưa có nội dung chữ phụ đề ở các cảnh.")
        return await asyncio.to_thread(
            hhd_extensions.save_local_file_with_dialog,
            out_path,
            out_path.name,
            f"Lưu file phụ đề .{fmt_clean.upper()} về máy tính",
            True,
        )

    @app.patch("/api/hhd/voice-slide/{vs_id}")
    async def api_vs_update_project(vs_id: str, request: Request):
        proj = _get_project(vs_id)
        if not proj:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án này.")
        body = await request.json()
        updates = {}
        if "title" in body:
            new_title = str(body.get("title") or "").strip()
            if not new_title:
                raise HTTPException(status_code=400, detail="Tên dự án không được để trống.")
            updates["title"] = new_title[:140]
        if "story_hint" in body:
            updates["story_hint"] = str(body.get("story_hint") or "").strip()
        if "video_workflow" in body:
            wf_val = str(body.get("video_workflow") or "").strip().lower()
            if wf_val in ("direct_t2v", "frame_chain", "storyboard_i2v"):
                updates["video_workflow"] = wf_val
        if "video_clip_dur" in body:
            updates["video_clip_dur"] = 5 if int(body.get("video_clip_dur") or 10) <= 5 else 10
        if updates:
            proj = _update_project(vs_id, updates) or proj
        return {"ok": True, "project": proj, "projects": _read_projects()}

    @app.post("/api/hhd/voice-slide/bulk-delete")
    async def api_vs_bulk_delete(request: Request):
        body = await request.json()
        mode = str(body.get("mode") or "ids").strip().lower()
        target_ids = set(str(x) for x in (body.get("ids") or []) if x)
        delete_files = bool(body.get("delete_files", False))

        all_items = _read_projects()
        kept = []
        removed = []
        for item in all_items:
            pid = str(item.get("id") or "")
            should_del = (item.get("status") == "failed") if mode == "failed" else (pid in target_ids)
            if should_del:
                removed.append(item)
            else:
                kept.append(item)

        if delete_files:
            for item in removed:
                pdir = str(item.get("project_dir") or "").strip()
                if pdir:
                    try:
                        rp = Path(pdir).resolve()
                        if _VS_OUT_ROOT.resolve() in rp.parents and rp.exists():
                            shutil.rmtree(rp, ignore_errors=True)
                    except Exception:
                        pass

        _write_projects(kept)
        return {"ok": True, "deleted": len(removed), "projects": kept}

    @app.delete("/api/hhd/voice-slide/{vs_id}")
    async def api_vs_delete(vs_id: str, delete_files: int = 0):
        all_items = _read_projects()
        if delete_files:
            for item in all_items:
                if item.get("id") == vs_id:
                    pdir = str(item.get("project_dir") or "").strip()
                    if pdir:
                        try:
                            rp = Path(pdir).resolve()
                            if _VS_OUT_ROOT.resolve() in rp.parents and rp.exists():
                                shutil.rmtree(rp, ignore_errors=True)
                        except Exception:
                            pass
        items = [x for x in all_items if x.get("id") != vs_id]
        _write_projects(items)
        return {"ok": True, "projects": items}
