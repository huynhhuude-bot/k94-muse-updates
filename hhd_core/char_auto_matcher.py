# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Bộ Nhận Diện & Tự Động Gắn Ảnh Nhân Vật Từ Kho Theo Tên Trong Prompt (v2 Multi-Cast Pro)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Nâng cấp chuyên sâu cho Kho Chứa Nhiều Nhân Vật (10 - 100+ nhân vật):
  1. Ưu tiên Tên Dài Trước + Khóa Vùng Chữ Đã Bắt (Longest-Match-First & Span Masking):
     - Chống bắt nhầm tên ngắn nằm bên trong tên dài (VD Kho có cả "Khải" và "Khải 34 tuổi", hoặc "An" và "Bình An":
       câu "Khải 34 tuổi bước vào" chỉ gắn đúng 1 ảnh "Khải 34 tuổi"; câu "Khải nắm tay Khải 34 tuổi" gắn đủ cả 2 ảnh!).
  2. Tự Suy Luận Tên Gọi Tắt Duy Nhất Từ Họ Tên Đầy Đủ:
     - Nếu Kho lưu "Nguyễn Minh Khải" (duy nhất 1 người tên Khải trong Kho), khi Prompt viết "Minh Khải" hoặc "Khải"
       (kể cả không dấu "Minh Khai" / "Khai" trong Prompt tiếng Anh) hệ thống vẫn tự nhận diện chính xác!
  3. Hiểu Biến Thể Độ Tuổi / Giai Đoạn Song Ngữ Việt - Anh:
     - Kho lưu "Khải 34 tuổi", Prompt tiếng Anh viết "34-year-old ... Nguyen Minh Khai" hoặc "adult Khai" vẫn bắt trúng!
  4. Chống Bắt Nhầm Mạo Từ & Từ Thông Dụng Tiếng Anh / Tiếng Việt:
     - Nhân vật tên "An", "My", "In", "On", "Ha"... không bị bắt nhầm vào đầu câu tiếng Anh ("An abandoned room...", "My hand...").
  5. Gắn Tối Đa Tới 7 Ảnh Nhân Vật / Cảnh Video (chừa 1 slot cho Frame-Chain nối cảnh trên trần 8 ảnh của Muse) và 8 Ảnh / Cảnh Ảnh.
"""

import json
import os
import re
import threading
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from . import DATA_DIR

CHAR_BANK_FILE: Path = DATA_DIR / "character_bank.json"
AUTO_MATCH_CONFIG_FILE: Path = DATA_DIR / "char_auto_match_config.json"
REFS_DIR: Path = DATA_DIR / "uploads" / "refs"

_cfg_lock = threading.RLock()

DEFAULT_AUTO_MATCH_CONFIG: Dict[str, Any] = {
    "enabled": True,
    "carry_over_pronouns": True,
    "only_selected_chars": False,
    "inject_mapping_prompt": True,
    "max_video_refs": 7,
    "max_image_refs": 8,
    "active_group": "",
}

_VN_HONORIFICS = (
    "anh", "chi", "chị", "co", "cô", "chu", "chú", "bac", "bác",
    "ong", "ông", "ba", "bà", "em", "be", "bé", "chang", "chàng",
    "nang", "nàng", "thay", "thầy", "cau", "cậu", "lao", "lão",
    "su phu", "sư phụ", "tieu", "tiểu", "dai ca", "đại ca", "sep", "sếp",
)

# Các từ tiếng Anh viết hoa đầu câu dễ trùng với tên 1 âm tiết không dấu của người Việt
_ENGLISH_STOP_NAMES_LOWER: Set[str] = {
    "an", "am", "as", "at", "be", "by", "do", "go", "he", "hi", "if", "in",
    "is", "it", "me", "my", "no", "of", "oh", "ok", "on", "or", "so", "to",
    "up", "us", "we", "the", "and", "for", "are", "but", "not", "you", "all",
    "any", "can", "her", "was", "one", "our", "out", "day", "get", "has", "him",
    "his", "how", "man", "new", "now", "old", "see", "two", "way", "who", "boy",
    "did", "its", "let", "put", "say", "she", "too", "use", "sun", "sky", "sea",
    "pan", "low", "top", "end", "cut", "shot", "wide", "slow", "soft", "warm",
    "dark", "high", "long", "hand", "face", "eyes", "room", "rain", "wind", "fire",
}

_PURE_SCENERY_PATTERNS = (
    "no people", "no human", "nobody", "empty room", "empty street",
    "uninhabited", "landscape only", "scenery only", "macro insert",
    "khong co nguoi", "không có người", "phong canh trong", "phong cảnh trống",
    "canh trong", "bầu trời đêm", "toan canh thanh pho khong nguoi",
)

_HUMAN_PRONOUN_RE = re.compile(
    r"(?<!\w)("
    r"anh ấy|anh ta|chàng trai ấy|ông ấy|ông ta|chú ấy|bác ấy|cậu ấy|cậu ta|hắn|hắn ta|"
    r"cô ấy|cô ta|chị ấy|bà ấy|bà ta|nàng|cô gái ấy|bé ấy|"
    r"hai người|cả hai|họ|bọn họ|"
    r"he|him|his|she|her|hers|they|them|their|both of them"
    r")(?!\w)",
    re.IGNORECASE | re.UNICODE,
)

_AGE_SUFFIX_RE = re.compile(
    r"^(.+?)\s+(\d{1,2})\s*(?:tuổi|tuoi|t|years?\s*old|yo)$",
    re.IGNORECASE | re.UNICODE,
)

_STAGE_KEYWORDS_MAP: List[Tuple[Tuple[str, ...], Tuple[str, ...]]] = [
    (("lúc nhỏ", "luc nho", "hồi nhỏ", "hoi nho", "thơ ấu", "bé"), ("child", "kid", "little", "boy", "girl", "young")),
    (("trẻ", "lúc trẻ", "luc tre", "thanh niên", "18 tuổi", "20 tuổi"), ("young", "teen", "youth", "18-year-old", "20-year-old")),
    (("trưởng thành", "truong thanh", "lớn", "trung niên"), ("adult", "older", "grown", "middle-aged")),
    (("già", "lúc già", "luc gia", "lão", "cao tuổi"), ("old", "elderly", "aged", "senior")),
]


def _resolve_dynamic_data_dir() -> Path:
    try:
        from backend import database
        d = getattr(database, "DATA_DIR", None)
        if d:
            return Path(d)
    except Exception:
        pass
    return DATA_DIR


def strip_accents(text: str) -> str:
    if not text:
        return ""
    s = str(text).replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def slug_key(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", strip_accents(text or "")).strip("_").lower()


def get_auto_match_config() -> Dict[str, Any]:
    cfg = dict(DEFAULT_AUTO_MATCH_CONFIG)
    cfg_file = _resolve_dynamic_data_dir() / "char_auto_match_config.json"
    with _cfg_lock:
        target_f = cfg_file if cfg_file.is_file() else AUTO_MATCH_CONFIG_FILE
        if target_f.is_file():
            try:
                disk = json.loads(target_f.read_text(encoding="utf-8"))
                if isinstance(disk, dict):
                    cfg.update(disk)
            except Exception:
                pass
    cfg["enabled"] = bool(cfg.get("enabled", True))
    cfg["carry_over_pronouns"] = bool(cfg.get("carry_over_pronouns", True))
    cfg["only_selected_chars"] = bool(cfg.get("only_selected_chars", False))
    cfg["inject_mapping_prompt"] = bool(cfg.get("inject_mapping_prompt", True))
    cfg["max_video_refs"] = max(1, min(8, int(cfg.get("max_video_refs") or 7)))
    cfg["max_image_refs"] = max(1, min(10, int(cfg.get("max_image_refs") or 8)))
    cfg["active_group"] = str(cfg.get("active_group") or "").strip()
    return cfg


def save_auto_match_config(patch: Dict[str, Any]) -> Dict[str, Any]:
    cfg_file = _resolve_dynamic_data_dir() / "char_auto_match_config.json"
    with _cfg_lock:
        cur = get_auto_match_config()
        if isinstance(patch, dict):
            for k in DEFAULT_AUTO_MATCH_CONFIG:
                if k in patch:
                    cur[k] = patch[k]
        cur = {
            "enabled": bool(cur.get("enabled", True)),
            "carry_over_pronouns": bool(cur.get("carry_over_pronouns", True)),
            "only_selected_chars": bool(cur.get("only_selected_chars", False)),
            "inject_mapping_prompt": bool(cur.get("inject_mapping_prompt", True)),
            "max_video_refs": max(1, min(8, int(cur.get("max_video_refs") or 7))),
            "max_image_refs": max(1, min(10, int(cur.get("max_image_refs") or 8))),
            "active_group": str(cur.get("active_group") or "").strip(),
        }
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cfg_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(str(tmp), str(cfg_file))
        return cur


def load_character_bank(respect_active_group: bool = False) -> List[Dict[str, Any]]:
    dyn_file = _resolve_dynamic_data_dir() / "character_bank.json"
    target = dyn_file if dyn_file.is_file() else CHAR_BANK_FILE
    if not target.is_file():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else []
    except Exception:
        return []
    if respect_active_group:
        act_grp = str(get_auto_match_config().get("active_group") or "").strip()
        if act_grp:
            act_low = act_grp.lower()
            items = [
                c for c in items
                if isinstance(c, dict)
                and (
                    str(c.get("group") or "").strip().lower() == act_low
                    or str(c.get("group") or "").strip().lower() in ("__global__", "dùng chung", "dung chung")
                )
            ]
    return items


def normalize_aliases(raw_aliases: Any) -> List[str]:
    if isinstance(raw_aliases, list):
        items = [str(x).strip() for x in raw_aliases if str(x).strip()]
    elif isinstance(raw_aliases, str):
        items = [x.strip() for x in re.split(r"[,;\n|]+", raw_aliases) if x.strip()]
    else:
        items = []
    seen = set()
    out: List[str] = []
    for it in items:
        clean = it.lstrip("@#").strip()
        if not clean:
            continue
        low = clean.lower()
        if low not in seen:
            seen.add(low)
            out.append(clean)
    return out


def resolve_char_ref_and_outfit(char_obj: Dict[str, Any], wardrobe_hint: str = "") -> Tuple[str, str, str]:
    base_ref = str(char_obj.get("ref") or "").strip()
    base_outfit = str(char_obj.get("clothing") or "").strip()
    wardrobes = char_obj.get("wardrobes")
    if isinstance(wardrobes, list) and wardrobes:
        if wardrobe_hint:
            hint_slug = slug_key(wardrobe_hint)
            for w in wardrobes:
                if not isinstance(w, dict):
                    continue
                w_id_slug = slug_key(str(w.get("id") or ""))
                w_lbl_slug = slug_key(str(w.get("label") or ""))
                if hint_slug and (
                    hint_slug == w_id_slug
                    or hint_slug == w_lbl_slug
                    or (len(hint_slug) >= 3 and (hint_slug in w_lbl_slug or w_lbl_slug in hint_slug))
                ):
                    return (
                        str(w.get("ref") or "").strip() or base_ref,
                        str(w.get("clothing") or "").strip() or base_outfit,
                        str(w.get("label") or "").strip(),
                    )
        active_wid = str(char_obj.get("active_wardrobe_id") or "").strip()
        if active_wid:
            for w in wardrobes:
                if isinstance(w, dict) and str(w.get("id") or "") == active_wid:
                    return (
                        str(w.get("ref") or "").strip() or base_ref,
                        str(w.get("clothing") or "").strip() or base_outfit,
                        str(w.get("label") or "").strip(),
                    )
    return base_ref, base_outfit, ""


def _strip_existing_lock_headers_for_scan(prompt_text: str) -> str:
    s = str(prompt_text or "")
    s = re.sub(
        r"CHARACTER (?:FACE LOCK & SPECIFIED WARDROBE|REFERENCES):\s*.*?(?:attachment\.|throughout\.|voices\.|photo\)\.|character\.)",
        " ",
        s,
        flags=re.IGNORECASE | re.DOTALL,
    )
    return s


def _span_overlaps(span: Tuple[int, int], occupied: List[Tuple[int, int]]) -> bool:
    s0, e0 = span
    for s1, e1 in occupied:
        if s0 < e1 and e0 > s1:
            return True
    return False


def _iter_word_matches(pattern_str: str, text: str, flags: int = 0):
    if not pattern_str:
        return
    regex = rf"(?<!\w){re.escape(pattern_str)}(?!\w)"
    for m in re.finditer(regex, text, flags | re.UNICODE):
        yield m


def _is_english_sentence_starter_trap(matched_word: str, full_text: str, start_idx: int, end_idx: int) -> bool:
    """
    Chống bắt nhầm tên ngắn như 'An', 'My', 'In', 'On', 'To' khi nó chỉ là từ tiếng Anh đầu câu:
    VD: 'An abandoned 2010 workshop', 'An emotional score', 'My hand trembles'.
    """
    low = strip_accents(matched_word).lower()
    if low not in _ENGLISH_STOP_NAMES_LOWER:
        return False
    # Kiểm tra có nằm ở đầu câu / đầu mệnh đề không
    prefix = full_text[:start_idx]
    at_clause_start = (not prefix.strip()) or bool(re.search(r"(?:^|[.!?:;(\[\n\"“])\s*$", prefix))
    after = full_text[end_idx:]
    # Nếu ngay sau 'An'/'My' là 1 từ tiếng Anh chữ thường không dấu (VD 'An abandoned', 'An emotional', 'An old') -> chắc chắn là tiếng Anh!
    m_next = re.match(r"^\s+([a-z]{2,})\b", after)
    if at_clause_start and m_next:
        next_w = m_next.group(1)
        # Các động từ tiếng Việt phổ biến không dấu có thể đi sau tên riêng (ít gặp nếu viết không dấu đầu câu tiếng Anh)
        vn_verbs = {"buoc", "nhin", "cuoi", "khoc", "ngoi", "dung", "chay", "noi", "om", "nam", "quay", "mo", "dong", "di"}
        if next_w not in vn_verbs:
            return True
    return False


def _build_pool_derived_aliases(pool: List[Dict[str, Any]]) -> Dict[int, List[str]]:
    """
    Nếu Kho có nhiều nhân vật lưu Họ Tên đầy đủ (VD 'Nguyễn Minh Khải', 'Lê Bảo Ngọc'),
    tự động sinh thêm biệt danh ngắn ('Minh Khải', 'Khải') CHỈ KHI tên ngắn đó không bị trùng với nhân vật khác trong Kho!
    """
    explicit_all_low: Set[str] = set()
    tail2_counts: Dict[str, int] = {}
    tail1_counts: Dict[str, int] = {}
    per_idx_candidates: Dict[int, Tuple[str, str]] = {}

    for idx, c in enumerate(pool):
        if not isinstance(c, dict):
            continue
        nm = str(c.get("name") or "").strip()
        if not nm:
            continue
        explicit_all_low.add(strip_accents(nm).lower())
        for al in normalize_aliases(c.get("aliases")):
            explicit_all_low.add(strip_accents(al).lower())

        # Không cắt từ nếu tên là mô tả vai vế hoặc có hậu tố tuổi ("người đàn ông bí ẩn", "Khải 34 tuổi")
        if _AGE_SUFFIX_RE.match(nm):
            continue
        low_nm = strip_accents(nm).lower()
        if re.match(r"^(?:nguoi|dan ong|phu nu|co gai|chang trai|thieu nu|mot |nhung )\b", low_nm):
            continue

        words = [w for w in re.split(r"\s+", nm) if w]
        if len(words) >= 3:
            t2 = " ".join(words[-2:])
            t1 = words[-1]
            t2_key = strip_accents(t2).lower()
            t1_key = strip_accents(t1).lower()
            tail2_counts[t2_key] = tail2_counts.get(t2_key, 0) + 1
            tail1_counts[t1_key] = tail1_counts.get(t1_key, 0) + 1
            per_idx_candidates[idx] = (t2, t1)
        elif len(words) == 2:
            t1 = words[-1]
            t1_key = strip_accents(t1).lower()
            tail1_counts[t1_key] = tail1_counts.get(t1_key, 0) + 1
            per_idx_candidates[idx] = ("", t1)

    derived: Dict[int, List[str]] = {}
    for idx, (t2, t1) in per_idx_candidates.items():
        extras: List[str] = []
        if t2:
            k2 = strip_accents(t2).lower()
            if tail2_counts.get(k2) == 1 and k2 not in explicit_all_low:
                extras.append(t2)
        if t1 and len(t1) >= 3 and t1[0].isupper():
            k1 = strip_accents(t1).lower()
            if tail1_counts.get(k1) == 1 and k1 not in explicit_all_low and k1 not in _ENGLISH_STOP_NAMES_LOWER:
                extras.append(t1)
        if extras:
            derived[idx] = extras
    return derived


def _find_character_mention_with_span(
    char_obj: Dict[str, Any],
    scan_text: str,
    scan_text_ascii: str,
    occupied_spans: List[Tuple[int, int]],
    extra_aliases: Optional[List[str]] = None,
) -> Optional[Tuple[int, Tuple[int, int], str]]:
    """
    Tìm vị trí xuất hiện hợp lệ (không đè lên `occupied_spans` của tên dài hơn đã bắt trước đó).
    Trả về `(match_pos, (span_start, span_end), wardrobe_hint)` hoặc `None`.
    """
    name = str(char_obj.get("name") or "").strip()
    tag = str(char_obj.get("tag") or "").strip()
    aliases = normalize_aliases(char_obj.get("aliases"))
    if extra_aliases:
        for ea in extra_aliases:
            if ea not in aliases:
                aliases.append(ea)

    best_pos: Optional[int] = None
    best_span: Tuple[int, int] = (0, 0)
    found_wardrobe = ""

    def _record(span: Tuple[int, int], w_hint: str = ""):
        nonlocal best_pos, best_span, found_wardrobe
        if _span_overlaps(span, occupied_spans):
            return
        pos = span[0]
        if best_pos is None or pos < best_pos:
            best_pos = pos
            best_span = span
            if w_hint:
                found_wardrobe = w_hint
        elif w_hint and not found_wardrobe:
            found_wardrobe = w_hint

    # --- TẦNG 1: Cú pháp tường minh @Tag, @Tên, [TAG], #Tag và @Tên:trang_phục ---
    explicit_keys = [k for k in ([tag, name] + aliases) if k]
    for ek in explicit_keys:
        ek_ascii = strip_accents(ek)
        ek_slug = re.sub(r"\s+", "_", ek_ascii.strip())
        for cand in {ek, ek_ascii, ek_slug, ek.replace(" ", "_")}:
            if not cand:
                continue
            for m_at in re.finditer(
                rf"(?:@|#){re.escape(cand)}(?::([A-Za-z0-9_\-\u00C0-\u1EF9]+))?(?!\w)",
                scan_text,
                re.IGNORECASE | re.UNICODE,
            ):
                _record(m_at.span(), m_at.group(1) or "")
            for m_br in re.finditer(
                rf"\[\s*{re.escape(cand)}(?::([A-Za-z0-9_\-\u00C0-\u1EF9]+))?\s*\]",
                scan_text,
                re.IGNORECASE | re.UNICODE,
            ):
                _record(m_br.span(), m_br.group(1) or "")

    if tag and "_" in tag and len(tag) >= 4:
        for m_tag in _iter_word_matches(tag, scan_text, re.IGNORECASE):
            _record(m_tag.span())

    # --- TẦNG 1B: Biến thể Độ Tuổi / Giai Đoạn Song Ngữ (VD: "Khải 34 tuổi" <-> "34-year-old ... Khai" / "adult ... Khai") ---
    m_age = _AGE_SUFFIX_RE.match(name)
    if m_age:
        base_nm = m_age.group(1).strip()
        age_num = int(m_age.group(2))
        base_ascii = strip_accents(base_nm)
        # Kiểm tra sự xuất hiện của số tuổi (VD "34 tuổi", "34-year-old", "34 years old") HOẶC từ khóa adult/older (nếu >= 26 tuổi)
        age_pat_str = rf"(?<!\d){age_num}\s*(?:-\s*year\s*-\s*old|years?\s*old|tuổi|tuoi)\b"
        m_age_hit = re.search(age_pat_str, scan_text, re.IGNORECASE)
        if not m_age_hit and age_num >= 26:
            # Nếu trong câu có từ khóa adult / older self đi cạnh tên nhân vật
            m_age_hit = re.search(
                rf"\b(?:adult|older|grown-up|middle-aged)\b[^.!?\n]{{0,35}}\b{re.escape(base_ascii)}\b"
                rf"|\b{re.escape(base_ascii)}\b\s*(?:\(\s*adult\s*\)|adult\b)",
                scan_text_ascii,
                re.IGNORECASE,
            )
        if m_age_hit:
            # Xác nhận tên gốc cũng xuất hiện trong câu (tìm vị trí gần m_age_hit nhất mà chưa bị chiếm)
            name_matches = list(_iter_word_matches(base_nm, scan_text, re.IGNORECASE))
            if not name_matches and len(base_ascii) >= 3:
                name_matches = list(_iter_word_matches(base_ascii, scan_text_ascii, re.IGNORECASE))
            if name_matches:
                # Ưu tiên lần xuất hiện tên gần mốc tuổi / adult nhất!
                name_matches.sort(key=lambda m: abs(m.start() - m_age_hit.start()))
                chosen_nm = next((m for m in name_matches if not _span_overlaps(m.span(), occupied_spans)), None)
                if chosen_nm:
                    _record(chosen_nm.span())

    # Kiểm tra hậu tố giai đoạn ("Khải lúc nhỏ", "Minh lúc già"...)
    low_name_orig = name.lower()
    for vn_keys, en_keys in _STAGE_KEYWORDS_MAP:
        matched_vn_kw = next((vk for vk in vn_keys if low_name_orig.endswith(" " + vk)), None)
        if matched_vn_kw:
            base_nm = name[: len(name) - len(matched_vn_kw)].strip()
            base_ascii = strip_accents(base_nm)
            if len(base_ascii) >= 2:
                en_or = "|".join(re.escape(ek) for ek in en_keys)
                m_st = re.search(
                    rf"\b(?:{en_or})\b[^.!?\n]{{0,30}}\b{re.escape(base_ascii)}\b",
                    scan_text_ascii,
                    re.IGNORECASE,
                )
                if m_st:
                    _record(m_st.span())

    # --- TẦNG 2 & 3: Tên tự nhiên và Biệt danh (Aliases) ---
    hon_group = "|".join(re.escape(h) for h in _VN_HONORIFICS)
    natural_candidates = [c for c in ([name] + aliases) if c]
    for cand in natural_candidates:
        cand_clean = cand.strip()
        if not cand_clean:
            continue
        words = [w for w in re.split(r"\s+", cand_clean) if w]
        if len(words) >= 2:
            # Tên >= 2 từ: khớp cả bản có dấu và bản không dấu (>= 5 ký tự)
            found_multi = False
            for m_full in _iter_word_matches(cand_clean, scan_text, re.IGNORECASE):
                if not _span_overlaps(m_full.span(), occupied_spans):
                    _record(m_full.span())
                    found_multi = True
                    break
            if found_multi:
                continue
            cand_ascii = strip_accents(cand_clean)
            if len(cand_ascii) >= 5:
                for m_asc in _iter_word_matches(cand_ascii, scan_text_ascii, re.IGNORECASE):
                    if not _span_overlaps(m_asc.span(), occupied_spans):
                        _record(m_asc.span())
                        break
        else:
            # Tên đơn 1 từ (VD: "Khải", "Hạnh", "Huy", "An", "Mai"):
            if len(cand_clean) < 2:
                continue

            # 1) Đi sau danh xưng tiếng Việt ("anh Khải", "chị Hạnh", "bé An", "ông Bảy") -> 100% là tên người!
            for m_hon in re.finditer(
                rf"(?<!\w)(?:{hon_group})\s+{re.escape(cand_clean)}(?!\w)",
                scan_text,
                re.IGNORECASE | re.UNICODE,
            ):
                if not _span_overlaps(m_hon.span(), occupied_spans):
                    _record(m_hon.span())
                    break

            # 2) Khớp Viết Hoa chữ cái đầu trên văn bản gốc có dấu ("Khải", "Hạnh", "An")
            cap_form = cand_clean[0].upper() + cand_clean[1:]
            for m_cap in _iter_word_matches(cap_form, scan_text, flags=0):
                if _span_overlaps(m_cap.span(), occupied_spans):
                    continue
                if _is_english_sentence_starter_trap(m_cap.group(0), scan_text, m_cap.start(), m_cap.end()):
                    continue
                _record(m_cap.span())
                break

            if cand_clean.isupper() and len(cand_clean) >= 3:
                for m_up in _iter_word_matches(cand_clean, scan_text, flags=0):
                    if not _span_overlaps(m_up.span(), occupied_spans):
                        _record(m_up.span())
                        break

            # 3) Hỗ trợ Prompt tiếng Anh viết tên Việt KHÔNG DẤU Viết Hoa (VD: "Nguyen Minh Khai", "Hanh", "Thanh")
            cand_ascii = strip_accents(cand_clean)
            if (
                cand_ascii != cand_clean
                and len(cand_ascii) >= 3
                and cand_ascii.lower() not in _ENGLISH_STOP_NAMES_LOWER
            ):
                cap_ascii = cand_ascii[0].upper() + cand_ascii[1:].lower()
                for m_ac in _iter_word_matches(cap_ascii, scan_text_ascii, flags=0):
                    if not _span_overlaps(m_ac.span(), occupied_spans):
                        _record(m_ac.span())
                        break
                # Hỗ trợ cả dạng IN HOA trong header tiếng Anh ("NGUYEN MINH KHAI")
                up_ascii = cand_ascii.upper()
                for m_au in _iter_word_matches(up_ascii, scan_text_ascii, flags=0):
                    if not _span_overlaps(m_au.span(), occupied_spans):
                        _record(m_au.span())
                        break

    if best_pos is None:
        return None
    return (best_pos, best_span, found_wardrobe)


def is_pure_scenery_prompt(prompt_text: str) -> bool:
    low_ascii = strip_accents(prompt_text or "").lower()
    low_orig = (prompt_text or "").lower()
    return any(pat in low_orig or pat in low_ascii for pat in _PURE_SCENERY_PATTERNS)


def has_human_pronoun(prompt_text: str) -> bool:
    return bool(_HUMAN_PRONOUN_RE.search(prompt_text or ""))


def _character_specificity_rank(char_obj: Dict[str, Any]) -> Tuple[int, int, int]:
    """
    Xếp thứ tự ưu tiên quét từ ĐẶC THÙ NHẤT -> NGẮN NHẤT để tên dài ("Khải 34 tuổi", "Nguyễn Minh Khải", "Bình An")
    luôn chiếm vùng chữ trước tên đơn ("Khải", "An")!
    """
    nm = str(char_obj.get("name") or "").strip()
    has_age_or_stage = 1 if _AGE_SUFFIX_RE.match(nm) else 0
    word_cnt = len([w for w in re.split(r"\s+", nm) if w])
    return (has_age_or_stage, word_cnt, len(nm))


def match_characters_in_prompt(
    prompt_text: str,
    characters: Optional[List[Dict[str, Any]]] = None,
    prev_matched: Optional[List[Dict[str, Any]]] = None,
    carry_over_pronouns: bool = True,
) -> List[Dict[str, Any]]:
    pool = characters if characters is not None else load_character_bank(respect_active_group=True)
    if not pool or not (prompt_text or "").strip():
        return []

    scan_body = _strip_existing_lock_headers_for_scan(prompt_text)
    scan_ascii = strip_accents(scan_body)
    # Bảo toàn độ dài chuỗi 1:1 giữa scan_body và scan_ascii để dùng chung chỉ số span
    if len(scan_ascii) != len(scan_body):
        scan_ascii = "".join(
            (strip_accents(ch)[0] if len(strip_accents(ch)) == 1 else " ")
            for ch in scan_body
        )

    derived_aliases_map = _build_pool_derived_aliases(pool)

    # Quét theo độ đặc thù giảm dần (Tên dài / có tuổi quét trước, đánh dấu vùng chữ đã khớp)
    indexed_pool = [
        (idx, c)
        for idx, c in enumerate(pool)
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ]
    indexed_pool.sort(key=lambda pair: _character_specificity_rank(pair[1]), reverse=True)

    occupied_spans: List[Tuple[int, int]] = []
    hits: List[Tuple[int, Dict[str, Any]]] = []

    for orig_idx, c in indexed_pool:
        res = _find_character_mention_with_span(
            char_obj=c,
            scan_text=scan_body,
            scan_text_ascii=scan_ascii,
            occupied_spans=occupied_spans,
            extra_aliases=derived_aliases_map.get(orig_idx),
        )
        if res is not None:
            pos, span, w_hint = res
            occupied_spans.append(span)
            ref_fn, outfit_txt, w_lbl = resolve_char_ref_and_outfit(c, w_hint)
            surface_raw = scan_body[span[0]:span[1]].strip(" @#[]").split(":", 1)[0].strip()
            item = dict(c)
            item["_resolved_ref"] = ref_fn
            item["_resolved_outfit"] = outfit_txt
            item["_resolved_wardrobe_label"] = w_lbl
            item["_matched_surface"] = surface_raw
            item["_match_source"] = "explicit_or_name"
            hits.append((pos, item))

    if hits:
        # Sắp xếp kết quả cuối cùng theo đúng thứ tự xuất hiện từ trái sang phải trong câu Prompt!
        hits.sort(key=lambda x: x[0])
        return [h[1] for h in hits]

    if (
        carry_over_pronouns
        and prev_matched
        and not is_pure_scenery_prompt(scan_body)
        and has_human_pronoun(scan_body)
    ):
        carried: List[Dict[str, Any]] = []
        for pm in prev_matched:
            cp = dict(pm)
            cp["_match_source"] = "pronoun_carryover"
            carried.append(cp)
        return carried

    return []


def clean_explicit_char_syntax_in_prompt(prompt_text: str, matched_chars: List[Dict[str, Any]]) -> str:
    out = str(prompt_text or "")
    for c in matched_chars:
        name = str(c.get("name") or "").strip()
        tag = str(c.get("tag") or "").strip()
        aliases = normalize_aliases(c.get("aliases"))
        for key in [tag, name] + aliases:
            if not key:
                continue
            for form in {key, strip_accents(key), key.replace(" ", "_"), strip_accents(key).replace(" ", "_")}:
                if not form:
                    continue
                out = re.sub(
                    rf"(?:@|#){re.escape(form)}(?::[A-Za-z0-9_\-\u00C0-\u1EF9]+)?(?!\w)",
                    name,
                    out,
                    flags=re.IGNORECASE | re.UNICODE,
                )
    return out


def resolve_scene_prompt_and_refs(
    prompt_text: str,
    existing_refs: Optional[List[str]] = None,
    kind: str = "video",
    characters: Optional[List[Dict[str, Any]]] = None,
    prev_matched: Optional[List[Dict[str, Any]]] = None,
    carry_over_pronouns: bool = True,
    inject_mapping_prompt: bool = True,
    refs_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    cfg = get_auto_match_config()
    max_cap = cfg["max_video_refs"] if str(kind).lower() == "video" else cfg["max_image_refs"]
    r_dir = refs_dir or (_resolve_dynamic_data_dir() / "uploads" / "refs")

    base_refs: List[str] = []
    for r in (existing_refs or []):
        rs = str(r or "").strip()
        if rs and rs not in base_refs:
            base_refs.append(rs)

    matched = match_characters_in_prompt(
        prompt_text=prompt_text,
        characters=characters,
        prev_matched=prev_matched,
        carry_over_pronouns=carry_over_pronouns,
    )

    if not matched:
        return {
            "prompt": prompt_text,
            "refs": base_refs[:max_cap],
            "matched_characters": [],
            "overflow_text_only": [],
        }

    cleaned_prompt = clean_explicit_char_syntax_in_prompt(prompt_text, matched)
    merged_refs = list(base_refs[:max_cap])

    mapping_specs: List[str] = []
    overflow_specs: List[str] = []
    matched_summary: List[Dict[str, Any]] = []

    for c in matched:
        c_name = str(c.get("name") or "").strip()
        c_tag = str(c.get("tag") or "").strip()
        ref_fn = str(c.get("_resolved_ref") or c.get("ref") or "").strip()
        outfit = str(c.get("_resolved_outfit") or c.get("clothing") or "").strip()
        age_gender = str(c.get("age_gender") or "").strip()
        w_lbl = str(c.get("_resolved_wardrobe_label") or "").strip()

        ref_exists = False
        if ref_fn:
            cand_p = Path(ref_fn)
            if cand_p.is_file() or (r_dir / ref_fn).is_file():
                ref_exists = True

        attached_slot: Optional[int] = None
        if ref_fn and ref_exists:
            if ref_fn in merged_refs:
                attached_slot = merged_refs.index(ref_fn) + 1
            elif len(merged_refs) < max_cap:
                merged_refs.append(ref_fn)
                attached_slot = len(merged_refs)

        trait_parts = [x for x in (age_gender, f"Wardrobe: {outfit}" if outfit else "") if x]
        trait_desc = "; ".join(trait_parts)

        surface_nm = str(c.get("_matched_surface") or "").strip()
        display_target = c_name
        if surface_nm and strip_accents(surface_nm).lower() != strip_accents(c_name).lower():
            display_target = f"{surface_nm} ({c_name})"

        if attached_slot is not None:
            spec = f"Attachment #{attached_slot} ({Path(ref_fn).name}) = {display_target}"
            if trait_desc:
                spec += f" [{trait_desc}]"
            mapping_specs.append(spec)
        elif trait_desc:
            overflow_specs.append(f"{display_target}: {trait_desc}")

        matched_summary.append({
            "id": c.get("id") or "",
            "name": c_name,
            "matched_as": surface_nm or c_name,
            "tag": c_tag,
            "ref": ref_fn if attached_slot is not None else "",
            "slot": attached_slot,
            "wardrobe_label": w_lbl,
            "source": c.get("_match_source") or "explicit_or_name",
        })

    final_prompt = cleaned_prompt
    if inject_mapping_prompt and (mapping_specs or overflow_specs):
        already_has_ref_block = "CHARACTER REFERENCES:" in cleaned_prompt or "CHARACTER FACE LOCK" in cleaned_prompt
        if not already_has_ref_block:
            clauses: List[str] = []
            if mapping_specs:
                clauses.append(
                    "CHARACTER REFERENCES: "
                    + "; ".join(mapping_specs)
                    + ". Preserve 100% of each named character's exact facial identity, hairstyle, and specified wardrobe from their corresponding reference attachment."
                )
            if overflow_specs:
                clauses.append("SUPPORTING CHARACTER APPEARANCE: " + "; ".join(overflow_specs) + ".")
            final_prompt = " ".join(clauses) + " " + cleaned_prompt

    return {
        "prompt": final_prompt.strip(),
        "refs": merged_refs[:max_cap],
        "matched_characters": matched_summary,
        "raw_matched_objs": matched,
        "overflow_text_only": overflow_specs,
    }


def resolve_batch_prompts_and_refs(
    items: List[Dict[str, Any]],
    kind: str = "video",
    characters: Optional[List[Dict[str, Any]]] = None,
    carry_over_pronouns: Optional[bool] = None,
    inject_mapping_prompt: Optional[bool] = None,
    refs_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    cfg = get_auto_match_config()
    use_carry = cfg["carry_over_pronouns"] if carry_over_pronouns is None else bool(carry_over_pronouns)
    use_inject = cfg["inject_mapping_prompt"] if inject_mapping_prompt is None else bool(inject_mapping_prompt)
    pool = characters if characters is not None else load_character_bank(respect_active_group=True)

    results: List[Dict[str, Any]] = []
    prev_matched: Optional[List[Dict[str, Any]]] = None

    for it in items:
        p_str = str(it.get("prompt") or "").strip()
        ex_refs = list(it.get("refs") or [])
        res = resolve_scene_prompt_and_refs(
            prompt_text=p_str,
            existing_refs=ex_refs,
            kind=kind,
            characters=pool,
            prev_matched=prev_matched,
            carry_over_pronouns=use_carry,
            inject_mapping_prompt=use_inject,
            refs_dir=refs_dir,
        )
        raw_objs = res.pop("raw_matched_objs", None)
        if raw_objs:
            prev_matched = raw_objs
        elif is_pure_scenery_prompt(p_str):
            prev_matched = None
        results.append(res)

    return results


def enrich_newly_created_batch_tasks(
    conn: Any,
    batch_id: str,
    refs_dir: Optional[Path] = None,
    min_seq: int = 0,
) -> int:
    cfg = get_auto_match_config()
    if not cfg.get("enabled", True):
        return 0

    pool = load_character_bank(respect_active_group=True)
    if not pool:
        return 0

    b_row = conn.execute("SELECT kind FROM batches WHERE id = ?", (batch_id,)).fetchone()
    kind_val = b_row["kind"] if isinstance(b_row, dict) else (b_row[0] if b_row else "video")
    kind = str(kind_val or "video").lower()

    rows = conn.execute(
        "SELECT id, prompt, refs_json FROM tasks WHERE batch_id = ? AND status = 'queued' AND seq > ? ORDER BY seq ASC",
        (batch_id, int(min_seq or 0)),
    ).fetchall()
    if not rows:
        return 0

    batch_inputs: List[Dict[str, Any]] = []
    task_ids: List[str] = []
    for r in rows:
        t_id = r["id"] if isinstance(r, dict) else r[0]
        p_txt = r["prompt"] if isinstance(r, dict) else r[1]
        r_json = r["refs_json"] if isinstance(r, dict) else r[2]
        try:
            parsed_refs = json.loads(r_json) if r_json else []
            if not isinstance(parsed_refs, list):
                parsed_refs = []
        except Exception:
            parsed_refs = []
        task_ids.append(str(t_id))
        batch_inputs.append({"prompt": str(p_txt or ""), "refs": parsed_refs})

    resolved_list = resolve_batch_prompts_and_refs(
        items=batch_inputs,
        kind=kind,
        characters=pool,
        carry_over_pronouns=cfg["carry_over_pronouns"],
        inject_mapping_prompt=cfg["inject_mapping_prompt"],
        refs_dir=refs_dir or (_resolve_dynamic_data_dir() / "uploads" / "refs"),
    )

    enriched_count = 0
    for tid, orig_in, res in zip(task_ids, batch_inputs, resolved_list):
        if not res["matched_characters"]:
            continue
        new_prompt = res["prompt"]
        new_refs = res["refs"]
        if new_prompt != orig_in["prompt"] or new_refs != orig_in["refs"]:
            conn.execute(
                "UPDATE tasks SET prompt = ?, refs_json = ? WHERE id = ?",
                (new_prompt, json.dumps(new_refs, ensure_ascii=False), tid),
            )
            enriched_count += 1

    return enriched_count
