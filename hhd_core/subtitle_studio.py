# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Xưởng Thiết Kế Phụ Đề Động, Chữ Chạy & Đóng Dấu Kênh Pro (Libass / SRT Engine)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
Được tách mô-đun hóa từ hhd_voice_slide.py để tái sử dụng cho cả Voice-Slide, Auto-Movie và Hậu Kỳ.
"""

import os
import re
import json
import shutil
import hashlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from hhd_core import APP_DIR, DATA_DIR

BUNDLED_FONTS_DIR: Path = APP_DIR / "static" / "fonts"
SUB_DEFAULTS_FILE: Path = DATA_DIR / "voice_slide_subtitle_defaults.json"

SUBTITLE_PRESETS: Dict[str, Dict[str, Any]] = {
    "tiktok_gold": {
        "font_family": "Be Vietnam Pro",
        "primary_color": "#FFFFFF",
        "highlight_color": "#FFD700",
        "outline_color": "#000000",
        "outline_width": 4.5,
        "bg_box": False,
        "bg_opacity": 0.55,
        "anim_mode": "karaoke_sweep",
        "position": "tiktok_safe",
    },
    "capcut_pop": {
        "font_family": "Montserrat",
        "primary_color": "#FFFFFF",
        "highlight_color": "#34D399",
        "outline_color": "#000000",
        "outline_width": 4.8,
        "bg_box": False,
        "bg_opacity": 0.55,
        "anim_mode": "capcut_pop",
        "position": "tiktok_safe",
    },
    "cinema_warm": {
        "font_family": "Playfair Display",
        "primary_color": "#FEF3C7",
        "highlight_color": "#F59E0B",
        "outline_color": "#1C1917",
        "outline_width": 3.6,
        "bg_box": False,
        "bg_opacity": 0.50,
        "anim_mode": "typewriter",
        "position": "bottom",
    },
    "neon_drama": {
        "font_family": "Oswald",
        "primary_color": "#FFFFFF",
        "highlight_color": "#FF2E63",
        "outline_color": "#450A0A",
        "outline_width": 4.0,
        "bg_box": False,
        "bg_opacity": 0.60,
        "anim_mode": "neon_glow",
        "position": "tiktok_safe",
    },
    "healing_box": {
        "font_family": "Be Vietnam Pro",
        "primary_color": "#FEF9C3",
        "highlight_color": "#38BDF8",
        "outline_color": "#0F172A",
        "outline_width": 3.2,
        "bg_box": True,
        "bg_opacity": 0.64,
        "anim_mode": "static_fade",
        "position": "tiktok_safe",
    },
    "news_k94": {
        "font_family": "Oswald",
        "primary_color": "#FFFFFF",
        "highlight_color": "#FACC15",
        "outline_color": "#082F49",
        "outline_width": 3.8,
        "bg_box": True,
        "bg_opacity": 0.72,
        "anim_mode": "news_ticker",
        "position": "bottom",
    },
}

DEFAULT_SUBTITLE_STYLE: Dict[str, Any] = {
    "preset": "tiktok_gold",
    "font_family": "Be Vietnam Pro",
    "font_scale": 1.0,
    "position": "tiktok_safe",
    "anim_mode": "karaoke_sweep",
    "primary_color": "#FFFFFF",
    "highlight_color": "#FFD700",
    "outline_color": "#000000",
    "outline_width": 4.5,
    "bg_box": False,
    "bg_opacity": 0.55,
    "smart_chunking": True,
    "auto_keyword": True,
    "speaker_colors": False,
    "tiktok_safe_zone": True,
    "intro_hook_enabled": True,
    "intro_hook_text": "",
    "watermark_text": "",
    "watermark_pos": "top_right",
    "outro_cta_enabled": False,
    "outro_cta_text": "🔔 Nhấn Like & Đăng Ký kênh để đón xem phần tiếp theo!",
}

_SPEAKER_PALETTE = ["#FDE047", "#38BDF8", "#F472B6", "#34D399", "#C084FC", "#FB923C"]

_ALLOWED_FONTS = {
    "Be Vietnam Pro",
    "Montserrat",
    "Oswald",
    "Anton",
    "Playfair Display",
    "Segoe UI",
    "Tahoma",
    "Arial",
}

_VI_EMPHASIS_WORDS = {
    "bí", "mật", "kinh", "hoàng", "sốc", "cảnh", "báo", "chấn", "động", "không", "ngờ",
    "sự", "thật", "nhân", "quả", "báo", "ứng", "hối", "hận", "nước", "mắt", "máu",
    "tuyệt", "đối", "vĩnh", "viễn", "lập", "tức", "nguy", "hiểm", "chết", "lặng",
    "tỷ", "triệu", "nghìn", "ngàn", "đêm", "khuya", "cuối", "cùng", "duy", "nhất",
}

_VI_EMPHASIS_BIGRAMS = {
    "bí mật", "kinh hoàng", "không ngờ", "cảnh báo", "sự thật", "chấn động",
    "nhân quả", "báo ứng", "hối hận", "nước mắt", "tuyệt đối", "vĩnh viễn",
    "lập tức", "nguy hiểm", "chết lặng", "cuối cùng", "đáng sợ", "bất ngờ",
}


def clean_hex_color(val: Any, fallback: str = "#FFFFFF") -> str:
    s = str(val or "").strip().upper()
    if re.fullmatch(r"#[0-9A-F]{6}", s):
        return s
    if re.fullmatch(r"[0-9A-F]{6}", s):
        return "#" + s
    return fallback


def hex_to_ass_color(hex_color: str, alpha: int = 0) -> str:
    hx = clean_hex_color(hex_color, "#FFFFFF")[1:]
    rr, gg, bb = hx[0:2], hx[2:4], hx[4:6]
    aa = max(0, min(255, int(alpha)))
    return f"&H{aa:02X}{bb}{gg}{rr}"


def read_saved_subtitle_defaults() -> Dict[str, Any]:
    if not SUB_DEFAULTS_FILE.exists():
        return dict(DEFAULT_SUBTITLE_STYLE)
    try:
        raw = json.loads(SUB_DEFAULTS_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            merged = dict(DEFAULT_SUBTITLE_STYLE)
            merged.update(raw)
            return merged
    except Exception:
        pass
    return dict(DEFAULT_SUBTITLE_STYLE)


def normalize_subtitle_style(
    raw_style: Optional[Dict[str, Any]] = None,
    base_style: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    out = dict(DEFAULT_SUBTITLE_STYLE)
    if isinstance(base_style, dict):
        out.update(base_style)
    if isinstance(raw_style, dict):
        preset_req = str(raw_style.get("preset") or "").strip().lower()
        if preset_req in SUBTITLE_PRESETS and raw_style.get("_apply_preset_colors"):
            out.update(SUBTITLE_PRESETS[preset_req])
        for k, v in raw_style.items():
            if k.startswith("_") or v is None:
                continue
            out[k] = v

    preset = str(out.get("preset") or "tiktok_gold").strip().lower()
    if preset not in SUBTITLE_PRESETS and preset != "custom":
        preset = "tiktok_gold"
    out["preset"] = preset

    ff = str(out.get("font_family") or "Be Vietnam Pro").strip()
    out["font_family"] = ff if ff in _ALLOWED_FONTS else "Be Vietnam Pro"

    try:
        fscale = float(out.get("font_scale") or 1.0)
    except Exception:
        fscale = 1.0
    out["font_scale"] = round(max(0.70, min(1.60, fscale)), 2)

    pos = str(out.get("position") or "tiktok_safe").strip().lower()
    out["position"] = pos if pos in ("bottom", "tiktok_safe", "center", "top_lower") else "tiktok_safe"

    anim = str(out.get("anim_mode") or "karaoke_sweep").strip().lower()
    out["anim_mode"] = anim if anim in (
        "karaoke_sweep", "capcut_pop", "typewriter", "neon_glow", "news_ticker", "static_fade"
    ) else "karaoke_sweep"

    out["primary_color"] = clean_hex_color(out.get("primary_color"), "#FFFFFF")
    out["highlight_color"] = clean_hex_color(out.get("highlight_color"), "#FFD700")
    out["outline_color"] = clean_hex_color(out.get("outline_color"), "#000000")

    try:
        ow = float(out.get("outline_width") or 4.5)
    except Exception:
        ow = 4.5
    out["outline_width"] = round(max(1.5, min(8.0, ow)), 1)

    out["bg_box"] = bool(out.get("bg_box", False))
    try:
        bg_op = float(out.get("bg_opacity") or 0.55)
    except Exception:
        bg_op = 0.55
    out["bg_opacity"] = round(max(0.15, min(0.92, bg_op)), 2)

    for bkey, bdef in (
        ("smart_chunking", True),
        ("auto_keyword", True),
        ("speaker_colors", False),
        ("tiktok_safe_zone", True),
        ("intro_hook_enabled", True),
        ("outro_cta_enabled", False),
    ):
        out[bkey] = bool(out.get(bkey, bdef))

    out["intro_hook_text"] = str(out.get("intro_hook_text") or "").strip()[:120]
    out["watermark_text"] = str(out.get("watermark_text") or "").strip()[:60]
    wm_pos = str(out.get("watermark_pos") or "top_right").strip().lower()
    out["watermark_pos"] = wm_pos if wm_pos in ("top_right", "top_left", "bottom_left") else "top_right"
    out["outro_cta_text"] = str(
        out.get("outro_cta_text") or "🔔 Nhấn Like & Đăng Ký kênh để đón xem phần tiếp theo!"
    ).strip()[:130]
    return out


def write_saved_subtitle_defaults(style: Dict[str, Any]) -> Dict[str, Any]:
    norm = normalize_subtitle_style(style, base_style=DEFAULT_SUBTITLE_STYLE)
    to_save = dict(norm)
    to_save["intro_hook_text"] = ""
    SUB_DEFAULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SUB_DEFAULTS_FILE.write_text(json.dumps(to_save, ensure_ascii=False, indent=2), encoding="utf-8")
    return to_save


def ensure_cache_fonts_dir(cache_dir: Path) -> str:
    if not BUNDLED_FONTS_DIR.is_dir():
        return ""
    ttf_files = list(BUNDLED_FONTS_DIR.glob("*.ttf"))
    if not ttf_files:
        return ""
    local_fdir = cache_dir / "_fonts"
    local_fdir.mkdir(parents=True, exist_ok=True)
    for src_ttf in ttf_files:
        dst_ttf = local_fdir / src_ttf.name
        if not dst_ttf.exists():
            try:
                os.link(src_ttf, dst_ttf)
            except Exception:
                try:
                    shutil.copy2(src_ttf, dst_ttf)
                except Exception:
                    pass
    return ":fontsdir=_fonts"


def format_ass_time(sec: float) -> str:
    s = max(0.0, float(sec))
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    rem = s - (h * 3600 + m * 60)
    return f"{h}:{m:02d}:{rem:05.2f}"


def format_srt_time(sec: float) -> str:
    s = max(0.0, float(sec))
    ms_total = int(round(s * 1000))
    h = ms_total // 3600000
    rem = ms_total % 3600000
    m = rem // 60000
    rem %= 60000
    sc = rem // 1000
    ms = rem % 1000
    return f"{h:02d}:{m:02d}:{sc:02d},{ms:03d}"


def pick_subtitle_font(text: str, preferred_font: str = "Be Vietnam Pro") -> str:
    for ch in (text or ""):
        cp = ord(ch)
        if 0xAC00 <= cp <= 0xD7AF or 0x1100 <= cp <= 0x11FF:
            return "Malgun Gothic"
        if 0x3040 <= cp <= 0x30FF:
            return "Yu Gothic UI"
        if 0x4E00 <= cp <= 0x9FFF:
            return "Microsoft YaHei"
        if 0x0E00 <= cp <= 0x0E7F:
            return "Leelawadee UI"
        if 0x0900 <= cp <= 0x0DFF:
            return "Segoe UI"
    pref = str(preferred_font or "").strip()
    return pref if pref in _ALLOWED_FONTS else "Be Vietnam Pro"


def sanitize_ass_plain(text: str) -> str:
    return (
        (text or "")
        .replace("\r", " ")
        .replace("\n", " ")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\\", "/")
        .strip()
    )


def split_subtitle_into_timed_chunks(
    text: str,
    dur_sec: float,
    smart_chunking: bool = True,
    anim_mode: str = "karaoke_sweep",
) -> List[Tuple[float, float, str]]:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return []
    dur = max(0.25, float(dur_sec))
    if not smart_chunking or anim_mode == "news_ticker":
        return [(0.0, dur, clean)]

    max_words = 6 if anim_mode == "capcut_pop" else 9
    words_all = clean.split(" ")
    if len(words_all) <= max_words or dur < 2.2:
        return [(0.0, dur, clean)]

    raw_clauses = [c.strip() for c in re.split(r"(?<=[.,;!?:—–])\s+", clean) if c.strip()]
    phrases: List[str] = []
    for cl in raw_clauses:
        w_list = cl.split(" ")
        if len(w_list) <= max_words:
            phrases.append(cl)
        else:
            n_groups = max(2, (len(w_list) + max_words - 1) // max_words)
            step = max(3, int(round(len(w_list) / n_groups)))
            idx = 0
            while idx < len(w_list):
                rem = len(w_list) - idx
                take = rem if rem <= step + 2 else step
                phrases.append(" ".join(w_list[idx : idx + take]))
                idx += take

    merged: List[str] = []
    for ph in phrases:
        if merged and len(ph.split(" ")) <= 2 and len((merged[-1] + " " + ph).split(" ")) <= max_words + 1:
            merged[-1] = merged[-1] + " " + ph
        else:
            merged.append(ph)

    if len(merged) <= 1:
        return [(0.0, dur, clean)]

    weights: List[float] = []
    for ph in merged:
        punct_bonus = 2.6 if ph[-1:] in ".!?" else (1.5 if ph[-1:] in ",;:—–" else 0.4)
        weights.append(max(2.0, len(ph) * 0.85 + punct_bonus))

    total_w = sum(weights) or 1.0
    result: List[Tuple[float, float, str]] = []
    cur_t = 0.0
    for i, ph in enumerate(merged):
        seg_d = (dur - cur_t) if i == len(merged) - 1 else round(dur * (weights[i] / total_w), 3)
        end_t = round(min(dur, cur_t + max(0.25, seg_d)), 3)
        result.append((round(cur_t, 3), end_t, ph))
        cur_t = end_t
    return result


def detect_emphasis_indices(tokens: List[str], auto_keyword: bool) -> Tuple[List[str], Set[int]]:
    cleaned_tokens: List[str] = []
    emph_indices: Set[int] = set()
    auto_candidates: List[int] = []

    for i, raw_tok in enumerate(tokens):
        t = raw_tok
        stripped_star = t.strip("*")
        if len(t) >= 3 and t.startswith("*") and (t.endswith("*") or re.search(r"\*[.,!?:;)]*$", t)):
            t = t.replace("*", "")
            emph_indices.add(i)
        cleaned_tokens.append(t)

        if not auto_keyword or i in emph_indices:
            continue
        bare = re.sub(r"^[^\w\d%$]+|[^\w\d%$]+$", "", stripped_star, flags=re.UNICODE).lower()
        if not bare:
            continue
        if re.search(r"\d", bare):
            auto_candidates.append(i)
            continue
        if i > 0 and re.search(r"\d", cleaned_tokens[i - 1]) and bare in {
            "tỷ", "triệu", "nghìn", "ngàn", "trăm", "đồng", "năm", "tháng", "ngày", "giờ", "phút", "giây", "tuổi", "lần"
        }:
            auto_candidates.append(i)

    if auto_keyword and len(auto_candidates) < 3:
        low_bare = [
            re.sub(r"^[^\w\d]+|[^\w\d]+$", "", x, flags=re.UNICODE).lower()
            for x in cleaned_tokens
        ]
        for i in range(len(low_bare) - 1):
            bg = f"{low_bare[i]} {low_bare[i + 1]}"
            if bg in _VI_EMPHASIS_BIGRAMS:
                auto_candidates.extend([i, i + 1])
                if len(set(auto_candidates)) >= 3:
                    break

    for idx in auto_candidates[:4]:
        emph_indices.add(idx)

    return cleaned_tokens, emph_indices


def resolve_speaker_primary_hex(
    slide_char_tags: Optional[List[str]],
    proj_char_tags: Optional[List[str]],
    style: Dict[str, Any],
) -> str:
    base_hex = style["primary_color"]
    if not style.get("speaker_colors") or not slide_char_tags:
        return base_hex
    s_tags = [str(t or "").strip().upper() for t in slide_char_tags if str(t or "").strip()]
    if not s_tags:
        return base_hex
    p_tags = [str(t or "").strip().upper() for t in (proj_char_tags or []) if str(t or "").strip()]
    first_tag = s_tags[0]
    slot = p_tags.index(first_tag) if first_tag in p_tags else sum(ord(c) for c in first_tag)
    return _SPEAKER_PALETTE[slot % len(_SPEAKER_PALETTE)]


def build_ass_styles_header(
    res_x: int,
    res_y: int,
    ratio: str,
    font_name: str,
    style: Dict[str, Any],
    speaker_primary_hex: Optional[str] = None,
) -> Tuple[List[str], int]:
    base_fs = 56 if ratio == "9:16" else 50
    font_size = max(28, int(round(base_fs * float(style["font_scale"]))))

    safe_zone = bool(style.get("tiktok_safe_zone", True)) and ratio == "9:16"
    margin_l = 66 if ratio == "9:16" else 130
    margin_r = (138 if safe_zone else 66) if ratio == "9:16" else 130

    pos = style["position"]
    alignment = 2
    if pos == "center":
        alignment = 5
        margin_v = 60
    elif pos == "top_lower":
        alignment = 8
        margin_v = 260 if ratio == "9:16" else 90
    elif pos == "tiktok_safe":
        margin_v = (340 if safe_zone else 255) if ratio == "9:16" else 92
    else:
        margin_v = (235 if safe_zone else 155) if ratio == "9:16" else 68

    eff_primary_hex = speaker_primary_hex or style["primary_color"]
    hl_hex = style["highlight_color"]
    out_hex = style["outline_color"]
    anim = style["anim_mode"]
    bg_box = bool(style["bg_box"])
    bg_alpha = int(round((1.0 - float(style["bg_opacity"])) * 255))

    if anim == "karaoke_sweep":
        prim_ass = hex_to_ass_color(hl_hex, 0)
        sec_ass = hex_to_ass_color(eff_primary_hex, 0)
    elif anim == "typewriter":
        prim_ass = hex_to_ass_color(eff_primary_hex, 0)
        sec_ass = hex_to_ass_color(eff_primary_hex, 215)
    else:
        prim_ass = hex_to_ass_color(eff_primary_hex, 0)
        sec_ass = hex_to_ass_color(hl_hex, 0)

    if bg_box:
        border_style = 3
        outline_val = max(10.0, round(font_size * 0.24, 1))
        shadow_val = 0.0
        outline_ass = hex_to_ass_color(out_hex, bg_alpha)
        back_ass = hex_to_ass_color(out_hex, bg_alpha)
    else:
        border_style = 1
        outline_val = float(style["outline_width"])
        shadow_val = 2.0
        outline_ass = hex_to_ass_color(out_hex, 0)
        back_ass = hex_to_ass_color("#000000", 120)

    glow_ass = hex_to_ass_color(hl_hex, 55)
    hook_fs = max(36, int(round((62 if ratio == "9:16" else 56) * min(1.22, max(0.9, float(style["font_scale"]))))))
    hook_mv = 175 if ratio == "9:16" else 75
    wm_fs = 32 if ratio == "9:16" else 30
    wm_pos = style.get("watermark_pos") or "top_right"
    wm_align = 9 if wm_pos == "top_right" else (7 if wm_pos == "top_left" else 1)
    wm_mv = 64 if wm_align in (7, 9) else (290 if safe_zone else 90)
    cta_fs = 40 if ratio == "9:16" else 38
    cta_mv = (155 if pos == "tiktok_safe" else 460) if ratio == "9:16" else 165

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {res_x}",
        f"PlayResY: {res_y}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{font_name},{font_size},{prim_ass},{sec_ass},{outline_ass},{back_ass},-1,0,0,0,100,100,0.4,0,{border_style},{outline_val},{shadow_val},{alignment},{margin_l},{margin_r},{margin_v},1",
        f"Style: Glow,{font_name},{font_size},{glow_ass},{glow_ass},{glow_ass},&HFF000000,-1,0,0,0,100,100,0.4,0,1,{round(outline_val + 6.5, 1)},0.0,{alignment},{margin_l},{margin_r},{margin_v},1",
        f"Style: Hook,{font_name},{hook_fs},{hex_to_ass_color('#FFD700', 0)},{hex_to_ass_color('#FFFFFF', 0)},{hex_to_ass_color('#090D16', 45)},{hex_to_ass_color('#090D16', 45)},-1,0,0,0,100,100,1.0,0,3,16.0,0.0,8,65,65,{hook_mv},1",
        f"Style: Watermark,{font_name},{wm_fs},{hex_to_ass_color('#FFFFFF', 95)},{hex_to_ass_color('#FFFFFF', 95)},{hex_to_ass_color('#000000', 110)},&HFF000000,-1,0,0,0,100,100,1.2,0,1,2.2,1.0,{wm_align},42,48,{wm_mv},1",
        f"Style: OutroCTA,{font_name},{cta_fs},{hex_to_ass_color('#FEF08A', 0)},{hex_to_ass_color('#FFFFFF', 0)},{hex_to_ass_color('#991B1B', 35)},{hex_to_ass_color('#991B1B', 35)},-1,0,0,0,100,100,0.5,0,3,13.0,0.0,2,65,{margin_r},{cta_mv},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    return lines, margin_v


def build_chunk_dialogue_events(
    chunk_text: str,
    st_sec: float,
    en_sec: float,
    res_x: int,
    res_y: int,
    margin_v: int,
    style: Dict[str, Any],
    style_name: str = "Default",
    glow_style_name: str = "Glow",
) -> List[str]:
    dur = max(0.18, en_sec - st_sec)
    st_s = format_ass_time(st_sec)
    en_s = format_ass_time(en_sec)
    anim = style["anim_mode"]
    hl_ass = hex_to_ass_color(style["highlight_color"], 0)

    raw_words = [w for w in chunk_text.split(" ") if w]
    if not raw_words:
        return []
    words, emph_set = detect_emphasis_indices(raw_words, bool(style.get("auto_keyword", True)))
    safe_words = [sanitize_ass_plain(w) for w in words if sanitize_ass_plain(w)]
    if not safe_words:
        return []

    def _format_plain_with_keywords() -> str:
        parts: List[str] = []
        for idx, sw in enumerate(safe_words):
            if idx in emph_set:
                parts.append(f"{{\\1c{hl_ass}\\fscx112\\fscy112}}{sw}{{\\r{style_name}}}")
            else:
                parts.append(sw)
        return " ".join(parts)

    events: List[str] = []

    if anim in ("karaoke_sweep", "typewriter"):
        total_cs = max(len(safe_words) * 4, int(round(dur * 100)))
        w_weights = [max(1.5, len(w) + (1.8 if w[-1:] in ".,!?;:" else 0.0)) for w in safe_words]
        sum_w = sum(w_weights) or 1.0
        cs_list = [max(3, int(round(total_cs * (wt / sum_w)))) for wt in w_weights]
        diff = total_cs - sum(cs_list)
        cs_list[-1] = max(3, cs_list[-1] + diff)

        k_parts: List[str] = []
        for idx, (sw, cs) in enumerate(zip(safe_words, cs_list)):
            suffix = " " if idx < len(safe_words) - 1 else ""
            if idx in emph_set:
                if anim == "typewriter":
                    k_parts.append(f"{{\\1c{hl_ass}\\fscx112\\fscy112\\kf{cs}}}{sw}{{\\r{style_name}}}{suffix}")
                else:
                    k_parts.append(f"{{\\fscx113\\fscy113\\kf{cs}}}{sw}{{\\fscx100\\fscy100}}{suffix}")
            else:
                k_parts.append(f"{{\\kf{cs}}}{sw}{suffix}")
        joined_k = "".join(k_parts)
        events.append(f"Dialogue: 1,{st_s},{en_s},{style_name},,0,0,0,,{{\\fad(50,70)}}{joined_k}")

    elif anim == "capcut_pop":
        styled_txt = _format_plain_with_keywords()
        pop_tag = "{\\fad(45,60)\\fscx80\\fscy80\\t(0,120,\\fscx107\\fscy107)\\t(120,210,\\fscx100\\fscy100)}"
        events.append(f"Dialogue: 1,{st_s},{en_s},{style_name},,0,0,0,,{pop_tag}{styled_txt}")

    elif anim == "neon_glow":
        plain_clean = " ".join(safe_words)
        styled_txt = _format_plain_with_keywords()
        events.append(f"Dialogue: 0,{st_s},{en_s},{glow_style_name},,0,0,0,,{{\\blur7\\fad(130,130)}}{plain_clean}")
        events.append(f"Dialogue: 1,{st_s},{en_s},{style_name},,0,0,0,,{{\\fad(130,130)}}{styled_txt}")

    elif anim == "news_ticker":
        plain_clean = " ".join(safe_words)
        styled_txt = _format_plain_with_keywords()
        y_pos = max(90, res_y - margin_v)
        est_w = max(400, len(plain_clean) * 28)
        x_start = res_x + 40
        x_end = -est_w
        events.append(f"Dialogue: 1,{st_s},{en_s},{style_name},,0,0,0,,{{\\an4\\q2\\move({x_start},{y_pos},{x_end},{y_pos})}}{styled_txt}")

    else:
        styled_txt = _format_plain_with_keywords()
        events.append(f"Dialogue: 1,{st_s},{en_s},{style_name},,0,0,0,,{{\\fad(140,140)}}{styled_txt}")

    return events


def write_srt_subtitles(
    slides: List[Dict[str, Any]],
    srt_path: Path,
    subtitle_style: Optional[Dict[str, Any]] = None,
) -> bool:
    style = normalize_subtitle_style(subtitle_style)
    entries: List[str] = []
    seq = 1
    for sl in slides:
        txt = (sl.get("subtitle") or "").strip()
        if not txt:
            continue
        s_start = float(sl.get("start") or 0.0)
        s_end = max(s_start + 0.3, float(sl.get("end") or (s_start + 4.0)))
        chunks = split_subtitle_into_timed_chunks(
            txt,
            s_end - s_start,
            smart_chunking=bool(style.get("smart_chunking", True)),
            anim_mode=style["anim_mode"],
        )
        for rel_s, rel_e, c_txt in chunks:
            clean_c = c_txt.replace("*", "").strip()
            if not clean_c:
                continue
            entries.append(
                f"{seq}\n{format_srt_time(s_start + rel_s)} --> {format_srt_time(s_start + rel_e)}\n{clean_c}\n"
            )
            seq += 1

    if not entries:
        return False
    srt_path.write_text("\ufeff" + "\n".join(entries), encoding="utf-8")
    return True


def write_ass_subtitles(
    slides: List[Dict[str, Any]],
    ass_path: Path,
    ratio: str,
    subtitle_style: Optional[Dict[str, Any]] = None,
    project_title: str = "",
    total_duration: float = 0.0,
    proj_char_tags: Optional[List[str]] = None,
) -> bool:
    style = normalize_subtitle_style(subtitle_style)
    has_any_sub = any((s.get("subtitle") or "").strip() for s in slides)
    has_overlays = bool(style.get("watermark_text") or style.get("intro_hook_enabled") or style.get("outro_cta_enabled"))
    if not has_any_sub and not has_overlays:
        return False

    sample_all = " ".join((s.get("subtitle") or "") for s in slides[:20]) + " " + project_title
    font_name = pick_subtitle_font(sample_all, style["font_family"])
    res_x, res_y = (1080, 1920) if ratio == "9:16" else (1920, 1080)
    lines, margin_v = build_ass_styles_header(res_x, res_y, ratio, font_name, style)

    speaker_style_map: Dict[str, str] = {}
    if style.get("speaker_colors"):
        events_idx = lines.index("[Events]") - 1
        for sp_i, sp_hex in enumerate(_SPEAKER_PALETTE):
            sp_name = f"Spk{sp_i}"
            sp_hdr, _ = build_ass_styles_header(res_x, res_y, ratio, font_name, style, speaker_primary_hex=sp_hex)
            sp_style_line = next((ln for ln in sp_hdr if ln.startswith("Style: Default,")), "")
            if sp_style_line:
                lines.insert(events_idx, sp_style_line.replace("Style: Default,", f"Style: {sp_name},", 1))
                events_idx += 1
                speaker_style_map[sp_hex] = sp_name

    full_dur = max(
        total_duration,
        max((float(s.get("end") or 0.0) for s in slides), default=5.0),
    )

    wm_txt = sanitize_ass_plain(style.get("watermark_text") or "")
    if wm_txt:
        lines.append(f"Dialogue: 3,0:00:00.00,{format_ass_time(full_dur)},Watermark,,0,0,0,,{wm_txt}")

    if style.get("intro_hook_enabled"):
        hook_raw = (style.get("intro_hook_text") or project_title or "").strip()
        hook_clean = sanitize_ass_plain(hook_raw)
        if hook_clean:
            hook_end = min(3.8, max(1.5, full_dur * 0.45))
            lines.append(
                f"Dialogue: 2,0:00:00.12,{format_ass_time(hook_end)},Hook,,0,0,0,,{{\\fad(180,320)\\fscx92\\fscy92\\t(0,220,\\fscx100\\fscy100)}}{hook_clean}"
            )

    if style.get("outro_cta_enabled") and full_dur >= 4.0:
        cta_clean = sanitize_ass_plain(style.get("outro_cta_text") or "")
        if cta_clean:
            cta_st = max(0.0, full_dur - 4.5)
            lines.append(
                f"Dialogue: 2,{format_ass_time(cta_st)},{format_ass_time(full_dur)},OutroCTA,,0,0,0,,{{\\fad(220,250)\\fscx88\\fscy88\\t(0,180,\\fscx100\\fscy100)}}{cta_clean}"
            )

    for sl in slides:
        txt = (sl.get("subtitle") or "").strip()
        if not txt:
            continue
        s_start = float(sl.get("start") or 0.0)
        s_end = max(s_start + 0.25, float(sl.get("end") or (s_start + 4.0)))
        spk_hex = resolve_speaker_primary_hex(sl.get("char_tags"), proj_char_tags, style)
        st_name = speaker_style_map.get(spk_hex, "Default")
        chunks = split_subtitle_into_timed_chunks(
            txt,
            s_end - s_start,
            smart_chunking=bool(style.get("smart_chunking", True)),
            anim_mode=style["anim_mode"],
        )
        for rel_s, rel_e, c_txt in chunks:
            lines.extend(
                build_chunk_dialogue_events(
                    c_txt,
                    s_start + rel_s,
                    s_start + rel_e,
                    res_x,
                    res_y,
                    margin_v,
                    style,
                    style_name=st_name,
                )
            )

    ass_path.write_text("\ufeff" + "\n".join(lines) + "\n", encoding="utf-8")
    return True


def write_single_clip_ass(
    subtitle_text: str,
    dur_sec: float,
    ass_path: Path,
    ratio: str,
    burn_subs: bool = True,
    subtitle_style: Optional[Dict[str, Any]] = None,
    clip_abs_start: float = 0.0,
    total_movie_dur: float = 0.0,
    project_title: str = "",
    speaker_primary_hex: Optional[str] = None,
) -> bool:
    style = normalize_subtitle_style(subtitle_style)
    txt = (subtitle_text or "").strip() if burn_subs else ""
    clip_dur = max(0.2, float(dur_sec))
    clip_abs_end = clip_abs_start + clip_dur

    wm_txt = sanitize_ass_plain(style.get("watermark_text") or "")
    hook_txt = ""
    hook_rel_s, hook_rel_e = 0.0, 0.0
    if burn_subs and style.get("intro_hook_enabled") and clip_abs_start < 3.8:
        raw_h = (style.get("intro_hook_text") or project_title or "").strip()
        if raw_h:
            hook_end_abs = min(3.8, max(1.8, total_movie_dur * 0.45)) if total_movie_dur > 0 else 3.8
            if clip_abs_start < hook_end_abs:
                hook_rel_s = max(0.0, 0.12 - clip_abs_start)
                hook_rel_e = min(clip_dur, hook_end_abs - clip_abs_start)
                if hook_rel_e - hook_rel_s >= 0.25:
                    hook_txt = sanitize_ass_plain(raw_h)

    cta_txt = ""
    cta_rel_s, cta_rel_e = 0.0, 0.0
    if burn_subs and style.get("outro_cta_enabled") and total_movie_dur >= 4.0:
        cta_abs_s = max(0.0, total_movie_dur - 4.5)
        if clip_abs_end > cta_abs_s:
            cta_rel_s = max(0.0, cta_abs_s - clip_abs_start)
            cta_rel_e = clip_dur
            if cta_rel_e - cta_rel_s >= 0.25:
                cta_txt = sanitize_ass_plain(style.get("outro_cta_text") or "")

    if not txt and not wm_txt and not hook_txt and not cta_txt:
        return False

    sample_probe = f"{txt} {hook_txt} {wm_txt} {cta_txt}"
    font_name = pick_subtitle_font(sample_probe, style["font_family"])
    res_x, res_y = (1080, 1920) if ratio == "9:16" else (1920, 1080)
    lines, margin_v = build_ass_styles_header(
        res_x,
        res_y,
        ratio,
        font_name,
        style,
        speaker_primary_hex=speaker_primary_hex,
    )

    if wm_txt:
        lines.append(f"Dialogue: 3,0:00:00.00,{format_ass_time(clip_dur)},Watermark,,0,0,0,,{wm_txt}")

    if hook_txt:
        fade_in_ms = 180 if clip_abs_start < 0.2 else 0
        fade_out_ms = 320 if (clip_abs_start + hook_rel_e) >= 3.6 else 0
        scale_in = "\\fscx92\\fscy92\\t(0,220,\\fscx100\\fscy100)" if clip_abs_start < 0.2 else ""
        lines.append(
            f"Dialogue: 2,{format_ass_time(hook_rel_s)},{format_ass_time(hook_rel_e)},Hook,,0,0,0,,{{\\fad({fade_in_ms},{fade_out_ms}){scale_in}}}{hook_txt}"
        )

    if cta_txt:
        fade_in_ms = 200 if cta_rel_s > 0.05 else 0
        lines.append(
            f"Dialogue: 2,{format_ass_time(cta_rel_s)},{format_ass_time(cta_rel_e)},OutroCTA,,0,0,0,,{{\\fad({fade_in_ms},220)}}{cta_txt}"
        )

    if txt:
        chunks = split_subtitle_into_timed_chunks(
            txt,
            clip_dur,
            smart_chunking=bool(style.get("smart_chunking", True)),
            anim_mode=style["anim_mode"],
        )
        for rel_s, rel_e, c_txt in chunks:
            lines.extend(build_chunk_dialogue_events(c_txt, rel_s, rel_e, res_x, res_y, margin_v, style))

    ass_path.write_text("\ufeff" + "\n".join(lines) + "\n", encoding="utf-8")
    return True


def build_clip_sub_signature(
    burn_subs: bool,
    subtitle_text: str,
    subtitle_style: Optional[Dict[str, Any]],
    clip_abs_start: float,
    total_movie_dur: float,
    project_title: str,
    speaker_primary_hex: Optional[str],
) -> str:
    style = normalize_subtitle_style(subtitle_style)
    has_hook = bool(burn_subs and style.get("intro_hook_enabled") and clip_abs_start < 3.8)
    has_cta = bool(
        burn_subs
        and style.get("outro_cta_enabled")
        and total_movie_dur >= 4.0
        and (clip_abs_start + 30.0) >= (total_movie_dur - 4.5)
    )
    payload = {
        "b": bool(burn_subs),
        "t": (subtitle_text or "").strip() if burn_subs else "",
        "st": style,
        "spk": speaker_primary_hex or "",
        "hk": (style.get("intro_hook_text") or project_title) if has_hook else "",
        "hks": round(clip_abs_start, 2) if has_hook else 0,
        "cta": style.get("outro_cta_text") if has_cta else "",
        "ctad": round(total_movie_dur - clip_abs_start, 2) if has_cta else 0,
    }
    return hashlib.sha1(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
