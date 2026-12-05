# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Xưởng Hậu Kỳ Affiliate Toàn Diện v4.1.0:
  - [Ưu tiên 3] Khóa Giọng Thuyết Minh TTS Việt Nam Đồng Nhất 100% Xuyên Suốt Các Cảnh (Edge AI / Gemini / 9Router)
  - [Ưu tiên 4] Đốt Phụ Đề Chữ Chạy Karaoke Tiếng Việt + Tiêu Đề Hook 3s Đầu + Tem Giỏ Hàng Góc Trái Cuối Video
  - [Ưu tiên 5] Xử Lý Làm Sạch Viền Quảng Cáo / Banner Chữ Rác Hàng Xuyên Biên Giới (Pillow Pre-Clean)
  - [Ưu tiên 6] Xuất Gói Đăng Kênh Tự Động Chuẩn Công Nghiệp:
      + 01_Video_Hoan_Chinh.mp4
      + 02_Anh_Bia_Thumbnail.jpg
      + 03_Caption_Hashtag_LinkAff.txt
"""

import io
import os
import re
import math
import wave
import json
import time
import uuid
import array
import shutil
import hashlib
import socket
import asyncio
import ipaddress
import threading
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, Request, UploadFile, File, HTTPException
from fastapi.responses import FileResponse

_APP_DIR = Path(os.path.abspath(__file__)).resolve().parent.parent
_DATA_DIR = _APP_DIR / "data"
_BGM_DIR = _DATA_DIR / "aff_bgm_library"
_JOBS_FILE = _DATA_DIR / "aff_bgm_jobs.json"
_FFMPEG_BIN_DIR = _APP_DIR / "ffmpeg" / "bin"
_FONTS_DIR = _APP_DIR / "static" / "fonts"

_BGM_DIR.mkdir(parents=True, exist_ok=True)
_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
_jobs_lock = threading.RLock()
_merge_lock = threading.Lock()
_watcher_started = False

BUILTIN_BGM_PRESETS: List[Dict[str, str]] = [
    {
        "id": "preset_upbeat_pop",
        "name": "✨ Nhạc Trẻ Bắt Tai (TikTok Upbeat Pop - Khuyên dùng)",
        "style": "upbeat_pop",
    },
    {
        "id": "preset_lofi_chill",
        "name": "☕ Lo-Fi Chill Êm Ái (Review Đời Sống / Unbox)",
        "style": "lofi_chill",
    },
    {
        "id": "preset_flash_sale",
        "name": "🔥 Nhịp Nhanh Săn Sale (Flash Deal / Giỏ Hàng)",
        "style": "flash_sale",
    },
    {
        "id": "preset_luxury_soft",
        "name": "💎 Sang Trọng Dịu Nhẹ (Mỹ Phẩm / Thời Trang)",
        "style": "luxury_soft",
    },
    {
        "id": "preset_acoustic_warm",
        "name": "🌿 Acoustic Ấm Áp (Gia Dụng / Mẹ & Bé)",
        "style": "acoustic_warm",
    },
]


def _get_bin(name: str) -> str:
    cand = _FFMPEG_BIN_DIR / f"{name}.exe"
    if cand.is_file():
        return str(cand)
    cand2 = _APP_DIR / "pro_engine" / f"{name}.exe"
    if cand2.is_file():
        return str(cand2)
    return name


def _safe_slug(text: str, default: str = "AFF_Video") -> str:
    s = re.sub(r'[\\/:*?"<>|]+', "_", (text or "").strip())
    s = re.sub(r"\s+", "_", s).strip("._")
    return s[:65] if s else default


def _validate_public_url(raw_url: str) -> str:
    u = (raw_url or "").strip()
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Đường link không hợp lệ (chỉ hỗ trợ http/https).")
    infos = socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    for item in infos:
        if not ipaddress.ip_address(item[4][0]).is_global:
            raise ValueError("Từ chối truy cập địa chỉ nội bộ.")
    return u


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


# ==============================================================================
# [ƯU TIÊN 5] LÀM SẠCH VIỀN KHUNG SALE / BANNER CHỮ RÁC TRÊN ẢNH HÀNG XUYÊN BIÊN GIỚI
# ==============================================================================
def clean_crossborder_product_image_bytes(raw_bytes: bytes, crop_border_pct: float = 0.065) -> Tuple[bytes, str]:
    """
    Cắt tinh tế phần viền khung quảng cáo / banner chữ Trung Quốc rìa ngoài ảnh Shopee (mặc định 6.5% mỗi cạnh
    khi ảnh đủ lớn >= 450px) và tăng độ nét sản phẩm trung tâm bằng Pillow.
    """
    try:
        from PIL import Image, ImageFilter, ImageOps

        with Image.open(io.BytesIO(raw_bytes)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            w, h = im.size
            if w >= 420 and h >= 420 and 0.02 <= crop_border_pct <= 0.14:
                dx = int(round(w * crop_border_pct))
                dy = int(round(h * crop_border_pct))
                im = im.crop((dx, dy, w - dx, h - dy))
                im = im.resize((w, h), Image.Resampling.LANCZOS)
            im = im.filter(ImageFilter.UnsharpMask(radius=1.2, percent=115, threshold=3))
            out_buf = io.BytesIO()
            im.save(out_buf, format="JPEG", quality=93, optimize=True)
            return out_buf.getvalue(), ".jpg"
    except Exception:
        return raw_bytes, ".jpg"


# ==============================================================================
# [ƯU TIÊN 6] TẠO ẢNH BÌA THUMBNAIL BÁN HÀNG CHUẨN ĐẸP (02_Anh_Bia_Thumbnail.jpg)
# ==============================================================================
def generate_affiliate_thumbnail_jpg(
    out_jpg: Path,
    product_img_paths: List[str],
    hook_title: str,
    cta_badge: str = "🔥 ĐANG ƯU ĐÃI TRONG GIỎ HÀNG",
    ratio: str = "9:16",
    fallback_video_path: str = "",
) -> Optional[str]:
    """Thiết kế tự động 02_Anh_Bia_Thumbnail.jpg sắc nét từ ảnh sản phẩm + tiêu đề Hook tiếng Việt."""
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

        target_w, target_h = (1080, 1920) if ratio != "16:9" else (1920, 1080)
        src_img: Optional[Image.Image] = None

        for p in product_img_paths:
            if p and os.path.isfile(p):
                try:
                    with Image.open(p) as im_open:
                        src_img = ImageOps.exif_transpose(im_open).convert("RGB")
                        break
                except Exception:
                    pass

        # Nếu không có sẵn ảnh ref trên đĩa, trích frame giây thứ 1.5 từ video hoàn chỉnh
        if src_img is None and fallback_video_path and os.path.isfile(fallback_video_path):
            tmp_frame = out_jpg.with_suffix(".frame_tmp.jpg")
            try:
                subprocess.run(
                    [_get_bin("ffmpeg"), "-y", "-ss", "1.5", "-i", fallback_video_path, "-frames:v", "1", "-q:v", "2", str(tmp_frame)],
                    capture_output=True,
                    creationflags=_CREATE_NO_WINDOW,
                    timeout=15,
                )
                if tmp_frame.is_file():
                    with Image.open(tmp_frame) as im_f:
                        src_img = im_f.convert("RGB")
            except Exception:
                pass
            finally:
                tmp_frame.unlink(missing_ok=True)

        if src_img is None:
            return None

        # 1. Nền mờ sang trọng lấp đầy khung 9:16 / 16:9
        bg = ImageOps.fit(src_img, (target_w, target_h), method=Image.Resampling.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=28))
        dark_overlay = Image.new("RGBA", (target_w, target_h), (9, 14, 23, 135))
        canvas = Image.alpha_composite(bg.convert("RGBA"), dark_overlay)

        # 2. Ảnh sản phẩm chính sắc nét đặt ở trung tâm có khung bo góc vàng kim
        box_max_w = int(target_w * (0.88 if ratio != "16:9" else 0.56))
        box_max_h = int(target_h * (0.58 if ratio != "16:9" else 0.72))
        fg = src_img.copy()
        fg.thumbnail((box_max_w, box_max_h), Image.Resampling.LANCZOS)
        fw, fh = fg.size
        fx = (target_w - fw) // 2
        fy = int(target_h * 0.23) if ratio != "16:9" else (target_h - fh) // 2

        draw = ImageDraw.Draw(canvas)
        pad = 10
        draw.rounded_rectangle(
            (fx - pad, fy - pad, fx + fw + pad, fy + fh + pad),
            radius=28,
            fill=(15, 23, 42, 235),
            outline=(251, 191, 36, 255),
            width=6,
        )
        canvas.paste(fg.convert("RGBA"), (fx, fy))

        # 3. Font tiếng Việt BeVietnamPro-ExtraBold
        font_file = _FONTS_DIR / "BeVietnamPro-ExtraBold.ttf"
        if not font_file.is_file():
            font_file = _FONTS_DIR / "Montserrat-ExtraBold.ttf"
        font_title = ImageFont.truetype(str(font_file), 54 if ratio != "16:9" else 46) if font_file.is_file() else ImageFont.load_default()
        font_badge = ImageFont.truetype(str(font_file), 38 if ratio != "16:9" else 34) if font_file.is_file() else ImageFont.load_default()

        # Tự ngắt dòng tiêu đề Hook tối đa 2 dòng trên đỉnh (bỏ từ cụt do cắt ngang nếu có)
        raw_h = re.sub(r",\s*[A-Za-zÀ-ỹ]{1,2}$", "", (hook_title or "REVIEW THỰC TẾ SẢN PHẨM HOT").strip()).strip(" ,.-")
        clean_hook = re.sub(r"\s+", " ", raw_h).strip().upper()
        words = clean_hook.split(" ")
        lines: List[str] = []
        cur = ""
        max_txt_w = int(target_w * 0.86)
        for w_tok in words:
            cand = f"{cur} {w_tok}".strip()
            bbox = draw.textbbox((0, 0), cand, font=font_title)
            if (bbox[2] - bbox[0]) <= max_txt_w or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = w_tok
                if len(lines) >= 2:
                    break
        if cur and len(lines) < 2:
            lines.append(cur)

        top_y = 95 if ratio != "16:9" else 38
        for ln in lines[:2]:
            bb = draw.textbbox((0, 0), ln, font=font_title)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            tx = (target_w - tw) // 2
            draw.text((tx, top_y), ln, font=font_title, fill=(255, 225, 65, 255), stroke_width=5, stroke_fill=(0, 0, 0, 255))
            top_y += th + 20

        # 4. Băng rôn kêu gọi chốt đơn bên dưới (tự co cỡ chữ để luôn nằm gọn trong khung)
        clean_cta = re.sub(r"[^\w\sÀ-ỹ!%.,/-]+", "", (cta_badge or "BẤM GIỎ HÀNG GÓC TRÁI SĂN ƯU ĐÃI")).strip().upper()
        if clean_cta:
            max_pill_txt_w = target_w - 130
            for fsz in (36, 32, 28, 25, 22):
                if font_file.is_file():
                    font_badge = ImageFont.truetype(str(font_file), fsz)
                bb_c = draw.textbbox((0, 0), clean_cta, font=font_badge)
                if (bb_c[2] - bb_c[0]) <= max_pill_txt_w:
                    break
            bb_c = draw.textbbox((0, 0), clean_cta, font=font_badge)
            cw, ch = bb_c[2] - bb_c[0], bb_c[3] - bb_c[1]
            cx = (target_w - cw) // 2
            cy = min(target_h - 165, fy + fh + 52) if ratio != "16:9" else target_h - 105
            draw.rounded_rectangle(
                (cx - 32, cy - 16, cx + cw + 32, cy + ch + 22),
                radius=999,
                fill=(220, 38, 38, 245),
                outline=(254, 240, 138, 255),
                width=4,
            )
            draw.text((cx, cy), clean_cta, font=font_badge, fill=(255, 255, 255, 255), stroke_width=2, stroke_fill=(69, 10, 10, 255))

        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        canvas.convert("RGB").save(str(out_jpg), format="JPEG", quality=93, optimize=True)
        return str(out_jpg)
    except Exception:
        return None


# ==============================================================================
# [ƯU TIÊN 3] TẠO TRACK GIỌNG ĐỌC TTS VIỆT ĐỒNG NHẤT 100% KHỚP TỪNG CẢNH
# ==============================================================================
def _build_synced_tts_voice_track_for_clips(
    dialogues: List[str],
    clip_durations: List[float],
    voice_spec: str,
    work_dir: Path,
    tts_speed: float = 1.04,
) -> Tuple[Optional[Path], List[Tuple[float, float, str]]]:
    """
    Tạo từng file giọng đọc TTS cho từng cảnh, căn khớp chính xác thời điểm bắt đầu của mỗi cảnh (0s, 10s, 20s...)
    để:
      1. Giọng thuyết minh đồng nhất 100% từ đầu đến cuối video.
      2. Không bao giờ lệch câu thoại sang cảnh sau.
      3. Trả về danh sách mốc thời gian thực (start, end, text) để đốt Phụ đề chữ chạy khớp 100% miệng đọc!
    """
    from hhd_core import tts_studio

    gem_provider = None
    gw_provider = None
    try:
        import hhd_pro_upgrades

        def _gem_keys() -> List[str]:
            return tts_studio.collect_all_gemini_keys()

        def _gw_cfg() -> Dict[str, Any]:
            cfg = hhd_pro_upgrades.load_adv_config()
            return {
                "base_url": cfg.get("custom_base_url") or "http://127.0.0.1:20128/v1",
                "api_keys": cfg.get("custom_api_keys") or [],
            }

        gem_provider = _gem_keys
        gw_provider = _gw_cfg
    except Exception:
        pass

    ffmpeg = _get_bin("ffmpeg")
    tts_tmp_dir = work_dir / f"_aff_tts_{uuid.uuid4().hex[:6]}"
    tts_tmp_dir.mkdir(parents=True, exist_ok=True)

    seg_wavs: List[Path] = []
    timed_subs: List[Tuple[float, float, str]] = []
    abs_cursor = 0.0
    use_spd = max(0.75, min(1.45, float(tts_speed or 1.04)))

    try:
        for idx, clip_dur in enumerate(clip_durations):
            dlg = (dialogues[idx] if idx < len(dialogues) else "").strip()
            slot_dur = max(1.0, float(clip_dur))
            seg_wav = tts_tmp_dir / f"slot_{idx:02d}.wav"

            if len(dlg) >= 4:
                tts_res = tts_studio.synthesize_script_to_voice(
                    text=dlg,
                    voice_spec=voice_spec,
                    speed=use_spd,
                    title_hint=f"aff_sc{idx + 1}",
                    gemini_keys_provider=gem_provider,
                    custom_gateway_provider=gw_provider,
                )
                raw_mp3 = Path(tts_res["path"])
                raw_dur = max(0.3, float(tts_res.get("duration") or _probe_duration(str(raw_mp3)) or 4.0))
                max_talk = max(0.8, slot_dur - 0.25)

                # Nếu câu thoại dài hơn thời lượng cảnh -> tăng nhẹ tốc độ (tối đa 1.42x) cho vừa khít cảnh!
                if raw_dur > max_talk:
                    tempo = min(1.42, raw_dur / max_talk)
                    af_chain = f"atempo={round(tempo, 3)},aresample=44100,aformat=sample_fmts=s16:channel_layouts=stereo,apad=whole_dur={round(slot_dur, 3)}"
                    actual_talk_dur = min(slot_dur, raw_dur / tempo)
                else:
                    af_chain = f"adelay=120|120,aresample=44100,aformat=sample_fmts=s16:channel_layouts=stereo,apad=whole_dur={round(slot_dur, 3)}"
                    actual_talk_dur = min(slot_dur, raw_dur + 0.12)

                subprocess.run(
                    [ffmpeg, "-y", "-i", str(raw_mp3), "-af", af_chain, "-t", str(round(slot_dur, 3)), str(seg_wav)],
                    check=True,
                    capture_output=True,
                    creationflags=_CREATE_NO_WINDOW,
                    timeout=45,
                )
                raw_mp3.unlink(missing_ok=True)
                timed_subs.append((round(abs_cursor + 0.10, 2), round(abs_cursor + actual_talk_dur, 2), dlg))
            else:
                subprocess.run(
                    [
                        ffmpeg, "-y", "-f", "lavfi",
                        "-i", f"anullsrc=channel_layout=stereo:sample_rate=44100:d={round(slot_dur, 3)}",
                        str(seg_wav),
                    ],
                    check=True,
                    capture_output=True,
                    creationflags=_CREATE_NO_WINDOW,
                    timeout=20,
                )
            seg_wavs.append(seg_wav)
            abs_cursor += slot_dur

        if not seg_wavs:
            return None, []

        full_voice_mp3 = work_dir / "_voiceover_tts_synced.mp3"
        concat_txt = tts_tmp_dir / "concat.txt"
        concat_txt.write_text(
            "\n".join("file '" + str(p.resolve()).replace("'", "'\\''") + "'" for p in seg_wavs),
            encoding="utf-8",
        )
        subprocess.run(
            [
                ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                "-c:a", "libmp3lame", "-b:a", "192k", str(full_voice_mp3),
            ],
            check=True,
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=60,
        )
        return (full_voice_mp3 if full_voice_mp3.is_file() else None), timed_subs
    except Exception:
        return None, []
    finally:
        shutil.rmtree(tts_tmp_dir, ignore_errors=True)


# ==============================================================================
# KHO NHẠC NỀN BGM SYNTH & QUẢN LÝ
# ==============================================================================
def _synth_preset_mp3_if_missing(out_mp3: Path, style: str, duration: float = 16.0) -> Path:
    if out_mp3.is_file() and out_mp3.stat().st_size > 10_000:
        return out_mp3

    sr = 44100
    n_samples = int(sr * duration)
    buf = array.array("h", [0] * (n_samples * 2))

    if style == "upbeat_pop":
        bpm, arp_div, kick_on = 120.0, 2.0, True
        chords = [
            (261.63, 329.63, 392.00, 523.25),
            (196.00, 246.94, 392.00, 493.88),
            (220.00, 261.63, 329.63, 440.00),
            (174.61, 261.63, 349.23, 440.00),
        ]
    elif style == "lofi_chill":
        bpm, arp_div, kick_on = 85.0, 1.0, True
        chords = [
            (174.61, 220.00, 261.63, 329.63),
            (164.81, 196.00, 246.94, 293.66),
            (146.83, 174.61, 220.00, 261.63),
            (130.81, 196.00, 246.94, 329.63),
        ]
    elif style == "flash_sale":
        bpm, arp_div, kick_on = 128.0, 4.0, True
        chords = [
            (220.00, 261.63, 329.63, 440.00),
            (174.61, 220.00, 261.63, 349.23),
            (261.63, 329.63, 392.00, 523.25),
            (196.00, 246.94, 293.66, 392.00),
        ]
    elif style == "luxury_soft":
        bpm, arp_div, kick_on = 76.0, 1.0, False
        chords = [
            (146.83, 220.00, 277.18, 369.99),
            (123.47, 185.00, 220.00, 293.66),
            (196.00, 246.94, 293.66, 369.99),
            (110.00, 220.00, 277.18, 329.63),
        ]
    else:
        bpm, arp_div, kick_on = 100.0, 2.0, True
        chords = [
            (196.00, 246.94, 293.66, 392.00),
            (146.83, 220.00, 293.66, 369.99),
            (164.81, 246.94, 329.63, 392.00),
            (130.81, 196.00, 261.63, 329.63),
        ]

    beat_sec = 60.0 / bpm
    bar_sec = beat_sec * 4.0
    step_sec = beat_sec / arp_div
    two_pi = 2.0 * math.pi

    for i in range(n_samples):
        t = i / sr
        bar_idx = int(t / bar_sec) % len(chords)
        chord = chords[bar_idx]
        bar_pos = (t % bar_sec) / bar_sec

        pad_env = math.sin(math.pi * min(1.0, bar_pos * 1.05)) ** 0.4
        pad_l = (
            math.sin(two_pi * chord[0] * 0.5 * t) * 0.22
            + math.sin(two_pi * chord[1] * t) * 0.14
            + math.sin(two_pi * chord[2] * t * 1.001) * 0.12
        ) * pad_env
        pad_r = (
            math.sin(two_pi * chord[0] * 0.5 * t) * 0.22
            + math.sin(two_pi * chord[1] * t * 0.999) * 0.12
            + math.sin(two_pi * chord[3] * t) * 0.14
        ) * pad_env

        step_idx = int(t / step_sec)
        step_t = t - step_idx * step_sec
        note_f = chord[step_idx % len(chord)] * (2.0 if (step_idx % 8 == 7) else 1.0)
        pluck_env = math.exp(-step_t * 7.5)
        pluck = (math.sin(two_pi * note_f * t) + 0.35 * math.sin(two_pi * note_f * 2.0 * t)) * pluck_env * 0.26

        drum = 0.0
        if kick_on:
            beat_t = t % beat_sec
            if beat_t < 0.14:
                kf = 52.0 + 95.0 * math.exp(-beat_t * 38.0)
                drum += math.sin(two_pi * kf * beat_t) * math.exp(-beat_t * 22.0) * 0.32

        pan = 0.65 if (step_idx % 2 == 0) else 0.35
        l_val = pad_l + pluck * pan + drum
        r_val = pad_r + pluck * (1.0 - pan) + drum

        edge = 1.0
        if t < 0.25:
            edge = t / 0.25
        elif duration - t < 0.25:
            edge = (duration - t) / 0.25

        buf[2 * i] = max(-30000, min(30000, int(l_val * edge * 18500)))
        buf[2 * i + 1] = max(-30000, min(30000, int(r_val * edge * 18500)))

    tmp_wav = out_mp3.with_suffix(f".{uuid.uuid4().hex[:5]}.wav")
    try:
        with wave.open(str(tmp_wav), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(buf.tobytes())
        subprocess.run(
            [
                _get_bin("ffmpeg"), "-y", "-i", str(tmp_wav),
                "-af", "lowpass=f=7500,aecho=0.8:0.85:45:0.18",
                "-c:a", "libmp3lame", "-b:a", "192k",
                str(out_mp3),
            ],
            check=True,
            capture_output=True,
            creationflags=_CREATE_NO_WINDOW,
            timeout=45,
        )
    finally:
        tmp_wav.unlink(missing_ok=True)
    return out_mp3


def ensure_all_builtin_bgm_tracks() -> None:
    for p in BUILTIN_BGM_PRESETS:
        try:
            _synth_preset_mp3_if_missing(_BGM_DIR / f"{p['id']}.mp3", p["style"])
        except Exception:
            pass


def list_all_bgm_tracks() -> List[Dict[str, Any]]:
    tracks: List[Dict[str, Any]] = [
        {"id": "none", "name": "🔇 Không gắn nhạc nền (Chỉ giữ giọng nói gốc)", "builtin": True}
    ]
    builtin_ids = set()
    for p in BUILTIN_BGM_PRESETS:
        builtin_ids.add(f"{p['id']}.mp3")
        tracks.append({"id": p["id"], "name": p["name"], "builtin": True})

    if _BGM_DIR.is_dir():
        custom_files = sorted(
            [f for f in _BGM_DIR.glob("*.mp3") if f.name not in builtin_ids],
            key=lambda x: x.stat().st_mtime,
            reverse=True,
        )
        for cf in custom_files:
            label = cf.stem.replace("custom_", "").replace("tiktok_", "🎵 TikTok: ").replace("_", " ")
            dur = round(_probe_duration(str(cf)), 1)
            tracks.append({
                "id": cf.stem,
                "name": f"🎵 {label} ({dur}s)" if dur > 0 else f"🎵 {label}",
                "builtin": False,
            })
    return tracks


def resolve_bgm_file_by_id(bgm_id: str) -> Optional[Path]:
    bid = (bgm_id or "").strip()
    if not bid or bid == "none":
        return None
    preset = next((p for p in BUILTIN_BGM_PRESETS if p["id"] == bid), None)
    if preset:
        return _synth_preset_mp3_if_missing(_BGM_DIR / f"{bid}.mp3", preset["style"])
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", bid)
    cand = (_BGM_DIR / f"{safe_stem}.mp3").resolve()
    if cand.parent == _BGM_DIR.resolve() and cand.is_file():
        return cand
    return _synth_preset_mp3_if_missing(_BGM_DIR / "preset_upbeat_pop.mp3", "upbeat_pop")


def _read_bgm_jobs() -> Dict[str, Dict[str, Any]]:
    with _jobs_lock:
        if not _JOBS_FILE.is_file():
            return {}
        try:
            data = json.loads(_JOBS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def _save_bgm_jobs(jobs: Dict[str, Dict[str, Any]]) -> None:
    with _jobs_lock:
        tmp = _JOBS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, _JOBS_FILE)


def register_aff_batch_bgm_job(
    batch_id: str,
    title: str,
    bgm_id: str = "preset_upbeat_pop",
    bgm_volume: float = 0.18,
    auto_ducking: bool = True,
    auto_merge: bool = True,
    ratio: str = "9:16",
    output_dir: str = "",
    caption: str = "",
    dialogues: Optional[List[str]] = None,
    hook_banner: str = "",
    cta_banner: str = "🛒 Bấm ngay Giỏ Hàng góc trái săn ưu đãi hôm nay!",
    voice_mode: str = "muse_native",
    tts_voice: str = "edge:vi-VN-HoaiMyNeural",
    tts_speed: float = 1.04,
    burn_subs: bool = True,
    sub_preset: str = "tiktok_gold",
    cart_cta_enabled: bool = True,
    product_ref_paths: Optional[List[str]] = None,
    aff_link: str = "",
) -> None:
    jobs = _read_bgm_jobs()
    jobs[batch_id] = {
        "batch_id": batch_id,
        "title": title,
        "bgm_id": bgm_id,
        "bgm_volume": max(0.02, min(0.80, float(bgm_volume or 0.18))),
        "auto_ducking": bool(auto_ducking),
        "auto_merge": bool(auto_merge),
        "ratio": ratio,
        "output_dir": output_dir,
        "caption": caption,
        "dialogues": list(dialogues or []),
        "hook_banner": hook_banner or title[:52],
        "cta_banner": cta_banner,
        "voice_mode": voice_mode,
        "tts_voice": tts_voice,
        "tts_speed": max(0.75, min(1.45, float(tts_speed or 1.04))),
        "burn_subs": bool(burn_subs),
        "sub_preset": sub_preset or "tiktok_gold",
        "cart_cta_enabled": bool(cart_cta_enabled),
        "product_ref_paths": list(product_ref_paths or []),
        "aff_link": aff_link,
        "merge_status": "waiting_muse" if auto_merge else "manual_only",
        "final_video": "",
        "thumbnail_file": "",
        "caption_file": "",
        "updated_at": time.time(),
    }
    _save_bgm_jobs(jobs)


def _archive_or_recover_clean_scenes(out_dir: Path, live_done_clips: List[str], job_cfg: Dict[str, Any]) -> Tuple[List[str], bool]:
    """
    1. Nếu đang có file cảnh gốc từ Hàng đợi -> sao lưu bản sạch vào `out_dir/_raw_scenes` để sau này người dùng xóa Hàng đợi vẫn còn cảnh sạch 100%!
    2. Nếu người dùng đã lỡ xóa Hàng đợi từ trước (chỉ còn `01_Video_Hoan_Chinh.mp4`) -> tự động cắt tách thành các phân cảnh 10s để vẫn Đổi Giọng / Đẻ Biến Thể mượt mà!
    Trả về `(danh_sach_clip, la_cat_tu_video_da_dot_sub)`.
    """
    raw_vault = out_dir / "_raw_scenes"
    if live_done_clips:
        try:
            raw_vault.mkdir(parents=True, exist_ok=True)
            vaulted: List[str] = []
            for idx, cp in enumerate(live_done_clips, start=1):
                dst = raw_vault / f"scene_{idx:02d}.mp4"
                if not dst.is_file() or dst.stat().st_size < 4096:
                    shutil.copy2(cp, dst)
                vaulted.append(str(dst))
            return vaulted, False
        except Exception:
            return live_done_clips, False

    if raw_vault.is_dir():
        existing_clean = sorted(str(p) for p in raw_vault.glob("scene_*.mp4") if p.is_file() and p.stat().st_size > 4096)
        if existing_clean:
            return existing_clean, False
        existing_sliced = sorted(str(p) for p in raw_vault.glob("sliced_*.mp4") if p.is_file() and p.stat().st_size > 4096)
        if existing_sliced:
            return existing_sliced, True

    saved_src = [str(cp) for cp in (job_cfg.get("source_clips") or []) if cp and os.path.isfile(str(cp))]
    if saved_src:
        is_from_sliced = any("sliced_" in os.path.basename(x) for x in saved_src)
        return saved_src, is_from_sliced

    # Fallback cho các gói cũ đã xóa hàng đợi chỉ còn 01_Video_Hoan_Chinh.mp4
    master_mp4 = out_dir / "01_Video_Hoan_Chinh.mp4"
    if not master_mp4.is_file() and job_cfg.get("final_video") and os.path.isfile(str(job_cfg["final_video"])):
        master_mp4 = Path(str(job_cfg["final_video"]))

    if master_mp4.is_file():
        dur = _probe_duration(str(master_mp4))
        if dur >= 4.0:
            n_seg = max(1, min(8, int(round(dur / 10.0)) or 1))
            seg_len = dur / n_seg
            raw_vault.mkdir(parents=True, exist_ok=True)
            ffmpeg = _get_bin("ffmpeg")
            sliced_list: List[str] = []
            for i in range(n_seg):
                st_sec = round(i * seg_len, 3)
                d_sec = round(seg_len if i < n_seg - 1 else max(1.5, dur - st_sec), 3)
                out_seg = raw_vault / f"sliced_{i + 1:02d}.mp4"
                subprocess.run(
                    [
                        ffmpeg, "-y", "-ss", str(st_sec), "-t", str(d_sec),
                        "-i", str(master_mp4),
                        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "19",
                        str(out_seg),
                    ],
                    capture_output=True,
                    creationflags=_CREATE_NO_WINDOW,
                    timeout=90,
                )
                if out_seg.is_file() and out_seg.stat().st_size > 4096:
                    sliced_list.append(str(out_seg))
            if sliced_list:
                return sliced_list, True

    return [], False


def _extract_dialogues_from_prompts_fallback(prompts: List[str]) -> List[str]:
    """Trích lời thoại tiếng Việt từ prompt của các lô cũ chưa lưu mảng dialogues riêng."""
    out: List[str] = []
    for p in prompts:
        m = re.search(r'(?:voiceover|speech)\s*\([^)]*\)\s*:\s*"([^"]+)"', p or "", flags=re.I)
        out.append(m.group(1).strip() if m else "")
    return out


# ==============================================================================
# BỘ GHÉP THÀNH PHẨM TOÀN DIỆN (TTS + BGM AUTO-DUCKING + PHỤ ĐỀ KARAOKE + GÓI 3 FILE)
# ==============================================================================
def merge_aff_batch_with_bgm(
    batch_id: str,
    bgm_id: Optional[str] = None,
    bgm_volume: Optional[float] = None,
    auto_ducking: Optional[bool] = None,
    voice_mode: Optional[str] = None,
    tts_voice: Optional[str] = None,
    burn_subs: Optional[bool] = None,
    sub_preset: Optional[str] = None,
    cart_cta_enabled: Optional[bool] = None,
    cta_banner: Optional[str] = None,
    tts_speed: Optional[float] = None,
    override_dialogues: Optional[List[str]] = None,
    visual_spin_idx: int = 0,
) -> Dict[str, Any]:
    from backend import database
    from hhd_core import subtitle_studio

    jobs = _read_bgm_jobs()
    job_cfg = dict(jobs.get(batch_id) or {})

    eff_bgm_id = bgm_id if bgm_id is not None else str(job_cfg.get("bgm_id") or "preset_upbeat_pop")
    eff_vol = max(0.02, min(0.80, float(bgm_volume if bgm_volume is not None else (job_cfg.get("bgm_volume") or 0.18))))
    eff_duck = bool(auto_ducking if auto_ducking is not None else job_cfg.get("auto_ducking", True))
    eff_voice_mode = str(voice_mode if voice_mode is not None else (job_cfg.get("voice_mode") or "muse_native"))
    eff_tts_voice = str(tts_voice if tts_voice is not None else (job_cfg.get("tts_voice") or "edge:vi-VN-HoaiMyNeural"))
    eff_tts_speed = max(0.75, min(1.45, float(tts_speed if tts_speed is not None else (job_cfg.get("tts_speed") or 1.04))))
    eff_burn_subs = bool(burn_subs if burn_subs is not None else job_cfg.get("burn_subs", True))
    eff_sub_preset = str(sub_preset if sub_preset is not None else (job_cfg.get("sub_preset") or "tiktok_gold"))
    eff_cart_cta = bool(cart_cta_enabled if cart_cta_enabled is not None else job_cfg.get("cart_cta_enabled", True))
    eff_cta_text = str(cta_banner if cta_banner is not None else (job_cfg.get("cta_banner") or "🛒 Bấm ngay Giỏ Hàng góc trái săn ưu đãi hôm nay!"))

    with database._db_lock:
        conn = database.get_conn()
        try:
            b_row = conn.execute(
                "SELECT set_name, ratio, output_dir FROM batches WHERE id = ?",
                (batch_id,),
            ).fetchone()
            t_rows = conn.execute(
                "SELECT seq, status, output_file, prompt, refs_json FROM tasks WHERE batch_id = ? AND archived = 0 ORDER BY seq ASC",
                (batch_id,),
            ).fetchall()
        finally:
            conn.close()

    if not b_row:
        raise ValueError(f"Không tìm thấy lô video {batch_id}.")

    set_name, ratio, out_dir_str = b_row[0] or "AFF_Video", b_row[1] or "9:16", b_row[2] or ""
    clean_title = str(job_cfg.get("title") or re.sub(r"^AFF\s*·\s*", "", str(set_name)).strip() or "San_Pham")

    done_clips: List[str] = []
    done_prompts: List[str] = []
    task_ref_paths: List[str] = []

    for r in t_rows:
        if r[1] == "done" and r[2] and os.path.isfile(r[2]):
            bname = os.path.basename(r[2])
            if not bname.startswith(("01_Video_Hoan_Chinh", "VIDEO_HOAN_CHINH_")):
                done_clips.append(r[2])
                done_prompts.append(str(r[3] or ""))
                try:
                    for rf in json.loads(r[4] or "[]"):
                        rp = str(database.REFS_DIR / rf)
                        if os.path.isfile(rp) and rp not in task_ref_paths:
                            task_ref_paths.append(rp)
                except Exception:
                    pass

    prelim_dir = Path(out_dir_str) if out_dir_str else (Path(done_clips[0]).parent if done_clips else (_DATA_DIR / "outputs" / "Shopee_TikTok_AFF"))
    prelim_dir.mkdir(parents=True, exist_ok=True)
    done_clips, is_sliced_legacy = _archive_or_recover_clean_scenes(prelim_dir, done_clips, job_cfg)
    if not done_prompts and done_clips:
        done_prompts = ["" for _ in done_clips]

    if not done_clips:
        raise ValueError("Chưa có cảnh video nào quay xong trong lô này để ghép thành phẩm!")

    out_dir = prelim_dir
    if is_sliced_legacy:
        eff_sub_preset = "healing_box"

    saved_dlgs = list(override_dialogues) if (isinstance(override_dialogues, list) and any(str(x).strip() for x in override_dialogues)) else list(job_cfg.get("dialogues") or [])
    dialogues = saved_dlgs if len(saved_dlgs) >= len(done_clips) else _extract_dialogues_from_prompts_fallback(done_prompts)
    hook_banner = str(job_cfg.get("hook_banner") or clean_title[:48]).strip()

    # Chuẩn xuất 3 tệp cố định trong gói Đăng Kênh Tự Động:
    out_mp4 = out_dir / "01_Video_Hoan_Chinh.mp4"
    out_thumb = out_dir / "02_Anh_Bia_Thumbnail.jpg"
    out_cap = out_dir / "03_Caption_Hashtag_LinkAff.txt"

    w, h = (1080, 1920) if ratio != "16:9" else (1920, 1080)
    bgm_path = resolve_bgm_file_by_id(eff_bgm_id)
    ffmpeg = _get_bin("ffmpeg")

    clip_durs = [max(1.0, _probe_duration(cp) or 10.0) for cp in done_clips]
    total_est_dur = sum(clip_durs)

    with _merge_lock:
        # 1. [Ưu tiên 3] Nếu chọn Khóa Giọng TTS Việt đồng nhất 100% -> Tạo track giọng đọc chuẩn khớp từng cảnh
        tts_voice_mp3: Optional[Path] = None
        tts_timed_subs: List[Tuple[float, float, str]] = []
        if eff_voice_mode == "tts_viet" and any(len(d.strip()) >= 4 for d in dialogues):
            tts_voice_mp3, tts_timed_subs = _build_synced_tts_voice_track_for_clips(
                dialogues=dialogues,
                clip_durations=clip_durs,
                voice_spec=eff_tts_voice,
                work_dir=out_dir,
                tts_speed=eff_tts_speed,
            )

        # 2. [Ưu tiên 4] Tạo file Phụ đề động ASS (Karaoke / CapCut Pop) + Hook 3s đầu + Tem Giỏ Hàng cuối video
        ass_filter_suffix = ""
        ass_file = out_dir / "_aff_subtitles.ass"
        if eff_burn_subs or eff_cart_cta:
            slides_for_ass: List[Dict[str, Any]] = []
            if eff_burn_subs:
                if tts_timed_subs:
                    for st_t, en_t, dlg_t in tts_timed_subs:
                        slides_for_ass.append({"start": st_t, "end": en_t, "subtitle": dlg_t})
                else:
                    cur_t = 0.0
                    for idx_c, c_dur in enumerate(clip_durs):
                        dlg_t = (dialogues[idx_c] if idx_c < len(dialogues) else "").strip()
                        if dlg_t:
                            slides_for_ass.append({
                                "start": round(cur_t + 0.15, 2),
                                "end": round(cur_t + max(1.0, c_dur - 0.25), 2),
                                "subtitle": dlg_t,
                            })
                        cur_t += c_dur

            sub_style = {
                "preset": eff_sub_preset if eff_sub_preset in subtitle_studio.SUBTITLE_PRESETS else "tiktok_gold",
                "_apply_preset_colors": True,
                "position": "tiktok_safe",
                "smart_chunking": True,
                "auto_keyword": True,
                "intro_hook_enabled": bool(eff_cart_cta and hook_banner),
                "intro_hook_text": hook_banner,
                "outro_cta_enabled": bool(eff_cart_cta and eff_cta_text),
                "outro_cta_text": eff_cta_text,
            }
            if subtitle_studio.write_ass_subtitles(
                slides=slides_for_ass,
                ass_path=ass_file,
                ratio=ratio,
                subtitle_style=sub_style,
                project_title=hook_banner,
                total_duration=total_est_dur,
            ):
                fonts_opt = subtitle_studio.ensure_cache_fonts_dir(out_dir)
                ass_filter_suffix = f",ass={ass_file.name}{fonts_opt}"

        # 3. Dựng chuỗi Filter FFmpeg: Nối cảnh + Đốt phụ đề ASS + Hòa âm Giọng thoại & Nhạc nền Auto-Ducking
        cmd: List[str] = [ffmpeg, "-y"]
        filter_parts: List[str] = []
        v_concat_ins: List[str] = []
        a_concat_ins: List[str] = []

        use_external_tts = bool(tts_voice_mp3 and tts_voice_mp3.is_file())

        eff_spin = int(visual_spin_idx or job_cfg.get("visual_spin_idx") or 0)
        spin_vf_extra = ""
        if eff_spin > 0:
            # Vi tinh chỉnh zoom/màu sắc cực nhẹ để mỗi Biến thể có mã MD5 & dấu vân tay hình ảnh mới 100% (chống thuật toán quét Reup/Duplicate)
            zoom_f = round(1.0 + min(5, eff_spin) * 0.012, 3)
            sat_f = round(1.0 + ((eff_spin % 3) - 1) * 0.025, 3)
            bri_f = round(((eff_spin % 2) * 2 - 1) * 0.008, 4)
            spin_vf_extra = f",scale=iw*{zoom_f}:ih*{zoom_f},crop={w}:{h},eq=saturation={sat_f}:brightness={bri_f}"

        legacy_mask_vf = ",drawbox=x=0:y=ih*0.74:w=iw:h=ih*0.26:color=black@0.82:t=fill" if is_sliced_legacy else ""
        for idx, clip_p in enumerate(done_clips):
            dur_c = clip_durs[idx]
            cmd.extend(["-i", str(Path(clip_p).resolve())])
            filter_parts.append(
                f"[{idx}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1{spin_vf_extra}{legacy_mask_vf},fps=30,format=yuv420p[v{idx}]"
            )
            v_concat_ins.append(f"[v{idx}]")
            if not use_external_tts:
                if _probe_has_audio(clip_p):
                    filter_parts.append(
                        f"[{idx}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,volume=1.15[a{idx}]"
                    )
                else:
                    filter_parts.append(f"anullsrc=channel_layout=stereo:sample_rate=44100:d={round(dur_c, 3)}[a{idx}]")
                a_concat_ins.append(f"[a{idx}]")

        n_clips = len(done_clips)
        next_input_idx = n_clips

        if use_external_tts:
            filter_parts.append(f"{''.join(v_concat_ins)}concat=n={n_clips}:v=1:a=0[vcat]")
            cmd.extend(["-i", str(tts_voice_mp3.resolve())])
            tts_idx = next_input_idx
            next_input_idx += 1
            filter_parts.append(
                f"[{tts_idx}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,volume=1.18[avoice]"
            )
        else:
            interleaved = "".join(f"{v_concat_ins[i]}{a_concat_ins[i]}" for i in range(n_clips))
            filter_parts.append(f"{interleaved}concat=n={n_clips}:v=1:a=1[vcat][avoice]")

        if ass_filter_suffix:
            filter_parts.append(f"[vcat]null{ass_filter_suffix}[vout]")
        else:
            filter_parts.append("[vcat]null[vout]")

        if bgm_path is not None and bgm_path.is_file():
            bgm_idx = next_input_idx
            cmd.extend(["-stream_loop", "-1", "-i", str(bgm_path.resolve())])
            fade_out_st = max(0.5, round(total_est_dur - 1.5, 2))
            filter_parts.append(
                f"[{bgm_idx}:a]atrim=0:{round(total_est_dur + 0.5, 2)},asetpts=PTS-STARTPTS,"
                f"aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_out_st}:d=1.5,volume={round(eff_vol, 3)}[abgm]"
            )
            if eff_duck:
                filter_parts.append("[avoice]asplit=2[vmain][vsc]")
                filter_parts.append(
                    "[abgm][vsc]sidechaincompress=threshold=0.028:ratio=4.2:attack=30:release=380[abgm_duck]"
                )
                filter_parts.append(
                    "[vmain][abgm_duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.96[aout]"
                )
            else:
                filter_parts.append(
                    "[avoice][abgm]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.96[aout]"
                )
        else:
            filter_parts.append("[avoice]alimiter=limit=0.96[aout]")

        tmp_out_mp4 = out_dir / f"_building_{uuid.uuid4().hex[:6]}.mp4"
        cmd.extend([
            "-filter_complex", ";".join(filter_parts),
            "-map", "[vout]",
            "-map", "[aout]",
            "-map_metadata", "-1",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(tmp_out_mp4.resolve()),
        ])

        try:
            proc = subprocess.run(
                cmd,
                cwd=str(out_dir.resolve()),
                capture_output=True,
                text=True,
                creationflags=_CREATE_NO_WINDOW,
                timeout=600,
            )
            if proc.returncode != 0 or not tmp_out_mp4.is_file():
                raise RuntimeError(f"Lỗi FFmpeg xuất thành phẩm Affiliate: {(proc.stderr or '')[-380:]}")
            os.replace(tmp_out_mp4, out_mp4)
        finally:
            tmp_out_mp4.unlink(missing_ok=True)
            ass_file.unlink(missing_ok=True)
            if tts_voice_mp3 and tts_voice_mp3.is_file():
                tts_voice_mp3.unlink(missing_ok=True)

    final_dur = round(_probe_duration(str(out_mp4)), 2)

    # 4. [Ưu tiên 6] Xuất 02_Anh_Bia_Thumbnail.jpg & 03_Caption_Hashtag_LinkAff.txt chuẩn gói đăng kênh
    ref_candidates = list(job_cfg.get("product_ref_paths") or []) + task_ref_paths
    thumb_created = generate_affiliate_thumbnail_jpg(
        out_jpg=out_thumb,
        product_img_paths=ref_candidates,
        hook_title=hook_banner or clean_title,
        cta_badge=eff_cta_text,
        ratio=ratio,
        fallback_video_path=str(out_mp4),
    )

    cap_raw = str(job_cfg.get("caption") or "").strip()
    aff_link = str(job_cfg.get("aff_link") or "").strip()
    old_cap = out_dir / "Caption_Hashtag_TikTok.txt"
    if not cap_raw and old_cap.is_file():
        cap_raw = old_cap.read_text(encoding="utf-8", errors="ignore").strip()

    cap_lines = [
        f"SẢN PHẨM: {clean_title}",
    ]
    if aff_link:
        cap_lines.append(f"LINK MUA HÀNG AFFILIATE: {aff_link}")
    cap_lines.extend([
        "",
        "=== CAPTION & HASHTAG ĐĂNG KÊNH (COPY DÁN NGAY) ===",
        cap_raw or f"Trải nghiệm thực tế {clean_title} cực ưng ý! Bấm ngay giỏ hàng góc trái nha! #review #tiktokshop #shopeehaul",
    ])
    if aff_link and aff_link not in cap_raw:
        cap_lines.append(f"\n👉 Mua chính hãng ưu đãi tại: {aff_link}")
    out_cap.write_text("\n".join(cap_lines) + "\n", encoding="utf-8")

    # Lưu vào Thư viện chung
    try:
        lib_id = f"lib_aff_{uuid.uuid4().hex[:8]}"
        now_iso = database.now_iso()
        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute(
                    """
                    INSERT INTO library_items (id, task_id, batch_id, seq, kind, prompt, output_file, created_at, archived)
                    VALUES (?, ?, ?, 999, 'video', ?, ?, ?, 0)
                    """,
                    (
                        lib_id,
                        f"aff_merged_{uuid.uuid4().hex[:6]}",
                        batch_id,
                        f"[AFF Hoàn Chỉnh ({final_dur}s)] {clean_title}",
                        str(out_mp4),
                        now_iso,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
    except Exception:
        pass

    jobs = _read_bgm_jobs()
    cur_job = jobs.get(batch_id) or {"batch_id": batch_id, "title": clean_title}
    cur_job.update({
        "bgm_id": eff_bgm_id,
        "bgm_volume": eff_vol,
        "auto_ducking": eff_duck,
        "voice_mode": eff_voice_mode,
        "tts_voice": eff_tts_voice,
        "tts_speed": eff_tts_speed,
        "dialogues": dialogues,
        "burn_subs": eff_burn_subs,
        "sub_preset": eff_sub_preset,
        "cart_cta_enabled": eff_cart_cta,
        "cta_banner": eff_cta_text,
        "merge_status": "done",
        "final_video": str(out_mp4),
        "thumbnail_file": thumb_created or "",
        "caption_file": str(out_cap),
        "final_duration": final_dur,
        "scenes_merged": n_clips,
        "updated_at": time.time(),
    })
    jobs[batch_id] = cur_job
    _save_bgm_jobs(jobs)

    database.log_event(
        f"🎬 [Gói Đăng Kênh Affiliate] Đã xuất đủ Bộ 3 File (Video {final_dur}s + Ảnh Bìa + Caption) cho '{clean_title[:40]}'!",
        "info",
    )

    return {
        "ok": True,
        "batch_id": batch_id,
        "title": clean_title,
        "scenes_merged": n_clips,
        "duration": final_dur,
        "final_video": str(out_mp4),
        "thumbnail_file": thumb_created or "",
        "caption_file": str(out_cap),
        "output_dir": str(out_dir),
        "filename": out_mp4.name,
    }


def _watcher_loop() -> None:
    from backend import database

    ensure_all_builtin_bgm_tracks()
    active_statuses = {"queued", "running", "processing", "retrying", "waiting"}

    while True:
        time.sleep(4.5)
        try:
            jobs = _read_bgm_jobs()
            waiting = [j for j in jobs.values() if j.get("merge_status") == "waiting_muse" and j.get("auto_merge", True)]
            if not waiting:
                continue

            for job in waiting:
                bid = job["batch_id"]
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        rows = conn.execute(
                            "SELECT status, output_file FROM tasks WHERE batch_id = ? AND archived = 0",
                            (bid,),
                        ).fetchall()
                    finally:
                        conn.close()
                if not rows:
                    continue
                pending = sum(1 for r in rows if str(r[0] or "").lower() in active_statuses)
                done_ok = sum(1 for r in rows if r[0] == "done" and r[1] and os.path.isfile(r[1]))
                if pending == 0:
                    if done_ok >= 1:
                        try:
                            merge_aff_batch_with_bgm(batch_id=bid)
                        except Exception as exc:
                            jobs2 = _read_bgm_jobs()
                            if bid in jobs2:
                                jobs2[bid]["merge_status"] = "error"
                                jobs2[bid]["error"] = str(exc)
                                _save_bgm_jobs(jobs2)
                    else:
                        jobs2 = _read_bgm_jobs()
                        if bid in jobs2:
                            jobs2[bid]["merge_status"] = "failed_muse"
                            _save_bgm_jobs(jobs2)
        except Exception:
            pass


def start_aff_bgm_watcher() -> None:
    global _watcher_started
    if _watcher_started:
        return
    _watcher_started = True
    threading.Thread(target=_watcher_loop, daemon=True, name="hhd_aff_bgm_watcher").start()


def _generate_spin_variant_scripts(
    product_title: str,
    scene_count: int,
    variant_count: int,
    orig_dialogues: List[str],
    custom_hint: str = "",
) -> List[Dict[str, Any]]:
    """Dùng AI viết N kịch bản biến thể hoàn toàn khác góc tiếp cận (Hook + Lời thoại từng cảnh + Caption) cho 1 sản phẩm."""
    angle_defs = [
        ("🔥 Góc Nỗi Đau → Giải Pháp", "Mở đầu đánh thẳng vào nỗi bực mình/bất tiện thường gặp rồi đưa sản phẩm ra cứu cánh cực mượt"),
        ("⚡ Góc Bóc Trần & Test Thực Tế", "Mở đầu kiểu người mua kỹ tính soi xét chất liệu, độ bền thật trên tay, tạo niềm tin tuyệt đối"),
        ("🛒 Góc Săn Deal Trợ Giá Sâu", "Nhịp dồn dập năng lượng cao, nhấn mạnh sự tiện lợi đáng tiền và hối thúc bấm giỏ hàng kẻo hết mã"),
        ("💬 Góc Giải Đáp Bình Luận Khách Hỏi", "Mở đầu dạng trả lời câu hỏi thực tế nhiều bác thắc mắc nhất trước khi xuống tiền mua"),
        ("🎁 Góc Top 3 Điểm Ăn Tiền Nhất", "Đếm nhanh 3 ưu điểm vượt trội nhất so với hàng thông thường trên thị trường"),
    ]

    chosen_angles = angle_defs[: max(1, min(5, variant_count))]
    short_t = re.sub(r"^\[V\d+[^\]]*\]\s*", "", product_title).strip()[:65]

    sys_p = (
        "Bạn là Giám đốc Sáng tạo Video Affiliate TikTok Shop / Shopee triệu view tại Việt Nam năm 2026.\n"
        "Nhiệm vụ: Từ 1 sản phẩm đã có sẵn bộ clip hình ảnh, hãy viết ra các BIẾN THỂ KỊCH BẢN LỜI THOẠI hoàn toàn mới (không trùng lặp câu chữ với nhau và không trùng bản gốc) để đăng A/B Testing đa kênh không bị quét trùng lặp nội dung.\n"
        "QUY TẮC BẮT BUỘC:\n"
        "1. TUYỆT ĐỐI KHÔNG nhắc con số giá tiền cụ thể, không dùng từ vi phạm chính sách TikTok Shop ('cam kết 100%', 'rẻ nhất', 'chữa khỏi', 'Zalo').\n"
        f"2. Mỗi biến thể PHẢI có ĐÚNG {scene_count} câu lời thoại tiếng Việt tự nhiên (`dialogues`), mỗi câu dài khoảng 20–28 chữ để đọc vừa khít 9–10 giây mỗi cảnh. Câu cuối cùng luôn kêu gọi bấm vào Giỏ hàng góc trái màn hình.\n"
        "3. Trả về DUY NHẤT JSON hợp lệ dạng:\n"
        '{"variants": [{"angle_tag": "Tên góc ngắn", "hook_banner": "Tiêu đề Hook 3s đầu <= 38 ký tự", "dialogues": ["Câu cảnh 1...", "Câu cảnh 2..."], "cta_banner": "↙ 🛒 Bấm Giỏ Hàng góc trái săn ưu đãi ngay!", "caption": "Caption cuốn hút kèm 4-5 hashtag #review #tiktokshop"}]}'
    )

    angle_lines = "\n".join(f"- Biến thể {idx + 1} ({tag}): {desc}" for idx, (tag, desc) in enumerate(chosen_angles))
    orig_preview = " | ".join(x[:80] for x in orig_dialogues[:4] if x)
    user_p = (
        f"Sản phẩm: {short_t}\n"
        f"Số cảnh video cần lồng tiếng mỗi bản: {scene_count} cảnh\n"
        f"Lời thoại bản gốc (HÃY VIẾT KHÁC ĐI KHÔNG LẶP CÂU): {orig_preview or '(Chưa có)'}\n"
        f"Yêu cầu thêm của chủ kênh: {custom_hint or '(Tự nhiên, cuốn hút, chốt đơn mạnh)'}\n\n"
        f"Hãy tạo ĐÚNG {len(chosen_angles)} biến thể theo các góc sau:\n{angle_lines}"
    )

    parsed_variants: List[Dict[str, Any]] = []
    try:
        import hhd_pro_upgrades

        raw_ai = hhd_pro_upgrades.call_ai_any(sys_p, user_p, json_mode=True)
        m_js = re.search(r"\{.*\}", raw_ai, flags=re.S)
        data = json.loads(m_js.group(0) if m_js else raw_ai)
        cand_list = data.get("variants") if isinstance(data, dict) else data
        if isinstance(cand_list, list):
            for idx, item in enumerate(cand_list[: len(chosen_angles)]):
                if not isinstance(item, dict):
                    continue
                dlgs = [str(x).strip() for x in (item.get("dialogues") or []) if str(x).strip()]
                if len(dlgs) >= 1:
                    while len(dlgs) < scene_count:
                        dlgs.append("Mình để sẵn link chính hãng ngay giỏ hàng màu vàng góc trái, mọi người bấm vào săn ưu đãi hôm nay nha!")
                    parsed_variants.append({
                        "angle_tag": str(item.get("angle_tag") or chosen_angles[idx][0]).strip()[:36],
                        "hook_banner": str(item.get("hook_banner") or f"{chosen_angles[idx][0][:18]}: {short_t[:20]}").strip()[:44],
                        "dialogues": dlgs[:scene_count],
                        "cta_banner": str(item.get("cta_banner") or "↙ 🛒 Bấm Giỏ Hàng góc trái nhận ưu đãi hôm nay!").strip()[:68],
                        "caption": str(item.get("caption") or f"Góc trải nghiệm thực tế {short_t} cực đáng tiền! Bấm ngay giỏ hàng góc trái nha! #review #tiktokshop #xuhuong").strip(),
                    })
    except Exception:
        pass

    # Fallback chắc chắn nếu thiếu số lượng biến thể
    fallback_packs = [
        (
            "🔥 Nỗi Đau → Giải Pháp",
            f"🛑 Đừng mua nhầm! Xem {short_t[:22]}",
            [
                f"Ai từng mua nhầm hàng kém chất lượng thì dừng lại xem ngay mẫu {short_t[:42]} bản chuẩn xịn này nha!",
                "Soi cận cảnh từng đường nét hoàn thiện mới thấy chất liệu cực kỳ dày dặn và cứng cáp luôn mọi người ạ.",
                "Đưa vào sử dụng thực tế hàng ngày vừa gọn lẹ vừa giải quyết dứt điểm sự bất tiện trước đây.",
                "Đang có mã trợ giá cực hời ngay giỏ hàng màu vàng góc trái, mọi người bấm vào chốt liền kẻo lỡ nhé!",
            ],
            "↙ 🛒 Bấm Giỏ Hàng góc trái săn Freeship ngay!",
        ),
        (
            "⚡ Test Thực Tế Cận Cảnh",
            f"🔍 Test thật trên tay {short_t[:22]}",
            [
                f"Hôm nay khui hộp test thực chiến cận cảnh em {short_t[:42]} xem bên ngoài có chuẩn như lời đồn không nha!",
                "Cầm trực tiếp trên tay cảm giác chắc nịch, từng chi tiết khớp nối làm rất chỉn chu sắc sảo.",
                "Vận hành thử liên tục mới thấy hiệu quả vượt mong đợi, dùng cho gia đình hay mang theo đều tiện.",
                "Shop uy tín kiểm hàng thoải mái, bấm ngay giỏ hàng góc trái màn hình để áp voucher hôm nay nha!",
            ],
            "↙ 🛒 Đang giảm sâu · Chốt ngay Giỏ Hàng góc trái!",
        ),
        (
            "🛒 Săn Deal Giờ Vàng",
            f"🔥 Deal Hời Hôm Nay: {short_t[:20]}",
            [
                f"Khoan lướt qua mọi người ơi! Mẫu {short_t[:42]} đang chạy chương trình ưu đãi sâu nhất trong tuần này!",
                "Hàng chuẩn loại đẹp, bề mặt hoàn thiện tỉ mỉ nét căng từ trong ra ngoài luôn nha.",
                "Mua một lần dùng bền bỉ lâu dài, tiết kiệm công sức và thời gian hơn hẳn cách cũ.",
                "Suất trợ giá trong giỏ hàng góc trái không còn nhiều đâu, bấm lẹ vào giỏ hàng săn ngay nha!",
            ],
            "↙ 🛒 Số lượng có hạn · Bấm Giỏ Hàng góc trái!",
        ),
        (
            "💬 Giải Đáp Khách Mua",
            f"💬 Giải đáp thật về {short_t[:22]}",
            [
                f"Nhiều bác nhắn hỏi mẫu {short_t[:42]} dùng lâu có bền không thì xem hết clip quay thật này nhé!",
                "Nhìn cận chất liệu thực tế dưới ánh sáng thường nè, dày dặn chắc tay không hề ọp ẹp chút nào.",
                "Lắp đặt và thao tác cực kỳ dễ dàng, ai trong nhà cũng dùng mượt ngay từ lần đầu tiên.",
                "Link chuẩn chính hãng mình ghim sẵn ở giỏ hàng góc trái rồi đó, bấm vào tham khảo liền nha!",
            ],
            "↙ 🛒 Xem chi tiết tại Giỏ Hàng góc trái!",
        ),
        (
            "🎁 Top 3 Lý Do Đáng Mua",
            f"⭐ 3 điểm mê tít ở {short_t[:22]}",
            [
                f"Ba lý do khiến mẫu {short_t[:42]} liên tục cháy hàng suốt mấy tuần vừa qua trên sàn!",
                "Thứ nhất là ngoại hình gọn đẹp hiện đại, chất liệu cao cấp cầm lên tay ưng ngay lập tức.",
                "Thứ hai là công năng thực chiến cực kỳ thông minh, đáp ứng trọn vẹn nhu cầu hàng ngày.",
                "Thứ ba là đang có ưu đãi freeship ngay giỏ hàng góc trái, bấm vào rinh ngay hôm nay nhé!",
            ],
            "↙ 🛒 Săn ưu đãi chính hãng ở Giỏ Hàng góc trái!",
        ),
    ]

    while len(parsed_variants) < len(chosen_angles):
        idx = len(parsed_variants)
        fb_tag, fb_hook, fb_dlgs, fb_cta = fallback_packs[idx % len(fallback_packs)]
        padded_dlgs = list(fb_dlgs[: max(1, scene_count - 1)])
        while len(padded_dlgs) < max(1, scene_count - 1):
            padded_dlgs.append("Từng chi tiết thực tế bên ngoài đều sắc nét, dùng cực kỳ hài lòng luôn mọi người ạ.")
        if scene_count == 1:
            padded_dlgs = [fb_dlgs[0]]
        else:
            padded_dlgs = padded_dlgs[: scene_count - 1] + [fb_dlgs[-1]]
        parsed_variants.append({
            "angle_tag": fb_tag,
            "hook_banner": fb_hook,
            "dialogues": padded_dlgs,
            "cta_banner": fb_cta,
            "caption": f"{fb_hook} — Trải nghiệm thực tế {short_t} quá ưng ý! Bấm ngay giỏ hàng góc trái săn ưu đãi nha! #review #tiktokshop #shopeehaul #xuhuong",
        })

    return parsed_variants


def spin_aff_batch_variants(
    source_batch_id: str,
    variant_count: int = 3,
    auto_rotate_voice: bool = True,
    auto_rotate_bgm: bool = True,
    shuffle_scenes: bool = True,
    custom_hint: str = "",
) -> Dict[str, Any]:
    """
    Nhân bản 1 Gói Thành Phẩm Affiliate thành 2–5 Biến thể khác hoàn toàn về Hook + Lời thoại + Giọng đọc + Nhạc nền + Thứ tự cảnh & Dấu vân tay MP4.
    TỐN 0 LƯỢT MUSE (tái sử dụng các clip MP4 gốc đã quay xong, xuất siêu tốc bằng FFmpeg + TTS).
    """
    from backend import database

    v_cnt = max(1, min(5, int(variant_count or 3)))
    jobs = _read_bgm_jobs()
    src_cfg = dict(jobs.get(source_batch_id) or {})

    with database._db_lock:
        conn = database.get_conn()
        try:
            b_row = conn.execute(
                "SELECT set_name, ratio, output_dir FROM batches WHERE id = ?",
                (source_batch_id,),
            ).fetchone()
            t_rows = conn.execute(
                "SELECT seq, status, output_file, refs_json FROM tasks WHERE batch_id = ? AND archived = 0 ORDER BY seq ASC",
                (source_batch_id,),
            ).fetchall()
        finally:
            conn.close()

    if not b_row:
        raise ValueError("Không tìm thấy gói sản phẩm gốc để nhân bản.")

    sname, ratio, odir = b_row[0] or "AFF_Video", b_row[1] or "9:16", b_row[2] or ""
    base_title = re.sub(r"^\[(?:V\d+|Biến thể[^\]]*)\]\s*", "", str(src_cfg.get("title") or re.sub(r"^AFF\s*·\s*", "", sname)).strip()) or "San_Pham"

    raw_clips: List[str] = []
    ref_paths: List[str] = list(src_cfg.get("product_ref_paths") or [])
    for r in t_rows:
        if r[1] == "done" and r[2] and os.path.isfile(r[2]):
            bn = os.path.basename(r[2])
            if not bn.startswith(("01_Video_Hoan_Chinh", "VIDEO_HOAN_CHINH_")):
                raw_clips.append(r[2])
                try:
                    for rf in json.loads(r[3] or "[]"):
                        rp = str(database.REFS_DIR / rf)
                        if os.path.isfile(rp) and rp not in ref_paths:
                            ref_paths.append(rp)
                except Exception:
                    pass

    src_dir_path = Path(odir) if odir else (_DATA_DIR / "outputs" / "Shopee_TikTok_AFF")
    raw_clips, _ = _archive_or_recover_clean_scenes(src_dir_path, raw_clips, src_cfg)

    if not raw_clips:
        raise ValueError("Gói gốc chưa có các file cảnh quay thành phần để nhân bản biến thể!")

    n_scenes = len(raw_clips)
    orig_dlgs = list(src_cfg.get("dialogues") or [])
    variant_scripts = _generate_spin_variant_scripts(
        product_title=base_title,
        scene_count=n_scenes,
        variant_count=v_cnt,
        orig_dialogues=orig_dlgs,
        custom_hint=custom_hint,
    )

    # Danh sách giọng Edge Neural Việt & Đa ngữ an toàn 100% (không lo thiếu key) để xoay vòng đa sắc thái
    base_voice = str(src_cfg.get("tts_voice") or "edge:vi-VN-HoaiMyNeural")
    voice_pool = [
        "edge:vi-VN-HoaiMyNeural",
        "edge:vi-VN-NamMinhNeural",
        base_voice,
    ]
    # Bổ sung giọng Gemini nếu người dùng đã cấu hình Gemini Key
    try:
        from hhd_core import tts_studio
        if tts_studio.collect_all_gemini_keys():
            for gv in ("gemini:Kore", "gemini:Aoede", "gemini:Puck"):
                if gv not in voice_pool:
                    voice_pool.append(gv)
    except Exception:
        pass
    dedup_voices: List[str] = []
    for vp in ([base_voice] + voice_pool):
        if vp not in dedup_voices:
            dedup_voices.append(vp)

    bgm_pool = [
        "preset_flash_sale",
        "preset_upbeat_pop",
        "preset_lofi_chill",
        "preset_acoustic_warm",
        "preset_luxury_soft",
    ]
    sub_pool = ["capcut_pop", "tiktok_gold", "healing_box"]
    speed_pool = [1.06, 1.12, 1.03, 1.09, 1.14]

    parent_out_root = Path(odir).parent if odir else (_DATA_DIR / "outputs" / "Shopee_TikTok_AFF")
    parent_out_root.mkdir(parents=True, exist_ok=True)

    created_variants: List[Dict[str, Any]] = []
    for idx_v, v_script in enumerate(variant_scripts, start=1):
        # Đảo thứ tự các cảnh mở đầu/giữa thông minh (giữ cảnh chốt CTA cuối cùng cố định để cử chỉ tay chỉ giỏ hàng khớp thoại cuối!)
        ordered_clips = list(raw_clips)
        if shuffle_scenes and n_scenes >= 3:
            head_mid = list(raw_clips[:-1])
            shift = idx_v % len(head_mid)
            if shift == 0 and len(head_mid) >= 2:
                head_mid = list(reversed(head_mid))
            else:
                head_mid = head_mid[shift:] + head_mid[:shift]
            ordered_clips = head_mid + [raw_clips[-1]]
        elif shuffle_scenes and n_scenes == 2 and idx_v % 2 == 1:
            ordered_clips = [raw_clips[1], raw_clips[0]]

        chosen_voice = dedup_voices[idx_v % len(dedup_voices)] if auto_rotate_voice else base_voice
        chosen_bgm = bgm_pool[(idx_v - 1) % len(bgm_pool)] if auto_rotate_bgm else str(src_cfg.get("bgm_id") or "preset_upbeat_pop")
        chosen_sub = sub_pool[(idx_v - 1) % len(sub_pool)]
        chosen_speed = speed_pool[(idx_v - 1) % len(speed_pool)]

        new_bid = f"aff_spin_{uuid.uuid4().hex[:8]}"
        var_title = f"[V{idx_v} · {v_script['angle_tag']}] {base_title}"
        var_dir = parent_out_root / f"{_safe_slug(base_title, 'AFF')}_V{idx_v}_{new_bid[-4:]}"
        var_dir.mkdir(parents=True, exist_ok=True)
        now_iso = database.now_iso()

        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute(
                    """
                    INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                    VALUES (?, 'video', 10, ?, 2, 30, ?, ?, 0, ?)
                    """,
                    (new_bid, ratio, str(var_dir), now_iso, f"AFF · {var_title[:85]}"),
                )
                conn.commit()
            finally:
                conn.close()

        jobs_cur = _read_bgm_jobs()
        jobs_cur[new_bid] = {
            "batch_id": new_bid,
            "parent_batch_id": source_batch_id,
            "is_spun_variant": True,
            "variant_tag": v_script["angle_tag"],
            "visual_spin_idx": idx_v,
            "source_clips": ordered_clips,
            "product_ref_paths": ref_paths,
            "title": var_title,
            "hook_banner": v_script["hook_banner"],
            "dialogues": v_script["dialogues"],
            "caption": v_script["caption"],
            "aff_link": str(src_cfg.get("aff_link") or ""),
            "bgm_id": chosen_bgm,
            "bgm_volume": float(src_cfg.get("bgm_volume") or 0.18),
            "auto_ducking": True,
            "voice_mode": "tts_viet",
            "tts_voice": chosen_voice,
            "tts_speed": chosen_speed,
            "burn_subs": True,
            "sub_preset": chosen_sub,
            "cart_cta_enabled": True,
            "cta_banner": v_script["cta_banner"],
            "auto_merge": False,
            "merge_status": "merging",
            "updated_at": time.time(),
        }
        _save_bgm_jobs(jobs_cur)

        merged_res = merge_aff_batch_with_bgm(
            batch_id=new_bid,
            bgm_id=chosen_bgm,
            voice_mode="tts_viet",
            tts_voice=chosen_voice,
            tts_speed=chosen_speed,
            burn_subs=True,
            sub_preset=chosen_sub,
            cart_cta_enabled=True,
            cta_banner=v_script["cta_banner"],
            override_dialogues=v_script["dialogues"],
            visual_spin_idx=idx_v,
        )
        created_variants.append(merged_res)

    database.log_event(
        f"🧬 [Affiliate Spin A/B] Đã đẻ siêu tốc {len(created_variants)} Gói Biến Thể mới tinh (0 tốn lượt Muse) cho '{base_title[:38]}'!",
        "info",
    )
    return {
        "ok": True,
        "source_batch_id": source_batch_id,
        "created_count": len(created_variants),
        "variants": created_variants,
    }


def delete_aff_batch_package(batch_id: str, delete_disk_files: bool = False) -> Dict[str, Any]:
    from backend import database

    bid = (batch_id or "").strip()
    if not bid:
        raise ValueError("Thiếu batch_id cần xóa.")

    jobs = _read_bgm_jobs()
    j_info = jobs.get(bid) or {}
    out_dir_str = ""

    with database._db_lock:
        conn = database.get_conn()
        try:
            b_row = conn.execute("SELECT output_dir FROM batches WHERE id = ?", (bid,)).fetchone()
            if b_row and b_row[0]:
                out_dir_str = str(b_row[0])
            for sql, params in (
                ("DELETE FROM task_segment_attempts WHERE task_id IN (SELECT id FROM tasks WHERE batch_id = ?)", (bid,)),
                ("DELETE FROM task_attempts WHERE task_id IN (SELECT id FROM tasks WHERE batch_id = ?)", (bid,)),
                ("DELETE FROM events WHERE task_id IN (SELECT id FROM tasks WHERE batch_id = ?)", (bid,)),
                ("DELETE FROM task_segments WHERE task_id IN (SELECT id FROM tasks WHERE batch_id = ?)", (bid,)),
                ("DELETE FROM film_batch_projects WHERE batch_id = ?", (bid,)),
                ("DELETE FROM completion_notices WHERE batch_id = ?", (bid,)),
                ("UPDATE library_items SET archived = 1 WHERE batch_id = ?", (bid,)),
            ):
                try:
                    conn.execute(sql, params)
                except Exception:
                    pass
            conn.execute("DELETE FROM tasks WHERE batch_id = ?", (bid,))
            conn.execute("DELETE FROM batches WHERE id = ?", (bid,))
            conn.commit()
        finally:
            conn.close()

    if bid in jobs:
        jobs[bid]["deleted"] = True
        jobs.pop(bid, None)
        _save_bgm_jobs(jobs)

    removed_disk = False
    if delete_disk_files:
        cand_dir = out_dir_str or (str(Path(j_info["final_video"]).parent) if j_info.get("final_video") else "")
        if cand_dir:
            try:
                resolved = Path(cand_dir).resolve()
                outputs_root = (_DATA_DIR / "outputs").resolve()
                if outputs_root in resolved.parents and resolved != outputs_root and resolved.is_dir():
                    shutil.rmtree(resolved, ignore_errors=True)
                    removed_disk = True
            except Exception:
                pass

    return {"ok": True, "batch_id": bid, "removed_disk": removed_disk}


def get_recent_aff_batches_summary(limit: int = 60) -> List[Dict[str, Any]]:
    from backend import database

    jobs = _read_bgm_jobs()
    with database._db_lock:
        conn = database.get_conn()
        try:
            b_rows = conn.execute(
                """
                SELECT id, set_name, ratio, output_dir, created_at
                FROM batches
                WHERE set_name LIKE 'AFF ·%'
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            out_list: List[Dict[str, Any]] = []
            for br in b_rows:
                bid, sname, ratio, odir, cat = br[0], br[1] or "", br[2] or "9:16", br[3] or "", br[4] or ""
                j_info = jobs.get(bid) or {}
                if j_info.get("deleted"):
                    continue

                t_rows = conn.execute(
                    "SELECT status, output_file FROM tasks WHERE batch_id = ? AND archived = 0 ORDER BY seq ASC",
                    (bid,),
                ).fetchall()
                total_sc = len(t_rows)
                done_sc = sum(1 for r in t_rows if r[0] == "done" and r[1] and os.path.isfile(r[1]))
                queued_sc = sum(1 for r in t_rows if r[0] in ("queued", "running", "processing", "retrying", "generating", "sending", "opening_chat"))

                if total_sc == 0 and j_info.get("source_clips"):
                    valid_src = [cp for cp in (j_info.get("source_clips") or []) if cp and os.path.isfile(str(cp))]
                    total_sc = len(valid_src)
                    done_sc = len(valid_src)

                final_v = str(j_info.get("final_video") or "")
                if final_v and not os.path.isfile(final_v):
                    final_v = ""
                if not final_v and odir and os.path.isdir(odir):
                    p01 = Path(odir) / "01_Video_Hoan_Chinh.mp4"
                    if p01.is_file():
                        final_v = str(p01)
                    else:
                        cands = sorted(Path(odir).glob("VIDEO_HOAN_CHINH_*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
                        if cands:
                            final_v = str(cands[0])

                thumb_f = str(j_info.get("thumbnail_file") or "")
                if not thumb_f and odir and (Path(odir) / "02_Anh_Bia_Thumbnail.jpg").is_file():
                    thumb_f = str(Path(odir) / "02_Anh_Bia_Thumbnail.jpg")

                cap_txt = str(j_info.get("caption") or "")
                if odir:
                    for cname in ("03_Caption_Hashtag_LinkAff.txt", "Caption_Hashtag_TikTok.txt"):
                        cf = Path(odir) / cname
                        if cf.is_file():
                            try:
                                cap_txt = cf.read_text(encoding="utf-8", errors="ignore")
                                break
                            except Exception:
                                pass

                out_list.append({
                    "batch_id": bid,
                    "parent_batch_id": j_info.get("parent_batch_id") or "",
                    "is_spun_variant": bool(j_info.get("is_spun_variant", False)),
                    "variant_tag": j_info.get("variant_tag") or "",
                    "aff_link": j_info.get("aff_link") or "",
                    "hook_banner": j_info.get("hook_banner") or "",
                    "title": j_info.get("title") or re.sub(r"^AFF\s*·\s*", "", sname).strip() or bid,
                    "ratio": ratio,
                    "output_dir": odir,
                    "created_at": cat,
                    "total_scenes": total_sc,
                    "done_scenes": done_sc,
                    "active_scenes": queued_sc,
                    "merge_status": "done" if final_v else (j_info.get("merge_status") or ("ready_to_merge" if done_sc > 0 else "waiting")),
                    "final_video": final_v,
                    "thumbnail_file": thumb_f if (thumb_f and os.path.isfile(thumb_f)) else "",
                    "final_duration": j_info.get("final_duration") or (_probe_duration(final_v) if final_v else 0),
                    "bgm_id": j_info.get("bgm_id") or "preset_upbeat_pop",
                    "bgm_volume": j_info.get("bgm_volume") if j_info.get("bgm_volume") is not None else 0.18,
                    "auto_ducking": bool(j_info.get("auto_ducking", True)),
                    "voice_mode": j_info.get("voice_mode") or "muse_native",
                    "tts_voice": j_info.get("tts_voice") or "edge:vi-VN-HoaiMyNeural",
                    "tts_speed": j_info.get("tts_speed") or 1.05,
                    "burn_subs": bool(j_info.get("burn_subs", True)),
                    "sub_preset": j_info.get("sub_preset") or "tiktok_gold",
                    "cart_cta_enabled": bool(j_info.get("cart_cta_enabled", True)),
                    "cta_banner": j_info.get("cta_banner") or "🛒 Bấm ngay Giỏ Hàng góc trái săn ưu đãi hôm nay!",
                    "dialogues": list(j_info.get("dialogues") or []),
                    "caption": cap_txt,
                })
        finally:
            conn.close()
    return out_list


def register_aff_bgm_routes(app: FastAPI) -> None:
    from hhd_core import tts_studio

    start_aff_bgm_watcher()

    @app.get("/api/hhd/shop/bgm/list")
    async def api_bgm_list():
        tracks = await asyncio.to_thread(list_all_bgm_tracks)
        return {
            "ok": True,
            "tracks": tracks,
            "tts_voices": tts_studio.TTS_VOICE_CATALOG,
        }

    @app.post("/api/hhd/shop/tts/preview")
    async def api_aff_tts_preview(request: Request):
        body = await request.json()
        voice_spec = str(body.get("voice") or "edge:vi-VN-HoaiMyNeural").strip()
        speed = max(0.75, min(1.45, float(body.get("speed") or 1.04)))
        raw_text = str(body.get("text") or "").strip()[:950]
        if len(raw_text) < 6:
            is_male = any(k in voice_spec for k in ("NamMinh", "Brian", "Andrew", "Remy", "Hyunsu", "Puck", "Charon", "Fenrir", "Orus", "onyx", "echo"))
            raw_text = (
                "Ê anh em coi nè, hàng cầm lên tay hoàn thiện cực kỳ chắc chắn luôn nha, bấm ngay giỏ hàng góc trái nhận ưu đãi hôm nay!"
                if is_male
                else "Trời ơi mấy bà coi nè, hàng bên ngoài xinh xỉu mà chất cực kỳ ưng ý luôn á, bấm ngay giỏ hàng góc trái chốt liền nha!"
            )

        preview_dir = _BGM_DIR / "_voice_previews"
        preview_dir.mkdir(parents=True, exist_ok=True)
        cache_key = hashlib.md5(f"v422|{voice_spec}|{round(speed, 2)}|{raw_text}".encode("utf-8")).hexdigest()[:16]
        cached_mp3 = preview_dir / f"prev_{cache_key}.mp3"

        def _synth_prev() -> Path:
            if cached_mp3.is_file() and cached_mp3.stat().st_size > 512:
                return cached_mp3
            import hhd_pro_upgrades

            def _gw():
                cfg = hhd_pro_upgrades.load_adv_config()
                return {
                    "base_url": cfg.get("custom_base_url") or "http://127.0.0.1:20128/v1",
                    "api_keys": cfg.get("custom_api_keys") or [],
                }

            res = tts_studio.synthesize_script_to_voice(
                text=raw_text,
                voice_spec=voice_spec,
                speed=speed,
                title_hint="aff_preview",
                gemini_keys_provider=tts_studio.collect_all_gemini_keys,
                custom_gateway_provider=_gw,
            )
            gen_p = Path(res["path"])
            if gen_p.is_file():
                shutil.move(str(gen_p), str(cached_mp3))
            return cached_mp3

        try:
            mp3_p = await asyncio.to_thread(_synth_prev)
            return {
                "ok": True,
                "stream_url": f"/api/hhd/shop/tts/preview-file?name={mp3_p.name}&t={int(time.time())}",
                "text": raw_text,
            }
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Không phát thử được giọng này: {exc}") from exc

    @app.get("/api/hhd/shop/tts/preview-file")
    async def api_aff_tts_preview_file(name: str = ""):
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "", name or "")
        p = (_BGM_DIR / "_voice_previews" / safe_name).resolve()
        if p.parent != (_BGM_DIR / "_voice_previews").resolve() or not p.is_file():
            raise HTTPException(status_code=404, detail="Không tìm thấy file nghe thử.")
        return FileResponse(str(p), media_type="audio/mpeg", filename=p.name)

    @app.get("/api/hhd/shop/bgm/stream")
    async def api_bgm_stream(id: str = "preset_upbeat_pop"):
        p = await asyncio.to_thread(resolve_bgm_file_by_id, id)
        if not p or not p.is_file():
            raise HTTPException(status_code=404, detail="Không tìm thấy bản nhạc này.")
        return FileResponse(str(p), media_type="audio/mpeg", filename=p.name)

    @app.post("/api/hhd/shop/bgm/upload")
    async def api_bgm_upload(file: UploadFile = File(...)):
        orig_name = file.filename or "nhac_nen.mp3"
        stem = _safe_slug(Path(orig_name).stem, "Nhac_Rieng")
        tmp_in = _BGM_DIR / f"_tmp_{uuid.uuid4().hex[:8]}{Path(orig_name).suffix.lower() or '.mp3'}"
        out_mp3 = _BGM_DIR / f"custom_{stem}_{uuid.uuid4().hex[:4]}.mp3"
        try:
            raw = await file.read(150 * 1024 * 1024)
            tmp_in.write_bytes(raw)

            def _convert():
                subprocess.run(
                    [
                        _get_bin("ffmpeg"), "-y", "-i", str(tmp_in),
                        "-vn", "-ar", "44100", "-ac", "2",
                        "-c:a", "libmp3lame", "-b:a", "192k",
                        str(out_mp3),
                    ],
                    check=True,
                    capture_output=True,
                    creationflags=_CREATE_NO_WINDOW,
                    timeout=90,
                )

            await asyncio.to_thread(_convert)
        except Exception as exc:
            out_mp3.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail=f"Không đọc được file âm thanh/video này: {exc}") from exc
        finally:
            tmp_in.unlink(missing_ok=True)

        tracks = await asyncio.to_thread(list_all_bgm_tracks)
        return {"ok": True, "selected_id": out_mp3.stem, "tracks": tracks}

    @app.post("/api/hhd/shop/bgm/extract-url")
    async def api_bgm_extract_url(request: Request):
        body = await request.json()
        url = _validate_public_url(str(body.get("url") or ""))
        ytdlp = _get_bin("yt-dlp")
        tag = f"tiktok_{int(time.time()) % 100000}"
        tmp_tpl = str(_BGM_DIR / f"_yt_{tag}.%(ext)s")
        out_mp3 = _BGM_DIR / f"{tag}.mp3"

        def _pull():
            proc = subprocess.run(
                [
                    ytdlp, "--no-playlist", "--no-warnings",
                    "-x", "--audio-format", "mp3", "--audio-quality", "192K",
                    "--ffmpeg-location", str(_FFMPEG_BIN_DIR),
                    "-o", tmp_tpl, url,
                ],
                capture_output=True,
                text=True,
                creationflags=_CREATE_NO_WINDOW,
                timeout=120,
            )
            cands = list(_BGM_DIR.glob(f"_yt_{tag}*"))
            if proc.returncode != 0 or not cands:
                raise RuntimeError((proc.stderr or proc.stdout or "Không tải được nhạc từ link này.")[-280:])
            src = cands[0]
            if src.suffix.lower() == ".mp3":
                os.replace(src, out_mp3)
            else:
                subprocess.run(
                    [_get_bin("ffmpeg"), "-y", "-i", str(src), "-vn", "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)],
                    check=True, capture_output=True, creationflags=_CREATE_NO_WINDOW, timeout=60,
                )
            for c in _BGM_DIR.glob(f"_yt_{tag}*"):
                c.unlink(missing_ok=True)

        try:
            await asyncio.to_thread(_pull)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        tracks = await asyncio.to_thread(list_all_bgm_tracks)
        return {"ok": True, "selected_id": out_mp3.stem, "tracks": tracks}

    @app.get("/api/hhd/shop/batches")
    async def api_shop_list_batches():
        items = await asyncio.to_thread(get_recent_aff_batches_summary, 60)
        return {"ok": True, "batches": items}

    @app.post("/api/hhd/shop/batches/spin-variants")
    async def api_shop_spin_variants(request: Request):
        body = await request.json()
        batch_id = str(body.get("batch_id") or "").strip()
        if not batch_id:
            raise HTTPException(status_code=400, detail="Thiếu mã gói sản phẩm gốc (batch_id).")
        try:
            res = await asyncio.to_thread(
                spin_aff_batch_variants,
                source_batch_id=batch_id,
                variant_count=int(body.get("variant_count") or 3),
                auto_rotate_voice=bool(body.get("auto_rotate_voice", True)),
                auto_rotate_bgm=bool(body.get("auto_rotate_bgm", True)),
                shuffle_scenes=bool(body.get("shuffle_scenes", True)),
                custom_hint=str(body.get("custom_hint") or "").strip(),
            )
            return res
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/hhd/shop/batches/delete")
    async def api_shop_delete_batch(request: Request):
        body = await request.json()
        batch_id = str(body.get("batch_id") or "").strip()
        delete_files = bool(body.get("delete_disk_files", False))
        try:
            return await asyncio.to_thread(delete_aff_batch_package, batch_id, delete_files)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/hhd/shop/batches/open-multiplatform")
    async def api_shop_open_multiplatform(request: Request):
        import webbrowser

        body = await request.json()
        platform = str(body.get("platform") or "reels").strip().lower()
        video_path = str(body.get("video_path") or "").strip()

        target_urls = {
            "reels": "https://www.facebook.com/reels/create",
            "shopee_video": "https://banhang.shopee.vn/creator-center/video-upload",
            "youtube_shorts": "https://studio.youtube.com",
        }
        open_url = target_urls.get(platform, target_urls["reels"])

        # Mở trình duyệt thật của người dùng tới trang đăng kênh + bôi đen sẵn file 01_Video_Hoan_Chinh.mp4 trong Explorer để kéo-thả 1 giây!
        webbrowser.open(open_url)
        if video_path:
            try:
                resolved = Path(video_path).expanduser().resolve()
                data_root = _DATA_DIR.resolve()
                if (resolved == data_root or data_root in resolved.parents) and resolved.is_file():
                    subprocess.Popen(["explorer.exe", f"/select,{resolved}"])
            except Exception:
                pass
        return {"ok": True, "url": open_url, "platform": platform}

    @app.post("/api/hhd/shop/batches/remix")
    async def api_shop_remix_batch(request: Request):
        body = await request.json()
        batch_id = str(body.get("batch_id") or "").strip()
        if not batch_id:
            raise HTTPException(status_code=400, detail="Thiếu mã lô video (batch_id).")
        try:
            res = await asyncio.to_thread(
                merge_aff_batch_with_bgm,
                batch_id,
                body.get("bgm_id"),
                body.get("bgm_volume"),
                body.get("auto_ducking"),
                body.get("voice_mode"),
                body.get("tts_voice"),
                body.get("burn_subs"),
                body.get("sub_preset"),
                body.get("cart_cta_enabled"),
                body.get("cta_banner"),
                body.get("tts_speed"),
                body.get("dialogues"),
            )
            return res
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/hhd/shop/video-stream")
    async def api_shop_video_stream(path: str = "", download: int = 0):
        if not path:
            raise HTTPException(status_code=400, detail="Thiếu đường dẫn tệp.")
        resolved = Path(path).expanduser().resolve()
        data_root = _DATA_DIR.resolve()
        if resolved != data_root and data_root not in resolved.parents:
            raise HTTPException(status_code=403, detail="Chỉ cho phép truy cập tệp trong thư mục dữ liệu HHD Muse.")
        if not resolved.is_file():
            raise HTTPException(status_code=404, detail="Không tìm thấy tệp.")
        disp = "attachment" if int(download or 0) == 1 else "inline"
        mtype = "image/jpeg" if resolved.suffix.lower() in (".jpg", ".jpeg") else "video/mp4"
        return FileResponse(str(resolved), media_type=mtype, filename=resolved.name, content_disposition_type=disp)

    @app.post("/api/hhd/shop/open-output-folder")
    async def api_shop_open_output_folder(request: Request):
        body = await request.json()
        raw_p = str(body.get("path") or "").strip()
        if not raw_p:
            raise HTTPException(status_code=400, detail="Thiếu đường dẫn.")
        resolved = Path(raw_p).expanduser().resolve()
        data_root = _DATA_DIR.resolve()
        if resolved != data_root and data_root not in resolved.parents:
            raise HTTPException(status_code=403, detail="Từ chối truy cập ngoài thư mục dữ liệu.")
        if resolved.is_file():
            subprocess.Popen(["explorer.exe", f"/select,{resolved}"])
        elif resolved.is_dir():
            subprocess.Popen(["explorer.exe", str(resolved)])
        return {"ok": True}
