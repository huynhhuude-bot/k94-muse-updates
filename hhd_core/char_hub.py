# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Trung Tâm Quản Lý Kho Nhân Vật & Diễn Viên Đồng Nhất (Character Hub Pro)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Tính năng cốt lõi:
  1. CRUD Toàn Diện Nhân Vật: Thêm mới, Chỉnh sửa trực tiếp Tên, Biệt danh tự bắt (Aliases), Mã @TAG,
     Nhóm Phim / Dự án, Độ tuổi & Đặc điểm khuôn mặt, Trang phục cố định, Giọng nói và Thay ảnh chân dung mới.
  2. Tủ Đồ Đa Trang Phục (Multi-Wardrobes): Gắn nhiều bộ trang phục (kèm ảnh riêng hoặc mô tả riêng) cho 1 nhân vật,
     hỗ trợ chọn bộ mặc định hoặc gọi nhanh trong kịch bản qua @Tên:mã_đồ.
  3. Phân Nhóm Theo Bộ Phim / Vũ Trụ Phim (Movie Groups) & Khóa Phạm Vi Tự Bắt Tên chống nhầm tên giữa các phim.
  4. Nhập Hàng Loạt Từ Nhiều Ảnh Chân Dung (Bulk Upload 1-Click) & Nhân Bản Nhanh Nhân Vật.
  5. Sao Lưu / Khôi Phục Gói .ZIP (kèm toàn bộ file ảnh gốc) & Đồng Bộ 1-Click Giữa Bản Ổ H: ⇄ Bản Phim Trường Ổ I:.
"""

import base64
import io
import json
import os
import re
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import APP_DIR, DATA_DIR
from .char_auto_matcher import (
    get_auto_match_config,
    normalize_aliases,
    save_auto_match_config,
    strip_accents,
)

_hub_lock = threading.RLock()
_gen_watch_lock = threading.Lock()
_char_gen_watchers: Dict[str, Dict[str, Any]] = {}
_ALLOWED_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _get_active_paths() -> Tuple[Path, Path]:
    """Trả về `(char_bank_json_path, refs_dir_path)` động theo môi trường hiện hành (H: hoặc I:)."""
    try:
        from backend import database
        d_dir = Path(getattr(database, "DATA_DIR", DATA_DIR))
        r_dir = Path(getattr(database, "REFS_DIR", d_dir / "uploads" / "refs"))
    except Exception:
        d_dir = Path(DATA_DIR)
        r_dir = d_dir / "uploads" / "refs"
    d_dir.mkdir(parents=True, exist_ok=True)
    r_dir.mkdir(parents=True, exist_ok=True)
    return (d_dir / "character_bank.json", r_dir)


def _find_peer_paths() -> Optional[Tuple[str, Path, Path]]:
    """Tìm kho dữ liệu của bản cài đặt song song trên cùng máy tính (Ổ H: ⇄ Ổ I:)."""
    cur_bank, _ = _get_active_paths()
    cur_resolved = cur_bank.parent.resolve()
    candidates = [
        ("Bản Chính (H:\\HHD Muse)", Path(r"H:\HHD Muse\data")),
        ("Bản Phim Trường (I:\\HHD_PhimTruong_KhoDuLieu)", Path(r"I:\HHD_PhimTruong_KhoDuLieu")),
        ("Bản Dev (I:\\HHD Muse_PhimTruong_Dev\\data)", Path(r"I:\HHD Muse_PhimTruong_Dev\data")),
    ]
    for label, d_path in candidates:
        try:
            if d_path.is_dir() and d_path.resolve() != cur_resolved:
                b_file = d_path / "character_bank.json"
                if b_file.is_file():
                    r_dir = d_path / "uploads" / "refs"
                    if not r_dir.is_dir() and (d_path / "refs").is_dir():
                        r_dir = d_path / "refs"
                    return (label, b_file, r_dir)
        except Exception:
            continue
    return None


def _make_slug_tag(text: str, prefix: str = "CHAR") -> str:
    clean = strip_accents(text or "").upper()
    clean = re.sub(r"[^A-Z0-9]+", "_", clean).strip("_")
    return clean[:32] if clean else f"{prefix}_{uuid.uuid4().hex[:6].upper()}"


def _human_name_from_filename(filename: str) -> str:
    stem = Path(filename or "Nhan_Vat").stem
    # Bỏ hậu tố mã hex ngẫu nhiên nếu có (VD KHAI_05c2b7 -> KHAI)
    stem = re.sub(r"_[0-9a-fA-F]{6}$", "", stem)
    stem = re.sub(r"[_\-]+", " ", stem).strip()
    if not stem:
        return "Nhân vật mới"
    if stem.islower() or stem.isupper():
        return " ".join(w.capitalize() for w in stem.split())
    return stem


def _read_bank() -> List[Dict[str, Any]]:
    bank_file, _ = _get_active_paths()
    with _hub_lock:
        if not bank_file.is_file():
            return []
        for _ in range(3):
            try:
                raw = json.loads(bank_file.read_text(encoding="utf-8"))
                return raw if isinstance(raw, list) else []
            except Exception:
                time.sleep(0.02)
        return []


def _write_bank(chars: List[Dict[str, Any]]) -> None:
    bank_file, _ = _get_active_paths()
    with _hub_lock:
        bank_file.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(chars, ensure_ascii=False, indent=2)
        tmp = bank_file.with_name(f"character_bank.{uuid.uuid4().hex[:8]}.tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            for attempt in range(6):
                try:
                    os.replace(str(tmp), str(bank_file))
                    return
                except OSError:
                    time.sleep(0.02 * (attempt + 1))
            bank_file.write_text(payload, encoding="utf-8")
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass


def _save_b64_to_refs(image_b64: str, image_ext: str, prefix_tag: str, refs_dir: Path) -> str:
    raw_str = (image_b64 or "").strip()
    if not raw_str:
        return ""
    ext = (image_ext or ".png").strip().lower()
    if raw_str.startswith("data:image/"):
        m_mime = re.match(r"^data:image/([a-zA-Z0-9+]+);base64,", raw_str)
        if m_mime:
            sub = m_mime.group(1).lower()
            if sub == "jpeg":
                ext = ".jpg"
            elif f".{sub}" in _ALLOWED_EXTS:
                ext = f".{sub}"
    if "," in raw_str:
        raw_str = raw_str.split(",", 1)[1]
    if not ext.startswith("."):
        ext = "." + ext
    if ext not in _ALLOWED_EXTS:
        ext = ".png"

    raw_bytes = base64.b64decode(raw_str)
    if len(raw_bytes) < 64:
        raise ValueError("Dữ liệu ảnh tải lên không hợp lệ hoặc quá nhỏ.")
    refs_dir.mkdir(parents=True, exist_ok=True)
    safe_prefix = _make_slug_tag(prefix_tag, "CHAR")[:22]
    fname = f"{safe_prefix}_{uuid.uuid4().hex[:6]}{ext}"
    (refs_dir / fname).write_bytes(raw_bytes)
    return fname


def _compute_groups_summary(chars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    counts: Dict[str, int] = {}
    display_names: Dict[str, str] = {}
    ungrouped = 0
    for c in chars:
        if not isinstance(c, dict):
            continue
        g = str(c.get("group") or "").strip()
        if not g:
            ungrouped += 1
        else:
            key = g.lower()
            counts[key] = counts.get(key, 0) + 1
            if key not in display_names:
                display_names[key] = g
    out = [
        {"name": display_names[k], "count": counts[k]}
        for k in sorted(counts.keys(), key=lambda x: display_names[x].lower())
    ]
    return out


def _normalize_char_record(c: Dict[str, Any], refs_dir: Path) -> Dict[str, Any]:
    out = dict(c)
    out["id"] = str(out.get("id") or f"char_{uuid.uuid4().hex[:8]}")
    out["name"] = str(out.get("name") or "").strip()
    out["tag"] = str(out.get("tag") or _make_slug_tag(out["name"]))
    out["aliases"] = normalize_aliases(out.get("aliases"))
    out["group"] = str(out.get("group") or "").strip()
    out["age_gender"] = str(out.get("age_gender") or "").strip()
    out["clothing"] = str(out.get("clothing") or "").strip()
    out["voice_note"] = str(out.get("voice_note") or "").strip()
    out["style_preset"] = str(out.get("style_preset") or "auto").strip()
    ref_fn = str(out.get("ref") or "").strip()
    out["ref"] = ref_fn
    out["ref_exists"] = bool(ref_fn and ((refs_dir / ref_fn).is_file() or Path(ref_fn).is_file()))
    out["is_3view_sheet"] = bool(
        out.get("is_3view_sheet")
        or ref_fn.upper().startswith("SHEET3V_")
        or ref_fn.upper().startswith("SHEET5V_")
    )
    bkp_ref = str(out.get("portrait_backup_ref") or "").strip()
    out["portrait_backup_ref"] = bkp_ref if (bkp_ref and (refs_dir / bkp_ref).is_file()) else ""
    s3v_ref = str(
        out.get("sheet_3view_ref")
        or (ref_fn if (ref_fn.upper().startswith("SHEET3V_") or ref_fn.upper().startswith("SHEET5V_")) else "")
    ).strip()
    out["sheet_3view_ref"] = s3v_ref if (s3v_ref and (refs_dir / s3v_ref).is_file()) else ""
    raw_ws = out.get("wardrobes")
    norm_ws: List[Dict[str, Any]] = []
    if isinstance(raw_ws, list):
        for w in raw_ws:
            if not isinstance(w, dict):
                continue
            lbl = str(w.get("label") or "").strip()
            w_cloth = str(w.get("clothing") or "").strip()
            w_ref = str(w.get("ref") or "").strip()
            if not lbl and not w_cloth and not w_ref:
                continue
            wid = str(w.get("id") or _make_slug_tag(lbl or "OUTFIT", "W").lower())
            norm_ws.append({
                "id": wid,
                "label": lbl or wid,
                "clothing": w_cloth,
                "ref": w_ref,
            })
    out["wardrobes"] = norm_ws
    out["active_wardrobe_id"] = str(out.get("active_wardrobe_id") or "").strip()
    return out


_SKIP_AUTO_REF_PREFIXES = (
    "shopref_", "set_", "master_", "singer_", "tryon_", "char_", "sheet3v_", "sheet5v_",
    "main_lead_", "second_lead_", "narrator_", "dad_", "son_", "wife_",
    "cont_", "frame_", "lastframe_", "thumb_",
)


def auto_discover_and_consolidate_existing_characters() -> int:
    """
    Tự động gom & kế thừa toàn bộ nhân vật đã có sẵn từ trước của người dùng:
      1) Kho nhân vật của bản cài đặt song song trên máy (Ổ H: ⇄ Ổ I:), tự chép file ảnh gốc qua lại.
      2) Các nhân vật từ xưởng Clone & Chuyển Kiếp / Phim Trường (`rival_autopilot_jobs.json`).
      3) Các ảnh chân dung có đặt tên người thật trong `uploads/refs` (VD `Kiều_333b1ce0.png`, `Lan_91b05dfb.png`, `Minh_...`).
    Lưu vết `seen_keys` trong `char_hub_seen_sources.json` để nếu sau này người dùng chủ động xóa 1 nhân vật thì không bao giờ tự nạp lại!
    """
    bank_file, my_refs_dir = _get_active_paths()
    seen_file = bank_file.parent / "char_hub_seen_sources.json"

    with _hub_lock:
        my_chars = _read_bank()
        try:
            seen_data = json.loads(seen_file.read_text(encoding="utf-8")) if seen_file.is_file() else {}
            seen_keys = set(seen_data.get("seen_keys") or [])
        except Exception:
            seen_keys = set()

        existing_ids = {str(c.get("id") or "") for c in my_chars if isinstance(c, dict)}
        existing_refs = {str(c.get("ref") or "") for c in my_chars if isinstance(c, dict) and c.get("ref")}
        existing_names_low = {str(c.get("name") or "").strip().lower() for c in my_chars if isinstance(c, dict)}

        for r0 in existing_refs:
            seen_keys.add(f"ref:{r0}")
        for id0 in existing_ids:
            if id0:
                seen_keys.add(f"id:{id0}")

        added = 0
        now_str = time.strftime("%Y-%m-%dT%H:%M:%S+00:00")

        # Nguồn 1: Đồng bộ từ các kho song song trên máy (H:\HHD Muse\data, I:\HHD_PhimTruong_KhoDuLieu, I:\HHD Muse_PhimTruong_Dev\data)
        peer_dirs = [
            Path(r"H:\HHD Muse\data"),
            Path(r"I:\HHD_PhimTruong_KhoDuLieu"),
            Path(r"I:\HHD Muse_PhimTruong_Dev\data"),
        ]
        for pd in peer_dirs:
            try:
                if not pd.is_dir() or pd.resolve() == bank_file.parent.resolve():
                    continue
                p_bank = pd / "character_bank.json"
                p_refs = pd / "uploads" / "refs"
                if p_bank.is_file():
                    p_list = json.loads(p_bank.read_text(encoding="utf-8"))
                    if isinstance(p_list, list):
                        for pc in p_list:
                            if not isinstance(pc, dict) or not str(pc.get("name") or "").strip():
                                continue
                            pid = str(pc.get("id") or "")
                            pref = str(pc.get("ref") or "").strip()
                            pname_low = str(pc.get("name") or "").strip().lower()
                            if pref and p_refs.is_dir() and (p_refs / pref).is_file() and not (my_refs_dir / pref).is_file():
                                shutil.copy2(str(p_refs / pref), str(my_refs_dir / pref))
                            key_id = f"id:{pid}" if pid else f"ref:{pref}"
                            if key_id in seen_keys or pid in existing_ids or pname_low in existing_names_low:
                                continue
                            my_chars.append(dict(pc))
                            existing_ids.add(pid)
                            if pref:
                                existing_refs.add(pref)
                                seen_keys.add(f"ref:{pref}")
                            existing_names_low.add(pname_low)
                            seen_keys.add(key_id)
                            added += 1

                # Nguồn 2: Nhân vật đã tạo từ Clone & Chuyển Kiếp (rival_autopilot_jobs.json)
                ap_file = pd / "rival_autopilot_jobs.json"
                if ap_file.is_file():
                    ap_jobs = json.loads(ap_file.read_text(encoding="utf-8"))
                    if isinstance(ap_jobs, list):
                        for jb in ap_jobs:
                            if not isinstance(jb, dict):
                                continue
                            j_title = str(jb.get("title") or "").strip()
                            for ast in (jb.get("assets") or []):
                                if not isinstance(ast, dict) or ast.get("kind") != "character":
                                    continue
                                a_name = str(ast.get("name") or "").strip()
                                r_url = str(ast.get("ref_url") or "").strip()
                                r_fn = Path(r_url).name if r_url else ""
                                if not a_name or not r_fn:
                                    continue
                                if p_refs.is_dir() and (p_refs / r_fn).is_file() and not (my_refs_dir / r_fn).is_file():
                                    shutil.copy2(str(p_refs / r_fn), str(my_refs_dir / r_fn))
                                if not (my_refs_dir / r_fn).is_file():
                                    continue
                                rk = f"ref:{r_fn}"
                                if rk in seen_keys or r_fn in existing_refs or a_name.lower() in existing_names_low:
                                    continue
                                new_c = {
                                    "id": f"char_{uuid.uuid4().hex[:8]}",
                                    "name": a_name,
                                    "tag": _make_slug_tag(a_name),
                                    "aliases": [],
                                    "group": j_title,
                                    "age_gender": "",
                                    "clothing": "",
                                    "voice_note": "",
                                    "ref": r_fn,
                                    "wardrobes": [],
                                    "active_wardrobe_id": "",
                                    "created_at": now_str,
                                    "updated_at": now_str,
                                }
                                my_chars.append(new_c)
                                existing_refs.add(r_fn)
                                existing_names_low.add(a_name.lower())
                                seen_keys.add(rk)
                                added += 1
            except Exception:
                continue

        # Kiểm tra cả rival_autopilot_jobs.json ngay trong thư mục DATA_DIR hiện tại
        local_ap = bank_file.parent / "rival_autopilot_jobs.json"
        if local_ap.is_file():
            try:
                ap_jobs = json.loads(local_ap.read_text(encoding="utf-8"))
                if isinstance(ap_jobs, list):
                    for jb in ap_jobs:
                        if not isinstance(jb, dict):
                            continue
                        j_title = str(jb.get("title") or "").strip()
                        for ast in (jb.get("assets") or []):
                            if not isinstance(ast, dict) or ast.get("kind") != "character":
                                continue
                            a_name = str(ast.get("name") or "").strip()
                            r_url = str(ast.get("ref_url") or "").strip()
                            r_fn = Path(r_url).name if r_url else ""
                            rk = f"ref:{r_fn}"
                            if a_name and r_fn and (my_refs_dir / r_fn).is_file() and rk not in seen_keys and r_fn not in existing_refs and a_name.lower() not in existing_names_low:
                                my_chars.append({
                                    "id": f"char_{uuid.uuid4().hex[:8]}",
                                    "name": a_name,
                                    "tag": _make_slug_tag(a_name),
                                    "aliases": [],
                                    "group": j_title,
                                    "age_gender": "",
                                    "clothing": "",
                                    "voice_note": "",
                                    "ref": r_fn,
                                    "wardrobes": [],
                                    "active_wardrobe_id": "",
                                    "created_at": now_str,
                                    "updated_at": now_str,
                                })
                                existing_refs.add(r_fn)
                                existing_names_low.add(a_name.lower())
                                seen_keys.add(rk)
                                added += 1
            except Exception:
                pass

        # Nguồn 3: Các ảnh chân dung đặt tên người thật trong uploads/refs (VD: Kiều_333b1ce0.png, Lan_91b05dfb.png...)
        for cand_rdir in [my_refs_dir] + [pd / "uploads" / "refs" for pd in peer_dirs if pd.is_dir()]:
            if not cand_rdir.is_dir():
                continue
            for img_p in sorted(cand_rdir.iterdir()):
                if not img_p.is_file() or img_p.suffix.lower() not in _ALLOWED_EXTS:
                    continue
                fn = img_p.name
                low_fn = fn.lower()
                if low_fn.startswith(_SKIP_AUTO_REF_PREFIXES) or re.match(r"^\d{6,}", low_fn):
                    continue
                # Chỉ nhận file có mẫu <TênNgườiCóChữThườngHoặcDấu>_<6-8hex>.ext (loại bỏ các file mã TAG_hex đã có chủ)
                m_named = re.match(r"^([A-Za-zÀ-ỹ][A-Za-z0-9À-ỹ_\s]{1,35}?)_([0-9a-f]{6,8})\.(?:png|jpg|jpeg|webp)$", fn)
                if not m_named:
                    continue
                raw_stem = m_named.group(1)
                # Bỏ qua các mã TAG toàn chữ IN HOA kiểu KH_I_34_TU_I hoặc AN_78651a
                if raw_stem.isupper():
                    continue
                nice_name = _human_name_from_filename(raw_stem)
                rk = f"ref:{fn}"
                if rk in seen_keys or fn in existing_refs or nice_name.lower() in existing_names_low:
                    seen_keys.add(rk)
                    continue
                if not (my_refs_dir / fn).is_file():
                    shutil.copy2(str(img_p), str(my_refs_dir / fn))
                my_chars.append({
                    "id": f"char_{uuid.uuid4().hex[:8]}",
                    "name": nice_name,
                    "tag": _make_slug_tag(nice_name),
                    "aliases": [],
                    "group": "",
                    "age_gender": "",
                    "clothing": "",
                    "voice_note": "",
                    "ref": fn,
                    "wardrobes": [],
                    "active_wardrobe_id": "",
                    "created_at": now_str,
                    "updated_at": now_str,
                })
                existing_refs.add(fn)
                existing_names_low.add(nice_name.lower())
                seen_keys.add(rk)
                added += 1

        if added > 0:
            _write_bank(my_chars)
        try:
            seen_file.write_text(json.dumps({"seen_keys": sorted(seen_keys)}, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        return added


def _guess_style_from_image_pil(image_path: Path) -> str:
    """Fast local heuristic using PIL to detect flat 2D illustration/chibi on uniform white/solid background."""
    try:
        from PIL import Image
        if not image_path or not image_path.is_file():
            return ""
        with Image.open(image_path) as im:
            nearest = getattr(getattr(Image, "Resampling", Image), "NEAREST", 0)
            rgb = im.convert("RGB").resize((128, 128), nearest)
            px = list(rgb.get_flattened_data()) if hasattr(rgb, "get_flattened_data") else list(rgb.getdata())
            # Check border pixels for pure white / solid flat background
            border = []
            for x in range(128):
                border.append(px[x])
                border.append(px[127 * 128 + x])
            for y in range(128):
                border.append(px[y * 128])
                border.append(px[y * 128 + 127])
            white_border = sum(1 for r, g, b in border if r >= 240 and g >= 240 and b >= 240)
            white_ratio = white_border / max(1, len(border))

            # Check flat-color dominance only with very strict threshold (true 2D vector/cel art has almost zero micro-noise)
            flat_adj = 0
            for i in range(0, len(px) - 1, 2):
                r1, g1, b1 = px[i]
                r2, g2, b2 = px[i + 1]
                if abs(r1 - r2) <= 2 and abs(g1 - g2) <= 2 and abs(b1 - b2) <= 2:
                    flat_adj += 1
            flat_ratio = flat_adj / max(1, len(px) // 2)

            if white_ratio >= 0.85 and flat_ratio >= 0.82:
                return "2d_chibi"
    except Exception:
        pass
    return ""


def _detect_image_style_preset(image_path: Path) -> Tuple[str, str]:
    """
    When style_preset == 'auto', analyze Attachment #1 using fast external AI Vision (if configured)
    or local PIL heuristic so the prompt uses positive-only medium-accurate keywords with ZERO photographic bias.
    Returns (detected_style, custom_visual_desc).
    """
    if not image_path or not image_path.is_file():
        return ("auto", "")

    # 1. Try fast external Vision API only if configured (avoid slow headless browser fallback)
    try:
        import hhd_pro_upgrades
        cfg = hhd_pro_upgrades.load_adv_config()
        has_fast_api = bool(
            (cfg.get("api_key") or "").strip()
            or (cfg.get("ninerouter_key") or "").strip()
            or cfg.get("use_pool")
        )
        if has_fast_api:
            sys_p = (
                "You are a Visual Medium Classifier. Classify the art style of the character image into ONE exact key: "
                "'2d_chibi', 'anime_retro', 'blindbox', 'claymation', 'sand_art', '3d_animation', or 'realistic'. "
                "Also write 1 short positive-only English sentence describing the exact medium, linework, shading, and background "
                "(NEVER use negative words like 'not realistic' or 'do not'). "
                "Return strict JSON: {\"style\": \"...\", \"desc\": \"...\"}"
            )
            raw = hhd_pro_upgrades.call_ai_any(
                system_prompt=sys_p,
                user_prompt="Classify the exact art style and visual medium of this character image.",
                json_mode=True,
                image_paths=[image_path],
            )
            if raw:
                m = re.search(r"\{.*\}", str(raw), flags=re.DOTALL)
                if m:
                    data = json.loads(m.group(0))
                    st = str(data.get("style") or "").strip().lower()
                    desc = str(data.get("desc") or "").strip()
                    valid_styles = {"2d_chibi", "anime_retro", "blindbox", "claymation", "sand_art", "3d_animation", "realistic"}
                    if st in valid_styles:
                        # Safety: strip accidental photographic words from desc if non-realistic
                        if st != "realistic":
                            desc = re.sub(r"\b(photorealistic|photography|photograph|real\s+human|skin\s+texture)\b", "", desc, flags=re.IGNORECASE).strip()
                        return (st, desc)
    except Exception:
        pass

    # 2. Fast local PIL heuristic fallback
    pil_guess = _guess_style_from_image_pil(image_path)
    if pil_guess:
        return (pil_guess, "")
    return ("auto", "")


def _get_style_prompt_clause(style_preset: str, custom_desc: str = "") -> str:
    s = str(style_preset or "auto").strip().lower()
    extra = f" Visual style details: {custom_desc.strip()}." if str(custom_desc or "").strip() else ""
    if s in ("2d_chibi", "chibi", "anime_chibi", "hoat_hinh_2d"):
        return (
            "MANDATORY ART STYLE: 100% 2D Cute Chibi Anime Vector Illustration. "
            "Clean crisp dark ink outlines, large expressive round anime eyes, cute chibi 1:2 head-to-body proportions, "
            f"soft flat cel-shading, kawaii 2D digital drawing on a pure solid white background.{extra} "
        )
    if s in ("blindbox", "3d_chibi", "chibi_blindbox"):
        return (
            "MANDATORY ART STYLE: 100% 3D Chibi Blindbox Collectible Toy Figure (Pop Mart style). "
            "Cute stylized chibi proportions, smooth matte vinyl PVC toy texture, soft toy showcase lighting, "
            f"adorable designer vinyl figurine on a clean solid light background.{extra} "
        )
    if s in ("claymation", "clay", "dat_set"):
        return (
            "MANDATORY ART STYLE: 100% Handcrafted Claymation Plasticine Stop-Motion Animation Style. "
            "Tactile sculpted modeling clay textures, subtle handmade clay surface, stop-motion miniature character "
            f"on a clean solid light background.{extra} "
        )
    if s in ("anime_retro", "retro_90s", "anime_90s"):
        return (
            "MANDATORY ART STYLE: 100% Classic 1990s Retro 2D Cel Anime Illustration. "
            "Nostalgic hand-drawn cel animation linework, vintage 90s anime color palette, "
            f"classic 2D anime character model sheet on a pure solid white background.{extra} "
        )
    if s in ("sand_art", "tranh_cat"):
        return (
            "MANDATORY ART STYLE: 100% Glowing Sand Animation Art. "
            "Delicate sand grains and particles on backlit illuminated glass table, warm glowing golden backlight, "
            f"artistic sand silhouette and textures.{extra} "
        )
    if s in ("3d_animation", "pixar", "disney", "hoat_hinh_3d"):
        return (
            "MANDATORY ART STYLE: 100% 3D Stylized Animated Feature Film Style (Pixar / Disney 3D Animation). "
            "Stylized 3D animated character design, soft stylized lighting, expressive cartoon proportions "
            f"on a clean solid light background.{extra} "
        )
    if s in ("realistic", "photorealistic", "nguoi_that"):
        return (
            "MANDATORY ART STYLE: Live-Action Cinematic Studio Photography. "
            f"Ultra-sharp 85mm portrait photography, natural human skin texture, soft studio lighting on a clean neutral gray studio background.{extra} "
        )
    # "auto" fallback - strictly positive-only, ZERO photographic/realistic/studio/skin keywords
    return (
        "MANDATORY ART STYLE LOCK: Replicate the EXACT visual medium, rendering technique, linework, shading, "
        "color palette, and proportions of Attachment #1 with 100% fidelity on a clean solid plain background "
        f"matching Attachment #1.{extra} "
    )


def _build_turnaround_5view_prompt(
    src_face_ref: str,
    style_preset: str,
    en_age: str = "",
    en_cloth: str = "",
    custom_desc: str = "",
) -> str:
    """Shared positive-only 5-view turnaround prompt builder that strictly preserves non-realistic mediums."""
    resolved = str(style_preset or "auto").strip().lower()
    is_realistic = resolved in ("realistic", "photorealistic", "nguoi_that")
    style_clause = _get_style_prompt_clause(resolved, custom_desc=custom_desc)

    outfit_instruction = (
        f"wearing the exact same upper-body clothing shown in Attachment #1 ({en_cloth}), completed naturally down to matching lower garment and footwear in the exact same style"
        if en_cloth
        else "wearing the exact same clothing shown in Attachment #1, completed naturally and cohesively from waist down to matching lower garment and footwear in the exact same style"
    )

    if is_realistic:
        layout_bg = "arranged in a clean studio turnaround layout on a solid, clean, neutral gray studio background"
        expr_clause = "with a calm natural expression"
        p2_face = "cheek, jawline, and left ear"
        p3_face = "opposite profile, hair silhouette, and right ear"
        p5_back = "rear hairstyle, back of upper and lower outfit, and shoes"
        anatomy_lock = (
            f"IDENTITY & ANATOMY LOCK: Strictly preserve 100% of the exact real human identity, gender, age, ethnicity, facial features, skin tone, natural eyes, "
            f"hair color and hairstyle, natural realistic human body proportions, and any real-world accessories of the exact person in Attachment #1 ({src_face_ref}) — NEVER alter their gender, ethnicity, or face. "
        )
        sheet_label = "5-View Live-Action Photographic Turnaround Sheet (16:9 widescreen layout)"
        closing = (
            "All 5 views must be 100% consistent live-action studio photographs of the exact same real person in Attachment #1. "
            "Photorealistic 85mm portrait photography, natural human skin texture, clean studio presentation, no text labels, no watermark, no split divider borders."
        )
    elif resolved == "auto":
        layout_bg = "arranged in a clean studio turnaround layout on a solid plain background matching Attachment #1"
        expr_clause = "with the exact same expression as Attachment #1"
        p2_face = "cheek, jawline, and left ear/accessory"
        p3_face = "opposite profile, hair silhouette, and right ear/accessory"
        p5_back = "rear hairstyle, back of outfit, and footwear"
        anatomy_lock = (
            f"IDENTITY & ANATOMY LOCK: Preserve 100% of the exact identity, facial features, eyes, hair color and hairstyle, "
            f"accessories, and exact body proportions of Attachment #1 ({src_face_ref}) in the exact same visual medium as Attachment #1. "
        )
        sheet_label = "5-View Character Turnaround Sheet (16:9 widescreen layout)"
        closing = "All 5 views must be 100% consistent with each other in the EXACT SAME visual medium and rendering style as Attachment #1. Clean presentation, no text labels, no watermark, no split divider borders."
    else:
        layout_bg = "arranged in a clean character turnaround model sheet layout on a pure solid plain background matching Attachment #1"
        expr_clause = "with the exact same lively facial expression and charm as Attachment #1"
        p2_face = "side of face, eye, and left ear/accessory"
        p3_face = "opposite side, hair silhouette, and right ear/accessory"
        p5_back = "rear hairstyle, rear outfit silhouette, and shoes"
        anatomy_lock = (
            f"IDENTITY & ANATOMY LOCK: Preserve 100% of the exact character identity, facial features, eyes, hair color and hairstyle, "
            f"head accessories, jewellery, exact body proportions, and all distinctive traits from Attachment #1 ({src_face_ref}). "
        )
        sheet_label = "5-View Character Turnaround Sheet (16:9 widescreen layout)"
        closing = "All 5 views must be 100% consistent with each other in the EXACT SAME visual medium and art style as Attachment #1. Clean character design sheet, no text labels, no watermark, no split divider borders."

    return (
        f"CHARACTER REFERENCES: Attachment #1 ({src_face_ref}) = Master Character Reference. "
        + style_clause
        + anatomy_lock
        + (f"Character traits: {en_age}. " if en_age else "")
        + f"Create a {sheet_label} showing ONLY this ONE exact {'person' if is_realistic else 'character'} {outfit_instruction}, "
        f"{layout_bg}: "
        f"[PANEL 1 - Large Left]: Front-facing half-body (waist-up) view facing forward {expr_clause}, showcasing facial features, eyes, hairstyle, accessories, and upper outfit in the exact same medium; "
        f"[PANEL 2 - Top Center]: 45-degree left three-quarter angle view showing {p2_face} in the exact same medium; "
        f"[PANEL 3 - Top Right]: 45-degree right three-quarter angle view showing {p3_face} in the exact same medium; "
        f"[PANEL 4 - Bottom Center]: Full-body standing front view from head to toe showing complete proportions, outfit, and footwear in the exact same medium; "
        f"[PANEL 5 - Bottom Right]: Full-body standing back view seen directly from behind from head to toe showing {p5_back} in the exact same medium. "
        + closing
    )


def register_char_hub_routes(app: Any) -> None:
    from fastapi import File, HTTPException, Request, UploadFile
    from fastapi.responses import StreamingResponse
    from backend import database

    try:
        auto_discover_and_consolidate_existing_characters()
    except Exception:
        pass

    @app.get("/api/hhd/char-hub/list")
    async def api_char_hub_list():
        try:
            auto_discover_and_consolidate_existing_characters()
        except Exception:
            pass
        _, refs_dir = _get_active_paths()
        chars = [_normalize_char_record(c, refs_dir) for c in _read_bank() if isinstance(c, dict)]
        peer = _find_peer_paths()
        peer_info = None
        if peer:
            try:
                peer_chars = json.loads(peer[1].read_text(encoding="utf-8"))
                if isinstance(peer_chars, list):
                    peer_info = {"label": peer[0], "count": len(peer_chars)}
            except Exception:
                peer_info = None
        return {
            "ok": True,
            "characters": chars,
            "groups": _compute_groups_summary(chars),
            "auto_match_config": get_auto_match_config(),
            "peer_info": peer_info,
        }

    @app.post("/api/hhd/char-hub/save")
    async def api_char_hub_save(req: Request):
        body = await req.json()
        name = str(body.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail="Vui lòng nhập Tên nhân vật!")

        _, refs_dir = _get_active_paths()
        now_iso = database.now_iso()

        with _hub_lock:
            chars = _read_bank()
            cid = str(body.get("id") or "").strip()
            existing_idx = next(
                (i for i, x in enumerate(chars) if isinstance(x, dict) and str(x.get("id") or "") == cid),
                -1,
            )
            prev_obj = chars[existing_idx] if existing_idx >= 0 else {}
            if not cid:
                cid = f"char_{uuid.uuid4().hex[:8]}"

            raw_tag = str(body.get("tag") or "").strip()
            tag = _make_slug_tag(raw_tag or name)
            aliases = normalize_aliases(body.get("aliases") if "aliases" in body else prev_obj.get("aliases"))
            group = str(body.get("group") if "group" in body else (prev_obj.get("group") or "")).strip()
            age_gender = str(body.get("age_gender") if "age_gender" in body else (prev_obj.get("age_gender") or "")).strip()
            clothing = str(body.get("clothing") if "clothing" in body else (prev_obj.get("clothing") or "")).strip()
            voice_note = str(body.get("voice_note") if "voice_note" in body else (prev_obj.get("voice_note") or "")).strip()
            style_preset = str(body.get("style_preset") if "style_preset" in body else (prev_obj.get("style_preset") or "auto")).strip()
            active_wid = str(body.get("active_wardrobe_id") if "active_wardrobe_id" in body else (prev_obj.get("active_wardrobe_id") or "")).strip()

            ref_filename = str(body.get("ref") if "ref" in body else (prev_obj.get("ref") or "")).strip()
            if body.get("remove_image"):
                ref_filename = ""
            img_b64 = str(body.get("image_base64") or "").strip()
            img_ext = str(body.get("image_ext") or ".png").strip()
            if img_b64:
                try:
                    ref_filename = _save_b64_to_refs(img_b64, img_ext, tag, refs_dir)
                except Exception as exc:
                    raise HTTPException(status_code=400, detail=f"Lỗi lưu ảnh chân dung: {exc}") from exc

            # Xử lý danh sách Tủ đồ (Wardrobes)
            in_wardrobes = body.get("wardrobes") if "wardrobes" in body else prev_obj.get("wardrobes")
            saved_wardrobes: List[Dict[str, Any]] = []
            if isinstance(in_wardrobes, list):
                for w in in_wardrobes:
                    if not isinstance(w, dict):
                        continue
                    w_lbl = str(w.get("label") or "").strip()
                    w_cloth = str(w.get("clothing") or "").strip()
                    w_ref = str(w.get("ref") or "").strip()
                    w_b64 = str(w.get("image_base64") or "").strip()
                    w_ext = str(w.get("image_ext") or ".png").strip()
                    if w_b64:
                        w_ref = _save_b64_to_refs(w_b64, w_ext, f"{tag}_{w_lbl or 'OUTFIT'}", refs_dir)
                    if not w_lbl and not w_cloth and not w_ref:
                        continue
                    w_id = str(w.get("id") or "").strip() or f"w_{_make_slug_tag(w_lbl or 'DO', 'W').lower()}_{uuid.uuid4().hex[:4]}"
                    saved_wardrobes.append({
                        "id": w_id,
                        "label": w_lbl or w_id,
                        "clothing": w_cloth,
                        "ref": w_ref,
                    })

            valid_wids = {w["id"] for w in saved_wardrobes}
            if active_wid and active_wid not in valid_wids:
                active_wid = ""

            updated_obj = dict(prev_obj)
            updated_obj.update({
                "id": cid,
                "name": name,
                "tag": tag,
                "aliases": aliases,
                "group": group,
                "age_gender": age_gender,
                "clothing": clothing,
                "voice_note": voice_note,
                "style_preset": style_preset,
                "ref": ref_filename,
                "wardrobes": saved_wardrobes,
                "active_wardrobe_id": active_wid,
                "created_at": prev_obj.get("created_at") or now_iso,
                "updated_at": now_iso,
            })

            if existing_idx >= 0:
                chars[existing_idx] = updated_obj
            else:
                chars.insert(0, updated_obj)

            _write_bank(chars)
            norm_all = [_normalize_char_record(c, refs_dir) for c in chars if isinstance(c, dict)]
            return {
                "ok": True,
                "character": _normalize_char_record(updated_obj, refs_dir),
                "characters": norm_all,
                "groups": _compute_groups_summary(norm_all),
            }

    @app.post("/api/hhd/char-hub/bulk-upload")
    async def api_char_hub_bulk_upload(req: Request):
        body = await req.json()
        items = body.get("items") or []
        group = str(body.get("group") or "").strip()
        if not isinstance(items, list) or not items:
            raise HTTPException(status_code=400, detail="Chưa có ảnh nhân vật nào được chọn.")

        _, refs_dir = _get_active_paths()
        now_iso = database.now_iso()
        added_objs: List[Dict[str, Any]] = []

        with _hub_lock:
            chars = _read_bank()
            for raw_it in items[:60]:
                if not isinstance(raw_it, dict):
                    continue
                b64 = str(raw_it.get("image_base64") or "").strip()
                if not b64:
                    continue
                fname_orig = str(raw_it.get("filename") or "Nhan_Vat.png")
                ext = Path(fname_orig).suffix.lower() or ".png"
                nm = str(raw_it.get("name") or "").strip() or _human_name_from_filename(fname_orig)
                tag = _make_slug_tag(nm)
                try:
                    saved_ref = _save_b64_to_refs(b64, ext, tag, refs_dir)
                except Exception:
                    continue
                new_obj = {
                    "id": f"char_{uuid.uuid4().hex[:8]}",
                    "name": nm,
                    "tag": tag,
                    "aliases": [],
                    "group": group,
                    "age_gender": "",
                    "clothing": "",
                    "voice_note": "",
                    "ref": saved_ref,
                    "wardrobes": [],
                    "active_wardrobe_id": "",
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }
                added_objs.append(new_obj)

            if not added_objs:
                raise HTTPException(status_code=400, detail="Không lưu được file ảnh hợp lệ nào.")

            chars = added_objs + chars
            _write_bank(chars)
            norm_all = [_normalize_char_record(c, refs_dir) for c in chars if isinstance(c, dict)]
            return {
                "ok": True,
                "added_count": len(added_objs),
                "characters": norm_all,
                "groups": _compute_groups_summary(norm_all),
            }

    @app.post("/api/hhd/char-hub/duplicate")
    async def api_char_hub_duplicate(req: Request):
        body = await req.json()
        cid = str(body.get("id") or "").strip()
        _, refs_dir = _get_active_paths()
        now_iso = database.now_iso()

        with _hub_lock:
            chars = _read_bank()
            src_idx = next((i for i, c in enumerate(chars) if isinstance(c, dict) and c.get("id") == cid), -1)
            if src_idx < 0:
                raise HTTPException(status_code=404, detail="Không tìm thấy nhân vật gốc để nhân bản.")
            src = chars[src_idx]
            new_name = f"{src.get('name', 'Nhân vật')} (Bản sao)"
            new_tag = _make_slug_tag(new_name)
            new_ref = str(src.get("ref") or "")
            if new_ref and (refs_dir / new_ref).is_file():
                ext = Path(new_ref).suffix or ".png"
                copied_ref = f"{new_tag[:20]}_{uuid.uuid4().hex[:6]}{ext}"
                shutil.copy2(str(refs_dir / new_ref), str(refs_dir / copied_ref))
                new_ref = copied_ref

            dup_obj = dict(src)
            dup_obj.update({
                "id": f"char_{uuid.uuid4().hex[:8]}",
                "name": new_name,
                "tag": new_tag,
                "aliases": [],
                "ref": new_ref,
                "created_at": now_iso,
                "updated_at": now_iso,
            })
            chars.insert(src_idx + 1, dup_obj)
            _write_bank(chars)
            norm_all = [_normalize_char_record(c, refs_dir) for c in chars if isinstance(c, dict)]
            return {
                "ok": True,
                "character": _normalize_char_record(dup_obj, refs_dir),
                "characters": norm_all,
                "groups": _compute_groups_summary(norm_all),
            }

    @app.post("/api/hhd/char-hub/move-group")
    async def api_char_hub_move_group(req: Request):
        body = await req.json()
        ids = set(str(x) for x in (body.get("ids") or []) if x)
        old_group = str(body.get("old_group") or "").strip()
        new_group = str(body.get("new_group") if "new_group" in body else (body.get("group") or "")).strip()
        _, refs_dir = _get_active_paths()

        with _hub_lock:
            chars = _read_bank()
            updated = 0
            for c in chars:
                if not isinstance(c, dict):
                    continue
                if ids and str(c.get("id") or "") in ids:
                    c["group"] = new_group
                    updated += 1
                elif old_group and str(c.get("group") or "").strip().lower() == old_group.lower():
                    c["group"] = new_group
                    updated += 1
            if updated > 0:
                _write_bank(chars)
            norm_all = [_normalize_char_record(c, refs_dir) for c in chars if isinstance(c, dict)]
            return {
                "ok": True,
                "updated_count": updated,
                "characters": norm_all,
                "groups": _compute_groups_summary(norm_all),
            }

    @app.post("/api/hhd/char-hub/sync-peer")
    async def api_char_hub_sync_peer():
        """Đồng bộ 2 chiều an toàn toàn bộ nhân vật & file ảnh chân dung giữa ổ H: và ổ I:!"""
        peer = _find_peer_paths()
        if not peer:
            raise HTTPException(status_code=404, detail="Không tìm thấy kho nhân vật của bản cài đặt song song trên máy.")
        peer_label, peer_bank_file, peer_refs_dir = peer
        _, my_refs_dir = _get_active_paths()

        with _hub_lock:
            my_chars = _read_bank()
            try:
                peer_chars = json.loads(peer_bank_file.read_text(encoding="utf-8"))
                if not isinstance(peer_chars, list):
                    peer_chars = []
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Không đọc được kho đối ứng: {exc}") from exc

            my_by_id = {str(c.get("id")): c for c in my_chars if isinstance(c, dict) and c.get("id")}
            my_names_low = {
                (str(c.get("name") or "").strip().lower(), str(c.get("group") or "").strip().lower())
                for c in my_chars
                if isinstance(c, dict)
            }

            imported_to_me = 0
            exported_to_peer = 0

            def _copy_char_assets(c_obj: Dict[str, Any], src_refs: Path, dst_refs: Path) -> None:
                dst_refs.mkdir(parents=True, exist_ok=True)
                rf = str(c_obj.get("ref") or "").strip()
                if rf and (src_refs / rf).is_file() and not (dst_refs / rf).is_file():
                    shutil.copy2(str(src_refs / rf), str(dst_refs / rf))
                for w in (c_obj.get("wardrobes") or []):
                    if isinstance(w, dict):
                        wrf = str(w.get("ref") or "").strip()
                        if wrf and (src_refs / wrf).is_file() and not (dst_refs / wrf).is_file():
                            shutil.copy2(str(src_refs / wrf), str(dst_refs / wrf))

            # 1) Kéo nhân vật từ bản kia sang bản hiện tại
            for pc in peer_chars:
                if not isinstance(pc, dict) or not str(pc.get("name") or "").strip():
                    continue
                pid = str(pc.get("id") or "")
                nm_key = (str(pc.get("name") or "").strip().lower(), str(pc.get("group") or "").strip().lower())
                _copy_char_assets(pc, peer_refs_dir, my_refs_dir)
                if pid not in my_by_id and nm_key not in my_names_low:
                    my_chars.append(dict(pc))
                    my_by_id[pid] = pc
                    my_names_low.add(nm_key)
                    imported_to_me += 1

            # 2) Đẩy nhân vật từ bản hiện tại sang bản kia (để cả 2 bản giống nhau 100%)
            peer_by_id = {str(c.get("id")): c for c in peer_chars if isinstance(c, dict) and c.get("id")}
            peer_names_low = {
                (str(c.get("name") or "").strip().lower(), str(c.get("group") or "").strip().lower())
                for c in peer_chars
                if isinstance(c, dict)
            }
            for mc in my_chars:
                if not isinstance(mc, dict) or not str(mc.get("name") or "").strip():
                    continue
                mid = str(mc.get("id") or "")
                nm_key = (str(mc.get("name") or "").strip().lower(), str(mc.get("group") or "").strip().lower())
                _copy_char_assets(mc, my_refs_dir, peer_refs_dir)
                if mid not in peer_by_id and nm_key not in peer_names_low:
                    peer_chars.append(dict(mc))
                    peer_by_id[mid] = mc
                    peer_names_low.add(nm_key)
                    exported_to_peer += 1
                elif mid in peer_by_id:
                    # Cập nhật thông tin mới nhất sang bản kia nếu vừa sửa trên bản này
                    if str(mc.get("updated_at") or "") > str(peer_by_id[mid].get("updated_at") or ""):
                        idx_p = peer_chars.index(peer_by_id[mid])
                        peer_chars[idx_p] = dict(mc)
                        exported_to_peer += 1

            _write_bank(my_chars)
            try:
                peer_bank_file.write_text(json.dumps(peer_chars, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass

            norm_all = [_normalize_char_record(c, my_refs_dir) for c in my_chars if isinstance(c, dict)]
            return {
                "ok": True,
                "peer_label": peer_label,
                "imported_count": imported_to_me,
                "exported_count": exported_to_peer,
                "characters": norm_all,
                "groups": _compute_groups_summary(norm_all),
            }

    @app.get("/api/hhd/char-hub/export-zip")
    async def api_char_hub_export_zip(group: str = ""):
        _, refs_dir = _get_active_paths()
        chars = [c for c in _read_bank() if isinstance(c, dict)]
        grp_clean = (group or "").strip()
        if grp_clean:
            chars = [c for c in chars if str(c.get("group") or "").strip().lower() == grp_clean.lower()]

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("character_bank.json", json.dumps(chars, ensure_ascii=False, indent=2))
            packed_refs = set()
            for c in chars:
                extra_refs = [c.get("ref"), c.get("portrait_backup_ref"), c.get("sheet_3view_ref")]
                for rf in extra_refs + [w.get("ref") for w in (c.get("wardrobes") or []) if isinstance(w, dict)]:
                    r_str = str(rf or "").strip()
                    if r_str and r_str not in packed_refs and (refs_dir / r_str).is_file():
                        zf.write(str(refs_dir / r_str), arcname=f"refs/{r_str}")
                        packed_refs.add(r_str)
        buf.seek(0)
        slug = _make_slug_tag(grp_clean, "ALL").lower() if grp_clean else "full"
        headers = {"Content-Disposition": f'attachment; filename="K94_Kho_Nhan_Vat_{slug}.zip"'}
        return StreamingResponse(buf, media_type="application/zip", headers=headers)

    @app.post("/api/hhd/char-hub/import-zip")
    async def api_char_hub_import_zip(file: UploadFile = File(...)):
        raw_bytes = await file.read()
        if not raw_bytes:
            raise HTTPException(status_code=400, detail="File ZIP trống.")
        _, refs_dir = _get_active_paths()

        try:
            with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
                if "character_bank.json" not in zf.namelist():
                    raise ValueError("File ZIP không chứa character_bank.json hợp lệ.")
                in_chars = json.loads(zf.read("character_bank.json").decode("utf-8"))
                if not isinstance(in_chars, list):
                    raise ValueError("Dữ liệu nhân vật trong ZIP không hợp lệ.")
                for member in zf.namelist():
                    if member.startswith("refs/") and not member.endswith("/"):
                        base_fn = Path(member).name
                        ext = Path(base_fn).suffix.lower()
                        if base_fn and ext in _ALLOWED_EXTS:
                            (refs_dir / base_fn).write_bytes(zf.read(member))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Không thể nhập gói ZIP: {exc}") from exc

        with _hub_lock:
            cur_chars = _read_bank()
            by_id = {str(c.get("id")): i for i, c in enumerate(cur_chars) if isinstance(c, dict) and c.get("id")}
            added = 0
            updated = 0
            for ic in in_chars:
                if not isinstance(ic, dict) or not str(ic.get("name") or "").strip():
                    continue
                cid = str(ic.get("id") or f"char_{uuid.uuid4().hex[:8]}")
                ic["id"] = cid
                if cid in by_id:
                    cur_chars[by_id[cid]] = ic
                    updated += 1
                else:
                    cur_chars.insert(0, ic)
                    by_id[cid] = 0
                    added += 1
            _write_bank(cur_chars)
            norm_all = [_normalize_char_record(c, refs_dir) for c in cur_chars if isinstance(c, dict)]
            return {
                "ok": True,
                "added_count": added,
                "updated_count": updated,
                "characters": norm_all,
                "groups": _compute_groups_summary(norm_all),
            }

    def _translate_char_desc_to_english_fast(vn_text: str) -> str:
        clean = (vn_text or "").strip()
        if not clean:
            return ""
        # Nếu mô tả đã là tiếng Anh thuần thì dùng luôn không tốn thời gian gọi LLM
        if not re.search(r"[àáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵđ]", clean.lower()):
            return clean
        try:
            import hhd_pro_upgrades
            res = hhd_pro_upgrades.call_ai_any(
                system_prompt=(
                    "Translate the following Vietnamese character appearance / wardrobe note into concise, "
                    "vivid English studio costume & casting description (1 short sentence, visual nouns/adjectives only, no intro, no quotes)."
                ),
                user_prompt=clean,
                json_mode=False,
            )
            out = str(res or "").strip().strip('"\'')
            return out if out else clean
        except Exception:
            return clean

    def _watch_char_hub_gen_bg(
        watch_id: str,
        task_id: str,
        char_id: str,
        gen_variant: str,
        wardrobe_id: str,
    ) -> None:
        deadline = time.time() + 15 * 60
        fail_seen_since: Optional[float] = None

        while time.time() < deadline:
            time.sleep(2.0)
            status_val = ""
            phase_val = ""
            out_file = ""
            err_val = ""
            try:
                with database._db_lock:
                    conn = database.get_conn()
                    try:
                        row = conn.execute(
                            "SELECT status, phase, output_file, error FROM tasks WHERE id = ?",
                            (task_id,),
                        ).fetchone()
                        if row:
                            status_val = str(row[0] or "")
                            phase_val = str(row[1] or "")
                            out_file = str(row[2] or "")
                            err_val = str(row[3] or "")
                    finally:
                        conn.close()
            except Exception:
                continue

            with _gen_watch_lock:
                if watch_id in _char_gen_watchers:
                    _char_gen_watchers[watch_id]["status"] = status_val or "running"
                    _char_gen_watchers[watch_id]["phase"] = phase_val or status_val

            if status_val == "done" and out_file and os.path.isfile(out_file):
                src_p = Path(out_file)
                ext = src_p.suffix.lower() if src_p.suffix.lower() in _ALLOWED_EXTS else ".png"
                _, refs_dir = _get_active_paths()
                prefix = "SHEET5V" if gen_variant in ("turnaround_5view", "turnaround_3view") else "TRYON"
                ref_fn = f"{prefix}_{uuid.uuid4().hex[:8]}{ext}"
                try:
                    refs_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(str(src_p), str(refs_dir / ref_fn))
                    now_iso = database.now_iso()
                    updated_char_norm = None

                    with _hub_lock:
                        chars = _read_bank()
                        for c in chars:
                            if isinstance(c, dict) and str(c.get("id") or "") == char_id:
                                if gen_variant == "wardrobe_tryon" and wardrobe_id:
                                    w_list = list(c.get("wardrobes") or [])
                                    for w in w_list:
                                        if isinstance(w, dict) and str(w.get("id") or "") == wardrobe_id:
                                            w["ref"] = ref_fn
                                            break
                                    c["wardrobes"] = w_list
                                    c["active_wardrobe_id"] = wardrobe_id
                                else:
                                    cur_ref = str(c.get("ref") or "").strip()
                                    if cur_ref and not (cur_ref.upper().startswith("SHEET3V_") or cur_ref.upper().startswith("SHEET5V_")):
                                        c["portrait_backup_ref"] = cur_ref
                                    c["sheet_3view_ref"] = ref_fn
                                    c["ref"] = ref_fn
                                    c["is_3view_sheet"] = True
                                c["updated_at"] = now_iso
                                updated_char_norm = _normalize_char_record(c, refs_dir)
                                break
                        _write_bank(chars)

                    database.log_event(
                        f"✨ [Kho Nhân Vật] Đã tạo xong {'Bản Thiết Kế 5 Góc Điện Ảnh Chuẩn Phim Trường' if gen_variant in ('turnaround_5view', 'turnaround_3view') else 'Ảnh Thử Trang Phục AI'} ({ref_fn})!",
                        "info",
                        task_id,
                    )
                    with _gen_watch_lock:
                        if watch_id in _char_gen_watchers:
                            _char_gen_watchers[watch_id].update({
                                "status": "done",
                                "phase": "done",
                                "ref": ref_fn,
                                "character": updated_char_norm,
                            })
                except Exception as save_exc:
                    with _gen_watch_lock:
                        if watch_id in _char_gen_watchers:
                            _char_gen_watchers[watch_id].update({"status": "failed", "error": str(save_exc)})
                return

            if status_val == "cancelled":
                with _gen_watch_lock:
                    if watch_id in _char_gen_watchers:
                        _char_gen_watchers[watch_id].update({"status": "failed", "error": "Tác vụ đã bị hủy."})
                return

            if status_val in ("failed", "needs_review"):
                # Chờ 8s xem Batch Guardian có tự nạp lại (re-queue 3x + AI) hay không trước khi báo lỗi cuối
                if fail_seen_since is None:
                    fail_seen_since = time.time()
                elif time.time() - fail_seen_since > 8.5:
                    with _gen_watch_lock:
                        if watch_id in _char_gen_watchers:
                            _char_gen_watchers[watch_id].update({
                                "status": "failed",
                                "error": err_val or "Muse chưa tạo được ảnh (hãy kiểm tra tài khoản Muse đang bật).",
                            })
                    return
            else:
                fail_seen_since = None

    @app.post("/api/hhd/char-hub/generate-3view")
    async def api_char_hub_generate_3view(req: Request):
        """
        Nhận 1 nhân vật có sẵn ảnh bán thân (hoặc tạo mới ngay nếu gửi kèm image_base64)
        -> Tự động gửi sang Muse AI dựng tấm Ảnh 3 Góc Chuẩn Phim Trường (Chính diện · Nghiêng 3/4 · Toàn thân)
        hoặc Mặc Thử Trang Phục Mới (gen_variant='wardrobe_tryon') giữ nguyên 100% khuôn mặt gốc!
        """
        import asyncio
        from backend import muse_worker, server

        body = await req.json()
        cid = str(body.get("id") or "").strip()
        gen_variant = str(body.get("gen_variant") or "turnaround_3view").strip()
        wardrobe_id = str(body.get("wardrobe_id") or "").strip()
        outfit_override = str(body.get("outfit_override") or "").strip()
        _, refs_dir = _get_active_paths()
        now_iso = database.now_iso()

        # Kiểm tra còn ít nhất 1 tài khoản Muse đang bật không
        with database._db_lock:
            conn_chk = database.get_conn()
            try:
                live_acc = conn_chk.execute(
                    "SELECT COUNT(*) FROM accounts WHERE archived = 0 AND enabled = 1 AND lower(coalesce(auth_status,'')) NOT IN ('expired','unauthorized','logged_out')"
                ).fetchone()[0]
            finally:
                conn_chk.close()
        if int(live_acc or 0) <= 0:
            raise HTTPException(
                status_code=400,
                detail="Hiện chưa có Tài khoản Muse nào đang Bật / Đăng nhập hợp lệ! Hãy kiểm tra tab Tài khoản trước khi tạo ảnh 3 góc.",
            )

        # Nếu người dùng bấm tạo ngay trên form Thêm Mới (chưa lưu ID hoặc vừa đổi ảnh mới chưa bấm Lưu), tự lưu trước!
        img_b64 = str(body.get("image_base64") or "").strip()
        img_ext = str(body.get("image_ext") or ".png").strip()
        in_name = str(body.get("name") or "").strip()

        with _hub_lock:
            chars = _read_bank()
            idx = next((i for i, x in enumerate(chars) if isinstance(x, dict) and str(x.get("id") or "") == cid), -1)
            if idx < 0:
                if not in_name:
                    raise HTTPException(status_code=400, detail="Vui lòng nhập Tên nhân vật và chọn Ảnh bán thân trước!")
                if not img_b64:
                    raise HTTPException(status_code=400, detail="Vui lòng chọn Ảnh bán thân gốc của nhân vật trước khi tạo Ảnh 3 Góc!")
                cid = f"char_{uuid.uuid4().hex[:8]}"
                tag = _make_slug_tag(str(body.get("tag") or "").strip() or in_name)
                saved_ref = _save_b64_to_refs(img_b64, img_ext, tag, refs_dir)
                new_obj = {
                    "id": cid,
                    "name": in_name,
                    "tag": tag,
                    "aliases": normalize_aliases(body.get("aliases")),
                    "group": str(body.get("group") or "").strip(),
                    "age_gender": str(body.get("age_gender") or "").strip(),
                    "clothing": str(body.get("clothing") or "").strip(),
                    "voice_note": str(body.get("voice_note") or "").strip(),
                    "style_preset": str(body.get("style_preset") or "auto").strip(),
                    "ref": saved_ref,
                    "portrait_backup_ref": saved_ref,
                    "wardrobes": [],
                    "active_wardrobe_id": "",
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }
                chars.insert(0, new_obj)
                _write_bank(chars)
                ch = new_obj
            else:
                ch = chars[idx]
                if img_b64:
                    tag = _make_slug_tag(str(ch.get("tag") or ch.get("name") or "CHAR"))
                    saved_ref = _save_b64_to_refs(img_b64, img_ext, tag, refs_dir)
                    ch["ref"] = saved_ref
                    ch["portrait_backup_ref"] = saved_ref
                if in_name:
                    ch["name"] = in_name
                for fld in ("group", "age_gender", "clothing", "voice_note", "style_preset"):
                    if fld in body and body.get(fld) is not None:
                        ch[fld] = str(body.get(fld) or "").strip()
                if "aliases" in body:
                    ch["aliases"] = normalize_aliases(body.get("aliases"))
                _write_bank(chars)

        # Luôn ưu tiên lấy tấm ảnh Bán Thân Gốc (portrait_backup_ref) làm nguồn khóa mặt sạch nhất!
        bkp_fn = str(ch.get("portrait_backup_ref") or "").strip()
        cur_fn = str(ch.get("ref") or "").strip()
        src_face_ref = ""
        if bkp_fn and (refs_dir / bkp_fn).is_file():
            src_face_ref = bkp_fn
        elif cur_fn and (refs_dir / cur_fn).is_file():
            src_face_ref = cur_fn

        if not src_face_ref:
            raise HTTPException(
                status_code=400,
                detail=f"Nhân vật '{ch.get('name')}' chưa có ảnh bán thân gốc! Hãy tải lên 1 ảnh bán thân trước.",
            )

        char_name = str(ch.get("name") or "Character").strip()
        raw_age = str(ch.get("age_gender") or "").strip()
        raw_cloth = outfit_override or str(ch.get("clothing") or "").strip()

        if gen_variant == "wardrobe_tryon" and wardrobe_id:
            for w in (ch.get("wardrobes") or []):
                if isinstance(w, dict) and str(w.get("id") or "") == wardrobe_id:
                    if str(w.get("clothing") or "").strip():
                        raw_cloth = str(w["clothing"]).strip()
                    break

        en_age, en_cloth = await asyncio.gather(
            asyncio.to_thread(_translate_char_desc_to_english_fast, raw_age),
            asyncio.to_thread(_translate_char_desc_to_english_fast, raw_cloth),
        )

        style_preset = str(body.get("style_preset") or ch.get("style_preset") or "auto").strip().lower()
        custom_style_desc = ""
        if style_preset in ("", "auto"):
            detected_style, custom_style_desc = await asyncio.to_thread(_detect_image_style_preset, refs_dir / src_face_ref)
            if detected_style:
                style_preset = detected_style
        is_realistic = style_preset in ("realistic", "photorealistic", "nguoi_that")
        style_clause = _get_style_prompt_clause(style_preset, custom_desc=custom_style_desc)

        if gen_variant == "wardrobe_tryon":
            if not en_cloth:
                raise HTTPException(status_code=400, detail="Hãy nhập mô tả bộ trang phục cần thử trước khi bấm Thử Đồ AI!")
            ratio = "9:16"
            bg_phrase = (
                "Waist-up to three-quarter body studio portrait in the EXACT SAME art style and medium, calm natural expression, clean solid plain neutral studio background, sharp focus, no color cast, no text, no watermark."
                if is_realistic
                else "Waist-up to three-quarter body character illustration in the EXACT SAME visual medium and art style as Attachment #1, matching facial expression, clean solid plain background matching Attachment #1, crisp lines, no text, no watermark."
            )
            prompt = (
                f"CHARACTER REFERENCES: Attachment #1 ({src_face_ref}) = Master Character Reference. "
                + style_clause
                + f"IDENTITY & ANATOMY LOCK: Preserve 100% of the exact identity, facial expression, eyes, hair color and hairstyle, "
                f"and all distinctive traits from Attachment #1 ({src_face_ref}). "
                + (f"Character traits: {en_age}. " if en_age else "")
                + f"VIRTUAL WARDROBE FITTING: Dress this exact same character in the following outfit: {en_cloth}. "
                + bg_phrase
            )
            title_label = f"👔 [Thử Đồ AI] {char_name}"
        else:
            ratio = "16:9"
            prompt = _build_turnaround_5view_prompt(
                src_face_ref=src_face_ref,
                style_preset=style_preset,
                en_age=en_age,
                en_cloth=en_cloth,
                custom_desc=custom_style_desc,
            )
            title_label = f"✨ [Ảnh 5 Góc Điện Ảnh] {char_name}"

        out_root = Path(getattr(database, "OUTPUTS_DIR", DATA_DIR / "outputs"))
        out_dir = out_root / "Kho_Nhan_Vat_5Goc"
        out_dir.mkdir(parents=True, exist_ok=True)

        batch_id = f"batch_chub3v_{uuid.uuid4().hex[:8]}"
        task_id = f"task_{uuid.uuid4().hex[:10]}"

        # Tắt tự ghép video trên batch ảnh này trong Batch Guardian
        with database._db_lock:
            conn = database.get_conn()
            try:
                conn.execute(
                    """
                    INSERT INTO batches (id, kind, duration, ratio, threads_per_account, timeout_minutes, output_dir, created_at, multi_set, set_name)
                    VALUES (?, 'image', NULL, ?, 1, 30, ?, ?, 0, ?)
                    """,
                    (batch_id, ratio, str(out_dir), now_iso, title_label),
                )
                seq_no = server._next_task_seq(conn)
                conn.execute(
                    """
                    INSERT INTO tasks (id, batch_id, seq, prompt, refs_json, status, attempts, created_at, updated_at, archived)
                    VALUES (?, ?, ?, ?, ?, 'queued', 0, ?, ?, 0)
                    """,
                    (task_id, batch_id, seq_no, prompt, json.dumps([src_face_ref], ensure_ascii=False), now_iso, now_iso),
                )
                conn.commit()
            finally:
                conn.close()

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

        watch_id = f"cw_{uuid.uuid4().hex[:8]}"
        with _gen_watch_lock:
            _char_gen_watchers[watch_id] = {
                "watch_id": watch_id,
                "task_id": task_id,
                "char_id": cid,
                "gen_variant": gen_variant,
                "wardrobe_id": wardrobe_id,
                "status": "queued",
                "phase": "queued",
                "ref": "",
                "error": "",
                "started_at": int(time.time()),
            }

        threading.Thread(
            target=_watch_char_hub_gen_bg,
            args=(watch_id, task_id, cid, gen_variant, wardrobe_id),
            daemon=True,
        ).start()

        norm_all = [_normalize_char_record(c, refs_dir) for c in _read_bank() if isinstance(c, dict)]
        cur_norm = next((x for x in norm_all if x["id"] == cid), None)
        return {
            "ok": True,
            "watch_id": watch_id,
            "task_id": task_id,
            "char_id": cid,
            "character": cur_norm,
            "characters": norm_all,
            "groups": _compute_groups_summary(norm_all),
        }

    @app.get("/api/hhd/char-hub/gen-status/{watch_id}")
    async def api_char_hub_gen_status(watch_id: str):
        with _gen_watch_lock:
            info = dict(_char_gen_watchers.get(watch_id) or {})
        if not info:
            raise HTTPException(status_code=404, detail="Không tìm thấy tiến trình tạo ảnh nhân vật.")
        return {"ok": True, **info}

    @app.post("/api/hhd/char-hub/switch-ref-mode")
    async def api_char_hub_switch_ref_mode(req: Request):
        """Đổi 1-Click qua lại giữa Ảnh 3 Góc (3view) và Ảnh Bán Thân Gốc (portrait) mà không mất file nào!"""
        body = await req.json()
        cid = str(body.get("id") or "").strip()
        mode = str(body.get("mode") or "3view").strip().lower()
        _, refs_dir = _get_active_paths()

        with _hub_lock:
            chars = _read_bank()
            target = next((c for c in chars if isinstance(c, dict) and str(c.get("id") or "") == cid), None)
            if not target:
                raise HTTPException(status_code=404, detail="Không tìm thấy nhân vật.")
            if mode == "portrait":
                bkp = str(target.get("portrait_backup_ref") or "").strip()
                if not bkp or not (refs_dir / bkp).is_file():
                    raise HTTPException(status_code=400, detail="Không tìm thấy file ảnh bán thân gốc dự phòng.")
                cur = str(target.get("ref") or "").strip()
                if cur.upper().startswith("SHEET3V_") or cur.upper().startswith("SHEET5V_"):
                    target["sheet_3view_ref"] = cur
                target["ref"] = bkp
                target["is_3view_sheet"] = False
            else:
                s3v = str(target.get("sheet_3view_ref") or "").strip()
                if not s3v or not (refs_dir / s3v).is_file():
                    raise HTTPException(status_code=400, detail="Nhân vật này chưa có bản Ảnh 5 Góc Điện Ảnh.")
                cur = str(target.get("ref") or "").strip()
                if cur and not (cur.upper().startswith("SHEET3V_") or cur.upper().startswith("SHEET5V_")):
                    target["portrait_backup_ref"] = cur
                target["ref"] = s3v
                target["is_3view_sheet"] = True
            target["updated_at"] = database.now_iso()
            _write_bank(chars)
            norm_all = [_normalize_char_record(c, refs_dir) for c in chars if isinstance(c, dict)]
            cur_norm = next((x for x in norm_all if x["id"] == cid), None)
            return {
                "ok": True,
                "character": cur_norm,
                "characters": norm_all,
                "groups": _compute_groups_summary(norm_all),
            }
