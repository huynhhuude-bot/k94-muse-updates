# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Xưởng Tạo Giọng Đọc AI Khép Kín (Kịch Bản -> Giọng Đọc TTS -> Video & Slide / Affiliate)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Hỗ trợ 3 Engine TTS không cần cài thêm thư viện ngoài (38 Giọng Đọc Đa Phong Cách):
  1. Microsoft Edge Neural TTS v2 (Sec-MS-GEC v2 · Miễn phí 100%, Giọng Việt + Persona Bán Hàng + Đa ngôn ngữ đọc Việt 24kHz)
  2. Gemini 2.5 Flash Preview TTS (10 Giọng Phòng Thu 24kHz - Tự nhận Key từ Cài đặt / Hồ sơ AI / Pool Key)
  3. 9Router / Custom OpenAI Audio Speech (/v1/audio/speech)
"""

import os
import re
import ssl
import uuid
import json
import time
import struct
import secrets
import base64
import hashlib
import asyncio
import subprocess
import urllib.parse
import urllib.request
from email.utils import parsedate_to_datetime
from functools import lru_cache
from xml.sax.saxutils import escape as xml_escape
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import FastAPI, Request, HTTPException
from hhd_core import APP_DIR, DATA_DIR

TTS_OUT_DIR: Path = DATA_DIR / "outputs" / "VoiceSlide_HHD" / "_uploads"
_FFMPEG_BIN_DIR: Path = APP_DIR / "ffmpeg" / "bin"
_CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

EDGE_TRUSTED_CLIENT_TOKEN = "6A5AA1D4EAFF4E9FB37E23D68491D6F4"
EDGE_CHROMIUM_FULL_VERSION = "143.0.3650.75"
EDGE_CHROMIUM_MAJOR = EDGE_CHROMIUM_FULL_VERSION.split(".", 1)[0]
EDGE_SEC_MS_GEC_VERSION = f"2-{EDGE_CHROMIUM_FULL_VERSION}"
EDGE_WIN_EPOCH = 11644473600

# ==============================================================================
# THUẬT TOÁN KÝ TOKEN BẢO MẬT SEC-MS-GEC V2 CHUẨN MICROSOFT EDGE 143+ (PURE PYTHON)
# ==============================================================================
_SHA256_INITIAL = (
    0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A,
    0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19,
)
_SHA256_STATE = (
    0xFD9FBEA2, 0x91243CE7, 0xBE499094, 0xCD2E1E0A,
    0x6C006F49, 0x04BD35AB, 0xFEB0A7E4, 0x03EFFBD2,
)
_SHA256_SCHEDULE = (
    0xEB24BF9E, 0x1558691F, 0xA0C09EE2, 0x0CFA32BA,
    0xA622EE8C, 0xD1DD9491, 0xC0DD25A0, 0xF9E70AB6,
    0xF0C31573, 0x7058CE4E, 0x7188E606, 0x00E5AB33,
    0xD258B060, 0x72766564,
)
_SHA256_ROUND_CONSTANTS = (
    0x428A2F98, 0x71374491, 0xB5C0FBCF, 0xE9B5DBA5, 0x3956C25B, 0x59F111F1, 0x923F82A4, 0xAB1C5ED5,
    0xD807AA98, 0x12835B01, 0x243185BE, 0x550C7DC3, 0x72BE5D74, 0x80DEB1FE, 0x9BDC06A7, 0xC19BF174,
    0xE49B69C1, 0xEFBE4786, 0x0FC19DC6, 0x240CA1CC, 0x2DE92C6F, 0x4A7484AA, 0x5CB0A9DC, 0x76F988DA,
    0x983E5152, 0xA831C66D, 0xB00327C8, 0xBF597FC7, 0xC6E00BF3, 0xD5A79147, 0x06CA6351, 0x14292967,
    0x27B70A85, 0x2E1B2138, 0x4D2C6DFC, 0x53380D13, 0x650A7354, 0x766A0ABB, 0x81C2C92E, 0x92722C85,
    0xA2BFE8A1, 0xA81A664B, 0xC24B8B70, 0xC76C51A3, 0xD192E819, 0xD6990624, 0xF40E3585, 0x106AA070,
    0x19A4C116, 0x1E376C08, 0x2748774C, 0x34B0BCB5, 0x391C0CB3, 0x4ED8AA4A, 0x5B9CCA4F, 0x682E6FF3,
    0x748F82EE, 0x78A5636F, 0x84C87814, 0x8CC70208, 0x90BEFFFA, 0xA4506CEB, 0xBEF9A3F7, 0xC67178F2,
)
_SHA256_ADJUSTMENT = 0xC9DC06A7
_SHA256_BLOCK_CONSTANTS = _SHA256_ROUND_CONSTANTS[:14] + (_SHA256_ADJUSTMENT,) + _SHA256_ROUND_CONSTANTS[15:]
_SHA256_SIGMA0_ADJUSTMENT = 0x059C0B80
_SHA256_SIGMA1_ADJUSTMENT = 0x000B92C0
_CS64_COEFFICIENTS = (
    (0xE82E91B1, 0xB32700D0), (0x44DE24C6, 0x88DFF51D), (0x3BEB65BC, 0x29514038),
    (0xC89C5933, 0xB328CBDF), (0x8D1EC211, 0xD405B4D5), (0x314EF5D5, 0x26E55F3C),
    (0xE92491B1, 0x607801C6), (0xF0A5B9D5, 0x82B2C1FB), (0x06064CF3, 0xFA51A3DA),
    (0xDA79FA60, 0x207CC464), (0xBED20560, 0x3C3C74F3), (0x89F9C9F8, 0xD2D14B61),
    (0x35FA38C6, 0xBB04A2C1), (0xCB49E3C6, 0xC5626167),
)
_CS64_FACTOR = 0x82893933
_CS64_ADJUSTMENT0 = 0xF2F90B1A
_CS64_ADJUSTMENT1 = 0x0B1A0000
_U32_MASK = 0xFFFFFFFF

_clock_skew_sec: float = 0.0
_clock_synced_at: float = 0.0


def _rol16(v: int) -> int:
    v &= _U32_MASK
    return ((v << 16) | (v >> 16)) & _U32_MASK


def _words_le4_even(data: bytes) -> List[int]:
    padded = data + b"\x00" * ((-len(data)) % 4)
    if not padded:
        return []
    words = list(struct.unpack(f"<{len(padded) // 4}I", padded))
    if len(words) % 2:
        words.append(0)
    return words


def _sigma0(v: int) -> int:
    return ((v >> 7) ^ (v << 25) ^ (v >> 18) ^ (v << 14) ^ (v >> 3)) & _U32_MASK


def _sigma1(v: int) -> int:
    return ((v >> 17) ^ (v << 15) ^ (v >> 19) ^ (v << 13) ^ (v >> 10)) & _U32_MASK


def _sha256_rounds(state: Tuple[int, ...], words: List[int], first_round: int = 0) -> Tuple[int, ...]:
    a, b, c, d, e, f, g, h = state
    mask = _U32_MASK
    constants = _SHA256_BLOCK_CONSTANTS if first_round == 14 else _SHA256_ROUND_CONSTANTS
    for idx in range(first_round, 64):
        rot_e = e * 0x100000001
        rot_a = a * 0x100000001
        t1 = (
            h
            + ((rot_e >> 6) ^ (rot_e >> 11) ^ (rot_e >> 25))
            + (g ^ (e & (f ^ g)))
            + constants[idx]
            + words[idx]
        )
        t2 = ((rot_a >> 2) ^ (rot_a >> 13) ^ (rot_a >> 22)) + ((a & b) | (c & (a | b)))
        a, b, c, d, e, f, g, h = (t1 + t2) & mask, a, b, c, (d + t1) & mask, e, f, g
    return a, b, c, d, e, f, g, h


def _expand_sha256_schedule(words: List[int], first_word: int = 16) -> None:
    mask = _U32_MASK
    for idx in range(first_word, 64):
        x, y = words[idx - 2], words[idx - 15]
        s1 = (x >> 17) ^ (x << 15) ^ (x >> 19) ^ (x << 13) ^ (x >> 10)
        s0 = (y >> 7) ^ (y << 25) ^ (y >> 18) ^ (y << 14) ^ (y >> 3)
        words.append((s1 + words[idx - 7] + s0 + words[idx - 16]) & mask)


@lru_cache(maxsize=2)
def _sha256_init(data7: bytes) -> Tuple[int, ...]:
    mask = _U32_MASK
    words = [0] * 14 + [int.from_bytes(data7[:3], "big"), int.from_bytes(data7[3:7], "big")]
    for idx in range(16, 30):
        val = _SHA256_SCHEDULE[idx - 16]
        if idx - 2 >= 14:
            val += (_sigma1(words[idx - 2]) ^ _SHA256_SIGMA1_ADJUSTMENT) if idx == 16 else _sigma1(words[idx - 2])
        if idx - 7 >= 14:
            val += words[idx - 7]
        if idx - 15 >= 14:
            val += (_sigma0(words[idx - 15]) ^ _SHA256_SIGMA0_ADJUSTMENT) if idx == 29 else _sigma0(words[idx - 15])
        words.append(val & mask)
    words.append(
        (_sigma1(words[28]) + words[23] + _sigma0(words[15]) + words[14] + _SHA256_ADJUSTMENT - _SHA256_ROUND_CONSTANTS[14]) & mask
    )
    _expand_sha256_schedule(words, 31)
    working = _sha256_rounds(_SHA256_STATE, words, 14)
    return tuple((x + y) & mask for x, y in zip(_SHA256_INITIAL, working))


def _sha256_digest_custom(data: bytes) -> bytes:
    mask = _U32_MASK
    length = 57 + len(data)
    padded = data[7:] + b"\x80" + b"\x00" * ((55 - length) % 64) + struct.pack(">Q", length * 8)
    state = _sha256_init(data[:7])
    for offset in range(0, len(padded), 64):
        words = list(struct.unpack(">16I", padded[offset : offset + 64]))
        _expand_sha256_schedule(words)
        working = _sha256_rounds(state, words)
        state = tuple((x + y) & mask for x, y in zip(state, working))
    return struct.pack(">8I", *state)


def _cs64_digest(data: bytes, digest: bytes) -> Tuple[int, int]:
    mask = _U32_MASK
    key_a, key_b = struct.unpack_from("<II", digest)
    key_a |= 1
    key_b |= 1
    factors = ((key_a * _CS64_FACTOR) & mask, (key_b * _CS64_FACTOR) & mask)
    terms = [(coeff * factors[idx % 2]) & mask for idx, (coeff, _) in enumerate(_CS64_COEFFICIENTS)]
    offsets = [off for _, off in _CS64_COEFFICIENTS]
    for idx, word in enumerate(_words_le4_even(b"\x00" + data)):
        term = word * (key_a if idx % 2 == 0 else key_b)
        off = _rol16(word) * (0xEF0569FB if idx % 2 == 0 else 0xC31713DB)
        if idx == 0:
            term += _CS64_ADJUSTMENT0 * factors[0]
            off += _CS64_ADJUSTMENT1
        terms.append(term & mask)
        offsets.append(off & mask)
    swap_acc = swap_last = state = acc = 0
    for idx in range(0, len(terms), 2):
        x, y = terms[idx], terms[idx + 1]
        t = _rol16((offsets[idx] + x) & mask)
        q = (t * 0x76F50F34) & mask
        swap_acc += (_rol16(q) * 0xC3EFEA97 + q) & mask
        t = _rol16((offsets[idx + 1] + y) & mask)
        q = (t * 0x1881CE3C) & mask
        swap_last = (_rol16(q) * 0x35BD1EC9 + q) & mask
        swap_acc = (swap_acc + swap_last) & mask

        state = (state * key_a + x) & mask
        state = (_rol16(state) * 0xCF98B111) & mask
        state = (_rol16(state) * 0x87085B9F) & mask
        state = (_rol16(state) * 0x12CEB96D) & mask
        state = (_rol16(state) * 0x257E1D83) & mask
        acc += state
        t = (state * key_b + y) & mask
        t = (_rol16(t) * 0xA27416F5) & mask
        t = (_rol16(t) * 0xD38396FF) & mask
        state = (_rol16((_rol16(t) * 0x7C932B89) & mask) * 0xBFA49F69) & mask
        acc = (acc + state) & mask
    return swap_last ^ state, swap_acc ^ acc


def _sync_real_utc_clock_if_needed(force: bool = False) -> float:
    """Đồng bộ giờ UTC thực từ header Date của Bing/Google để chống lỗi HTTP 403 khi máy tính lệch ngày giờ."""
    global _clock_skew_sec, _clock_synced_at
    now = time.time()
    if not force and _clock_synced_at > 0 and (now - _clock_synced_at) < 1800:
        return now + _clock_skew_sec
    for probe_url in ("https://www.bing.com", "https://www.microsoft.com", "https://www.google.com"):
        try:
            req = urllib.request.Request(probe_url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=4) as resp:
                d_hdr = resp.headers.get("Date")
                if d_hdr:
                    srv_ts = parsedate_to_datetime(d_hdr).timestamp()
                    _clock_skew_sec = srv_ts - time.time()
                    _clock_synced_at = time.time()
                    return time.time() + _clock_skew_sec
        except Exception:
            continue
    return now + _clock_skew_sec


def _generate_sec_ms_gec(force_resync: bool = False) -> str:
    unix_ts = _sync_real_utc_clock_if_needed(force=force_resync)
    ticks = unix_ts + EDGE_WIN_EPOCH
    ticks -= ticks % 300
    ticks *= 1e7
    str_to_hash = f"{ticks:.0f}{EDGE_TRUSTED_CLIENT_TOKEN}".encode("ascii")
    digest = _sha256_digest_custom(str_to_hash)
    cs64 = struct.pack("<II", *_cs64_digest(str_to_hash, digest)).hex().upper()
    return f"{cs64}-{digest.hex().upper()}"


def _format_ms_voice_name(short_voice: str) -> str:
    m = re.match(r"^([a-z]{2,})-([A-Z]{2,})-(.+Neural)$", (short_voice or "").strip())
    if not m:
        return short_voice
    lang, region, name = m.group(1), m.group(2), m.group(3)
    if "-" in name:
        region = f"{region}-{name[:name.find('-')]}"
        name = name[name.find("-") + 1 :]
    return f"Microsoft Server Speech Text to Speech Voice ({lang}-{region}, {name})"


# ==============================================================================
# DANH MỤC 38 GIỌNG ĐỌC AI ĐA PHONG CÁCH (33 GIỌNG VIỆT & AFFILIATE CHUYÊN DỤNG)
# ==============================================================================
TTS_VOICE_CATALOG: List[Dict[str, Any]] = [
    # --- NHÓM 1: 🇻🇳 GIỌNG VIỆT CHUẨN & PERSONA REVIEW BÁN HÀNG (MIỄN PHÍ 100% · EDGE AI V2) ---
    {
        "id": "edge:vi-VN-HoaiMyNeural",
        "engine": "edge", "voice": "vi-VN-HoaiMyNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 4, "aff_ready": True,
        "group": "🇻🇳 Giọng Việt Chuẩn & Persona Bán Hàng (Miễn phí 100%)",
        "label": "🇻🇳 Nữ Hoài My · Truyền cảm tự nhiên (Review Đa Ngành · Miễn phí)",
    },
    {
        "id": "edge:vi-VN-HoaiMyNeural:koc_energetic",
        "engine": "edge", "voice": "vi-VN-HoaiMyNeural", "lang": "vi",
        "pitch": "+7Hz", "base_rate": 12, "aff_ready": True,
        "group": "🇻🇳 Giọng Việt Chuẩn & Persona Bán Hàng (Miễn phí 100%)",
        "label": "🇻🇳 Nữ Khánh Vy · Trẻ trung bắt trend (Thời trang / Mỹ phẩm · Miễn phí)",
    },
    {
        "id": "edge:vi-VN-HoaiMyNeural:flash_sale",
        "engine": "edge", "voice": "vi-VN-HoaiMyNeural", "lang": "vi",
        "pitch": "+5Hz", "base_rate": 18, "aff_ready": True,
        "group": "🇻🇳 Giọng Việt Chuẩn & Persona Bán Hàng (Miễn phí 100%)",
        "label": "🇻🇳 Nữ Bảo Ngọc · Săn Deal Flash Sale dồn dập (Chốt đơn nhanh · Miễn phí)",
    },
    {
        "id": "edge:vi-VN-HoaiMyNeural:soft_healing",
        "engine": "edge", "voice": "vi-VN-HoaiMyNeural", "lang": "vi",
        "pitch": "-4Hz", "base_rate": -4, "aff_ready": True,
        "group": "🇻🇳 Giọng Việt Chuẩn & Persona Bán Hàng (Miễn phí 100%)",
        "label": "🇻🇳 Nữ Thảo Tâm · Dịu dàng tâm sự (Mẹ & Bé / Decor / Chữa lành · Miễn phí)",
    },
    {
        "id": "edge:vi-VN-HoaiMyNeural:luxury",
        "engine": "edge", "voice": "vi-VN-HoaiMyNeural", "lang": "vi",
        "pitch": "-7Hz", "base_rate": 0, "aff_ready": True,
        "group": "🇻🇳 Giọng Việt Chuẩn & Persona Bán Hàng (Miễn phí 100%)",
        "label": "🇻🇳 Nữ Minh Châu · Sang trọng đằm thắm (Skincare / Hàng cao cấp · Miễn phí)",
    },
    {
        "id": "edge:vi-VN-NamMinhNeural",
        "engine": "edge", "voice": "vi-VN-NamMinhNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 4, "aff_ready": True,
        "group": "🇻🇳 Giọng Việt Chuẩn & Persona Bán Hàng (Miễn phí 100%)",
        "label": "🇻🇳 Nam Nam Minh · Trầm ấm uy tín (Đồ Nam / Gia dụng · Miễn phí)",
    },
    {
        "id": "edge:vi-VN-NamMinhNeural:tech_fast",
        "engine": "edge", "voice": "vi-VN-NamMinhNeural", "lang": "vi",
        "pitch": "+5Hz", "base_rate": 13, "aff_ready": True,
        "group": "🇻🇳 Giọng Việt Chuẩn & Persona Bán Hàng (Miễn phí 100%)",
        "label": "🇻🇳 Nam Hoàng Nam · Năng động dứt khoát (Công nghệ / Phụ kiện / Xe · Miễn phí)",
    },
    {
        "id": "edge:vi-VN-NamMinhNeural:deep_cinema",
        "engine": "edge", "voice": "vi-VN-NamMinhNeural", "lang": "vi",
        "pitch": "-8Hz", "base_rate": -2, "aff_ready": True,
        "group": "🇻🇳 Giọng Việt Chuẩn & Persona Bán Hàng (Miễn phí 100%)",
        "label": "🇻🇳 Nam Tuấn Kiệt · Trầm hùng thuyết phục (Đồng hồ / Phong thủy · Miễn phí)",
    },
    {
        "id": "edge:vi-VN-NamMinhNeural:friendly",
        "engine": "edge", "voice": "vi-VN-NamMinhNeural", "lang": "vi",
        "pitch": "+8Hz", "base_rate": 9, "aff_ready": True,
        "group": "🇻🇳 Giọng Việt Chuẩn & Persona Bán Hàng (Miễn phí 100%)",
        "label": "🇻🇳 Nam Minh Khôi · Gần gũi vui vẻ (Ẩm thực / Đời sống · Miễn phí)",
    },

    # --- NHÓM 2: 🌟 GIỌNG ĐA NGÔN NGỮ THẾ HỆ MỚI ĐỌC TIẾNG VIỆT (MIỄN PHÍ 100%) ---
    {
        "id": "edge:en-US-AvaMultilingualNeural",
        "engine": "edge", "voice": "en-US-AvaMultilingualNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 5, "aff_ready": True,
        "group": "🌟 Giọng AI Thế Hệ Mới Đọc Tiếng Việt (Miễn phí 100%)",
        "label": "🌟 Nữ Ava Multilingual · Hiện đại sang xịn đọc Việt (Unbox / Lifestyle)",
    },
    {
        "id": "edge:en-US-EmmaMultilingualNeural",
        "engine": "edge", "voice": "en-US-EmmaMultilingualNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 6, "aff_ready": True,
        "group": "🌟 Giọng AI Thế Hệ Mới Đọc Tiếng Việt (Miễn phí 100%)",
        "label": "🌟 Nữ Emma Multilingual · Tươi sáng trẻ trung đọc Việt (Gen-Z Haul)",
    },
    {
        "id": "edge:fr-FR-VivienneMultilingualNeural",
        "engine": "edge", "voice": "fr-FR-VivienneMultilingualNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 4, "aff_ready": True,
        "group": "🌟 Giọng AI Thế Hệ Mới Đọc Tiếng Việt (Miễn phí 100%)",
        "label": "🌟 Nữ Vivienne · Thanh lịch nhẹ nhàng đọc Việt (Nước hoa / Làm đẹp)",
    },
    {
        "id": "edge:de-DE-SeraphinaMultilingualNeural",
        "engine": "edge", "voice": "de-DE-SeraphinaMultilingualNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 5, "aff_ready": True,
        "group": "🌟 Giọng AI Thế Hệ Mới Đọc Tiếng Việt (Miễn phí 100%)",
        "label": "🌟 Nữ Seraphina · Ngọt ngào cuốn hút đọc Việt (Kể chuyện / Daily Vlog)",
    },
    {
        "id": "edge:pt-BR-ThalitaMultilingualNeural",
        "engine": "edge", "voice": "pt-BR-ThalitaMultilingualNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 6, "aff_ready": True,
        "group": "🌟 Giọng AI Thế Hệ Mới Đọc Tiếng Việt (Miễn phí 100%)",
        "label": "🌟 Nữ Thalita · Năng lượng sôi nổi đọc Việt (Đồ ăn / Săn Sale)",
    },
    {
        "id": "edge:en-US-BrianMultilingualNeural",
        "engine": "edge", "voice": "en-US-BrianMultilingualNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 5, "aff_ready": True,
        "group": "🌟 Giọng AI Thế Hệ Mới Đọc Tiếng Việt (Miễn phí 100%)",
        "label": "🌟 Nam Brian Multilingual · Trẻ trung hiện đại đọc Việt (Tech / Đồ tập)",
    },
    {
        "id": "edge:en-US-AndrewMultilingualNeural",
        "engine": "edge", "voice": "en-US-AndrewMultilingualNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 4, "aff_ready": True,
        "group": "🌟 Giọng AI Thế Hệ Mới Đọc Tiếng Việt (Miễn phí 100%)",
        "label": "🌟 Nam Andrew Multilingual · Điềm đạm chuyên gia đọc Việt (Review sâu)",
    },
    {
        "id": "edge:fr-FR-RemyMultilingualNeural",
        "engine": "edge", "voice": "fr-FR-RemyMultilingualNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 4, "aff_ready": True,
        "group": "🌟 Giọng AI Thế Hệ Mới Đọc Tiếng Việt (Miễn phí 100%)",
        "label": "🌟 Nam Remy · Lịch lãm ấm áp đọc Việt (Thời trang Nam / Nước hoa)",
    },
    {
        "id": "edge:ko-KR-HyunsuMultilingualNeural",
        "engine": "edge", "voice": "ko-KR-HyunsuMultilingualNeural", "lang": "vi",
        "pitch": "+0Hz", "base_rate": 5, "aff_ready": True,
        "group": "🌟 Giọng AI Thế Hệ Mới Đọc Tiếng Việt (Miễn phí 100%)",
        "label": "🌟 Nam Hyunsu · Phong cách Hàn Quốc đọc Việt (Mỹ phẩm / K-Style)",
    },

    # --- NHÓM 3: ✨ GIỌNG PHÒNG THU GEMINI 2.5 STUDIO 24KHZ (DÙNG API KEY CÀI ĐẶT / POOL) ---
    {
        "id": "gemini:Kore",
        "engine": "gemini", "voice": "Kore", "lang": "multi", "aff_ready": True,
        "group": "✨ Giọng Phòng Thu Gemini 2.5 Studio (24kHz · Chuẩn KOC)",
        "label": "✨ Gemini Studio · Nữ Kore (Cảm xúc tự nhiên, rõ nét · Khuyên dùng)",
    },
    {
        "id": "gemini:Zephyr",
        "engine": "gemini", "voice": "Zephyr", "lang": "multi", "aff_ready": True,
        "group": "✨ Giọng Phòng Thu Gemini 2.5 Studio (24kHz · Chuẩn KOC)",
        "label": "✨ Gemini Studio · Nữ Zephyr (Tươi vui, sáng trong trẻo · Review Hot)",
    },
    {
        "id": "gemini:Aoede",
        "engine": "gemini", "voice": "Aoede", "lang": "multi", "aff_ready": True,
        "group": "✨ Giọng Phòng Thu Gemini 2.5 Studio (24kHz · Chuẩn KOC)",
        "label": "✨ Gemini Studio · Nữ Aoede (Mềm mại, sang trọng · Mỹ phẩm / Thời trang)",
    },
    {
        "id": "gemini:Leda",
        "engine": "gemini", "voice": "Leda", "lang": "multi", "aff_ready": True,
        "group": "✨ Giọng Phòng Thu Gemini 2.5 Studio (24kHz · Chuẩn KOC)",
        "label": "✨ Gemini Studio · Nữ Leda (Trẻ trung Gen-Z, bắt tai · Unbox / Haul)",
    },
    {
        "id": "gemini:Callirrhoe",
        "engine": "gemini", "voice": "Callirrhoe", "lang": "multi", "aff_ready": True,
        "group": "✨ Giọng Phòng Thu Gemini 2.5 Studio (24kHz · Chuẩn KOC)",
        "label": "✨ Gemini Studio · Nữ Callirrhoe (Thân thiện, dễ mến · Gia dụng / Đời sống)",
    },
    {
        "id": "gemini:Despina",
        "engine": "gemini", "voice": "Despina", "lang": "multi", "aff_ready": True,
        "group": "✨ Giọng Phòng Thu Gemini 2.5 Studio (24kHz · Chuẩn KOC)",
        "label": "✨ Gemini Studio · Nữ Despina (Mượt mà, thuyết phục · Chốt đơn)",
    },
    {
        "id": "gemini:Puck",
        "engine": "gemini", "voice": "Puck", "lang": "multi", "aff_ready": True,
        "group": "✨ Giọng Phòng Thu Gemini 2.5 Studio (24kHz · Chuẩn KOC)",
        "label": "✨ Gemini Studio · Nam Puck (Năng lượng bùng nổ · Săn Sale / Công nghệ)",
    },
    {
        "id": "gemini:Charon",
        "engine": "gemini", "voice": "Charon", "lang": "multi", "aff_ready": True,
        "group": "✨ Giọng Phòng Thu Gemini 2.5 Studio (24kHz · Chuẩn KOC)",
        "label": "✨ Gemini Studio · Nam Charon (Trầm ấm, chuyên gia uy tín)",
    },
    {
        "id": "gemini:Fenrir",
        "engine": "gemini", "voice": "Fenrir", "lang": "multi", "aff_ready": True,
        "group": "✨ Giọng Phòng Thu Gemini 2.5 Studio (24kHz · Chuẩn KOC)",
        "label": "✨ Gemini Studio · Nam Fenrir (Mạnh mẽ, hào hứng · Thể thao / Đồ Nam)",
    },
    {
        "id": "gemini:Orus",
        "engine": "gemini", "voice": "Orus", "lang": "multi", "aff_ready": True,
        "group": "✨ Giọng Phòng Thu Gemini 2.5 Studio (24kHz · Chuẩn KOC)",
        "label": "✨ Gemini Studio · Nam Orus (Chững chạc, điềm đạm · Cao cấp)",
    },

    # --- NHÓM 4: 🌐 CỔNG 9ROUTER / OPENAI AUDIO SPEECH ---
    {
        "id": "openai:nova",
        "engine": "openai", "voice": "nova", "lang": "multi", "aff_ready": True,
        "group": "🌐 Cổng 9Router / OpenAI TTS",
        "label": "🌐 OpenAI / 9Router · Nữ Nova (Sáng rõ năng động)",
    },
    {
        "id": "openai:shimmer",
        "engine": "openai", "voice": "shimmer", "lang": "multi", "aff_ready": True,
        "group": "🌐 Cổng 9Router / OpenAI TTS",
        "label": "🌐 OpenAI / 9Router · Nữ Shimmer (Dịu êm truyền cảm)",
    },
    {
        "id": "openai:coral",
        "engine": "openai", "voice": "coral", "lang": "multi", "aff_ready": True,
        "group": "🌐 Cổng 9Router / OpenAI TTS",
        "label": "🌐 OpenAI / 9Router · Nữ Coral (Tự nhiên ấm áp)",
    },
    {
        "id": "openai:alloy",
        "engine": "openai", "voice": "alloy", "lang": "multi", "aff_ready": True,
        "group": "🌐 Cổng 9Router / OpenAI TTS",
        "label": "🌐 OpenAI / 9Router · Trung tính Alloy (Hiện đại)",
    },
    {
        "id": "openai:onyx",
        "engine": "openai", "voice": "onyx", "lang": "multi", "aff_ready": True,
        "group": "🌐 Cổng 9Router / OpenAI TTS",
        "label": "🌐 OpenAI / 9Router · Nam Onyx (Trầm sâu uy lực)",
    },
    {
        "id": "openai:echo",
        "engine": "openai", "voice": "echo", "lang": "multi", "aff_ready": True,
        "group": "🌐 Cổng 9Router / OpenAI TTS",
        "label": "🌐 OpenAI / 9Router · Nam Echo (Mượt mà kể chuyện)",
    },

    # --- NHÓM 5: 🌏 GIỌNG NGOẠI NGỮ BẢN ĐỊA CHO KÊNH NGOẠI (VOICE -> VIDEO & SLIDE) ---
    {
        "id": "edge:es-MX-DaliaNeural",
        "engine": "edge", "voice": "es-MX-DaliaNeural", "lang": "es",
        "pitch": "+0Hz", "base_rate": 0, "aff_ready": False,
        "group": "🌏 Giọng Ngoại Ngữ Bản Địa (Kênh Quốc Tế)",
        "label": "🇲🇽 Nữ Dalia Tây Ban Nha (Drama Viral · Edge AI)",
    },
    {
        "id": "edge:es-MX-JorgeNeural",
        "engine": "edge", "voice": "es-MX-JorgeNeural", "lang": "es",
        "pitch": "+0Hz", "base_rate": 0, "aff_ready": False,
        "group": "🌏 Giọng Ngoại Ngữ Bản Địa (Kênh Quốc Tế)",
        "label": "🇲🇽 Nam Jorge Tây Ban Nha (Kể chuyện · Edge AI)",
    },
    {
        "id": "edge:ja-JP-NanamiNeural",
        "engine": "edge", "voice": "ja-JP-NanamiNeural", "lang": "ja",
        "pitch": "+0Hz", "base_rate": 0, "aff_ready": False,
        "group": "🌏 Giọng Ngoại Ngữ Bản Địa (Kênh Quốc Tế)",
        "label": "🇯🇵 Nữ Nanami Nhật Bản (Edge AI)",
    },
    {
        "id": "edge:ko-KR-SunHiNeural",
        "engine": "edge", "voice": "ko-KR-SunHiNeural", "lang": "ko",
        "pitch": "+0Hz", "base_rate": 0, "aff_ready": False,
        "group": "🌏 Giọng Ngoại Ngữ Bản Địa (Kênh Quốc Tế)",
        "label": "🇰🇷 Nữ SunHi Hàn Quốc (Edge AI)",
    },
    {
        "id": "edge:zh-CN-XiaoxiaoNeural",
        "engine": "edge", "voice": "zh-CN-XiaoxiaoNeural", "lang": "zh",
        "pitch": "+0Hz", "base_rate": 0, "aff_ready": False,
        "group": "🌏 Giọng Ngoại Ngữ Bản Địa (Kênh Quốc Tế)",
        "label": "🇨🇳 Nữ Xiaoxiao Trung Quốc (Edge AI)",
    },
]


def collect_all_gemini_keys(extra_keys: Optional[List[str]] = None) -> List[str]:
    """Tự động thu thập toàn bộ API Key Gemini từ Pool Key, Cài đặt chính và Hồ sơ AI."""
    out: List[str] = []
    for ek in (extra_keys or []):
        k = (ek or "").strip()
        if k and k not in out:
            out.append(k)
    try:
        import hhd_pro_upgrades
        adv = hhd_pro_upgrades.load_adv_config()
        for pk in (adv.get("gemini_key_pool") or []):
            k = (pk or "").strip()
            if k and k not in out:
                out.append(k)
    except Exception:
        pass
    try:
        from backend import database
        st = database.get_settings_dict()
        sk = (st.get("_decrypted_api_key") or "").strip()
        sprov = (st.get("ai_provider") or "gemini").strip().lower()
        if sk and (sk.startswith(("AIza", "AQ.")) or sprov == "gemini") and not sk.startswith("sk-"):
            if sk not in out:
                out.append(sk)
        with database._db_lock:
            conn = database.get_conn()
            try:
                for row in conn.execute("SELECT provider, encrypted_key FROM prompt_ai_profiles").fetchall():
                    if row and row[1]:
                        dk = (database.decrypt_secret(row[1]) or "").strip()
                        prov = (row[0] or "").strip().lower()
                        if dk and (dk.startswith(("AIza", "AQ.")) or prov == "gemini") and not dk.startswith(("sk-", "key_")):
                            if dk not in out:
                                out.append(dk)
            finally:
                conn.close()
    except Exception:
        pass
    return out


def _get_bin(name: str) -> str:
    cand = _FFMPEG_BIN_DIR / f"{name}.exe"
    if cand.is_file():
        return str(cand)
    return name


def _probe_duration(file_path: str) -> float:
    ffprobe = _get_bin("ffprobe")
    try:
        out = subprocess.check_output(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", file_path],
            stderr=subprocess.STDOUT,
            creationflags=_CREATE_NO_WINDOW,
            timeout=20,
        ).decode("utf-8", errors="ignore").strip()
        return max(0.0, float(out))
    except Exception:
        return 0.0


def _clean_ctrl_chars(text: str) -> str:
    chars = list(text or "")
    for i, ch in enumerate(chars):
        code = ord(ch)
        if (0 <= code <= 8) or (11 <= code <= 12) or (14 <= code <= 31):
            chars[i] = " "
    return "".join(chars)


def _split_text_into_tts_chunks(text: str, max_chars: int = 1800) -> List[str]:
    clean = re.sub(r"\r\n?", "\n", _clean_ctrl_chars(text).strip())
    if not clean:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n+", clean) if p.strip()]
    chunks: List[str] = []
    cur = ""
    for para in paragraphs:
        sentences = re.split(r"(?<=[.!?…。！？])\s+", para)
        for sent in sentences:
            s = sent.strip()
            if not s:
                continue
            if len(s) > max_chars:
                words = s.split(" ")
                sub = ""
                for w in words:
                    if len(sub) + len(w) + 1 <= max_chars:
                        sub = f"{sub} {w}".strip()
                    else:
                        if sub:
                            chunks.append(sub)
                        sub = w
                if sub:
                    s = sub
                else:
                    continue
            if len(cur) + len(s) + 2 <= max_chars:
                cur = f"{cur}\n{s}".strip() if cur else s
            else:
                if cur:
                    chunks.append(cur)
                cur = s
    if cur:
        chunks.append(cur)
    return chunks


async def _edge_tts_chunk_async(
    text: str,
    voice: str,
    rate_pct: int,
    out_mp3: Path,
    pitch_hz: str = "+0Hz",
) -> None:
    import inspect
    import websockets

    full_voice = _format_ms_voice_name(voice)
    rate_clamped = max(-50, min(80, int(rate_pct)))
    rate_str = f"{rate_clamped:+d}%"
    pitch_str = pitch_hz if re.match(r"^[+-]\d+Hz$", str(pitch_hz or "")) else "+0Hz"

    ssl_ctx = ssl.create_default_context()
    sig = inspect.signature(websockets.connect)
    hdr_kw = "additional_headers" if "additional_headers" in sig.parameters else "extra_headers"

    last_err: Optional[Exception] = None
    for attempt in range(3):
        try:
            conn_id = uuid.uuid4().hex
            sec_gec = _generate_sec_ms_gec(force_resync=(attempt > 0))
            ws_url = (
                "wss://speech.platform.bing.com/consumer/speech/synthesize/readaloud/edge/v1"
                f"?TrustedClientToken={EDGE_TRUSTED_CLIENT_TOKEN}"
                f"&ConnectionId={conn_id}"
                f"&Sec-MS-GEC={sec_gec}"
                f"&Sec-MS-GEC-Version={EDGE_SEC_MS_GEC_VERSION}"
            )
            headers = {
                "Pragma": "no-cache",
                "Cache-Control": "no-cache",
                "Origin": "chrome-extension://jdiccldimpdaibmpdkjnbmckianbfold",
                "Accept-Encoding": "gzip, deflate, br, zstd",
                "Accept-Language": "en-US,en;q=0.9",
                "Cookie": f"muid={secrets.token_hex(16).upper()};",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    f"(KHTML, like Gecko) Chrome/{EDGE_CHROMIUM_MAJOR}.0.0.0 Safari/537.36 "
                    f"Edg/{EDGE_CHROMIUM_MAJOR}.0.0.0"
                ),
            }

            req_id = uuid.uuid4().hex
            real_now = _sync_real_utc_clock_if_needed()
            ts_str = time.strftime("%a %b %d %Y %H:%M:%S GMT+0000 (Coordinated Universal Time)", time.gmtime(real_now))

            cfg_msg = (
                f"X-Timestamp:{ts_str}\r\n"
                "Content-Type:application/json; charset=utf-8\r\n"
                "Path:speech.config\r\n\r\n"
                '{"context":{"synthesis":{"audio":{"metadataoptions":'
                '{"sentenceBoundaryEnabled":"false","wordBoundaryEnabled":"false"},'
                '"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n'
            )
            ssml = (
                "<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='en-US'>"
                f"<voice name='{xml_escape(full_voice)}'>"
                f"<prosody pitch='{pitch_str}' rate='{rate_str}' volume='+0%'>"
                f"{xml_escape(_clean_ctrl_chars(text))}"
                "</prosody></voice></speak>"
            )
            ssml_msg = (
                f"X-RequestId:{req_id}\r\n"
                "Content-Type:application/ssml+xml\r\n"
                f"X-Timestamp:{ts_str}Z\r\n"
                "Path:ssml\r\n\r\n"
                f"{ssml}"
            )

            audio_bytes = bytearray()
            ws_kwargs: Dict[str, Any] = {"ssl": ssl_ctx, "max_size": 16 * 1024 * 1024, "open_timeout": 18, hdr_kw: headers}

            async with websockets.connect(ws_url, **ws_kwargs) as ws:
                await ws.send(cfg_msg)
                await ws.send(ssml_msg)
                while True:
                    msg = await asyncio.wait_for(ws.recv(), timeout=40)
                    if isinstance(msg, bytes):
                        if len(msg) > 2:
                            hdr_len = int.from_bytes(msg[:2], byteorder="big")
                            hdr_txt = msg[2 : 2 + hdr_len].decode("utf-8", errors="ignore")
                            if "Path:audio" in hdr_txt:
                                audio_bytes.extend(msg[2 + hdr_len :])
                    elif isinstance(msg, str):
                        if "Path:turn.end" in msg:
                            break

            if len(audio_bytes) >= 256:
                out_mp3.write_bytes(bytes(audio_bytes))
                return
            last_err = RuntimeError("Edge TTS trả dữ liệu rỗng.")
        except Exception as exc:
            last_err = exc
            if attempt < 2:
                await asyncio.sleep(0.45 * (attempt + 1))

    raise RuntimeError(f"Edge TTS lỗi sau 3 lần thử: {last_err}")


def _google_translate_tts_fallback_chunk(text: str, lang: str, out_mp3: Path) -> None:
    """Dự phòng khẩn cấp qua Google Translate TTS nếu mạng khách chặn hoàn toàn cổng WebSocket."""
    sub_parts = _split_text_into_tts_chunks(text, max_chars=175)
    buf = bytearray()
    tl = (lang or "vi").split("-")[0] or "vi"
    if tl == "multi":
        tl = "vi"
    for sp in sub_parts:
        q = urllib.parse.quote(sp)
        url = f"https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl={tl}&q={q}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            buf.extend(resp.read())
    if len(buf) < 256:
        raise RuntimeError("Không thể tạo âm thanh dự phòng.")
    out_mp3.write_bytes(bytes(buf))


def _gemini_tts_chunk(text: str, voice_name: str, api_keys: List[str], out_mp3: Path) -> None:
    all_keys = collect_all_gemini_keys(api_keys)
    if not all_keys:
        raise RuntimeError("Chưa cấu hình Gemini API Key trong Cài đặt / Pool Key để dùng giọng Phòng Thu Gemini Studio!")
    last_err = ""
    for key in all_keys:
        try:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-2.5-flash-preview-tts:generateContent?key={urllib.parse.quote(key)}"
            )
            body = {
                "contents": [{"parts": [{"text": text}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {
                            "prebuiltVoiceConfig": {"voiceName": voice_name or "Kore"}
                        }
                    },
                },
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=75) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
            parts = (((raw.get("candidates") or [{}])[0].get("content") or {}).get("parts")) or []
            b64_audio = ""
            mime_type = ""
            for p in parts:
                inl = p.get("inlineData") or p.get("inline_data") or {}
                if inl.get("data"):
                    b64_audio = inl["data"]
                    mime_type = str(inl.get("mimeType") or inl.get("mime_type") or "audio/L16;rate=24000")
                    break
            if not b64_audio:
                raise RuntimeError("Gemini TTS không trả dữ liệu audio.")
            pcm_bytes = base64.b64decode(b64_audio)
            raw_pcm = out_mp3.with_suffix(".pcm")
            raw_pcm.write_bytes(pcm_bytes)
            try:
                ffmpeg = _get_bin("ffmpeg")
                m_rate = re.search(r"rate=(\d+)", mime_type)
                srate = m_rate.group(1) if m_rate else "24000"
                subprocess.run(
                    [
                        ffmpeg, "-y",
                        "-f", "s16le", "-ar", srate, "-ac", "1", "-i", str(raw_pcm),
                        "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3),
                    ],
                    capture_output=True,
                    creationflags=_CREATE_NO_WINDOW,
                    timeout=60,
                    check=True,
                )
            finally:
                raw_pcm.unlink(missing_ok=True)
            if out_mp3.is_file() and out_mp3.stat().st_size > 256:
                return
        except Exception as exc:
            last_err = str(exc)
            continue
    raise RuntimeError(f"Lỗi Gemini Studio TTS: {last_err}")


def _openai_compatible_tts_chunk(
    text: str,
    voice_name: str,
    base_url: str,
    api_keys: List[str],
    speed: float,
    out_mp3: Path,
) -> None:
    b_url = (base_url or "http://127.0.0.1:20128/v1").rstrip("/")
    if not b_url.endswith("/v1"):
        b_url = b_url + "/v1"
    endpoint = f"{b_url}/audio/speech"
    keys = [k for k in (api_keys or []) if k] or ["sk-9router-local"]
    last_err = ""
    for k in keys:
        try:
            payload = json.dumps({
                "model": "tts-1",
                "input": text,
                "voice": voice_name or "nova",
                "response_format": "mp3",
                "speed": max(0.5, min(2.0, float(speed or 1.0))),
            }, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                endpoint,
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {k}",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=75) as resp:
                audio_raw = resp.read()
            if len(audio_raw) < 256:
                raise RuntimeError("Cổng TTS trả về dữ liệu quá ngắn.")
            out_mp3.write_bytes(audio_raw)
            return
        except Exception as exc:
            last_err = str(exc)
    raise RuntimeError(f"Lỗi cổng 9Router/OpenAI TTS ({endpoint}): {last_err}")


def synthesize_script_to_voice(
    text: str,
    voice_spec: str = "edge:vi-VN-HoaiMyNeural",
    speed: float = 1.0,
    title_hint: str = "HHD_TTS",
    gemini_keys_provider: Optional[Callable[[], List[str]]] = None,
    custom_gateway_provider: Optional[Callable[[], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    clean_text = (text or "").strip()
    if len(clean_text) < 4:
        raise ValueError("Vui lòng nhập nội dung kịch bản / lời thoại cần đọc (ít nhất 4 ký tự)!")

    TTS_OUT_DIR.mkdir(parents=True, exist_ok=True)
    cat_entry = next((v for v in TTS_VOICE_CATALOG if v["id"] == voice_spec), None)
    pitch_hz = "+0Hz"
    base_rate_offset = 0
    if cat_entry:
        engine = str(cat_entry["engine"])
        voice_name = str(cat_entry["voice"])
        lang = str(cat_entry["lang"])
        pitch_hz = str(cat_entry.get("pitch") or "+0Hz")
        base_rate_offset = int(cat_entry.get("base_rate") or 0)
    elif ":" in str(voice_spec):
        parts_v = str(voice_spec).split(":")
        engine, voice_name = parts_v[0], parts_v[1]
        lang = voice_name.split("-")[0] if "-" in voice_name else "vi"
    else:
        engine, voice_name, lang = "edge", "vi-VN-HoaiMyNeural", "vi"

    spd = max(0.65, min(1.55, float(speed or 1.0)))
    rate_pct = int(round((spd - 1.0) * 100)) + base_rate_offset

    max_len = 1800 if engine == "edge" else (2400 if engine == "gemini" else 2000)
    chunks = _split_text_into_tts_chunks(clean_text, max_chars=max_len)
    if not chunks:
        raise ValueError("Không tách được câu thoại hợp lệ từ văn bản.")

    safe_slug = re.sub(r"[^0-9A-Za-zÀ-ỹ_-]+", "_", (title_hint or "KichBan_TTS").strip())[:45].strip("_") or "KichBan_TTS"
    job_tag = f"{safe_slug}_{int(time.time())}_{uuid.uuid4().hex[:5]}"
    tmp_dir = TTS_OUT_DIR / f"_tts_tmp_{job_tag}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    final_mp3 = TTS_OUT_DIR / f"{job_tag}.mp3"

    gem_keys = collect_all_gemini_keys(gemini_keys_provider() if gemini_keys_provider else [])
    gw_cfg = custom_gateway_provider() if custom_gateway_provider else {}

    part_files: List[Path] = []
    try:
        for idx, ch_txt in enumerate(chunks):
            p_mp3 = tmp_dir / f"part_{idx:04d}.mp3"
            if engine == "gemini":
                try:
                    _gemini_tts_chunk(ch_txt, voice_name, gem_keys, p_mp3)
                except Exception:
                    # Nếu tài khoản hết hạn mức Gemini TTS tạm thời -> tự chuyển mượt sang giọng Nam/Nữ Edge Neural tương ứng
                    fb_edge = "vi-VN-NamMinhNeural" if voice_name in ("Puck", "Charon", "Fenrir", "Orus") else "vi-VN-HoaiMyNeural"
                    asyncio.run(_edge_tts_chunk_async(ch_txt, fb_edge, rate_pct, p_mp3, pitch_hz="+0Hz"))
            elif engine == "openai":
                _openai_compatible_tts_chunk(
                    ch_txt,
                    voice_name,
                    str(gw_cfg.get("base_url") or ""),
                    list(gw_cfg.get("api_keys") or []),
                    spd,
                    p_mp3,
                )
            else:
                try:
                    asyncio.run(_edge_tts_chunk_async(ch_txt, voice_name, rate_pct, p_mp3, pitch_hz=pitch_hz))
                except Exception:
                    _google_translate_tts_fallback_chunk(ch_txt, lang, p_mp3)
            part_files.append(p_mp3)

        if len(part_files) == 1 and not (engine == "gemini" and abs(spd - 1.0) >= 0.04):
            part_files[0].replace(final_mp3)
        else:
            ffmpeg = _get_bin("ffmpeg")
            concat_list = tmp_dir / "concat.txt"
            concat_lines = [f"file '{str(pf.resolve()).replace(chr(39), chr(39)+chr(92)+chr(39)+chr(39))}'" for pf in part_files]
            concat_list.write_text("\n".join(concat_lines), encoding="utf-8")
            cmd = [
                ffmpeg, "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
            ]
            if engine == "gemini" and abs(spd - 1.0) >= 0.04:
                cmd.extend(["-filter:a", f"atempo={spd:.2f}"])
            cmd.extend(["-c:a", "libmp3lame", "-b:a", "192k", str(final_mp3)])
            subprocess.run(cmd, capture_output=True, creationflags=_CREATE_NO_WINDOW, timeout=180, check=True)
    finally:
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)

    dur = round(_probe_duration(str(final_mp3)), 2)
    return {
        "ok": True,
        "path": str(final_mp3.resolve()),
        "filename": final_mp3.name,
        "duration": dur,
        "chunks_count": len(chunks),
        "voice_spec": voice_spec,
        "char_count": len(clean_text),
    }


def register_tts_routes(
    app: FastAPI,
    grant_media_fn: Optional[Callable[[Path], None]] = None,
    gemini_keys_provider: Optional[Callable[[], List[str]]] = None,
    custom_gateway_provider: Optional[Callable[[], Dict[str, Any]]] = None,
) -> None:
    if getattr(app.state, "hhd_tts_routes_registered", False):
        return

    @app.get("/api/hhd/tts/voices")
    async def api_tts_voices():
        return {"ok": True, "voices": TTS_VOICE_CATALOG}

    @app.post("/api/hhd/tts/generate")
    async def api_tts_generate(req: Request):
        body = await req.json()
        text = str((body or {}).get("text") or "").strip()
        voice_spec = str((body or {}).get("voice") or "edge:vi-VN-HoaiMyNeural").strip()
        speed = float((body or {}).get("speed") or 1.0)
        title_hint = str((body or {}).get("title") or "Voice_AI_K94").strip()

        def _work():
            return synthesize_script_to_voice(
                text=text,
                voice_spec=voice_spec,
                speed=speed,
                title_hint=title_hint,
                gemini_keys_provider=gemini_keys_provider,
                custom_gateway_provider=custom_gateway_provider,
            )

        try:
            res = await asyncio.to_thread(_work)
            if grant_media_fn and res.get("path"):
                grant_media_fn(Path(res["path"]))
            return res
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Lỗi tạo giọng đọc AI: {exc}") from exc

    app.state.hhd_tts_routes_registered = True
