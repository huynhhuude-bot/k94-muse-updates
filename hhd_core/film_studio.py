# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Động Cơ Phim Trường Ảo Chuyên Nghiệp (Virtual Film Studio v4.0)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Bao gồm trọn bộ (Giai đoạn 1 + 2 + 3):
  1. Hồ Sơ Thiết Bị Phim Trường 5 Lớp (Art Engine · Tổ Máy Quay DOP/Lens · Ánh Sáng & Màu · Diễn Xuất · Hậu Kỳ LUT & Phụ Đề)
  2. Ngân Hàng Bối Cảnh Cố Định (Standing Set Bank) đồng bộ xuyên suốt sang Phim Trường, Auto-Movie & Voice → Video
  3. Character Sheet 3 Góc (Chính diện · Nghiêng 3/4 · Toàn thân) & Phòng Thử Đồ Nhanh (Virtual Try-On giữ mặt gốc)
  4. AI Storyboard Đạo Diễn Phân Cảnh Đa Bối Cảnh (Tự chia cảnh 10s, gán riêng Diễn viên + Bối cảnh + Góc máy từng cảnh)
  5. AI Style Cloner — Bóc tách DNA Phim Trường 1-Click từ Ảnh Mẫu, File Video MP4 hoặc Link TikTok / YouTube / Douyin
  6. Đồng Bộ Màu Phim FFmpeg (Color Grading LUT / Film Grain / Cinema Letterbox) & Tự Khớp Phụ Đề theo Phong cách
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from . import APP_DIR, DATA_DIR
try:
    from . import OUTPUTS_DIR
except Exception:
    OUTPUTS_DIR = DATA_DIR / "outputs"

STYLE_FILE: Path = DATA_DIR / "style_templates.json"
CHAR_BANK_FILE: Path = DATA_DIR / "character_bank.json"
SET_BANK_FILE: Path = DATA_DIR / "set_bank.json"
STYLE_PREVIEW_DIR: Path = DATA_DIR / "style_previews"
STUDIO_TMP_DIR: Path = DATA_DIR / "postprod_uploads" / "studio_cloner"
FFMPEG_BIN_DIR: Path = APP_DIR / "ffmpeg" / "bin"

for _d in (DATA_DIR, STYLE_PREVIEW_DIR, STUDIO_TMP_DIR):
    _d.mkdir(parents=True, exist_ok=True)

_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_studio_lock = threading.RLock()
_watcher_lock = threading.Lock()
_active_gen_watchers: Dict[str, Dict[str, Any]] = {}


def _get_bin(name: str) -> str:
    cand = FFMPEG_BIN_DIR / f"{name}.exe"
    if cand.exists():
        return str(cand)
    cand2 = APP_DIR / "pro_engine" / f"{name}.exe"
    if cand2.exists():
        return str(cand2)
    return name


def _slug_tag(text: str, prefix: str = "TAG") -> str:
    s = (text or "").strip().upper()
    vi_map = {
        "ÀÁẠẢÃÂẦẤẬẨẪĂẰẮẶẲẴ": "A",
        "ÈÉẸẺẼÊỀẾỆỂỄ": "E",
        "ÌÍỊỈĨ": "I",
        "ÒÓỌỎÕÔỒỐỘỔỖƠỜỚỢỞỠ": "O",
        "ÙÚỤỦŨƯỪỨỰỬỮ": "U",
        "ỲÝỴỶỸ": "Y",
        "Đ": "D",
    }
    for chars, rep in vi_map.items():
        for ch in chars:
            s = s.replace(ch, rep)
    s = re.sub(r"[^A-Z0-9]+", "_", s).strip("_")
    return s[:32] or f"{prefix}_{uuid.uuid4().hex[:4].upper()}"


def _read_json(path: Path, default: Any) -> Any:
    with _studio_lock:
        if not path.exists():
            return default
        for _ in range(3):
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                time.sleep(0.02)
        return default


def _write_json(path: Path, data: Any) -> None:
    with _studio_lock:
        payload = json.dumps(data, ensure_ascii=False, indent=2)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.stem}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            for attempt in range(8):
                try:
                    os.replace(tmp, path)
                    return
                except (PermissionError, OSError):
                    time.sleep(0.03 * (attempt + 1))
            path.write_text(payload, encoding="utf-8")
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass


def _validate_public_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise HTTPException(status_code=400, detail="URL không hợp lệ (chỉ hỗ trợ http/https công khai).")
    try:
        addresses = {item[4][0] for item in socket.getaddrinfo(parsed.hostname, parsed.port or 443)}
    except socket.gaierror as exc:
        raise HTTPException(status_code=400, detail="Không phân giải được tên miền video.") from exc
    if any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise HTTPException(status_code=400, detail="Không cho phép truy cập địa chỉ nội bộ hoặc localhost.")
    return value


# ==============================================================================
# 1. KHO MÀU HẬU KỲ FFMPEG & PRESET THIẾT BỊ PHIM TRƯỜNG (5 LỚP)
# ==============================================================================

FFMPEG_GRADE_PRESETS: Dict[str, Dict[str, str]] = {
    "none": {
        "label": "Giữ nguyên màu gốc Muse AI",
        "vf": "",
    },
    "cinema_teal_amber": {
        "label": "🎬 Điện ảnh Chiếu rạp (Teal Shadow · Warm Amber)",
        "vf": "eq=contrast=1.06:saturation=1.07,colorbalance=rs=-0.04:gs=-0.01:bs=0.05:rh=0.05:gh=0.02:bh=-0.04",
    },
    "wuxia_jade_gold": {
        "label": "⚔️ Cổ trang Kiếm hiệp / Cung đấu (Lục ngọc & Vàng hoàng gia)",
        "vf": "eq=contrast=1.07:saturation=1.09,colorbalance=rs=-0.02:gs=0.03:bs=0.01:rh=0.06:gh=0.03:bh=-0.04,vignette=PI/8",
    },
    "vn_golden_nostalgia": {
        "label": "🌾 Nắng chiều Quê hương / Hoài niệm ấm",
        "vf": "eq=contrast=1.03:brightness=0.01:saturation=1.06,colorbalance=rm=0.04:gm=0.02:bm=-0.03:rh=0.05:gh=0.03:bh=-0.05",
    },
    "ink_wash_bw": {
        "label": "🖌 Thủy mặc Đen Trắng (Đơn sắc giấy tuyên tương phản)",
        "vf": "hue=s=0,eq=contrast=1.18:brightness=0.02",
    },
    "noir_thriller": {
        "label": "🌑 Hắc ám / Kinh dị / Trinh thám (Lạnh & Tối 4 góc)",
        "vf": "eq=contrast=1.12:saturation=0.78:brightness=-0.02,colorbalance=bs=0.05:gs=0.01:rs=-0.03,vignette=PI/5",
    },
    "vibrant_pop_3d": {
        "label": "✨ Hoạt hình 3D / Viral Rực rỡ sắc nét",
        "vf": "eq=contrast=1.05:saturation=1.16:brightness=0.01",
    },
    "night_neon_glow": {
        "label": "🌌 Đêm Neon / Drone Light Show (Đen sâu · Hạt sáng rực)",
        "vf": "eq=contrast=1.14:brightness=-0.02:saturation=1.22,colorbalance=bs=0.05:rs=-0.03:gs=-0.01:rh=0.03:gh=0.03:bh=0.04",
    },
}


def build_ffmpeg_studio_grade_filter(style_tpl: Optional[Dict[str, Any]], ratio: str = "9:16") -> str:
    """
    Trả về chuỗi bộ lọc màu hậu kỳ FFmpeg (bắt đầu bằng dấu phẩy `,eq=...`) để gắn trước `,ass=...`
    Sao cho chỉ nhuộm màu lên hình ảnh phim mà KHÔNG làm biến màu chữ phụ đề!
    """
    if not style_tpl:
        return ""
    tpl = normalize_style_template(style_tpl) if style_tpl.get("studio_schema") != 3 else style_tpl
    if not tpl.get("post_enabled", True):
        return ""

    chains: List[str] = []
    grade_id = str(tpl.get("post_grade_preset") or "none").strip()
    grade_vf = (FFMPEG_GRADE_PRESETS.get(grade_id) or {}).get("vf") or ""
    if grade_vf:
        chains.append(grade_vf)

    if tpl.get("post_film_grain"):
        chains.append("noise=alls=4:allf=t+u")

    if tpl.get("post_letterbox"):
        bar_ratio = "0.045" if ratio == "9:16" else "0.085"
        chains.append(
            f"drawbox=x=0:y=0:w=iw:h=ih*{bar_ratio}:color=black:t=fill,"
            f"drawbox=x=0:y=ih-ih*{bar_ratio}:w=iw:h=ih*{bar_ratio}:color=black:t=fill"
        )

    return ("," + ",".join(chains)) if chains else ""


CATEGORY_STUDIO_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "animal_viral": {
        "palette_colors": ["#f59e0b", "#ea580c", "#10b981", "#fef3c7"],
        "camera_lens": "50mm Fur-Macro Storytelling & 85mm Expressive Bokeh (f/1.4)",
        "camera_movement": "Dynamic pet-eye-level Steadicam tracking & smooth emotional push-ins",
        "camera_fps": "30fps ultra-crisp fur simulation & expressive ear/tail physics",
        "lighting_mood": "Warm golden-hour rim light catching fluffy fur & soft Pixar/cinema bounce fill",
        "color_palette_text": "Warm ginger gold, rich amber, lush forest green, glossy eye highlights",
        "motion_lock_text": "Expressive animal eyes, natural ear & tail reactions, realistic fluffy fur dynamics — zero uncanny human faces",
        "negative_text": "human face on animal body, uncanny hybrid, 2D flat cartoon, low-poly smooth plastic coat, extra limbs, subtitles, watermark",
        "post_grade_preset": "vibrant_pop_3d",
        "post_film_grain": False,
        "post_letterbox": False,
        "default_sub_preset": "capcut_pop",
    },
    "vn_asian": {
        "palette_colors": ["#14532d", "#d97706", "#7f1d1d", "#fef3c7"],
        "camera_lens": "35mm Cinema Prime & 85mm Portrait Bokeh (f/1.8)",
        "camera_movement": "Smooth Steadicam tracking & gentle dolly push-in",
        "camera_fps": "24fps cinematic motion blur, shallow depth of field",
        "lighting_mood": "Warm golden-hour directional sunlight & soft atmospheric haze",
        "color_palette_text": "Warm amber gold, lush jade green, earthy terracotta, natural skin tones",
        "motion_lock_text": "Grounded natural human posture, subtle facial micro-expressions, authentic fabric wind physics",
        "negative_text": "plastic doll skin, 3D cartoon CGI, distorted hands, modern neon signage, subtitles, watermark",
        "post_grade_preset": "vn_golden_nostalgia",
        "post_film_grain": False,
        "post_letterbox": False,
        "default_sub_preset": "cinema_warm",
    },
    "cinema_scifi": {
        "palette_colors": ["#0f172a", "#0284c7", "#f59e0b", "#64748b"],
        "camera_lens": "35mm Anamorphic Widescreen Cinema Lens",
        "camera_movement": "Fluid Steadicam tracking & controlled handheld tension",
        "camera_fps": "24fps theatrical shutter (180-degree), rich dynamic range",
        "lighting_mood": "Moody volumetric rim lighting, practical tungsten & cool ambient shadows",
        "color_palette_text": "Teal shadows, warm tungsten highlights, metallic slate, restrained cinema grade",
        "motion_lock_text": "Realistic physical weight, natural camera inertia, subtle human breathing and eye focus",
        "negative_text": "flat cartoon shading, cheap low-poly CGI, oversaturated neon clip-art, text overlay, watermark",
        "post_grade_preset": "cinema_teal_amber",
        "post_film_grain": True,
        "post_letterbox": False,
        "default_sub_preset": "cinema_warm",
    },
    "viral": {
        "palette_colors": ["#ec4899", "#f59e0b", "#10b981", "#3b82f6"],
        "camera_lens": "50mm Macro-Storytelling & 85mm Expressive Close-up (f/1.4)",
        "camera_movement": "Dynamic social-first framing with crisp subject tracking",
        "camera_fps": "30fps ultra-crisp smooth animation, soft creamy bokeh",
        "lighting_mood": "Polished bright studio rim light & warm vibrant bounce fill",
        "color_palette_text": "Vibrant saturated primaries, glossy highlights, warm inviting contrast",
        "motion_lock_text": "Expressive emotional eyes, clear readable gestures, lively appealing character physics",
        "negative_text": "muddy dark colors, blurry face, deformed limbs, uncanny horror distortion, watermark, text",
        "post_grade_preset": "vibrant_pop_3d",
        "post_film_grain": False,
        "post_letterbox": False,
        "default_sub_preset": "capcut_pop",
    },
    "horror": {
        "palette_colors": ["#090d16", "#1e293b", "#991b1b", "#64748b"],
        "camera_lens": "24mm Wide Claustrophobic Lens with heavy vignette",
        "camera_movement": "Slow creeping push-in or tense handheld bodycam",
        "camera_fps": "24fps grainy low-light film stock",
        "lighting_mood": "Low-key chiaroscuro, flickering practical light, deep fog & heavy shadows",
        "color_palette_text": "Desaturated cold slate, abyssal black, sickly pale green, single blood-crimson accent",
        "motion_lock_text": "Slow unsettling movement, tense stillness, realistic shadow play",
        "negative_text": "bright cheerful daylight, cute cartoon pastel colors, comedy expressions, text, watermark",
        "post_grade_preset": "noir_thriller",
        "post_film_grain": True,
        "post_letterbox": False,
        "default_sub_preset": "neon_drama",
    },
    "knowledge_news": {
        "palette_colors": ["#0f172a", "#2563eb", "#ef4444", "#f8fafc"],
        "camera_lens": "50mm Clean Editorial / Isometric Studio Lens",
        "camera_movement": "Smooth controlled pan & clean parallax zoom",
        "camera_fps": "30fps razor-sharp editorial clarity",
        "lighting_mood": "Clean neutral studio lighting with crisp readable silhouette separation",
        "color_palette_text": "Editorial navy blue, crisp slate grey, pure off-white, single bold red accent",
        "motion_lock_text": "Clean purposeful graphic transitions, composed anonymous subjects, zero chaotic camera shake",
        "negative_text": "messy cluttered background, distorted garbled text, recognizable celebrity faces, watermark",
        "post_grade_preset": "none",
        "post_film_grain": False,
        "post_letterbox": False,
        "default_sub_preset": "news_k94",
    },
    "anim_art": {
        "palette_colors": ["#4338ca", "#06b6d4", "#f43f5e", "#fde047"],
        "camera_lens": "35mm Stylized Animation Virtual Camera",
        "camera_movement": "Sweeping multi-plane parallax & expressive character framing",
        "camera_fps": "24fps hand-crafted animation cadence",
        "lighting_mood": "Painterly global illumination, dramatic rim light & atmospheric glow",
        "color_palette_text": "Harmonious curated illustration palette, rich tonal contrast, luminous highlights",
        "motion_lock_text": "Fluid stylized animation arcs, expressive facial acting, cohesive brushwork/shading across frames",
        "negative_text": "photorealistic raw CCTV footage, uncanny valley skin pores, broken anatomy, watermark, text",
        "post_grade_preset": "vibrant_pop_3d",
        "post_film_grain": False,
        "post_letterbox": False,
        "default_sub_preset": "tiktok_gold",
    },
    "stickman": {
        "palette_colors": ["#0f172a", "#f8fafc", "#a16207", "#475569"],
        "camera_lens": "2D Flat Chalkboard / Paper Illustration Frame",
        "camera_movement": "Minimalist 2D slow zoom & quiet stage spotlight framing",
        "camera_fps": "12fps hand-drawn frame-by-frame sketchy Boil effect",
        "lighting_mood": "Isolated dramatic spotlight on dark textured chalkboard with heavy vignette",
        "color_palette_text": "Chalk ivory white, dark navy-charcoal board, muted warm sepia brown",
        "motion_lock_text": "Simple expressive posture & oversized eye emotion, handmade 2D frame-by-frame movement",
        "negative_text": "3D rendering, photorealistic human skin, complex cluttered scenery, glossy plastic, watermark",
        "post_grade_preset": "noir_thriller",
        "post_film_grain": True,
        "post_letterbox": False,
        "default_sub_preset": "healing_box",
    },
    "custom": {
        "palette_colors": ["#059669", "#0284c7", "#d97706", "#f8fafc"],
        "camera_lens": "35mm Cinematic Storytelling Lens",
        "camera_movement": "Smooth cinematic dolly & steady tracking",
        "camera_fps": "24fps cinematic motion",
        "lighting_mood": "Balanced cinematic key light, rim light & natural depth",
        "color_palette_text": "Cohesive cinematic color grading",
        "motion_lock_text": "Natural expressive acting and smooth physical continuity",
        "negative_text": "blurry, distorted anatomy, extra limbs, subtitles, text overlay, watermark",
        "post_grade_preset": "none",
        "post_film_grain": False,
        "post_letterbox": False,
        "default_sub_preset": "tiktok_gold",
    },
}

SPECIFIC_STYLE_OVERRIDES: Dict[str, Dict[str, Any]] = {
    "Kiếm hiệp cổ trang điện ảnh": {
        "category": "vn_asian",
        "palette_colors": ["#064e3b", "#991b1b", "#d97706", "#e2e8f0"],
        "camera_lens": "35mm Anamorphic Widescreen & 85mm Telephoto Compression",
        "camera_movement": "Fluid wire-fu tracking shot, sweeping crane establishing & dramatic low-angle push-in",
        "lighting_mood": "Misty mountain god-rays, golden-hour rim light & flickering torchlit interiors",
        "color_palette_text": "Rich imperial jade green, deep vermillion red, warm amber gold, misty ink slate",
        "motion_lock_text": "Fluid martial arts choreography, wind-blown silk sleeves & hair strands, grounded real-actor facial expressions",
        "post_grade_preset": "wuxia_jade_gold",
        "post_film_grain": True,
        "default_sub_preset": "cinema_warm",
    },
    "Cung đấu cổ trang điện ảnh": {
        "category": "vn_asian",
        "palette_colors": ["#7f1d1d", "#b45309", "#065f46", "#1c1917"],
        "camera_lens": "50mm & 85mm Prestige Drama Prime (shallow DoF isolating faces)",
        "camera_movement": "Slow deliberate dolly push-in, symmetrical palace framing & intimate over-the-shoulder",
        "lighting_mood": "Soft directional lattice-window daylight mixed with warm silk-lantern candlelight",
        "color_palette_text": "Deep palace crimson, imperial gold, antique jade, lacquer ink-black",
        "motion_lock_text": "Dignified restrained courtly bearing, subtle micro-expressions in eyes, heavy layered silk drape",
        "post_grade_preset": "wuxia_jade_gold",
        "post_film_grain": False,
        "default_sub_preset": "cinema_warm",
    },
    "Châm ngôn sống": {
        "category": "vn_asian",
        "palette_colors": ["#3f6212", "#ca8a04", "#d6d3d1", "#78350f"],
        "camera_lens": "50mm & 85mm Full-Frame DSLR Lens (creamy natural bokeh)",
        "camera_movement": "Calm documentary Steadicam & gentle tripod breathing",
        "lighting_mood": "Warm late-afternoon Vietnamese golden hour sun & soft directional backlight",
        "color_palette_text": "Lush rice-field green, muted olive, sunlit warm beige, authentic Vietnamese skin tones",
        "motion_lock_text": "Understated authentic Vietnamese rural body language, calm reflective emotion, gentle breeze in trees",
        "post_grade_preset": "vn_golden_nostalgia",
        "default_sub_preset": "healing_box",
    },
    "Thuỷ mặc đen trắng (Đạo nhân sinh)": {
        "category": "vn_asian",
        "palette_colors": ["#09090b", "#52525b", "#d4d4d8", "#fafaf9"],
        "camera_lens": "2D Traditional Scroll Composition with generous negative space",
        "camera_movement": "Slow meditative drift through drifting ink mist and unpainted paper void",
        "camera_fps": "24fps poetic flowing brush-wash motion",
        "lighting_mood": "Pure monochrome charcoal ink contrast against raw Xuan rice paper",
        "color_palette_text": "Deep sumi charcoal black, wet-ink grey washes, bare warm-white rice paper",
        "motion_lock_text": "Serene philosophical stillness, flowing robe silhouettes, drifting ink smoke and mist",
        "negative_text": "color, photography, 3D CGI, detailed facial features, rendered eyes or mouth, modern objects, text",
        "post_grade_preset": "ink_wash_bw",
        "default_sub_preset": "healing_box",
    },
    "Thám hiểm huyền bí": {
        "category": "cinema_scifi",
        "palette_colors": ["#ca8a04", "#1e293b", "#475569", "#cbd5e1"],
        "camera_lens": "16mm Action Bodycam / GoPro Wide-Angle POV Lens",
        "camera_movement": "Immersive first-person & selfie handheld expedition movement",
        "lighting_mood": "Raw natural overcast daylight, cave headlamp beams & atmospheric dust/frost",
        "color_palette_text": "Weathered mustard yellow, cold canyon slate, glacial cyan, muddy earth",
        "motion_lock_text": "Tactile survival realism, heavy protective suit movement, authentic camera shake on rough terrain",
        "post_grade_preset": "cinema_teal_amber",
        "post_film_grain": True,
        "default_sub_preset": "neon_drama",
    },
    "Người ma-nơ-canh": {
        "category": "cinema_scifi",
        "palette_colors": ["#0f172a", "#94a3b8", "#b45309", "#e2e8f0"],
        "camera_lens": "35mm Sharp Architectural Thriller Prime",
        "camera_movement": "Controlled symmetrical Kubrick-style dolly & tense political-thriller framing",
        "lighting_mood": "Moody walnut-office tungsten lamps & cool glass command-center reflections on liquid chrome",
        "color_palette_text": "Dark tailored navy, mirror-polished silver chrome, warm walnut amber, deep shadow black",
        "motion_lock_text": "Composed elite posture, smooth eerie faceless head turns, accurate environmental reflections on chrome skin",
        "post_grade_preset": "cinema_teal_amber",
        "default_sub_preset": "cinema_warm",
    },
    "Câu chuyện trái cây": {
        "category": "viral",
        "palette_colors": ["#ef4444", "#facc15", "#22c55e", "#fb923c"],
        "camera_lens": "50mm Macro Stylized 3D Portrait Lens (soft background bokeh)",
        "camera_movement": "Lively TikTok vertical storytelling framing with smooth emotional push-ins",
        "lighting_mood": "Polished Pixar-grade subsurface fruit translucency & warm daylight rim light",
        "color_palette_text": "Juicy ruby red, citrus gold, fresh leaf green, glossy specular highlights",
        "motion_lock_text": "Oversized emotional eyes, expressive mouth lip-sync & dramatic family-story gestures",
        "post_grade_preset": "vibrant_pop_3d",
        "default_sub_preset": "capcut_pop",
    },
    "Hổ Chúa Sơn Lâm Điện Ảnh 8K (Majestic Real Tiger)": {
        "category": "animal_viral",
        "palette_colors": ["#ea580c", "#064e3b", "#0f172a", "#fde68a"],
        "camera_lens": "200mm Wildlife Telephoto IMAX 8K Lens (f/2.8 razor-sharp fur)",
        "camera_movement": "Low-angle apex-predator tracking & high-speed water-splash slow-motion",
        "lighting_mood": "Volumetric jungle god-rays & dramatic misty mountain rim light",
        "color_palette_text": "Deep tiger orange, obsidian black stripes, emerald jungle moss, golden mist",
        "motion_lock_text": "Powerful anatomically accurate quadruple feline muscle physics, water/mud droplets in slow-motion",
        "post_grade_preset": "cinema_teal_amber",
        "post_film_grain": True,
        "default_sub_preset": "cinema_warm",
    },
    "Mèo Con & Hổ Khổng Lồ Tình Thâm (Kitten & Giant Tiger)": {
        "category": "animal_viral",
        "palette_colors": ["#f97316", "#fef3c7", "#14532d", "#451a03"],
        "camera_lens": "50mm & 85mm Cinema Prime highlighting extreme scale contrast",
        "camera_movement": "Gentle emotional dolly push-in & low-angle protective framing",
        "lighting_mood": "Warm golden sanctuary light & soft misty rainforest rays",
        "post_grade_preset": "vn_golden_nostalgia",
        "default_sub_preset": "healing_box",
    },
    "Đại Chiến Mèo · Chó · Hổ Võ Thuật (Kungfu Beasts CGI)": {
        "category": "animal_viral",
        "palette_colors": ["#b91c1c", "#f59e0b", "#065f46", "#1e293b"],
        "camera_lens": "35mm Dynamic Action Anamorphic CGI Camera",
        "camera_movement": "High-octane 360 martial-arts orbit, fast tracking & slow-mo chi impact",
        "lighting_mood": "Swirling golden chi energy glow & dramatic temple god-rays",
        "post_grade_preset": "wuxia_jade_gold",
        "default_sub_preset": "tiktok_gold",
    },
    "Chó Vàng & Mèo Mướp Quê Việt Nam (VN Countryside Pets)": {
        "category": "animal_viral",
        "palette_colors": ["#ca8a04", "#3f6212", "#9a3412", "#fef9c3"],
        "camera_lens": "50mm Natural DSLR Rural Documentary Lens",
        "camera_movement": "Warm courtyard pet-level tracking & nostalgic Vietnamese village framing",
        "lighting_mood": "Golden-hour Vietnamese afternoon sun over brick yard & rice fields",
        "post_grade_preset": "vn_golden_nostalgia",
        "default_sub_preset": "healing_box",
    },
    "Người que - Tư duy & Làm giàu (Dan Koe Neon)": {
        "category": "stickman",
        "palette_colors": ["#000000", "#ffffff", "#38bdf8", "#a855f7"],
        "camera_lens": "2D Crisp Minimalist Vector Motion-Graphics Frame",
        "camera_movement": "Smooth geometric zoom, clean graph transitions & minimalist cosmic pan",
        "camera_fps": "30fps razor-sharp motion graphics",
        "lighting_mood": "Glowing pure white neon linework against pitch-black void",
        "post_grade_preset": "none",
        "post_film_grain": False,
        "default_sub_preset": "tiktok_gold",
    },
    "Người que - Tâm lý học tối (Dark Psychology Red)": {
        "category": "stickman",
        "palette_colors": ["#09090b", "#dc2626", "#f8fafc", "#450a0a"],
        "camera_lens": "2D High-Contrast Psychological Noir Frame",
        "camera_movement": "Slow ominous zoom-in & dramatic puppet-string reveal",
        "lighting_mood": "Pitch-black void with stark white outlines and glowing crimson-red accents",
        "post_grade_preset": "noir_thriller",
        "post_film_grain": True,
        "default_sub_preset": "neon_drama",
    },
    "Người que - Đại chiến Kungfu (Alan Becker Action)": {
        "category": "stickman",
        "palette_colors": ["#f97316", "#0284c7", "#ef4444", "#0f172a"],
        "camera_lens": "2D Dynamic Wide Action Stage with camera shake on impact",
        "camera_movement": "High-speed 2D whip-pan, anime impact frames & shockwave zoom",
        "camera_fps": "24fps snappy sakuga martial-arts animation",
        "post_grade_preset": "vibrant_pop_3d",
        "post_film_grain": False,
        "default_sub_preset": "capcut_pop",
    },
    "Drone Light Show - Đại Tiệc Ánh Sáng Đêm 3D (Sky Drone Formation)": {
        "category": "viral",
        "palette_colors": ["#020617", "#00f2fe", "#ec4899", "#fbbf24"],
        "camera_lens": "16mm Ultra-Wide Night Sky Cinema Prime (f/1.4 low-light clarity & crisp point-light stars)",
        "camera_movement": "Sweeping low-angle waterfront tilt-up & smooth aerial FPV drone orbit around the giant sky formation",
        "camera_fps": "24fps long-shutter night cinematography with zero LED flicker",
        "lighting_mood": "Self-luminous high-intensity RGB LED drone point-cloud glow against pitch-dark night sky with shimmering water reflections",
        "color_palette_text": "Deep midnight navy-black, electric cyan, neon magenta, luminous gold, emerald laser accents",
        "motion_lock_text": "Synchronized drone swarm choreography, smooth 3D aerial rotation and fluid particle-swarm morphing transitions between formations, gentle water ripple reflections below",
        "negative_text": "daytime, bright sunlight, solid opaque 3D plastic surfaces, cartoon 2D flat lines, thick fireworks smoke obscuring formation, blurry smeared light trails, illegible text, watermark",
        "post_grade_preset": "night_neon_glow",
        "post_film_grain": False,
        "default_sub_preset": "neon_drama",
    },
    "Drone Light Show - Rồng Phượng & Sử Thi Việt Nam (VN Heritage Sky Show)": {
        "category": "vn_asian",
        "palette_colors": ["#090d16", "#f59e0b", "#ef4444", "#10b981"],
        "camera_lens": "20mm Wide-Angle Anamorphic Night Festival Prime (f/1.4, subtle star-glow & deep sky scale)",
        "camera_movement": "Majestic crane rise over lantern-lit riverbank tilting up into sweeping aerial orbit around the glowing sky formation",
        "camera_fps": "24fps theatrical night-festival cinema cadence, crisp point-light separation",
        "lighting_mood": "Radiant imperial gold, crimson and jade LED drone swarm illumination against deep night sky & warm riverside lantern reflections",
        "color_palette_text": "Velvet night black, imperial gold, festival crimson red, luminous jade green, lotus magenta",
        "motion_lock_text": "Majestic undulating 3D dragon/phoenix flight choreography in synchronized LED point-clouds, graceful swarm morphing from starry vortex into sacred formations, calm rippling water reflections",
        "negative_text": "daytime sky, solid CGI monster skin, 2D cartoon drawing, messy firework smoke clouds hiding drones, blurry light blobs, garbled text, watermark",
        "post_grade_preset": "night_neon_glow",
        "post_film_grain": False,
        "default_sub_preset": "tiktok_gold",
    },
    "⚡ Đô Thị Tu Tiên Hiện Đại (Urban Xianxia VFX)": {
        "category": "cinema_scifi",
        "palette_colors": ["#0b1324", "#fbbf24", "#00f2fe", "#38bdf8"],
        "camera_lens": "35mm & 50mm ARRI Master Anamorphic Prime (f/1.8, crisp subject separation & subtle horizontal cyan-gold lens flare)",
        "camera_movement": "Dynamic push-in, low-angle heroic reveal & smooth high-speed tracking following sword-qi / spiritual shockwaves",
        "camera_fps": "24fps IMAX blockbuster live-action & AAA VFX cinematography with crisp martial choreography",
        "lighting_mood": "Contemporary city night neon & luxury penthouse glass reflections illuminated by radiant golden spiritual qi, electric-cyan sword light and volumetric mist",
        "color_palette_text": "Metropolitan slate-navy, celestial imperial gold, electric sword-qi cyan, crisp alabaster highlights",
        "motion_lock_text": "Fluid martial-arts weight and crisp micro-expressions, razor-sharp hovering flying swords, swirling translucent spiritual qi ribbons and shockwave ripples interacting naturally with modern clothes, hair and environment",
        "negative_text": "ancient dynasty Hanfu robes unless specified, medieval wooden temples replacing modern skyscrapers, cheap plastic mobile-game shading, flat 2D cartoon, deformed hands, extra fingers, watermark, subtitles",
        "post_grade_preset": "teal_orange_cinema",
        "post_film_grain": False,
        "default_sub_preset": "tiktok_gold",
    },
    "📜 Hoạt Hình Cổ Tích Dân Gian 2D (Vietnamese Folktale Comic)": {
        "category": "anim_art",
        "palette_colors": ["#854d0e", "#991b1b", "#57534e", "#fef3c7"],
        "camera_lens": "2D Illustrated Storybook Framing & Narrative Tableau (wide and medium depth)",
        "camera_movement": "Gentle 2.5D parallax pan, slow storybook push-in & theatrical wide tableau",
        "camera_fps": "12fps to 24fps authentic traditional 2D animation cadence",
        "lighting_mood": "Warm diffused parchment daylight, soft amber ambient glow & gentle paper-grain shading",
        "color_palette_text": "Muted terracotta red, antique sepia parchment, aged tea-stained beige, rustic indigo grey",
        "motion_lock_text": "Expressive 2D animated comic motion, traditional Vietnamese folk gestures & facial expressions, fluttering cloth folds",
        "negative_text": "photorealistic 3D CGI, Pixar 3D, glossy shiny plastic skin, modern kawaii anime, cyberpunk, neon lights, modern clothing, sunglasses, flat vector icon, deformed anatomy, blurry linework, subtitles, text, watermark",
        "post_grade_preset": "vintage_sepia",
        "post_film_grain": False,
        "default_sub_preset": "folktale_gold",
    },
}

BUILTIN_CAT_MAP: Dict[str, str] = {
    "Mèo mập 3D đời thường (Cat Story)": "animal_viral",
    "Mèo vs Chó 3D Đại Chiến Hài Hước (Cat vs Dog Drama)": "animal_viral",
    "Mèo Con & Hổ Khổng Lồ Tình Thâm (Kitten & Giant Tiger)": "animal_viral",
    "Chó Trung Thành Giải Cứu Cảm Động (Heroic Loyal Dog)": "animal_viral",
    "Hổ Chúa Sơn Lâm Điện Ảnh 8K (Majestic Real Tiger)": "animal_viral",
    "Hổ Đại Ca 3D Mặc Đồ Đời Thường (Boss Tiger 3D)": "animal_viral",
    "Chó Shiba & Husky 3D Đi Làm Đời Thường (Dog Story 3D)": "animal_viral",
    "Đại Chiến Mèo · Chó · Hổ Võ Thuật (Kungfu Beasts CGI)": "animal_viral",
    "Hổ Con · Cún Con · Mèo Con 3D Dễ Thương (Baby Pets 3D)": "animal_viral",
    "Mèo Con & Cún Con Chữa Lành Thực Tế (Real Pet ASMR)": "animal_viral",
    "Giải Cứu Chó · Mèo · Hổ Cảm Động (POV Animal Rescue)": "animal_viral",
    "Chó Vàng & Mèo Mướp Quê Việt Nam (VN Countryside Pets)": "animal_viral",
    "Bạch Hổ Thần Thánh Tiên Hiệp (Mythical Divine Tiger)": "animal_viral",
    "Người que - Tư duy & Làm giàu (Dan Koe Neon)": "stickman",
    "Người que - Tâm lý học tối (Dark Psychology Red)": "stickman",
    "Người que - Hài hước Đời thường & Meme": "stickman",
    "Người que - Đại chiến Kungfu (Alan Becker Action)": "stickman",
    "Người que - 3D Trắng Sứ Hiện Đại (3D Stick Mannequin)": "stickman",
    "Người que - Vở Ô Ly Bút Bi (School Notebook Doodle)": "stickman",
    "Người que - Lịch Sử & Chiến Thuật (OverSimplified)": "stickman",
    "Người que - Kinh Dị Ám Ảnh (Creepypasta Sketch)": "stickman",
    "Người que - Chữa Lành & Tình Yêu (Cozy Pastel)": "stickman",
    "Người que - Bảng Trắng Bút Lông (Whiteboard Marker)": "stickman",
    "Người que - Giấy Da Dê Khắc Kỷ (Vintage Parchment)": "stickman",
    "Người que - Đèn Neon Cyberpunk (Glowing Wireframe)": "stickman",
    "Người que": "stickman",
    "Người que - Biểu tượng": "stickman",
    "Người que - Vẽ tay": "stickman",
    "Người que - Bảng phấn": "stickman",
    "Drone Light Show - Đại Tiệc Ánh Sáng Đêm 3D (Sky Drone Formation)": "viral",
    "Thế giới người tí hon ASMR (Miniature Tilt-Shift)": "viral",
    "Câu chuyện trái cây": "viral",
    "Hoạt hình len nỉ thủ công (Felt Stop-Motion)": "viral",
    "Hoạt hình lắp ghép LEGO (Brickfilm 3D)": "viral",
    "Claymation (đất sét)": "viral",
    "POV Xuyên không cổ đại (First-Person Historical)": "viral",
    "Drone Light Show - Rồng Phượng & Sử Thi Việt Nam (VN Heritage Sky Show)": "vn_asian",
    "Châm ngôn sống": "vn_asian",
    "Việt Nam thập niên 90 hoài niệm (Retro 90s VN)": "vn_asian",
    "Sử thi anh hùng lịch sử Việt Nam": "vn_asian",
    "Tranh dân gian Đông Hồ động (Woodblock Folk Art)": "vn_asian",
    "Kiếm hiệp cổ trang điện ảnh": "vn_asian",
    "Cung đấu cổ trang điện ảnh": "vn_asian",
    "Thần thoại tiên hiệp CGI đỉnh cao": "vn_asian",
    "Thuỷ mặc đen trắng (Đạo nhân sinh)": "vn_asian",
    "Điện ảnh chân thực": "cinema_scifi",
    "⚡ Đô Thị Tu Tiên Hiện Đại (Urban Xianxia VFX)": "cinema_scifi",
    "Phim nhựa Hồng Kông thập niên 90 (Retro Neon HK)": "cinema_scifi",
    "Thám hiểm huyền bí": "cinema_scifi",
    "Người ma-nơ-canh": "cinema_scifi",
    "Cyberpunk tương lai Neon (Cyberpunk Sci-Fi)": "cinema_scifi",
    "Unreal Engine 5 Game AAA (UE5 Cinematics)": "cinema_scifi",
    "Tài liệu thiên nhiên BBC 8K (Macro Wildlife)": "cinema_scifi",
    "Camera an ninh / Bodycam đêm (CCTV Found Footage)": "horror",
    "Kinh dị dân gian Á Đông (Asian Folk Horror)": "horror",
    "Cổ tích hắc ám Gothic (Tim Burton Style)": "horror",
    "Dark Fantasy": "horror",
    "Đồ họa 3D thủy tinh tối giản (3D Glassmorphism)": "knowledge_news",
    "Cắt lớp khoa học & cơ thể 3D (3D Medical Inside)": "knowledge_news",
    "Cắt dán báo cũ chuyển động (Vintage Paper Collage)": "knowledge_news",
    "Mô hình phòng 3D góc nghiêng (3D Isometric Cutaway)": "knowledge_news",
    "Tin tức - Đồ họa tin": "knowledge_news",
    "Tin tức - Tranh báo chí": "knowledge_news",
    "Tài liệu - Ảnh thực tế": "knowledge_news",
    "3D Pixar Animation": "anim_art",
    "📜 Hoạt Hình Cổ Tích Dân Gian 2D (Vietnamese Folktale Comic)": "anim_art",
    "Studio Ghibli": "anim_art",
    "Anime": "anim_art",
    "Manhwa Hàn Quốc hào quang (Dark Webtoon Action)": "anim_art",
    "Spider-Verse 2.5D đột phá (Comic Halftone)": "anim_art",
    "Hoạt hình 2D": "anim_art",
    "Truyện tranh động": "anim_art",
    "Cổ tích minh họa": "anim_art",
    "Giấy cắt 3D ngược sáng (Backlit Layered Papercut)": "anim_art",
    "Màu nước": "anim_art",
    "Tranh sơn dầu": "anim_art",
    "Tranh kỹ thuật số": "anim_art",
    "Vector phẳng": "anim_art",
}

DEFAULT_STANDING_SETS: List[Dict[str, Any]] = [
    {
        "id": "set_vn_village_home",
        "name": "Sân Nhà Quê & Đường Làng Việt Nam",
        "tag": "SET_LANG_QUE_VN",
        "ref": "",
        "architecture": "Traditional Northern/Central Vietnamese countryside house with red tile roof, clean brick courtyard, wooden tea table with ceramic teapot, lush green banana trees and rice paddies visible beyond a low mossy gate.",
        "lighting_time": "Warm late-afternoon golden hour sunlight casting long gentle shadows",
        "props_note": "Bamboo chairs, ceramic tea set, warm rural family atmosphere, zero modern neon signs",
        "created_at": "2026-11-19T08:40:00+00:00",
    },
    {
        "id": "set_imperial_hall",
        "name": "Chính Điện & Thư Phòng Cổ Trang",
        "tag": "SET_CUNG_DINH",
        "ref": "",
        "architecture": "Opulent ancient Eastern imperial palace study with carved dark-wood lattice screens, silk scroll paintings, bronze incense burner with subtle rising smoke, low rosewood desk with calligraphy brushes and porcelain lanterns.",
        "lighting_time": "Soft directional lattice-window daylight blended with warm flickering silk lanterns",
        "props_note": "Silk curtains, jade seal, calligraphy scrolls, polished dark timber floor",
        "created_at": "2026-11-19T08:40:00+00:00",
    },
    {
        "id": "set_ceo_penthouse",
        "name": "Phòng Tổng Tài / Command Center Đêm",
        "tag": "SET_PENTHOUSE_CEO",
        "ref": "",
        "architecture": "Luxury high-rise executive office with floor-to-ceiling glass overlooking rain-streaked city skyline at night, dark walnut bookshelves, minimalist leather sofa, warm brass desk lamp.",
        "lighting_time": "Moody night city bokeh through glass mixed with warm tungsten practical desk lamp",
        "props_note": "Crystal whiskey glass, sleek minimalist desk, subtle rain droplets on panoramic window",
        "created_at": "2026-11-19T08:40:00+00:00",
    },
    {
        "id": "set_misty_bamboo",
        "name": "Rừng Trúc Sương Mù Kiếm Hiệp",
        "tag": "SET_RUNG_TRUC",
        "ref": "",
        "architecture": "Ancient towering emerald bamboo forest bisected by a weathered stone-paved mountain path, drifting ground mist, fallen bamboo leaves, distant stone pavilion.",
        "lighting_time": "Dramatic morning god-rays piercing through dense bamboo canopy",
        "props_note": "Drifting mist, wind-rustled bamboo leaves, mossy stone steps",
        "created_at": "2026-11-19T08:40:00+00:00",
    },
    {
        "id": "set_drone_sky_arena",
        "name": "Bến Sông & Bầu Trời Đêm Thành Phố (Drone Light Show)",
        "tag": "SET_DRONE_SKY_NIGHT",
        "ref": "",
        "architecture": "Panoramic modern riverfront bay at night with a wide open velvet-black sky dome overhead, illuminated suspension bridge and sleek metropolis skyline sitting low on the distant horizon, calm dark river water in the middle ground acting as a giant neon mirror, stone waterfront promenade at the very bottom edge.",
        "lighting_time": "Deep clear midnight sky with crisp city horizon bokeh and vivid multicolored water reflections",
        "props_note": "Vast unobstructed upper night sky for giant 3D LED drone formations, rippled dark river reflections, subtle distant crowd silhouettes on riverbank",
        "created_at": "2026-11-20T07:30:00+00:00",
    },
]

BUILTIN_SEED_TEMPLATES: List[Dict[str, Any]] = [
    {
        "studio_schema": 3,
        "template_id": "d804e11f9c2a4b7d85e6a3109f4c2201",
        "name": "Drone Light Show - Đại Tiệc Ánh Sáng Đêm 3D (Sky Drone Formation)",
        "category": "viral",
        "pinned": False,
        "preview_ref": "",
        "palette_colors": ["#020617", "#00f2fe", "#ec4899", "#fbbf24"],
        "style_lock_enabled": True,
        "style_lock_text": (
            "Photorealistic 8K night-sky synchronized LED Drone Light Show cinematography, thousands of precision RGB quadcopter point-lights "
            "hovering in dense 3D volumetric point-cloud matrices high above a modern riverfront metropolis skyline and illuminated suspension bridge at night, "
            "crisp discrete glowing LED light nodes with subtle atmospheric star-bloom (strictly individual floating drone point-lights in open night air — "
            "NOT solid opaque 3D plastic meshes, NOT flat 2D neon lines), shimmering multicolored neon reflections dancing across dark rippled river water below, "
            "tiny foreground backlit silhouettes of awestruck spectators holding smartphones along the waterfront promenade to emphasize monumental sky-filling scale, "
            "jaw-dropping viral spectacle aesthetic."
        ),
        "camera_enabled": True,
        "camera_lens": "16mm Ultra-Wide Night Sky Cinema Prime (f/1.4 low-light clarity & crisp point-light stars)",
        "camera_movement": "Sweeping low-angle waterfront tilt-up & smooth aerial FPV drone orbit around the giant sky formation",
        "camera_fps": "24fps long-shutter night cinematography with zero LED flicker",
        "lighting_enabled": True,
        "lighting_mood": "Self-luminous high-intensity RGB LED drone point-cloud glow against pitch-dark night sky with shimmering water reflections",
        "color_palette_text": "Deep midnight navy-black, electric cyan, neon magenta, luminous gold, emerald laser accents",
        "char_lock_enabled": True,
        "char_lock_text": (
            "Render all main characters, creatures, vehicles, and focal story subjects high in the night sky as colossal 3D volumetric point-light sculptures "
            "formed by thousands of discrete synchronized glowing RGB LED drones arranged in readable wireframe-and-point-cloud density; "
            "ground-level spectators appear only as tiny distant backlit human silhouettes gazing upward from the riverfront."
        ),
        "bg_lock_enabled": True,
        "bg_lock_text": (
            "Vast unobstructed midnight-indigo night sky dome over a wide dark riverfront bay, modern illuminated city skyline and bridge kept low on the horizon, "
            "calm dark water reflecting multicolored neon drone light columns."
        ),
        "motion_enabled": True,
        "motion_lock_text": "Synchronized drone swarm choreography, smooth 3D aerial rotation and fluid particle-swarm morphing transitions between formations, gentle water ripple reflections below",
        "scene_prompt_prefix_enabled": False,
        "scene_prompt_prefix_text": "",
        "video_prompt_sample_enabled": False,
        "video_prompt_sample_text": "",
        "negative_enabled": True,
        "negative_text": "daytime, bright sunlight, solid opaque 3D plastic surfaces, cartoon 2D flat lines, thick fireworks smoke obscuring formation, blurry smeared light trails, illegible text, watermark",
        "post_enabled": True,
        "post_grade_preset": "night_neon_glow",
        "post_film_grain": False,
        "post_letterbox": False,
        "default_sub_preset": "neon_drama",
    },
    {
        "studio_schema": 3,
        "template_id": "d804e11f9c2a4b7d85e6a3109f4c2202",
        "name": "Drone Light Show - Rồng Phượng & Sử Thi Việt Nam (VN Heritage Sky Show)",
        "category": "vn_asian",
        "pinned": False,
        "preview_ref": "",
        "palette_colors": ["#090d16", "#f59e0b", "#ef4444", "#10b981"],
        "style_lock_enabled": True,
        "style_lock_text": (
            "Grand-scale photorealistic 8K Vietnamese & Eastern festival night-sky Drone Light Show spectacle, thousands of synchronized glowing imperial-gold, "
            "vermillion-red, emerald-jade and lotus-pink LED drones forming majestic colossal 3D point-light sculptures (soaring Eastern dragons, radiant phoenixes, "
            "Dong Son bronze drum patterns, blooming lotus flowers, heroic Dai Viet figures) high above iconic Vietnamese night bays, limestone karsts, ancient citadel roofs "
            "or sparkling riverfronts, crisp discrete LED light dots with subtle volumetric night-mist halo and vivid mirror reflections across dark water, "
            "festival crowd silhouettes cheering along lantern-lit riverbanks below — strictly real night photography look, NOT cartoon or solid CGI skin."
        ),
        "camera_enabled": True,
        "camera_lens": "20mm Wide-Angle Anamorphic Night Festival Prime (f/1.4, subtle star-glow & deep sky scale)",
        "camera_movement": "Majestic crane rise over lantern-lit riverbank tilting up into sweeping aerial orbit around the glowing sky formation",
        "camera_fps": "24fps theatrical night-festival cinema cadence, crisp point-light separation",
        "lighting_enabled": True,
        "lighting_mood": "Radiant imperial gold, crimson and jade LED drone swarm illumination against deep night sky & warm riverside lantern reflections",
        "color_palette_text": "Velvet night black, imperial gold, festival crimson red, luminous jade green, lotus magenta",
        "char_lock_enabled": True,
        "char_lock_text": (
            "Render all legendary beasts (dragons, phoenixes, sacred turtles), historical heroes, and main story figures high in the night sky as monumental 3D luminous "
            "constellations composed of thousands of discrete glowing gold, crimson, cyan and jade LED drones; foreground riverside crowds remain small atmospheric human silhouettes gazing upward."
        ),
        "bg_lock_enabled": True,
        "bg_lock_text": (
            "Clear velvet-black festival night sky over a calm Vietnamese riverbay, limestone bay or ancient citadel waterfront, distant warm silk-lantern glow "
            "and illuminated bridge low on the horizon, mirror-like dark water reflections."
        ),
        "motion_enabled": True,
        "motion_lock_text": "Majestic undulating 3D dragon/phoenix flight choreography in synchronized LED point-clouds, graceful swarm morphing from starry vortex into sacred formations, calm rippling water reflections",
        "scene_prompt_prefix_enabled": False,
        "scene_prompt_prefix_text": "",
        "video_prompt_sample_enabled": False,
        "video_prompt_sample_text": "",
        "negative_enabled": True,
        "negative_text": "daytime sky, solid CGI monster skin, 2D cartoon drawing, messy firework smoke clouds hiding drones, blurry light blobs, garbled text, watermark",
        "post_enabled": True,
        "post_grade_preset": "night_neon_glow",
        "post_film_grain": False,
        "post_letterbox": False,
        "default_sub_preset": "tiktok_gold",
    },
]


def normalize_style_template(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Chuẩn hóa & làm giàu tự động Style Template lên chuẩn Schema v3 (Phim Trường 5 Lớp + Hậu Kỳ)."""
    name = str(raw.get("name") or "").strip()
    cat = str(raw.get("category") or "").strip()
    if not cat or cat == "custom":
        if name in SPECIFIC_STYLE_OVERRIDES:
            cat = SPECIFIC_STYLE_OVERRIDES[name].get("category", cat or "custom")
        elif name in BUILTIN_CAT_MAP:
            cat = BUILTIN_CAT_MAP[name]
    if not cat:
        cat = "custom"

    cat_def = CATEGORY_STUDIO_DEFAULTS.get(cat, CATEGORY_STUDIO_DEFAULTS["custom"])
    spec_def = SPECIFIC_STYLE_OVERRIDES.get(name, {})

    def _pick_str(key: str) -> str:
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if key in spec_def and spec_def[key]:
            return str(spec_def[key]).strip()
        return str(cat_def.get(key, "")).strip()

    def _pick_bool(key: str, fallback: bool = False) -> bool:
        if key in raw:
            return bool(raw[key])
        if key in spec_def:
            return bool(spec_def[key])
        if key in cat_def:
            return bool(cat_def[key])
        return fallback

    palette = raw.get("palette_colors")
    if not isinstance(palette, list) or len(palette) < 2:
        palette = list(spec_def.get("palette_colors") or cat_def.get("palette_colors") or ["#10b981", "#0284c7", "#f59e0b"])

    neg_txt = (raw.get("negative_text") or "").strip()
    neg_enabled = bool(raw.get("negative_enabled", False))
    if not neg_txt:
        neg_txt = _pick_str("negative_text")
        neg_enabled = bool(neg_txt)

    has_rig = int(raw.get("studio_schema") or 1) >= 2
    camera_enabled = bool(raw.get("camera_enabled", True if not has_rig else False))
    lighting_enabled = bool(raw.get("lighting_enabled", True if not has_rig else False))
    motion_enabled = bool(raw.get("motion_enabled", True if not has_rig else False))
    post_enabled = bool(raw.get("post_enabled", True))

    post_grade = _pick_str("post_grade_preset") or "none"
    if post_grade not in FFMPEG_GRADE_PRESETS:
        post_grade = "none"

    sub_preset = _pick_str("default_sub_preset") or "tiktok_gold"

    return {
        "studio_schema": 3,
        "template_id": str(raw.get("template_id") or uuid.uuid4().hex).strip(),
        "name": name or "Phong cách mới",
        "category": cat,
        "pinned": bool(raw.get("pinned", False)),
        "preview_ref": str(raw.get("preview_ref") or "").strip(),
        "palette_colors": [str(c) for c in palette[:4]],
        # Lớp 1: Art & Render Engine
        "style_lock_enabled": bool(raw.get("style_lock_enabled", True)),
        "style_lock_text": str(raw.get("style_lock_text") or "").strip(),
        # Lớp 2: DOP Camera & Lens Rig
        "camera_enabled": camera_enabled,
        "camera_lens": _pick_str("camera_lens"),
        "camera_movement": _pick_str("camera_movement"),
        "camera_fps": _pick_str("camera_fps"),
        # Lớp 3: Lighting & Color Grade
        "lighting_enabled": lighting_enabled,
        "lighting_mood": _pick_str("lighting_mood"),
        "color_palette_text": _pick_str("color_palette_text"),
        # Lớp 4: Character, Environment, Acting Motion & Negative Shield
        "char_lock_enabled": bool(raw.get("char_lock_enabled", bool((raw.get("char_lock_text") or "").strip()))),
        "char_lock_text": str(raw.get("char_lock_text") or "").strip(),
        "bg_lock_enabled": bool(raw.get("bg_lock_enabled", bool((raw.get("bg_lock_text") or "").strip()))),
        "bg_lock_text": str(raw.get("bg_lock_text") or "").strip(),
        "motion_enabled": motion_enabled,
        "motion_lock_text": _pick_str("motion_lock_text"),
        "scene_prompt_prefix_enabled": bool(raw.get("scene_prompt_prefix_enabled", False)),
        "scene_prompt_prefix_text": str(raw.get("scene_prompt_prefix_text") or "").strip(),
        "video_prompt_sample_enabled": bool(raw.get("video_prompt_sample_enabled", False)),
        "video_prompt_sample_text": str(raw.get("video_prompt_sample_text") or "").strip(),
        "negative_enabled": neg_enabled,
        "negative_text": neg_txt,
        # Lớp 5: Post-Production FFmpeg Color LUT, Grain, Letterbox & Subtitle Sync
        "post_enabled": post_enabled,
        "post_grade_preset": post_grade,
        "post_film_grain": _pick_bool("post_film_grain", False),
        "post_letterbox": _pick_bool("post_letterbox", False),
        "default_sub_preset": sub_preset,
    }


def load_enriched_style_templates() -> List[Dict[str, Any]]:
    data = _read_json(STYLE_FILE, {"schema_version": 3, "templates": []})
    raw_list = data.get("templates", []) if isinstance(data, dict) else []
    seeded_ids = set(data.get("seeded_builtins", [])) if isinstance(data, dict) and isinstance(data.get("seeded_builtins"), list) else set()
    changed = (data.get("schema_version") != 3) if isinstance(data, dict) else True
    out: List[Dict[str, Any]] = []
    existing_ids = set()
    existing_names = set()
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        norm = normalize_style_template(item)
        if item.get("studio_schema") != 3:
            changed = True
        out.append(norm)
        existing_ids.add(norm["template_id"])
        existing_names.add(norm["name"])

    for seed in BUILTIN_SEED_TEMPLATES:
        sid = seed["template_id"]
        sname = seed["name"]
        if sid not in existing_ids and sname not in existing_names and sid not in seeded_ids:
            norm_seed = normalize_style_template(seed)
            # Chèn ngay đầu nhóm category tương ứng để dễ thấy trên Lookbook & Dropdown
            insert_idx = next((idx for idx, t in enumerate(out) if t.get("category") == norm_seed["category"]), len(out))
            out.insert(insert_idx, norm_seed)
            existing_ids.add(sid)
            existing_names.add(sname)
            seeded_ids.add(sid)
            changed = True
        elif sid in existing_ids and sid not in seeded_ids:
            seeded_ids.add(sid)
            changed = True

    if changed and out:
        _write_json(STYLE_FILE, {"schema_version": 3, "seeded_builtins": sorted(seeded_ids), "templates": out})
    return out


def load_set_bank() -> List[Dict[str, Any]]:
    if not SET_BANK_FILE.exists():
        _write_json(SET_BANK_FILE, DEFAULT_STANDING_SETS)
        return list(DEFAULT_STANDING_SETS)
    items = _read_json(SET_BANK_FILE, [])
    if not isinstance(items, list):
        return []
    existing_ids = {str(s.get("id") or "") for s in items if isinstance(s, dict)}
    added = False
    for def_set in DEFAULT_STANDING_SETS:
        if def_set["id"] == "set_drone_sky_arena" and def_set["id"] not in existing_ids:
            items.append(dict(def_set))
            added = True
    if added:
        _write_json(SET_BANK_FILE, items)
    return items


def load_sets_by_ids(set_ids: Optional[List[str]]) -> List[Dict[str, Any]]:
    if not set_ids:
        return []
    want = {str(x).strip() for x in set_ids if str(x).strip()}
    if not want:
        return []
    return [s for s in load_set_bank() if str(s.get("id") or "") in want]


def resolve_character_ref_and_outfit(char: Dict[str, Any]) -> Tuple[str, str]:
    """
    Trả về (ref_filename, outfit_description) đang kích hoạt của diễn viên.
    Nếu bộ đồ trong Tủ Phục Trang đã được Thử Đồ Nhanh (có ảnh `w['ref']` riêng), ưu tiên dùng ảnh bộ đồ đó!
    """
    base_ref = str(char.get("ref") or "").strip()
    base_outfit = str(char.get("clothing") or "").strip()
    wardrobes = char.get("wardrobes")
    active_id = str(char.get("active_wardrobe_id") or "").strip()
    if isinstance(wardrobes, list) and active_id:
        found = next((w for w in wardrobes if isinstance(w, dict) and str(w.get("id") or "") == active_id), None)
        if found:
            w_outfit = str(found.get("clothing") or "").strip() or base_outfit
            w_ref = str(found.get("ref") or "").strip() or base_ref
            return w_ref, w_outfit
    return base_ref, base_outfit


def resolve_character_outfit(char: Dict[str, Any]) -> str:
    return resolve_character_ref_and_outfit(char)[1]


# ==============================================================================
# 2. BỘ BIÊN DỊCH LỆNH PHIM TRƯỜNG DÙNG CHUNG TOÀN HỆ THỐNG (PROMPT COMPILER)
# ==============================================================================

def compile_studio_locks(
    style_tpl: Optional[Dict[str, Any]],
    characters: Optional[List[Dict[str, Any]]] = None,
    standing_sets: Optional[List[Dict[str, Any]]] = None,
    media_kind: str = "video",  # "video" | "image"
    include_char_refs: bool = True,
) -> Dict[str, Any]:
    prefix_parts: List[str] = []
    suffix_parts: List[str] = []
    merged_refs: List[str] = []

    if style_tpl:
        tpl = normalize_style_template(style_tpl) if style_tpl.get("studio_schema") != 3 else style_tpl
        if tpl.get("style_lock_enabled") and tpl.get("style_lock_text"):
            prefix_parts.append(f"STYLE LOCK: {tpl['style_lock_text'].strip()}")

        if tpl.get("camera_enabled"):
            cam_bits: List[str] = []
            if tpl.get("camera_lens"):
                cam_bits.append(f"Lens: {tpl['camera_lens'].strip()}")
            if media_kind == "video":
                if tpl.get("camera_movement"):
                    cam_bits.append(f"Camera movement: {tpl['camera_movement'].strip()}")
                if tpl.get("camera_fps"):
                    cam_bits.append(f"Cadence: {tpl['camera_fps'].strip()}")
            if cam_bits:
                prefix_parts.append("CAMERA & DOP RIG: " + "; ".join(cam_bits) + ".")

        if tpl.get("lighting_enabled"):
            light_bits: List[str] = []
            if tpl.get("lighting_mood"):
                light_bits.append(tpl["lighting_mood"].strip())
            if tpl.get("color_palette_text"):
                light_bits.append(f"Color palette: {tpl['color_palette_text'].strip()}")
            if light_bits:
                prefix_parts.append("LIGHTING & COLOR GRADE: " + " — ".join(light_bits) + ".")

        if tpl.get("char_lock_enabled") and tpl.get("char_lock_text"):
            prefix_parts.append(f"CHARACTER LOCK: {tpl['char_lock_text'].strip()}")

        if tpl.get("bg_lock_enabled") and tpl.get("bg_lock_text"):
            prefix_parts.append(f"ENVIRONMENT LOCK: {tpl['bg_lock_text'].strip()}")

        if media_kind == "video" and tpl.get("motion_enabled") and tpl.get("motion_lock_text"):
            suffix_parts.append(f"ACTING & MOTION PHYSICS: {tpl['motion_lock_text'].strip()}.")

        if tpl.get("negative_enabled") and tpl.get("negative_text"):
            suffix_parts.append(f"Avoid: {tpl['negative_text'].strip()}.")

    if standing_sets:
        set_descs: List[str] = []
        set_ref_specs: List[str] = []
        for st in standing_sets:
            if not isinstance(st, dict) or not st.get("name"):
                continue
            s_name = st["name"].strip()
            s_tag = st.get("tag") or _slug_tag(s_name, "SET")
            s_arch = (st.get("architecture") or "").strip()
            s_light = (st.get("lighting_time") or "").strip()
            s_props = (st.get("props_note") or "").strip()
            detail = ". ".join(
                x for x in (s_arch, f"Lighting: {s_light}" if s_light else "", f"Key props: {s_props}" if s_props else "") if x
            )
            if detail:
                set_descs.append(f"[{s_name} ({s_tag})]: {detail}")
            if st.get("ref"):
                ref_fn = str(st["ref"]).strip()
                set_ref_specs.append(f"{s_name} ({s_tag}) = {ref_fn}")
                if ref_fn not in merged_refs:
                    merged_refs.append(ref_fn)
        if set_descs:
            prefix_parts.append(
                "STANDING SET CONTINUITY (keep identical room/location geometry across scenes): " + " | ".join(set_descs)
            )
        if set_ref_specs and include_char_refs:
            prefix_parts.append(
                "SET PLATE REFERENCES: "
                + "; ".join(set_ref_specs)
                + ". Match the exact architecture, layout, and lighting of the reference set plate."
            )

    if characters and include_char_refs:
        char_specs: List[str] = []
        for c in characters:
            if not isinstance(c, dict) or not c.get("name"):
                continue
            ref_fn, outfit = resolve_character_ref_and_outfit(c)
            if ref_fn:
                if ref_fn not in merged_refs:
                    merged_refs.append(ref_fn)
                char_specs.append(
                    f"{c['name']} ({c.get('tag') or 'CHAR'}) = {ref_fn}" + (f" [Wardrobe: {outfit}]" if outfit else "")
                )
            elif outfit:
                char_specs.append(f"{c['name']} ({c.get('tag') or 'CHAR'}) [Wardrobe: {outfit}]")
        if char_specs:
            has_custom_wardrobe = any("[Wardrobe:" in cs for cs in char_specs)
            if has_custom_wardrobe:
                prefix_parts.append(
                    "CHARACTER FACE LOCK & SPECIFIED WARDROBE: "
                    + "; ".join(char_specs)
                    + ". Preserve 100% of their exact facial features, gender, age, and hairstyle from the reference portrait, while dressing them strictly in the specified [Wardrobe] (completely replacing any casual everyday clothes or room background in the reference photo)."
                )
            else:
                prefix_parts.append(
                    "CHARACTER REFERENCES: "
                    + "; ".join(char_specs)
                    + ". Preserve their exact facial identity, hair, age, and consistent wardrobe throughout."
                )

    return {
        "prefix": " ".join(p for p in prefix_parts if p),
        "suffix": " ".join(s for s in suffix_parts if s),
        "refs": merged_refs[:8],
    }


# ==============================================================================
# 3. AI STORYBOARD ĐẠO DIỄN PHÂN CẢNH ĐA BỐI CẢNH (MULTI-SET / MULTI-ACTOR)
# ==============================================================================

SHOT_TYPE_LABELS: Dict[str, str] = {
    "establishing_wide": "Wide establishing shot",
    "medium_action": "Medium tracking shot",
    "ots_dialogue": "Over-the-shoulder dialogue shot",
    "closeup_emotion": "Slow dolly push-in close-up",
    "insert_detail": "Cinematic macro/insert detail shot",
    "low_angle_hero": "Dramatic low-angle hero shot",
}


def _generate_ai_storyboard_plan(
    story_idea: str,
    scene_count: int,
    ratio: str,
    style_tpl: Optional[Dict[str, Any]],
    chars: List[Dict[str, Any]],
    sets: List[Dict[str, Any]],
) -> Tuple[bool, List[Dict[str, Any]]]:
    from backend import ai_service, database

    st = database.get_settings_dict()
    provider = st.get("ai_provider") or "gemini"
    model = st.get("ai_model") or "gemini-2.5-flash"
    api_key = st.get("_decrypted_api_key") or ""

    char_catalog = [
        {
            "id": c["id"],
            "name": c.get("name"),
            "tag": c.get("tag"),
            "wardrobe": resolve_character_outfit(c),
        }
        for c in chars
        if isinstance(c, dict) and c.get("id")
    ]
    set_catalog = [
        {
            "id": s["id"],
            "name": s.get("name"),
            "tag": s.get("tag"),
            "architecture": (s.get("architecture") or "")[:180],
        }
        for s in sets
        if isinstance(s, dict) and s.get("id")
    ]

    sys_prompt = (
        "You are a Master Film Director and Storyboard Artist for a Virtual Film Studio.\n"
        "Break the given story/script into progressive 10-second cinematic shots with varied camera grammar (wide establishing -> medium/OTS -> emotional close-up -> symbolic detail -> clean continuity).\n"
        "For EACH scene, assign which `char_ids` (from `available_characters`, empty list if pure scenery/insert) and which `set_id` (from `available_sets`, or empty string if outdoors/other) appear in that specific scene.\n"
        "Write vivid, concrete visual actions in Vietnamese or clear bilingual camera+Vietnamese action so the user can easily review and edit on the Storyboard.\n"
        "Return ONLY valid JSON matching this schema:\n"
        "{\n"
        '  "scenes": [\n'
        "    {\n"
        '      "scene_no": 1,\n'
        '      "shot_type": "establishing_wide | medium_action | ots_dialogue | closeup_emotion | insert_detail | low_angle_hero",\n'
        '      "set_id": "id from available_sets or empty string",\n'
        '      "char_ids": ["id from available_characters"],\n'
        '      "s02": "0-2s opening framing & action",\n'
        '      "s25": "2-5s main action / dialogue",\n'
        '      "s58": "5-8s emotional peak / camera push",\n'
        '      "s810": "8-10s settle movement",\n'
        '      "end_frame": "Clean final frame description to chain smoothly into next scene"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        f"Provide EXACTLY {scene_count} scenes. Aspect ratio: {ratio}."
    )

    usr_payload = json.dumps(
        {
            "story_idea": story_idea,
            "scene_count": scene_count,
            "aspect_ratio": ratio,
            "film_style": (style_tpl.get("name") if style_tpl else "") + " — " + ((style_tpl.get("style_lock_text") or "")[:240] if style_tpl else ""),
            "camera_rig": (style_tpl.get("camera_lens") or "") if style_tpl else "",
            "available_characters": char_catalog,
            "available_sets": set_catalog,
        },
        ensure_ascii=False,
    )

    valid_cids = {c["id"] for c in char_catalog}
    valid_sids = {s["id"] for s in set_catalog}

    try:
        raw = ai_service.call_llm(
            provider=provider,
            model=model,
            api_key=api_key,
            system_prompt=sys_prompt,
            user_prompt=usr_payload,
            json_mode=True,
        )
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(raw or "").strip(), flags=re.IGNORECASE)
        m = re.search(r"\{[\s\S]*\}", cleaned)
        if m:
            parsed = json.loads(m.group(0))
            raw_scenes = parsed.get("scenes") if isinstance(parsed, dict) else None
            if isinstance(raw_scenes, list) and raw_scenes:
                out_scenes: List[Dict[str, Any]] = []
                for idx, item in enumerate(raw_scenes[:scene_count], start=1):
                    if not isinstance(item, dict):
                        continue
                    shot = str(item.get("shot_type") or "medium_action").strip()
                    if shot not in SHOT_TYPE_LABELS:
                        shot = "medium_action"
                    sid = str(item.get("set_id") or "").strip()
                    if sid not in valid_sids:
                        sid = set_catalog[0]["id"] if len(set_catalog) == 1 else ""
                    cids = [str(x).strip() for x in (item.get("char_ids") or []) if str(x).strip() in valid_cids]
                    if not cids and char_catalog:
                        cids = [char_catalog[0]["id"]]
                    out_scenes.append({
                        "scene_no": idx,
                        "shot_type": shot,
                        "set_id": sid,
                        "char_ids": cids,
                        "s02": str(item.get("s02") or "").strip(),
                        "s25": str(item.get("s25") or "").strip(),
                        "s58": str(item.get("s58") or "").strip(),
                        "s810": str(item.get("s810") or "").strip(),
                        "end_frame": str(item.get("end_frame") or "").strip(),
                    })
                if out_scenes:
                    return True, out_scenes
    except Exception:
        pass

    # Fallback đạo diễn cục bộ thông minh (hoạt động 100% kể cả khi chưa cấu hình API Key)
    sentences = [ln.strip() for ln in re.split(r"[\r\n]+|(?<=[\.\!\?\;])\s+", story_idea) if ln.strip()]
    if not sentences:
        sentences = [story_idea.strip() or "Câu chuyện điện ảnh"]

    shot_cycle = ["establishing_wide", "medium_action", "ots_dialogue", "closeup_emotion", "low_angle_hero"]
    fb_scenes: List[Dict[str, Any]] = []
    default_cids = [c["id"] for c in char_catalog[:2]]
    for i in range(scene_count):
        beat = sentences[i % len(sentences)]
        shot = shot_cycle[i % len(shot_cycle)]
        sid = set_catalog[i % len(set_catalog)]["id"] if set_catalog else ""
        fb_scenes.append({
            "scene_no": i + 1,
            "shot_type": shot,
            "set_id": sid,
            "char_ids": list(default_cids),
            "s02": f"{SHOT_TYPE_LABELS[shot]}: Mở khung hình bối cảnh và tâm trạng nhân vật cho tình huống \"{beat[:95]}\"",
            "s25": f"Nhân vật diễn xuất trực diện hành động & cảm xúc cốt lõi: \"{beat[:120]}\"",
            "s58": "Máy quay đẩy nhẹ vào biểu cảm ánh mắt và cử chỉ cao trào chân thực",
            "s810": "Chuyển động máy êm ái thu về bố cục cân đối",
            "end_frame": "Nhân vật và ánh sáng bối cảnh giữ ổn định sắc nét để nối mượt sang cảnh kế tiếp",
        })
    return False, fb_scenes


# ==============================================================================
# 4. TRÍCH XUẤT KHUNG HÌNH & AI STYLE CLONER (ẢNH MẪU / MP4 / LINK ĐỐI THỦ)
# ==============================================================================

def _probe_video_duration(video_path: Path) -> float:
    ffprobe = _get_bin("ffprobe")
    try:
        out = subprocess.check_output(
            [
                ffprobe, "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
            timeout=15,
        )
        return max(0.0, float(out.decode("utf-8", errors="ignore").strip() or 0.0))
    except Exception:
        return 0.0


def _extract_representative_frames(video_path: Path, out_dir: Path, count: int = 3) -> List[Path]:
    ffmpeg = _get_bin("ffmpeg")
    dur = _probe_video_duration(video_path)
    ratios = [0.15, 0.50, 0.82] if count >= 3 else [0.25]
    frames: List[Path] = []
    for idx, r in enumerate(ratios[:count]):
        ts = max(0.2, dur * r) if dur > 1.0 else idx * 1.5
        out_jpg = out_dir / f"frame_{idx + 1}.jpg"
        cmd = [
            ffmpeg, "-y",
            "-ss", f"{ts:.2f}",
            "-i", str(video_path),
            "-frames:v", "1",
            "-vf", "scale='min(1280,iw)':-2",
            "-q:v", "3",
            str(out_jpg),
        ]
        try:
            subprocess.run(cmd, capture_output=True, creationflags=_CREATE_NO_WINDOW, timeout=30)
            if out_jpg.is_file() and out_jpg.stat().st_size > 512:
                frames.append(out_jpg)
        except Exception:
            continue
    return frames


def _analyze_style_dna_with_ai(
    frame_paths: List[Path],
    hint_name: str = "",
    user_note: str = "",
    video_meta_title: str = "",
) -> Dict[str, Any]:
    from backend import ai_service, database

    st = database.get_settings_dict()
    provider = st.get("ai_provider") or "gemini"
    model = st.get("ai_model") or "gemini-2.5-flash"
    api_key = st.get("_decrypted_api_key") or ""

    sys_prompt = (
        "You are an Academy-Award winning Cinematographer (DOP), Production Designer, and AI Video Prompt Architect for Meta Muse AI.\n"
        "Analyze the attached visual reference frame(s) and reverse-engineer their complete Virtual Film Studio DNA so every future 10-second video generated with this preset matches the exact visual medium, lighting, lens, color palette, character rendering, motion physics, and post-production grade.\n"
        "Return ONLY valid JSON with these exact keys:\n"
        "{\n"
        '  "name": "Tên phong cách ngắn gọn bằng tiếng Việt (3-7 từ, hấp dẫn, dễ nhớ)",\n'
        '  "category": "One of: animal_viral | stickman | viral | vn_asian | cinema_scifi | horror | knowledge_news | anim_art | custom",\n'
        '  "palette_colors": ["#hex1", "#hex2", "#hex3", "#hex4"],\n'
        '  "style_lock_text": "Detailed English visual medium & rendering lock (60-110 words: medium, surface textures, shading, atmosphere, composition style, explicit NOT-clauses to prevent style drift)",\n'
        '  "camera_lens": "English focal length, lens type & depth-of-field spec",\n'
        '  "camera_movement": "English signature camera rig & movement style",\n'
        '  "camera_fps": "English frame cadence & motion blur feel",\n'
        '  "lighting_mood": "English key/fill/rim lighting setup & atmospheric light",\n'
        '  "color_palette_text": "English descriptive color grading palette",\n'
        '  "char_lock_text": "English rule for rendering characters/faces/materials consistently in this style (30-60 words)",\n'
        '  "bg_lock_text": "English rule for environment/background architecture & set dressing",\n'
        '  "motion_lock_text": "English rule for acting subtlety, cloth/hair physics, and animation cadence",\n'
        '  "negative_text": "Comma-separated English negative exclusions",\n'
        '  "post_grade_preset": "One of: none | cinema_teal_amber | wuxia_jade_gold | vn_golden_nostalgia | ink_wash_bw | noir_thriller | vibrant_pop_3d | night_neon_glow",\n'
        '  "post_film_grain": false,\n'
        '  "default_sub_preset": "One of: tiktok_gold | capcut_pop | cinema_warm | neon_drama | healing_box | news_k94"\n'
        "}"
    )

    user_bits = ["Reverse-engineer the complete Virtual Film Studio DNA from the attached reference frame(s)."]
    if hint_name:
        user_bits.append(f"Preferred Vietnamese style name hint: {hint_name}")
    if video_meta_title:
        user_bits.append(f"Source video title context (for genre awareness only, do not copy plot): {video_meta_title[:160]}")
    if user_note:
        user_bits.append(f"Director's special focus note: {user_note}")

    raw_resp = ai_service.call_llm(
        provider=provider,
        model=model,
        api_key=api_key,
        system_prompt=sys_prompt,
        user_prompt="\n".join(user_bits),
        image_paths=frame_paths[:3],
        json_mode=True,
    )

    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(raw_resp or "").strip(), flags=re.IGNORECASE)
    m = re.search(r"\{[\s\S]*\}", cleaned)
    if not m:
        raise RuntimeError("AI không trả về cấu trúc JSON hợp lệ.")
    parsed = json.loads(m.group(0))
    if not isinstance(parsed, dict):
        raise RuntimeError("Dữ liệu DNA phong cách không hợp lệ.")
    if hint_name.strip():
        parsed["name"] = hint_name.strip()
    return parsed


# ==============================================================================
# 5. VẼ CHARACTER SHEET 3 GÓC / THỬ ĐỒ NHANH / BỐI CẢNH TRỰC TIẾP TRÊN MUSE
# ==============================================================================

def _watch_muse_image_task_bg(
    watch_id: str,
    task_id: str,
    target_type: str,
    target_id: str,
    gen_variant: str = "portrait",
    wardrobe_id: str = "",
) -> None:
    from backend import database

    deadline = time.time() + 1800
    while time.time() < deadline:
        time.sleep(2.5)
        status_val = ""
        out_file = ""
        err_val = ""
        try:
            with database._db_lock:
                conn = database.get_conn()
                try:
                    row = conn.execute(
                        "SELECT status, output_file, error FROM tasks WHERE id = ?",
                        (task_id,),
                    ).fetchone()
                    if row:
                        status_val = str(row[0] or "")
                        out_file = str(row[1] or "")
                        err_val = str(row[2] or "")
                finally:
                    conn.close()
        except Exception:
            continue

        with _watcher_lock:
            if watch_id in _active_gen_watchers:
                _active_gen_watchers[watch_id]["status"] = status_val or "running"

        if status_val == "done" and out_file and os.path.isfile(out_file):
            src_p = Path(out_file)
            ext = src_p.suffix.lower() if src_p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".png"
            try:
                if target_type in ("character", "set"):
                    database.REFS_DIR.mkdir(parents=True, exist_ok=True)
                    prefix = "SHEET5V" if gen_variant in ("turnaround_5view", "turnaround_3view") else ("TRYON" if gen_variant == "wardrobe_tryon" else ("CHAR" if target_type == "character" else "SET"))
                    ref_fn = f"{prefix}_{uuid.uuid4().hex[:8]}{ext}"
                    shutil.copy2(str(src_p), str(database.REFS_DIR / ref_fn))

                    if target_type == "character":
                        chars = _read_json(CHAR_BANK_FILE, [])
                        if isinstance(chars, list):
                            for c in chars:
                                if c.get("id") == target_id:
                                    if gen_variant == "wardrobe_tryon" and wardrobe_id:
                                        # Lưu ảnh riêng cho đúng bộ đồ vừa thử, đồng thời giữ ảnh gốc làm mặt chuẩn
                                        w_list = list(c.get("wardrobes") or [])
                                        for w in w_list:
                                            if isinstance(w, dict) and w.get("id") == wardrobe_id:
                                                w["ref"] = ref_fn
                                                break
                                        c["wardrobes"] = w_list
                                        c["active_wardrobe_id"] = wardrobe_id
                                        if not c.get("ref"):
                                            c["ref"] = ref_fn
                                    else:
                                        cur_ref = str(c.get("ref") or "").strip()
                                        if gen_variant in ("turnaround_5view", "turnaround_3view"):
                                            if cur_ref and not (cur_ref.upper().startswith("SHEET3V_") or cur_ref.upper().startswith("SHEET5V_")):
                                                c["portrait_backup_ref"] = cur_ref
                                            c["sheet_3view_ref"] = ref_fn
                                        c["ref"] = ref_fn
                                        c["is_3view_sheet"] = (gen_variant in ("turnaround_5view", "turnaround_3view"))
                                    c["gen_status"] = "ready"
                                    break
                            _write_json(CHAR_BANK_FILE, chars)
                    else:
                        sets = load_set_bank()
                        for s in sets:
                            if s.get("id") == target_id:
                                s["ref"] = ref_fn
                                break
                        _write_json(SET_BANK_FILE, sets)

                    with _watcher_lock:
                        if watch_id in _active_gen_watchers:
                            _active_gen_watchers[watch_id].update({"status": "done", "ref": ref_fn})
                elif target_type == "style_preview":
                    STYLE_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
                    prev_fn = f"sty_{target_id[:12]}_{uuid.uuid4().hex[:5]}{ext}"
                    shutil.copy2(str(src_p), str(STYLE_PREVIEW_DIR / prev_fn))
                    templates = load_enriched_style_templates()
                    for t in templates:
                        if t.get("template_id") == target_id:
                            t["preview_ref"] = prev_fn
                            break
                    _write_json(STYLE_FILE, {"schema_version": 3, "templates": templates})
                    with _watcher_lock:
                        if watch_id in _active_gen_watchers:
                            _active_gen_watchers[watch_id].update({"status": "done", "ref": prev_fn})
            except Exception as e:
                with _watcher_lock:
                    if watch_id in _active_gen_watchers:
                        _active_gen_watchers[watch_id].update({"status": "failed", "error": str(e)})
            return

        if status_val in ("failed", "cancelled"):
            with _watcher_lock:
                if watch_id in _active_gen_watchers:
                    _active_gen_watchers[watch_id].update({"status": "failed", "error": err_val or "Tác vụ tạo ảnh thất bại."})
            return


# ==============================================================================
# 6. ĐĂNG KÝ API ROUTES PHIM TRƯỜNG LÊN FASTAPI APP
# ==============================================================================

def register_film_studio_routes(app: FastAPI) -> None:
    from backend import database, muse_worker, server

    try:
        load_enriched_style_templates()
        load_set_bank()
    except Exception:
        pass

    @app.get("/api/hhd/studio/media/{filename}")
    async def api_get_studio_media(filename: str):
        safe_name = os.path.basename(filename)
        for folder in (STYLE_PREVIEW_DIR, database.REFS_DIR):
            cand = folder / safe_name
            if cand.is_file():
                return FileResponse(str(cand))
        raise HTTPException(status_code=404, detail="Không tìm thấy ảnh xem trước.")

    @app.get("/api/hhd/studio/grade-presets")
    async def api_get_grade_presets():
        return {
            "ok": True,
            "presets": [{"id": k, "label": v["label"]} for k, v in FFMPEG_GRADE_PRESETS.items()],
        }

    @app.post("/api/hhd/studio/reveal-ref")
    async def api_reveal_studio_ref(request: Request):
        body = await request.json()
        safe_name = os.path.basename(str(body.get("filename") or "").strip())
        if not safe_name:
            raise HTTPException(status_code=400, detail="Chưa có tệp ảnh tham chiếu.")
        target_file: Optional[Path] = None
        for folder in (database.REFS_DIR, STYLE_PREVIEW_DIR):
            cand = folder / safe_name
            if cand.is_file():
                target_file = cand.resolve()
                break
        if not target_file:
            raise HTTPException(status_code=404, detail="Không tìm thấy tệp ảnh trên ổ đĩa.")
        if os.name == "nt":
            subprocess.Popen(["explorer.exe", f"/select,{str(target_file)}"])
        return {"ok": True, "path": str(target_file)}

    @app.post("/api/hhd/studio/preview-scene-image")
    async def api_preview_scene_image(request: Request):
        body = await request.json()
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            raise HTTPException(status_code=400, detail="Nội dung phân cảnh trống.")
        refs = [str(r).strip() for r in (body.get("refs") or []) if str(r).strip()][:8]
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"
        scene_no = int(body.get("scene_no") or 1)

        img_prompt = (
            re.sub(r"^Create an exactly \d+-second cinematic (?:video|scene)[^.]*\.\s*", "", prompt, flags=re.IGNORECASE)
            + f" Single high-resolution cinematic storyboard concept frame, {ratio} composition, no text, no watermark."
        )
        now = database.now_iso()
        batch_id = f"batch_sbprev_{uuid.uuid4().hex[:8]}"
        task_id = f"task_{uuid.uuid4().hex[:10]}"
        out_dir = OUTPUTS_DIR / "Storyboard_Concepts"
        out_dir.mkdir(parents=True, exist_ok=True)

        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute(
                    """
                    INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                    VALUES (?, 'image', NULL, ?, 1, 30, ?, ?, 0, ?)
                    """,
                    (batch_id, ratio, str(out_dir), now, f"[Storyboard Cảnh #{scene_no}]"),
                )
                seq_no = server._next_task_seq(conn)
                conn.execute(
                    """
                    INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived)
                    VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0)
                    """,
                    (task_id, batch_id, seq_no, img_prompt, json.dumps(refs, ensure_ascii=False), now, now),
                )
                conn.commit()
            finally:
                conn.close()

        qm = muse_worker.queue_manager
        if not qm.running:
            try:
                qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
            except Exception:
                pass

        database.log_event(f"[Storyboard] Đã đẩy lệnh vẽ thử Ảnh Concept cho Cảnh #{scene_no} sang Muse Image.", "info")
        return {"ok": True, "task_id": task_id, "batch_id": batch_id}

    # --- SET BANK CRUD ---
    @app.get("/api/hhd/studio/set-bank")
    async def api_get_set_bank():
        return {"ok": True, "sets": load_set_bank()}

    @app.post("/api/hhd/studio/set-bank")
    async def api_save_set_bank(request: Request):
        body = await request.json()
        name = str(body.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Vui lòng nhập tên bối cảnh phim trường.")
        tag = _slug_tag(body.get("tag") or name, "SET")
        architecture = str(body.get("architecture") or "").strip()
        lighting_time = str(body.get("lighting_time") or "").strip()
        props_note = str(body.get("props_note") or "").strip()
        image_b64 = str(body.get("image_base64") or "")
        image_ext = str(body.get("image_ext") or ".png").lower()
        if not image_ext.startswith("."):
            image_ext = "." + image_ext
        if image_ext not in (".png", ".jpg", ".jpeg", ".webp"):
            image_ext = ".png"

        ref_filename = str(body.get("ref") or "").strip()
        if image_b64:
            if "," in image_b64:
                image_b64 = image_b64.split(",", 1)[1]
            raw_bytes = base64.b64decode(image_b64)
            database.REFS_DIR.mkdir(parents=True, exist_ok=True)
            ref_filename = f"{tag}_{uuid.uuid4().hex[:6]}{image_ext}"
            (database.REFS_DIR / ref_filename).write_bytes(raw_bytes)

        sets = load_set_bank()
        set_id = str(body.get("id") or "").strip() or f"set_{uuid.uuid4().hex[:8]}"
        new_set = {
            "id": set_id,
            "name": name,
            "tag": tag,
            "ref": ref_filename,
            "architecture": architecture,
            "lighting_time": lighting_time,
            "props_note": props_note,
            "created_at": database.now_iso(),
        }
        replaced = False
        for idx, s in enumerate(sets):
            if s.get("id") == set_id:
                if not ref_filename and s.get("ref"):
                    new_set["ref"] = s["ref"]
                sets[idx] = new_set
                replaced = True
                break
        if not replaced:
            sets.insert(0, new_set)

        _write_json(SET_BANK_FILE, sets)
        return {"ok": True, "set": new_set, "sets": sets}

    @app.delete("/api/hhd/studio/set-bank/{set_id}")
    async def api_delete_set_bank(set_id: str):
        sets = [s for s in load_set_bank() if str(s.get("id") or "") != set_id]
        _write_json(SET_BANK_FILE, sets)
        return {"ok": True, "sets": sets}

    # --- UPLOAD ẢNH PREVIEW CHO PHONG CÁCH ---
    @app.post("/api/hhd/studio/style-preview")
    async def api_upload_style_preview(request: Request):
        body = await request.json()
        tpl_id = str(body.get("template_id") or "").strip()
        image_b64 = str(body.get("image_base64") or "")
        image_ext = str(body.get("image_ext") or ".jpg").lower()
        if not tpl_id or not image_b64:
            raise HTTPException(status_code=400, detail="Thiếu mã phong cách hoặc dữ liệu ảnh.")
        if not image_ext.startswith("."):
            image_ext = "." + image_ext
        if image_ext not in (".png", ".jpg", ".jpeg", ".webp"):
            image_ext = ".jpg"
        if "," in image_b64:
            image_b64 = image_b64.split(",", 1)[1]
        raw_bytes = base64.b64decode(image_b64)
        STYLE_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
        prev_fn = f"sty_{tpl_id[:12]}_{uuid.uuid4().hex[:5]}{image_ext}"
        (STYLE_PREVIEW_DIR / prev_fn).write_bytes(raw_bytes)

        templates = load_enriched_style_templates()
        target_tpl = None
        for t in templates:
            if t.get("template_id") == tpl_id:
                t["preview_ref"] = prev_fn
                target_tpl = t
                break
        _write_json(STYLE_FILE, {"schema_version": 3, "templates": templates})
        return {"ok": True, "preview_ref": prev_fn, "template": target_tpl, "templates": templates}

    # --- TỦ PHỤC TRANG NHÂN VẬT (WARDROBE SLOTS) ---
    @app.post("/api/hhd/studio/character-wardrobe")
    async def api_update_character_wardrobe(request: Request):
        body = await request.json()
        char_id = str(body.get("char_id") or "").strip()
        action = str(body.get("action") or "select").strip()  # "add" | "select" | "delete"
        chars = _read_json(CHAR_BANK_FILE, [])
        if not isinstance(chars, list):
            chars = []
        target = next((c for c in chars if str(c.get("id") or "") == char_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhân vật trong Ngân hàng.")

        wardrobes: List[Dict[str, Any]] = list(target.get("wardrobes") or [])
        if not wardrobes and target.get("clothing"):
            wardrobes.append({
                "id": "w_default",
                "label": "Mặc định",
                "clothing": str(target["clothing"]).strip(),
                "ref": str(target.get("ref") or "").strip(),
            })

        new_wid = ""
        if action == "add":
            label = str(body.get("label") or "").strip() or f"Trang phục #{len(wardrobes) + 1}"
            clothing = str(body.get("clothing") or "").strip()
            if not clothing:
                raise HTTPException(status_code=400, detail="Vui lòng nhập mô tả phục trang.")
            new_wid = f"w_{uuid.uuid4().hex[:6]}"
            wardrobes.append({"id": new_wid, "label": label, "clothing": clothing, "ref": ""})
            target["wardrobes"] = wardrobes
            target["active_wardrobe_id"] = new_wid
            target["clothing"] = clothing
        elif action == "select":
            wid = str(body.get("wardrobe_id") or "").strip()
            target["wardrobes"] = wardrobes
            target["active_wardrobe_id"] = wid
            chosen = next((w for w in wardrobes if w.get("id") == wid), None)
            if chosen and chosen.get("clothing"):
                target["clothing"] = chosen["clothing"]
        elif action == "delete":
            wid = str(body.get("wardrobe_id") or "").strip()
            wardrobes = [w for w in wardrobes if w.get("id") != wid]
            target["wardrobes"] = wardrobes
            if target.get("active_wardrobe_id") == wid:
                target["active_wardrobe_id"] = wardrobes[0]["id"] if wardrobes else ""
                if wardrobes:
                    target["clothing"] = wardrobes[0]["clothing"]

        _write_json(CHAR_BANK_FILE, chars)
        return {"ok": True, "wardrobe_id": new_wid, "character": target, "characters": chars}

    # --- VẼ PHÁC THẢO / CHARACTER SHEET 3 GÓC / THỬ ĐỒ NHANH / BỐI CẢNH TRÊN MUSE ---
    @app.post("/api/hhd/studio/generate-ref-on-muse")
    async def api_generate_ref_on_muse(request: Request):
        body = await request.json()
        target_type = str(body.get("target_type") or "").strip()  # "character" | "set" | "style_preview"
        target_id = str(body.get("target_id") or "").strip()
        gen_variant = str(body.get("gen_variant") or "portrait").strip()  # "portrait" | "turnaround_3view" | "wardrobe_tryon"
        wardrobe_id = str(body.get("wardrobe_id") or "").strip()
        tpl_id = str(body.get("template_id") or "").strip()
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"

        templates = load_enriched_style_templates()
        tpl = next((t for t in templates if tpl_id and t.get("template_id") == tpl_id), None)
        style_lock = (
            (tpl.get("style_lock_text") or "").strip()
            if tpl
            else "Photorealistic live-action cinematic film still, natural human skin texture, ultra-detailed 8K"
        )
        light_lock = (tpl.get("lighting_mood") or "").strip() if tpl else ""

        task_refs: List[str] = []
        title_label = "Studio_Concept"

        if target_type == "character":
            chars = _read_json(CHAR_BANK_FILE, [])
            ch = next((c for c in (chars if isinstance(chars, list) else []) if c.get("id") == target_id), None)
            if not ch:
                raise HTTPException(status_code=404, detail="Không tìm thấy diễn viên.")
            if wardrobe_id and isinstance(ch.get("wardrobes"), list):
                w_obj = next((w for w in ch["wardrobes"] if isinstance(w, dict) and w.get("id") == wardrobe_id), None)
                outfit = str((w_obj or {}).get("clothing") or resolve_character_outfit(ch) or "").strip()
            else:
                wardrobe_id = str(ch.get("active_wardrobe_id") or "").strip()
                outfit = str(resolve_character_outfit(ch) or "").strip()

            bkp_face_ref = str(ch.get("portrait_backup_ref") or "").strip()
            cur_face_ref = str(ch.get("ref") or "").strip()
            if bkp_face_ref and (database.REFS_DIR / bkp_face_ref).is_file():
                base_face_ref = bkp_face_ref
            else:
                base_face_ref = cur_face_ref
            char_rule = (tpl.get("char_lock_text") or "").strip() if tpl else ""

            from hhd_core.char_hub import (
                _detect_image_style_preset,
                _get_style_prompt_clause,
                _build_turnaround_5view_prompt,
            )

            style_preset = str(ch.get("style_preset") or "auto").strip().lower()
            custom_style_desc = ""
            if style_preset in ("", "auto") and base_face_ref and (database.REFS_DIR / base_face_ref).is_file():
                detected_st, custom_style_desc = _detect_image_style_preset(database.REFS_DIR / base_face_ref)
                if detected_st:
                    style_preset = detected_st
            is_realistic = style_preset in ("realistic", "photorealistic", "nguoi_that")
            style_clause = _get_style_prompt_clause(style_preset, custom_desc=custom_style_desc)

            if gen_variant in ("turnaround_5view", "turnaround_3view"):
                ratio = "16:9"
                if base_face_ref and (database.REFS_DIR / base_face_ref).is_file():
                    task_refs = [base_face_ref]
                    prompt = _build_turnaround_5view_prompt(
                        src_face_ref=base_face_ref,
                        style_preset=style_preset,
                        en_age="",
                        en_cloth=outfit if outfit and outfit != "signature cinematic outfit" else "",
                        custom_desc=custom_style_desc,
                    )
                else:
                    use_outfit = outfit or "signature outfit"
                    prompt = (
                        f"STYLE LOCK: {style_lock}. "
                        + (f"CHARACTER LOCK: {char_rule}. " if char_rule else "")
                        + style_clause
                        + f"Master 5-View Character Turnaround & Model Reference Sheet (16:9 widescreen) of ONE single character ({ch['name']}) wearing {use_outfit}. "
                        "Show a master studio model layout on a clean neutral background matching the art style: "
                        "[PANEL 1 - Large Left]: Front-facing half-body (waist-up) view looking straight forward at the camera with a calm neutral expression; "
                        "[PANEL 2 - Top Center]: Left half-face angle close-up (left three-quarter facial view) capturing the cheekbone and features; "
                        "[PANEL 3 - Top Right]: Right half-face angle close-up (right three-quarter facial view) capturing the cheekbone and features; "
                        "[PANEL 4 - Bottom Center]: Full-body standing front view from head to toe showing complete outfit silhouette and footwear; "
                        "[PANEL 5 - Bottom Right]: Full-body standing back view seen from behind showing rear hairstyle, back silhouette, and footwear. "
                        "100% consistent across all 5 panels in the exact same art style. No text labels, no letters, no watermark, no split borders."
                    )
                title_label = f"✨ [5-View Sheet] {ch['name']}"
            elif gen_variant == "wardrobe_tryon":
                use_outfit = outfit or "signature outfit"
                if base_face_ref and (database.REFS_DIR / base_face_ref).is_file():
                    task_refs = [base_face_ref]
                    bg_phrase = (
                        "Waist-up to three-quarter body studio portrait in the EXACT SAME art style and medium, calm natural expression, clean solid plain neutral studio background, sharp focus, no color cast, no text, no watermark."
                        if is_realistic
                        else "Waist-up to three-quarter body character illustration in the EXACT SAME visual medium and art style as Attachment #1, matching facial expression, clean solid plain background matching Attachment #1, crisp lines, no text, no watermark."
                    )
                    prompt = (
                        f"CHARACTER REFERENCES: Attachment #1 ({base_face_ref}) = Master Character Reference. "
                        + style_clause
                        + f"IDENTITY & ANATOMY LOCK: Preserve 100% of the exact character identity, facial expression, eyes, hair color and hairstyle, "
                        f"and all distinctive character or fantasy features (such as pointy elf/fairy ears, wings, tail, horns if present) from Attachment #1 ({base_face_ref}). "
                        f"VIRTUAL WARDROBE FITTING: Dress this exact same character in the following outfit: {use_outfit}. "
                        + bg_phrase
                    )
                else:
                    prompt = (
                        f"STYLE LOCK: {style_lock}. "
                        + (f"CHARACTER LOCK: {char_rule}. " if char_rule else "")
                        + style_clause
                        + f"Character casting reference of {ch['name']}, now dressed in this exact new wardrobe: {use_outfit}. "
                        "Three-quarter upper-to-full body studio casting portrait, clean neutral background, crisp costume textures, no text, no watermark."
                    )
                title_label = f"[Try-On] {ch['name']}"
            else:
                prompt = (
                    f"STYLE LOCK: {style_lock}. "
                    + (f"CHARACTER LOCK: {char_rule}. " if char_rule else "")
                    + f"Character casting reference portrait of {ch['name']}: {outfit}. "
                    "Clear expressive face and upper-body framing, clean uncluttered studio/cinematic background, consistent lighting, no text, no watermark."
                )
                title_label = f"[Casting] {ch['name']}"

        elif target_type == "set":
            sets = load_set_bank()
            st_obj = next((s for s in sets if s.get("id") == target_id), None)
            if not st_obj:
                raise HTTPException(status_code=404, detail="Không tìm thấy bối cảnh trong Kho Phim Trường.")
            prompt = (
                f"STYLE LOCK: {style_lock}. "
                f"Empty film studio standing set establishing plate (NO PEOPLE, NO CHARACTERS IN FRAME) for '{st_obj['name']}': "
                f"{st_obj.get('architecture') or st_obj['name']}. "
                + (f"Lighting: {st_obj.get('lighting_time') or light_lock}. " if (st_obj.get("lighting_time") or light_lock) else "")
                + (f"Key props: {st_obj.get('props_note')}. " if st_obj.get("props_note") else "")
                + "Wide architectural establishing shot, crisp spatial depth, no text, no watermark."
            )
            title_label = f"[Set Plate] {st_obj['name']}"
        elif target_type == "style_preview":
            if not tpl:
                raise HTTPException(status_code=404, detail="Không tìm thấy phong cách.")
            target_id = tpl["template_id"]
            prompt = (
                f"STYLE LOCK: {style_lock}. "
                + (f"Lens: {tpl.get('camera_lens')}. " if tpl.get("camera_lens") else "")
                + (f"Lighting: {tpl.get('lighting_mood')}. " if tpl.get("lighting_mood") else "")
                + "Iconic cinematic showcase masterpiece frame demonstrating the signature atmosphere, lighting, texture, and visual storytelling of this film style. No text, no watermark."
            )
            title_label = f"[Lookbook] {tpl['name']}"
        else:
            raise HTTPException(status_code=400, detail="Loại đối tượng vẽ phác thảo không hợp lệ.")

        now = database.now_iso()
        batch_id = f"batch_studio_{uuid.uuid4().hex[:8]}"
        task_id = f"task_{uuid.uuid4().hex[:10]}"
        out_dir = OUTPUTS_DIR / "Studio_Concepts"
        out_dir.mkdir(parents=True, exist_ok=True)

        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute(
                    """
                    INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                    VALUES (?, 'image', NULL, ?, 1, 30, ?, ?, 0, ?)
                    """,
                    (batch_id, ratio, str(out_dir), now, title_label),
                )
                seq_no = server._next_task_seq(conn)
                conn.execute(
                    """
                    INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived)
                    VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0)
                    """,
                    (task_id, batch_id, seq_no, prompt, json.dumps(task_refs, ensure_ascii=False), now, now),
                )
                conn.commit()
            finally:
                conn.close()

        qm = muse_worker.queue_manager
        if not qm.running:
            try:
                qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
            except Exception:
                pass

        watch_id = f"w_{uuid.uuid4().hex[:8]}"
        with _watcher_lock:
            _active_gen_watchers[watch_id] = {
                "watch_id": watch_id,
                "task_id": task_id,
                "target_type": target_type,
                "target_id": target_id,
                "gen_variant": gen_variant,
                "status": "queued",
                "ref": "",
                "error": "",
                "started_at": int(time.time()),
            }
        threading.Thread(
            target=_watch_muse_image_task_bg,
            args=(watch_id, task_id, target_type, target_id, gen_variant, wardrobe_id),
            daemon=True,
        ).start()

        database.log_event(f"[Phim Trường HHD] Đã gửi lệnh vẽ '{title_label}' sang Muse Image (Task {task_id}).", "info")
        return {"ok": True, "watch_id": watch_id, "task_id": task_id, "prompt": prompt}

    @app.get("/api/hhd/studio/gen-status/{watch_id}")
    async def api_get_studio_gen_status(watch_id: str):
        with _watcher_lock:
            info = dict(_active_gen_watchers.get(watch_id) or {})
        if not info:
            raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình vẽ.")
        return {"ok": True, **info}

    # --- AI STORYBOARD DIRECTOR: TỰ CHIA CẢNH & GÁN DIỄN VIÊN + BỐI CẢNH RIÊNG TỪNG CẢNH ---
    @app.post("/api/hhd/studio/ai-storyboard")
    async def api_generate_ai_storyboard(request: Request):
        body = await request.json()
        story_idea = str(body.get("story_idea") or "").strip()
        if not story_idea:
            raise HTTPException(status_code=400, detail="Vui lòng nhập ý tưởng câu chuyện hoặc kịch bản thô để AI Đạo diễn chia cảnh!")
        scene_count = max(2, min(25, int(body.get("scene_count") or 5)))
        ratio = body.get("ratio") if body.get("ratio") in ("9:16", "16:9") else "9:16"
        tpl_id = str(body.get("template_id") or "").strip()
        cand_cids = [str(x).strip() for x in (body.get("char_ids") or []) if str(x).strip()]
        cand_sids = [str(x).strip() for x in (body.get("set_ids") or []) if str(x).strip()]

        templates = load_enriched_style_templates()
        tpl = next((t for t in templates if t.get("template_id") == tpl_id), None)

        all_chars = _read_json(CHAR_BANK_FILE, [])
        if not isinstance(all_chars, list):
            all_chars = []
        use_chars = [c for c in all_chars if c.get("id") in set(cand_cids)] if cand_cids else all_chars

        all_sets = load_set_bank()
        use_sets = [s for s in all_sets if s.get("id") in set(cand_sids)] if cand_sids else all_sets

        ai_used, scenes = await asyncio.to_thread(
            _generate_ai_storyboard_plan,
            story_idea,
            scene_count,
            ratio,
            tpl,
            use_chars,
            use_sets,
        )
        return {"ok": True, "ai_generated": ai_used, "scenes": scenes}

    # --- AI STYLE CLONER: BÓC TÁCH DNA PHIM TRƯỜNG TỪ ẢNH / MP4 / LINK VIDEO ---
    @app.post("/api/hhd/studio/clone-style")
    async def api_clone_style_dna(
        source_mode: str = Form("upload"),
        video_url: str = Form(""),
        hint_name: str = Form(""),
        user_note: str = Form(""),
        auto_save: str = Form("true"),
        files: List[UploadFile] = File(default=[]),
    ):
        job_dir = STUDIO_TMP_DIR / f"clone_{int(time.time())}_{uuid.uuid4().hex[:5]}"
        job_dir.mkdir(parents=True, exist_ok=True)
        frame_paths: List[Path] = []
        meta_title = ""

        try:
            if source_mode == "url":
                clean_url = _validate_public_url(video_url.strip())
                ytdlp = _get_bin("yt-dlp")
                out_tpl = str(job_dir / "sample_%(id)s.%(ext)s")
                cmd = [
                    ytdlp, "--no-playlist", "--no-warnings",
                    "--ffmpeg-location", str(FFMPEG_BIN_DIR),
                    "-f", "mp4/best[ext=mp4]/best",
                    "-o", out_tpl,
                    clean_url,
                ]
                await asyncio.to_thread(
                    subprocess.run, cmd, capture_output=True, text=True, creationflags=_CREATE_NO_WINDOW, timeout=180
                )
                vid_file = next(
                    (f for f in sorted(job_dir.iterdir()) if f.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")),
                    None,
                )
                if not vid_file:
                    raise HTTPException(
                        status_code=400,
                        detail="Không tải được video từ đường link này. Bạn có thể chụp màn hình (Ctrl+V) dán thẳng vào khung Ảnh Mẫu để bóc tách ngay!",
                    )
                frame_paths = await asyncio.to_thread(_extract_representative_frames, vid_file, job_dir, 3)
                try:
                    meta_bytes = await asyncio.to_thread(
                        subprocess.check_output,
                        [ytdlp, "--no-playlist", "--dump-single-json", "--skip-download", clean_url],
                        stderr=subprocess.DEVNULL,
                        creationflags=_CREATE_NO_WINDOW,
                        timeout=20,
                    )
                    meta_title = str(json.loads(meta_bytes.decode("utf-8", errors="ignore")).get("title") or "")
                except Exception:
                    pass
            else:
                if not files:
                    raise HTTPException(status_code=400, detail="Vui lòng chọn ít nhất 1 ảnh khung hình hoặc file video MP4 mẫu.")
                for idx, uf in enumerate(files[:4]):
                    ext = os.path.splitext(uf.filename or "")[1].lower() or ".jpg"
                    raw_data = await uf.read()
                    if len(raw_data) > 250 * 1024 * 1024:
                        raise HTTPException(status_code=400, detail="Kích thước tệp mẫu vượt quá 250MB.")
                    saved_p = job_dir / f"in_{idx}{ext}"
                    saved_p.write_bytes(raw_data)
                    if ext in (".mp4", ".mov", ".mkv", ".webm", ".m4v"):
                        extracted = await asyncio.to_thread(_extract_representative_frames, saved_p, job_dir, 3)
                        frame_paths.extend(extracted)
                    elif ext in (".png", ".jpg", ".jpeg", ".webp"):
                        frame_paths.append(saved_p)

            if not frame_paths:
                raise HTTPException(status_code=400, detail="Không trích xuất được khung hình hợp lệ từ tệp mẫu.")

            try:
                dna = await asyncio.to_thread(
                    _analyze_style_dna_with_ai,
                    frame_paths[:3],
                    hint_name.strip(),
                    user_note.strip(),
                    meta_title,
                )
            except Exception as ai_err:
                raise HTTPException(
                    status_code=502,
                    detail=f"Không thể gọi AI Vision để bóc tách phong cách ({ai_err}). Hãy kiểm tra Gemini API Key hoặc 9Router trong mục Cài đặt!",
                ) from ai_err

            tpl_id = uuid.uuid4().hex
            best_frame = frame_paths[min(1, len(frame_paths) - 1)]
            STYLE_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
            prev_ext = best_frame.suffix.lower() if best_frame.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else ".jpg"
            prev_fn = f"sty_{tpl_id[:12]}_{uuid.uuid4().hex[:5]}{prev_ext}"
            shutil.copy2(str(best_frame), str(STYLE_PREVIEW_DIR / prev_fn))

            new_tpl = normalize_style_template({
                **dna,
                "studio_schema": 3,
                "template_id": tpl_id,
                "preview_ref": prev_fn,
                "pinned": True,
                "style_lock_enabled": True,
                "camera_enabled": True,
                "lighting_enabled": True,
                "post_enabled": True,
                "char_lock_enabled": bool(dna.get("char_lock_text")),
                "bg_lock_enabled": bool(dna.get("bg_lock_text")),
                "motion_enabled": bool(dna.get("motion_lock_text")),
                "negative_enabled": bool(dna.get("negative_text")),
            })

            templates = load_enriched_style_templates()
            if auto_save.lower() in ("true", "1", "yes"):
                templates.insert(0, new_tpl)
                _write_json(STYLE_FILE, {"schema_version": 3, "templates": templates})

            return {
                "ok": True,
                "saved": auto_save.lower() in ("true", "1", "yes"),
                "template": new_tpl,
                "templates": templates,
            }
        finally:
            shutil.rmtree(job_dir, ignore_errors=True)
