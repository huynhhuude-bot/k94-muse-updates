# -*- coding: utf-8 -*-
"""
HHD Muse AI Studio Pro - Bộ AI Sửa Lại & Chuẩn Hóa Đồng Nhất Prompt (Prompt Consistency Rewriter)
Đơn vị phát triển: Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397

Tính năng cốt lõi:
  1. Bảo toàn tuyệt đối 5 lớp đồng nhất khi AI viết lại Prompt:
     - Khóa cứng ánh xạ ảnh đính kèm `CHARACTER REFERENCES: Attachment #1 (...) = ...`
     - Khóa ngoại hình, độ tuổi, kiểu tóc & trang phục nhân vật (`CHARACTER REFERENCE ...` + Kho Nhân Vật)
     - Khóa nguyên văn 100% lời thoại trong ngoặc kép ("..." / “...”) trừ khi người dùng chủ động yêu cầu đổi thoại
     - Khóa thông số kỹ thuật (9:16 / 16:9, thời lượng 5s/10s, mốc nhịp 0-3s / 3-7s / 7-10s, no subtitles)
     - Đối chiếu trực tiếp Cảnh liền trước & Cảnh liền sau trong cùng Batch / Single Chat để giữ liền mạch bối cảnh & ánh sáng
  2. Hỗ trợ 4 chế độ chuyên sâu + Yêu cầu tùy chỉnh tự do:
     - policy_safe: Làm mượt từ nhạy cảm, né kiểm duyệt Muse nhưng giữ 100% cốt truyện & cảm xúc
     - cinematic_sync: Nâng cấp ngôn ngữ điện ảnh, góc máy & đồng bộ chặt với các cảnh lân cận
     - concise_antihang: Tinh gọn câu chữ súc tích chống Muse trả lời văn bản hoặc treo Timeout
     - camera_variation: Đổi bố cục góc máy mới mượt hơn (dùng khi quay lại cảnh chưa ưng) nhưng giữ nguyên 100% nội dung
  3. Hỗ trợ cả sửa đơn lẻ (trong hộp thoại Chi tiết Task) lẫn sửa & đồng bộ hàng loạt nhiều cảnh (Composer / Hàng đợi).
"""

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .char_auto_matcher import (
    get_auto_match_config,
    load_character_bank,
    match_characters_in_prompt,
    resolve_scene_prompt_and_refs,
)

REWRITE_MODES: Dict[str, Dict[str, str]] = {
    "policy_safe": {
        "label": "🛡 Né Kiểm Duyệt & Làm Mượt (Giữ 100% Nội Dung)",
        "goal": (
            "Rewrite any potentially sensitive, dramatic-trigger, violent, medical, legal, distressing, "
            "or moderation-prone phrasing into 100% policy-safe, cinematic visual descriptions accepted by Meta Muse AI, "
            "while preserving 100% of the exact story meaning, emotional arc, characters, setting, timecode beats, and dialogue."
        ),
    },
    "cinematic_sync": {
        "label": "🎬 Tối Ưu Điện Ảnh & Khóa Đồng Nhất Mạch Phim",
        "goal": (
            "Refine and elevate camera framing, lighting continuity, realistic motion, and visual clarity for Meta Muse AI, "
            "strictly synchronizing character appearances, outfits, props, lighting, and environment with neighboring scenes "
            "while keeping 100% of the original plot events and beats unchanged."
        ),
    },
    "concise_antihang": {
        "label": "⚡ Tinh Gọn Chống Treo / Tránh Muse Hỏi Lại",
        "goal": (
            "Condense overly wordy, repetitive, or ambiguous clauses into a crisp, direct, unambiguous video/image generation prompt "
            "that Meta Muse renders immediately without asking clarifying questions or timing out, while keeping 100% of character locks, "
            "core actions, timecode progression, and spoken dialogue intact."
        ),
    },
    "camera_variation": {
        "label": "🔄 Làm Mới Góc Máy (Giữ Nguyên Nội Dung & Đồng Nhất)",
        "goal": (
            "Keep the exact same story beat, characters, outfits, setting, and spoken dialogue 100% identical, "
            "but refresh the camera angle/shot composition and smooth physical staging so re-rendering produces a cleaner, "
            "more natural cinematic shot without awkward limb/hand artifacts."
        ),
    },
}

_ATTACHMENT_HEADER_RE = re.compile(
    r"^(\s*CHARACTER REFERENCES:\s*Attachment\s*#\d+.*?"
    r"Preserve 100% of each named character's exact facial identity,\s*hairstyle,\s*and specified wardrobe from their corresponding reference attachment\."
    r"(?:\s*SUPPORTING CHARACTER APPEARANCE:[^.]+\.)?\s*)",
    re.IGNORECASE | re.DOTALL,
)

_INLINE_CHAR_REF_RE = re.compile(
    r"(CHARACTER REFERENCE\s+[A-Z0-9_\-\s\u00C0-\u1EF9]{2,45}:\s*[^.]+?\.)",
    re.IGNORECASE,
)

_QUOTED_DIALOGUE_RE = re.compile(r'(["“][^"”\n]{3,260}["”])')

_DIALOGUE_EDIT_KEYWORDS = (
    "thoại", "lời thoại", "câu nói", "nói thành", "đổi câu", "sửa câu",
    "dialogue", "spoken", "say ", "says ", "line to", "translate",
)


def _user_wants_dialogue_change(custom_instruction: str) -> bool:
    low = (custom_instruction or "").strip().lower()
    if not low:
        return False
    return any(k in low for k in _DIALOGUE_EDIT_KEYWORDS)


def extract_prompt_anchors(prompt_text: str) -> Dict[str, Any]:
    """Tách khóa Attachment đầu câu, mô tả nhân vật nội tuyến, câu thoại & thông số kỹ thuật để bảo vệ 100%."""
    raw = (prompt_text or "").strip()
    attachment_header = ""
    core_body = raw

    m_att = _ATTACHMENT_HEADER_RE.match(raw)
    if m_att:
        attachment_header = m_att.group(1).strip()
        core_body = raw[m_att.end():].strip()

    inline_char_defs = [m.group(1).strip() for m in _INLINE_CHAR_REF_RE.finditer(core_body)]
    dialogues = [m.group(1).strip() for m in _QUOTED_DIALOGUE_RE.finditer(core_body)]

    ratio = ""
    if "9:16" in raw:
        ratio = "9:16"
    elif "16:9" in raw:
        ratio = "16:9"

    dur_match = re.search(r"\b(\d{1,2})\s*(?:-|\s)?\s*(?:seconds|second|sec|s|giây)\b", core_body, re.IGNORECASE)
    duration_sec = int(dur_match.group(1)) if dur_match and int(dur_match.group(1)) in (4, 5, 6, 8, 10, 12, 15) else 0

    has_timecodes = bool(re.search(r"\b0\s*-\s*\d+(?:\.\d+)?s\s*:", core_body, re.IGNORECASE))
    has_no_subtitles = bool(re.search(r"\bno\s+subtitles\b", core_body, re.IGNORECASE))

    return {
        "raw": raw,
        "attachment_header": attachment_header,
        "core_body": core_body,
        "inline_char_defs": inline_char_defs,
        "dialogues": dialogues,
        "ratio": ratio,
        "duration_sec": duration_sec,
        "has_timecodes": has_timecodes,
        "has_no_subtitles": has_no_subtitles,
    }


def _clean_llm_prompt_output(text: str) -> str:
    s = (text or "").strip()
    s = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", s)
    s = re.sub(r"\s*```$", "", s).strip()
    # Bỏ các lời dẫn đầu thừa nếu LLM tự thêm
    s = re.sub(
        r"^(?:Here is the rewritten prompt|Rewritten prompt|Updated prompt|Prompt đã sửa|Prompt mới)\s*:\s*",
        "",
        s,
        flags=re.IGNORECASE,
    ).strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'") and 'CHARACTER REFERENCE' in s:
        s = s[1:-1].strip()
    # Gộp nhiều dòng thành 1 dòng chuẩn Muse prompt (tránh tách thành nhiều task khi dán vào khung nhiều dòng)
    s = re.sub(r"\s*\r?\n+\s*", " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def postprocess_and_enforce_locks(
    original_prompt: str,
    rewritten_body: str,
    anchors: Dict[str, Any],
    lock_dialogue: bool = True,
    expected_ratio: str = "",
) -> Tuple[str, List[str]]:
    """Hậu kiểm & khôi phục các khóa bắt buộc để đảm bảo không bao giờ mất đồng nhất."""
    notes: List[str] = []
    cleaned = _clean_llm_prompt_output(rewritten_body)
    if not cleaned:
        return original_prompt, ["Giữ nguyên prompt gốc do AI trả về rỗng."]

    # Nếu LLM vô tình lặp lại khối CHARACTER REFERENCES: Attachment #... ở đầu thì cắt bỏ để gắn bản chuẩn gốc
    m_dup = _ATTACHMENT_HEADER_RE.match(cleaned)
    if m_dup:
        cleaned = cleaned[m_dup.end():].strip()
    elif anchors.get("attachment_header"):
        cleaned = re.sub(
            r"^\s*CHARACTER REFERENCES:\s*Attachment\s*#\d+[^.]*\.(?:\s*Preserve 100%[^.]*\.)?\s*",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip()

    use_ratio = anchors.get("ratio") or expected_ratio
    if use_ratio == "9:16" and "16:9" in cleaned and "9:16" not in cleaned:
        cleaned = cleaned.replace("16:9", "9:16")
        notes.append("Đã khóa chuẩn tỷ lệ dọc 9:16")
    elif use_ratio == "16:9" and "9:16" in cleaned and "16:9" not in cleaned:
        cleaned = cleaned.replace("9:16", "16:9")
        notes.append("Đã khóa chuẩn tỷ lệ ngang 16:9")

    # Kiểm tra bảo toàn lời thoại trong ngoặc kép
    orig_dialogues: List[str] = anchors.get("dialogues") or []
    if lock_dialogue and orig_dialogues:
        new_quotes = [m.group(1).strip() for m in _QUOTED_DIALOGUE_RE.finditer(cleaned)]
        missing_quotes = [q for q in orig_dialogues if q not in cleaned and q.strip('"“”') not in cleaned]
        if missing_quotes:
            if len(orig_dialogues) == 1 and len(new_quotes) == 1:
                # Thay đúng câu thoại bị LLM dịch/viết chệch về nguyên bản 100%
                cleaned = cleaned.replace(new_quotes[0], orig_dialogues[0], 1)
                notes.append("Đã khóa nguyên văn 100% câu thoại gốc")
            else:
                for mq in missing_quotes:
                    if mq not in cleaned:
                        cleaned = f"{cleaned.rstrip('. ')}. Spoken line verbatim: {mq}."
                notes.append("Đã khôi phục đầy đủ lời thoại gốc")

    if anchors.get("has_no_subtitles") and not re.search(r"\bno\s+subtitles\b", cleaned, re.IGNORECASE):
        cleaned = f"{cleaned.rstrip('. ')}, no subtitles."

    att_header = anchors.get("attachment_header") or ""
    if att_header:
        final_prompt = f"{att_header} {cleaned}".strip()
        notes.append("Giữ nguyên 100% khóa ảnh nhân vật đính kèm")
    else:
        final_prompt = cleaned

    return final_prompt, notes


def load_task_continuity_context(database_mod: Any, task_id: str = "", seq: int = 0) -> Dict[str, Any]:
    """Đọc đầy đủ ngữ cảnh của Task: thông tin Batch, lỗi gần nhất, quy tắc Phim & 2 cảnh trước/sau liền kề."""
    ctx: Dict[str, Any] = {
        "task": None,
        "batch": None,
        "prev_scenes": [],
        "next_scenes": [],
        "film_rules": "",
        "is_film_project": False,
    }
    with database_mod._db_lock:
        conn = database_mod.get_conn()
        conn.row_factory = lambda cursor, row: {col[0]: row[idx] for idx, col in enumerate(cursor.description)}
        try:
            t_row = None
            if task_id:
                t_row = conn.execute("SELECT * FROM tasks WHERE id = ?", (str(task_id),)).fetchone()
            if not t_row and seq > 0:
                t_row = conn.execute("SELECT * FROM tasks WHERE seq = ?", (int(seq),)).fetchone()
            if not t_row:
                return ctx

            ctx["task"] = t_row
            b_id = t_row.get("batch_id") or ""
            t_seq = int(t_row.get("seq") or 0)
            sc_no = int(t_row.get("scene_no") or 0)

            if b_id:
                b_row = conn.execute("SELECT * FROM batches WHERE id = ?", (b_id,)).fetchone()
                ctx["batch"] = b_row

                prev_rows = conn.execute(
                    "SELECT seq, scene_no, prompt FROM tasks WHERE batch_id = ? AND seq < ? AND archived = 0 ORDER BY seq DESC LIMIT 2",
                    (b_id, t_seq),
                ).fetchall()
                ctx["prev_scenes"] = list(reversed(prev_rows or []))

                next_rows = conn.execute(
                    "SELECT seq, scene_no, prompt FROM tasks WHERE batch_id = ? AND seq > ? AND archived = 0 ORDER BY seq ASC LIMIT 2",
                    (b_id, t_seq),
                ).fetchall()
                ctx["next_scenes"] = list(next_rows or [])

                fp_link = conn.execute(
                    "SELECT project_id FROM film_batch_projects WHERE batch_id = ? LIMIT 1",
                    (b_id,),
                ).fetchone()
                if fp_link and fp_link.get("project_id"):
                    ctx["is_film_project"] = True
                    pid = fp_link["project_id"]
                    fp = conn.execute("SELECT name, rules FROM film_projects WHERE id = ?", (pid,)).fetchone()
                    rule_parts: List[str] = []
                    if fp and (fp.get("rules") or "").strip():
                        rule_parts.append(f"Project Rules ({fp.get('name', '')}): {fp['rules'].strip()}")
                    s_rules = conn.execute(
                        "SELECT name, rules, scene_start, scene_end FROM film_scene_rules WHERE project_id = ?",
                        (pid,),
                    ).fetchall()
                    for sr in (s_rules or []):
                        st_s = int(sr.get("scene_start") or 0)
                        en_s = int(sr.get("scene_end") or 999999)
                        if sc_no == 0 or (st_s <= sc_no <= en_s):
                            if (sr.get("rules") or "").strip():
                                rule_parts.append(f"Scene Rule ({sr.get('name', '')}): {sr['rules'].strip()}")
                    ctx["film_rules"] = "\n".join(rule_parts)
        finally:
            conn.close()
    return ctx


def _build_character_bank_context(prompts: List[str]) -> str:
    bank = load_character_bank()
    if not bank:
        return ""
    matched_by_id: Dict[str, Dict[str, Any]] = {}
    prev_m = None
    for p in prompts:
        hits = match_characters_in_prompt(p, characters=bank, prev_matched=prev_m, carry_over_pronouns=True)
        if hits:
            prev_m = hits
            for h in hits:
                key = str(h.get("id") or h.get("name") or "")
                if key and key not in matched_by_id:
                    matched_by_id[key] = h
    if not matched_by_id:
        return ""
    lines = ["LOCKED CHARACTERS FROM K94 CHARACTER BANK (DO NOT ALTER FACE, AGE, HAIR, OR WARDROBE):"]
    for c in matched_by_id.values():
        nm = str(c.get("name") or "").strip()
        outfit = str(c.get("_resolved_outfit") or c.get("clothing") or "").strip()
        aliases = c.get("aliases") or []
        al_txt = f" (aliases: {', '.join(str(a) for a in aliases)})" if isinstance(aliases, list) and aliases else ""
        lines.append(f"- {nm}{al_txt}: {outfit or 'Keep exact appearance from reference photo'}")
    return "\n".join(lines)


def _call_ai_text(system_prompt: str, user_prompt: str, json_mode: bool = False) -> str:
    import hhd_pro_upgrades

    return hhd_pro_upgrades.call_ai_any(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        json_mode=json_mode,
    )


def rewrite_single_prompt_consistent(
    prompt_text: str,
    mode: str = "policy_safe",
    custom_instruction: str = "",
    lock_dialogue: bool = True,
    prev_scenes: Optional[List[Dict[str, Any]]] = None,
    next_scenes: Optional[List[Dict[str, Any]]] = None,
    task_error: str = "",
    film_rules: str = "",
    kind: str = "video",
    ratio: str = "",
    duration: int = 0,
) -> Dict[str, Any]:
    """
    Viết lại 1 Prompt duy nhất bằng AI nhưng giữ nguyên 100% nội dung cốt lõi, lời thoại và tính đồng nhất.
    """
    orig = (prompt_text or "").strip()
    if not orig:
        raise ValueError("Prompt đang trống, không có nội dung để AI sửa.")

    mode_key = mode if mode in REWRITE_MODES else "policy_safe"
    mode_info = REWRITE_MODES[mode_key]
    effective_lock_dlg = bool(lock_dialogue) and not _user_wants_dialogue_change(custom_instruction)

    anchors = extract_prompt_anchors(orig)
    core_body = anchors["core_body"] or orig

    sample_prompts_for_bank = [orig]
    for s in (prev_scenes or []):
        if s.get("prompt"):
            sample_prompts_for_bank.append(str(s["prompt"]))
    char_bank_ctx = _build_character_bank_context(sample_prompts_for_bank)

    # Phát hiện ngôn ngữ chính của phần mô tả cảnh (ngoài lời thoại)
    body_without_quotes = _QUOTED_DIALOGUE_RE.sub("", core_body)
    vn_chars = len(re.findall(r"[àáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵđ]", body_without_quotes.lower()))
    lang_rule = (
        "Write visual/camera/action descriptions in English (matching the original prompt's language), while keeping Vietnamese proper names and Vietnamese spoken dialogue in their exact original Vietnamese."
        if vn_chars < 12
        else "Keep the prompt in the same language mix as the original prompt (if visual directions are in Vietnamese, keep Vietnamese; if English with Vietnamese dialogue, keep English with Vietnamese dialogue)."
    )

    sys_lines = [
        "You are K94 Continuity Script Doctor — an elite AI Video/Image Prompt Editor for Meta Muse AI.",
        "Your mission: Rewrite ONLY the target scene prompt to fulfill the requested goal while GUARANTEEING 100% narrative fidelity and visual continuity.",
        "",
        "STRICT NON-NEGOTIABLE CONTINUITY RULES:",
        "1. SAME STORY & MEANING: Preserve 100% of the plot event, emotional beat, character actions, era/year, and location. Never invent new characters or change the story outcome.",
        "2. CHARACTER & WARDROBE LOCK: If the prompt contains `CHARACTER REFERENCE <NAME>: ...` blocks or describes specific character ages, hairstyles, outfits, or props, preserve EVERY physical trait and outfit 100% identically so faces and clothes never drift across scenes.",
        "3. TIMECODE STRUCTURE: If the prompt uses timecode beats (e.g., `0-3s: ... 3-7s: ... 7-10s: ...`), keep the exact same total duration and clear timecode beat structure.",
        f"4. DIALOGUE LOCK: {'Keep ALL quoted spoken dialogue (`\"...\"`) 100% VERBATIM word-for-word without translating or paraphrasing.' if effective_lock_dlg else 'Follow the user instruction regarding dialogue while keeping character voices natural.'}",
        "5. MUSE DIRECTNESS: Output ONLY the final rewritten single-paragraph prompt text (no markdown fences, no commentary, no `CHARACTER REFERENCES: Attachment #...` prefix because the system re-attaches the exact attachment header automatically).",
        f"6. LANGUAGE: {lang_rule}",
    ]
    if kind == "video":
        sys_lines.append(
            "7. ANTI-MODERATION & RENDER STABILITY: Avoid graphic/blocked trigger words (blood, gore, suicide, explicit violence, panic/despair triggers, trademarked logos) by expressing tension through cinematic lighting, posture, eyes, and atmosphere. Keep `no subtitles` if present."
        )

    user_blocks: List[str] = [f"REWRITE MODE GOAL:\n{mode_info['goal']}"]

    if (custom_instruction or "").strip():
        user_blocks.append(
            f"USER'S SPECIFIC EDIT REQUEST (HIGHEST PRIORITY FOR REQUESTED DETAIL, KEEP EVERYTHING ELSE LOCKED):\n{custom_instruction.strip()}"
        )

    if (task_error or "").strip():
        user_blocks.append(
            f"PREVIOUS MUSE ERROR / REJECTION ON THIS SCENE (FIX THE CAUSE OF THIS ERROR):\n{task_error.strip()[:350]}"
        )

    if (film_rules or "").strip():
        user_blocks.append(f"PROJECT CONTINUITY RULES:\n{film_rules.strip()}")

    if char_bank_ctx:
        user_blocks.append(char_bank_ctx)

    if anchors["attachment_header"]:
        user_blocks.append(
            "LOCKED ATTACHMENT HEADER (ALREADY HANDLED BY SYSTEM — DO NOT REPEAT THIS HEADER IN YOUR OUTPUT, BUT KEEP CHARACTER NAMES CONSISTENT WITH IT):\n"
            + anchors["attachment_header"]
        )

    if anchors["inline_char_defs"]:
        user_blocks.append(
            "INLINE CHARACTER DEFINITIONS TO KEEP 100% CONSISTENT:\n- " + "\n- ".join(anchors["inline_char_defs"])
        )

    if effective_lock_dlg and anchors["dialogues"]:
        user_blocks.append(
            "EXACT QUOTED DIALOGUE LINES THAT MUST APPEAR VERBATIM IN YOUR OUTPUT:\n- " + "\n- ".join(anchors["dialogues"])
        )

    if prev_scenes:
        p_txt = "\n".join(
            f"- Scene {s.get('scene_no') or s.get('seq')}: {_ATTACHMENT_HEADER_RE.sub('', str(s.get('prompt') or '')).strip()[:360]}"
            for s in prev_scenes
        )
        user_blocks.append(f"PRECEDING SCENE(S) IN THE SAME FILM BATCH (FOR SEAMLESS CONTINUITY):\n{p_txt}")

    if next_scenes:
        n_txt = "\n".join(
            f"- Scene {s.get('scene_no') or s.get('seq')}: {_ATTACHMENT_HEADER_RE.sub('', str(s.get('prompt') or '')).strip()[:360]}"
            for s in next_scenes
        )
        user_blocks.append(f"FOLLOWING SCENE(S) IN THE SAME FILM BATCH (ENSURE SMOOTH HANDOFF):\n{n_txt}")

    spec_hints: List[str] = []
    if anchors["ratio"] or ratio:
        spec_hints.append(f"Aspect Ratio: {anchors['ratio'] or ratio}")
    if anchors["duration_sec"] or duration:
        spec_hints.append(f"Duration: {anchors['duration_sec'] or duration} seconds")
    if spec_hints:
        user_blocks.append("TECHNICAL SPECS TO MAINTAIN: " + " | ".join(spec_hints))

    user_blocks.append(f"TARGET SCENE PROMPT BODY TO REWRITE:\n{core_body}")

    raw_ai = _call_ai_text("\n".join(sys_lines), "\n\n".join(user_blocks), json_mode=False)
    final_prompt, guard_notes = postprocess_and_enforce_locks(
        original_prompt=orig,
        rewritten_body=raw_ai,
        anchors=anchors,
        lock_dialogue=effective_lock_dlg,
        expected_ratio=ratio,
    )

    return {
        "original_prompt": orig,
        "rewritten_prompt": final_prompt,
        "changed": final_prompt.strip() != orig.strip(),
        "mode": mode_key,
        "mode_label": mode_info["label"],
        "guard_notes": guard_notes,
    }


def _parse_json_rewritten_list(raw_text: str, expected_len: int) -> Optional[List[str]]:
    txt = (raw_text or "").strip()
    txt = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", txt)
    txt = re.sub(r"\s*```$", "", txt).strip()

    parsed = None
    try:
        parsed = json.loads(txt)
    except Exception:
        m_obj = re.search(r"\{.*\}", txt, re.DOTALL)
        if m_obj:
            try:
                parsed = json.loads(m_obj.group(0))
            except Exception:
                parsed = None
        if parsed is None:
            m_arr = re.search(r"\[.*\]", txt, re.DOTALL)
            if m_arr:
                try:
                    parsed = json.loads(m_arr.group(0))
                except Exception:
                    parsed = None

    items: Optional[List[Any]] = None
    if isinstance(parsed, dict):
        for k in ("scenes", "prompts", "rewritten", "items", "results"):
            if isinstance(parsed.get(k), list):
                items = parsed[k]
                break
    elif isinstance(parsed, list):
        items = parsed

    if not items or len(items) != expected_len:
        return None

    out: List[str] = []
    for it in items:
        if isinstance(it, str):
            out.append(it)
        elif isinstance(it, dict):
            val = it.get("rewritten_prompt") or it.get("prompt") or it.get("text") or ""
            out.append(str(val))
        else:
            return None
    return out


def rewrite_prompt_list_consistent(
    prompts: List[str],
    mode: str = "cinematic_sync",
    custom_instruction: str = "",
    lock_dialogue: bool = True,
    kind: str = "video",
    ratio: str = "",
    errors_per_item: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Sửa & đồng bộ hóa hàng loạt nhiều dòng Prompt (trong khung Composer hoặc nhiều Task đã chọn):
      - Tự trích xuất Hồ sơ Nhân vật & Bối cảnh chung xuyên suốt cả danh sách (Global Continuity Bible)
      - Xử lý theo cụm tối đa 8 cảnh/lượt JSON (nhanh gấp 6 lần gọi lẻ, đồng bộ tuyệt đối trang phục/bối cảnh giữa các cảnh)
      - Nếu bất kỳ cụm nào lệch số dòng -> tự động fallback sửa từng cảnh an toàn 100%, không bao giờ lệch thứ tự cảnh!
    """
    clean_inputs = [str(p or "").strip() for p in prompts]
    non_empty_indices = [i for i, p in enumerate(clean_inputs) if p]
    if not non_empty_indices:
        raise ValueError("Danh sách Prompt đang trống.")

    if len(non_empty_indices) == 1:
        idx0 = non_empty_indices[0]
        err0 = errors_per_item[idx0] if errors_per_item and idx0 < len(errors_per_item) else ""
        single_res = rewrite_single_prompt_consistent(
            prompt_text=clean_inputs[idx0],
            mode=mode,
            custom_instruction=custom_instruction,
            lock_dialogue=lock_dialogue,
            task_error=err0,
            kind=kind,
            ratio=ratio,
        )
        out_list = list(clean_inputs)
        out_list[idx0] = single_res["rewritten_prompt"]
        return {
            "prompts": out_list,
            "total": 1,
            "changed_count": 1 if single_res["changed"] else 0,
            "mode": single_res["mode"],
            "mode_label": single_res["mode_label"],
        }

    mode_key = mode if mode in REWRITE_MODES else "cinematic_sync"
    mode_info = REWRITE_MODES[mode_key]
    effective_lock_dlg = bool(lock_dialogue) and not _user_wants_dialogue_change(custom_instruction)

    active_prompts = [clean_inputs[i] for i in non_empty_indices]
    anchors_list = [extract_prompt_anchors(p) for p in active_prompts]
    char_bank_ctx = _build_character_bank_context(active_prompts)

    # Thu thập toàn bộ định nghĩa nhân vật nội tuyến có trong bộ prompt để làm chuẩn chung cho mọi cảnh
    shared_char_defs: List[str] = []
    seen_defs = set()
    for anc in anchors_list:
        for d in anc["inline_char_defs"]:
            norm_d = d.lower()
            if norm_d not in seen_defs:
                seen_defs.add(norm_d)
                shared_char_defs.append(d)
                if len(shared_char_defs) >= 10:
                    break

    rewritten_active: List[str] = []
    chunk_size = 8
    prev_rewritten_tail = ""

    for start in range(0, len(active_prompts), chunk_size):
        chunk_orig = active_prompts[start : start + chunk_size]
        chunk_anc = anchors_list[start : start + chunk_size]
        chunk_errs = []
        if errors_per_item:
            for offset in range(len(chunk_orig)):
                orig_idx = non_empty_indices[start + offset]
                chunk_errs.append(errors_per_item[orig_idx] if orig_idx < len(errors_per_item) else "")
        else:
            chunk_errs = [""] * len(chunk_orig)

        sys_prompt = "\n".join([
            "You are K94 Master Continuity Editor for multi-scene AI video/image production on Meta Muse AI.",
            "Rewrite each scene prompt in the provided list so ALL scenes share 100% consistent character appearances, wardrobes, setting details, visual style, and smooth narrative flow, while strictly preserving each scene's exact story content.",
            "",
            "CRITICAL RULES:",
            f"1. GOAL: {mode_info['goal']}",
            "2. EXACT SCENE COUNT & ORDER: You MUST return a JSON object `{\"scenes\": [\"...\", ...]}` with the EXACT same number of strings in the exact same order.",
            "3. UNIFIED CHARACTER & OUTFIT CONSISTENCY: Keep character names, ages, faces, hairstyles, and clothes 100% identical across scenes (unless a scene explicitly states a flashback/time-jump outfit).",
            f"4. DIALOGUE LOCK: {'Preserve ALL quoted spoken dialogue (`\"...\"`) 100% verbatim in its original language.' if effective_lock_dlg else 'Follow user instructions for dialogue while keeping character voices consistent.'}",
            "5. DO NOT output `CHARACTER REFERENCES: Attachment #...` prefixes — the system re-attaches each scene's exact attachment lock automatically.",
            "6. Each scene string must be a single clean line (no line breaks inside a scene prompt).",
        ])

        u_parts: List[str] = []
        if (custom_instruction or "").strip():
            u_parts.append(f"USER SPECIFIC INSTRUCTION FOR ALL SCENES:\n{custom_instruction.strip()}")
        if char_bank_ctx:
            u_parts.append(char_bank_ctx)
        if shared_char_defs:
            u_parts.append("ESTABLISHED CHARACTER DEFINITIONS ACROSS THIS FILM:\n- " + "\n- ".join(shared_char_defs[:8]))
        if prev_rewritten_tail:
            u_parts.append(f"IMMEDIATELY PRECEDING SCENE (SCENE {start}):\n{prev_rewritten_tail[:400]}")

        scene_payload = []
        for idx_in_chunk, (anc, err_txt) in enumerate(zip(chunk_anc, chunk_errs)):
            item_obj: Dict[str, Any] = {
                "scene_index": start + idx_in_chunk + 1,
                "prompt_body": anc["core_body"] or anc["raw"],
            }
            if effective_lock_dlg and anc["dialogues"]:
                item_obj["locked_verbatim_dialogue"] = anc["dialogues"]
            if err_txt:
                item_obj["previous_error_to_fix"] = err_txt[:220]
            scene_payload.append(item_obj)

        u_parts.append(
            f"REWRITE THESE {len(chunk_orig)} SCENE(S) AND RETURN JSON `{{\"scenes\": [ ... {len(chunk_orig)} strings ... ]}}`:\n"
            + json.dumps(scene_payload, ensure_ascii=False, indent=2)
        )

        parsed_chunk: Optional[List[str]] = None
        try:
            raw_json = _call_ai_text(sys_prompt, "\n\n".join(u_parts), json_mode=True)
            parsed_chunk = _parse_json_rewritten_list(raw_json, len(chunk_orig))
        except Exception:
            parsed_chunk = None

        if parsed_chunk is not None:
            for orig_p, anc, cand_body in zip(chunk_orig, chunk_anc, parsed_chunk):
                final_p, _ = postprocess_and_enforce_locks(
                    original_prompt=orig_p,
                    rewritten_body=cand_body,
                    anchors=anc,
                    lock_dialogue=effective_lock_dlg,
                    expected_ratio=ratio,
                )
                rewritten_active.append(final_p)
                prev_rewritten_tail = anc["core_body"] or final_p
        else:
            # Fallback từng cảnh đảm bảo không bao giờ lỗi cả lô
            for idx_in_chunk, (orig_p, err_txt) in enumerate(zip(chunk_orig, chunk_errs)):
                prev_ctx = [{"scene_no": start + idx_in_chunk, "prompt": rewritten_active[-1]}] if rewritten_active else []
                next_ctx = (
                    [{"scene_no": start + idx_in_chunk + 2, "prompt": chunk_orig[idx_in_chunk + 1]}]
                    if idx_in_chunk + 1 < len(chunk_orig)
                    else []
                )
                s_res = rewrite_single_prompt_consistent(
                    prompt_text=orig_p,
                    mode=mode_key,
                    custom_instruction=custom_instruction,
                    lock_dialogue=lock_dialogue,
                    prev_scenes=prev_ctx,
                    next_scenes=next_ctx,
                    task_error=err_txt,
                    kind=kind,
                    ratio=ratio,
                )
                rewritten_active.append(s_res["rewritten_prompt"])
                prev_rewritten_tail = s_res["rewritten_prompt"]

    final_all = list(clean_inputs)
    changed_cnt = 0
    for orig_idx, new_val in zip(non_empty_indices, rewritten_active):
        if new_val.strip() != final_all[orig_idx].strip():
            changed_cnt += 1
        final_all[orig_idx] = new_val

    return {
        "prompts": final_all,
        "total": len(non_empty_indices),
        "changed_count": changed_cnt,
        "mode": mode_key,
        "mode_label": mode_info["label"],
    }


def apply_rewritten_prompt_to_task(
    database_mod: Any,
    muse_worker_mod: Any,
    task_id: str,
    new_prompt: str,
    rerun_now: bool = False,
) -> Dict[str, Any]:
    """
    Cập nhật Prompt đã sửa vào thẳng SQLite của Task (hỗ trợ MỌI trạng thái task kể cả đang treo / lỗi / hoàn tất),
    tự động đồng bộ ảnh nhân vật từ Kho nếu có tên nhân vật mới, và tùy chọn kích hoạt chạy lại ngay lập tức!
    """
    clean_p = (new_prompt or "").strip()
    if not clean_p:
        raise ValueError("Nội dung Prompt không được để trống.")

    now_iso = database_mod.now_iso()
    updated_task: Optional[Dict[str, Any]] = None
    is_film_batch = False

    with database_mod._db_lock:
        conn = database_mod.get_conn()
        conn.row_factory = lambda cursor, row: {col[0]: row[idx] for idx, col in enumerate(cursor.description)}
        try:
            t_row = conn.execute("SELECT * FROM tasks WHERE id = ?", (str(task_id),)).fetchone()
            if not t_row:
                raise KeyError(f"Không tìm thấy Task ID: {task_id}")

            b_id = t_row.get("batch_id") or ""
            b_row = conn.execute("SELECT * FROM batches WHERE id = ?", (b_id,)).fetchone() if b_id else None
            kind = str((b_row or {}).get("kind") or "video").lower()

            fp_row = (
                conn.execute("SELECT project_id FROM film_batch_projects WHERE batch_id = ? LIMIT 1", (b_id,)).fetchone()
                if b_id
                else None
            )
            is_film_batch = bool(fp_row and fp_row.get("project_id"))

            try:
                cur_refs = json.loads(t_row.get("refs_json") or "[]")
                if not isinstance(cur_refs, list):
                    cur_refs = []
            except Exception:
                cur_refs = []

            # Đồng bộ thông minh với Kho Nhân Vật nếu bật Auto Matcher (giữ nguyên toàn bộ refs sẵn có)
            auto_cfg = get_auto_match_config()
            if auto_cfg.get("enabled", True):
                resolved = resolve_scene_prompt_and_refs(
                    prompt_text=clean_p,
                    existing_refs=cur_refs,
                    kind=kind,
                    carry_over_pronouns=False,
                    inject_mapping_prompt=auto_cfg.get("inject_mapping_prompt", True),
                    refs_dir=database_mod.REFS_DIR,
                )
                clean_p = resolved["prompt"]
                cur_refs = resolved["refs"]

            refs_json_str = json.dumps(cur_refs, ensure_ascii=False)

            if rerun_now:
                # Nếu không phải Single Chat nối trong 1 thread cố định -> xóa thread_url cũ để mở phòng chat Muse sạch mới
                keep_thread = t_row.get("thread_url") if is_film_batch else None
                conn.execute(
                    """
                    UPDATE tasks
                    SET prompt = ?,
                        refs_json = ?,
                        sent_prompt = NULL,
                        effective_refs_json = NULL,
                        effective_ref_plan_json = NULL,
                        status = 'queued',
                        phase = 'queued',
                        phase_at = ?,
                        error = '',
                        account_id = NULL,
                        thread_url = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (clean_p, refs_json_str, now_iso, keep_thread, now_iso, str(task_id)),
                )
                # Reset các phân đoạn phụ (nếu là video ghép nhiều segment >10s) để render mới đồng bộ
                conn.execute("DELETE FROM task_segments WHERE task_id = ?", (str(task_id),))
            else:
                cur_status = str(t_row.get("status") or "")
                if cur_status in ("queued", "failed", "needs_review", "cancelled"):
                    conn.execute(
                        """
                        UPDATE tasks
                        SET prompt = ?, refs_json = ?, sent_prompt = NULL, updated_at = ?
                        WHERE id = ?
                        """,
                        (clean_p, refs_json_str, now_iso, str(task_id)),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE tasks
                        SET prompt = ?, refs_json = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (clean_p, refs_json_str, now_iso, str(task_id)),
                    )

            conn.commit()
            updated_task = conn.execute("SELECT * FROM tasks WHERE id = ?", (str(task_id),)).fetchone()
        finally:
            conn.close()

    seq_label = updated_task.get("seq") if updated_task else task_id
    if rerun_now:
        database_mod.log_event(
            f"[AI Prompt Doctor] ✨ Đã cập nhật Prompt đồng nhất & xếp hàng chạy lại ngay cho Task #{seq_label}!",
            "info",
            str(task_id),
        )
        qm = getattr(muse_worker_mod, "queue_manager", None)
        if qm is not None:
            qm.retry_only = False
            if not qm.running:
                try:
                    if is_film_batch and updated_task and updated_task.get("batch_id"):
                        qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
                    else:
                        qm.start({"scope": "all", "retry_only": False, "batch_ids": [], "project_id": None})
                except Exception:
                    pass
            else:
                qm.scope = "all"
                qm._target_batch_ids = None
                qm._target_project_id = None
    else:
        database_mod.log_event(
            f"[AI Prompt Doctor] 💾 Đã lưu Prompt đã sửa (đảm bảo đồng nhất) cho Task #{seq_label}.",
            "info",
            str(task_id),
        )

    return {
        "ok": True,
        "task_id": str(task_id),
        "seq": seq_label,
        "prompt": clean_p,
        "rerun_started": bool(rerun_now),
        "status": updated_task.get("status") if updated_task else "queued",
    }


def register_prompt_rewriter_routes(app: Any) -> None:
    from fastapi import HTTPException, Request
    from backend import database, muse_worker
    import asyncio

    @app.get("/api/hhd/prompt-rewriter/modes")
    async def api_get_prompt_rewriter_modes():
        return {
            "ok": True,
            "modes": [
                {"id": k, "label": v["label"], "goal": v["goal"]}
                for k, v in REWRITE_MODES.items()
            ],
        }

    @app.post("/api/hhd/prompt-rewriter/task-context")
    async def api_get_task_rewriter_context(req: Request):
        body = await req.json()
        task_id = str(body.get("task_id") or "").strip()
        seq = int(body.get("seq") or 0)
        ctx = load_task_continuity_context(database, task_id=task_id, seq=seq)
        t = ctx.get("task")
        if not t:
            return {"ok": False, "found": False}
        b = ctx.get("batch") or {}
        return {
            "ok": True,
            "found": True,
            "task": {
                "id": t.get("id"),
                "seq": t.get("seq"),
                "scene_no": t.get("scene_no"),
                "batch_id": t.get("batch_id"),
                "status": t.get("status"),
                "error": t.get("error") or "",
                "prompt": t.get("prompt") or "",
                "kind": b.get("kind") or "video",
                "ratio": b.get("ratio") or "9:16",
                "duration": b.get("duration") or 10,
            },
            "prev_count": len(ctx.get("prev_scenes") or []),
            "next_count": len(ctx.get("next_scenes") or []),
            "prev_scenes": [
                {"seq": s.get("seq"), "scene_no": s.get("scene_no"), "prompt": str(s.get("prompt") or "")[:240]}
                for s in (ctx.get("prev_scenes") or [])
            ],
            "next_scenes": [
                {"seq": s.get("seq"), "scene_no": s.get("scene_no"), "prompt": str(s.get("prompt") or "")[:240]}
                for s in (ctx.get("next_scenes") or [])
            ],
            "is_film_project": bool(ctx.get("is_film_project")),
        }

    @app.post("/api/hhd/prompt-rewriter/rewrite-single")
    async def api_rewrite_single_prompt(req: Request):
        body = await req.json()
        prompt_text = str(body.get("prompt") or "").strip()
        task_id = str(body.get("task_id") or "").strip()
        seq = int(body.get("seq") or 0)
        mode = str(body.get("mode") or "policy_safe").strip()
        custom_instruction = str(body.get("custom_instruction") or "").strip()
        lock_dialogue = bool(body.get("lock_dialogue", True))
        use_neighbors = bool(body.get("use_neighbors", True))

        prev_scenes: List[Dict[str, Any]] = []
        next_scenes: List[Dict[str, Any]] = []
        task_error = str(body.get("task_error") or "").strip()
        film_rules = ""
        kind = str(body.get("kind") or "video").lower()
        ratio = str(body.get("ratio") or "").strip()
        duration = int(body.get("duration") or 0)

        if task_id or seq > 0:
            ctx = load_task_continuity_context(database, task_id=task_id, seq=seq)
            t = ctx.get("task")
            b = ctx.get("batch") or {}
            if t:
                if not prompt_text:
                    prompt_text = str(t.get("prompt") or "").strip()
                if not task_error:
                    task_error = str(t.get("error") or "").strip()
                if not ratio:
                    ratio = str(b.get("ratio") or "").strip()
                if not duration:
                    duration = int(b.get("duration") or 0)
                kind = str(b.get("kind") or kind).lower()
                film_rules = str(ctx.get("film_rules") or "")
                if use_neighbors:
                    prev_scenes = ctx.get("prev_scenes") or []
                    next_scenes = ctx.get("next_scenes") or []

        if not prompt_text:
            raise HTTPException(status_code=400, detail="Vui lòng nhập nội dung Prompt cần sửa.")

        try:
            res = await asyncio.to_thread(
                rewrite_single_prompt_consistent,
                prompt_text=prompt_text,
                mode=mode,
                custom_instruction=custom_instruction,
                lock_dialogue=lock_dialogue,
                prev_scenes=prev_scenes,
                next_scenes=next_scenes,
                task_error=task_error,
                film_rules=film_rules,
                kind=kind,
                ratio=ratio,
                duration=duration,
            )
            res["ok"] = True
            res["used_neighbors"] = len(prev_scenes) + len(next_scenes)
            return res
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Lỗi gọi AI sửa Prompt: {e}")

    @app.post("/api/hhd/prompt-rewriter/rewrite-batch")
    async def api_rewrite_batch_prompts(req: Request):
        body = await req.json()
        prompts = body.get("prompts")
        if not isinstance(prompts, list) or not prompts:
            raise HTTPException(status_code=400, detail="Danh sách Prompt trống.")
        if len(prompts) > 120:
            raise HTTPException(status_code=400, detail="Tối đa 120 cảnh mỗi lượt AI đồng bộ hàng loạt.")

        mode = str(body.get("mode") or "cinematic_sync").strip()
        custom_instruction = str(body.get("custom_instruction") or "").strip()
        lock_dialogue = bool(body.get("lock_dialogue", True))
        kind = str(body.get("kind") or "video").lower()
        ratio = str(body.get("ratio") or "").strip()

        try:
            res = await asyncio.to_thread(
                rewrite_prompt_list_consistent,
                prompts=[str(x or "") for x in prompts],
                mode=mode,
                custom_instruction=custom_instruction,
                lock_dialogue=lock_dialogue,
                kind=kind,
                ratio=ratio,
            )
            res["ok"] = True
            return res
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Lỗi AI đồng bộ loạt Prompt: {e}")

    @app.post("/api/hhd/prompt-rewriter/apply-task")
    async def api_apply_rewritten_task(req: Request):
        body = await req.json()
        task_id = str(body.get("task_id") or "").strip()
        seq = int(body.get("seq") or 0)
        new_prompt = str(body.get("prompt") or "").strip()
        rerun_now = bool(body.get("rerun_now", False))

        if not task_id and seq > 0:
            ctx = load_task_continuity_context(database, seq=seq)
            if ctx.get("task"):
                task_id = str(ctx["task"]["id"])

        if not task_id:
            raise HTTPException(status_code=400, detail="Không xác định được ID của Task cần lưu.")
        if not new_prompt:
            raise HTTPException(status_code=400, detail="Prompt mới không được để trống.")

        try:
            return apply_rewritten_prompt_to_task(
                database_mod=database,
                muse_worker_mod=muse_worker,
                task_id=task_id,
                new_prompt=new_prompt,
                rerun_now=rerun_now,
            )
        except KeyError as ke:
            raise HTTPException(status_code=404, detail=str(ke))
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Không lưu được Task: {e}")

    @app.post("/api/hhd/prompt-rewriter/rewrite-and-apply-tasks")
    async def api_rewrite_and_apply_multiple_tasks(req: Request):
        """Dùng cho Hàng đợi: Tự động dùng AI sửa lại đồng loạt các Task đã tích chọn (hoặc các Task lỗi) & tùy chọn chạy lại ngay!"""
        body = await req.json()
        task_ids = body.get("task_ids")
        if not isinstance(task_ids, list) or not task_ids:
            raise HTTPException(status_code=400, detail="Chưa chọn Task nào trong hàng đợi.")
        if len(task_ids) > 60:
            raise HTTPException(status_code=400, detail="Vui lòng chọn tối đa 60 Task mỗi lần AI sửa hàng loạt.")

        mode = str(body.get("mode") or "policy_safe").strip()
        custom_instruction = str(body.get("custom_instruction") or "").strip()
        lock_dialogue = bool(body.get("lock_dialogue", True))
        rerun_now = bool(body.get("rerun_now", True))

        # Đọc các task theo đúng thứ tự seq để giữ mạch liền kề
        loaded_rows: List[Dict[str, Any]] = []
        kind = "video"
        ratio = "9:16"
        with database._db_lock:
            conn = database.get_conn()
            conn.row_factory = lambda cursor, row: {col[0]: row[idx] for idx, col in enumerate(cursor.description)}
            try:
                placeholders = ",".join("?" for _ in task_ids)
                loaded_rows = conn.execute(
                    f"SELECT * FROM tasks WHERE id IN ({placeholders}) ORDER BY seq ASC",
                    tuple(str(x) for x in task_ids),
                ).fetchall()
                if loaded_rows and loaded_rows[0].get("batch_id"):
                    b_row = conn.execute("SELECT kind, ratio FROM batches WHERE id = ?", (loaded_rows[0]["batch_id"],)).fetchone()
                    if b_row:
                        kind = str(b_row.get("kind") or "video").lower()
                        ratio = str(b_row.get("ratio") or "9:16")
            finally:
                conn.close()

        if not loaded_rows:
            raise HTTPException(status_code=404, detail="Không tìm thấy các Task đã chọn.")

        try:
            # Nếu chỉ có 1-3 task rời rạc: gọi rewrite_single_prompt_consistent cho từng task kèm đủ ngữ cảnh 2 cảnh trước/sau trong DB!
            updated_items: List[Dict[str, Any]] = []
            if len(loaded_rows) <= 3:
                for r in loaded_rows:
                    tid = str(r["id"])
                    ctx = load_task_continuity_context(database, task_id=tid)
                    s_res = await asyncio.to_thread(
                        rewrite_single_prompt_consistent,
                        prompt_text=str(r.get("prompt") or ""),
                        mode=mode,
                        custom_instruction=custom_instruction,
                        lock_dialogue=lock_dialogue,
                        prev_scenes=ctx.get("prev_scenes") or [],
                        next_scenes=ctx.get("next_scenes") or [],
                        task_error=str(r.get("error") or ""),
                        film_rules=str(ctx.get("film_rules") or ""),
                        kind=kind,
                        ratio=ratio,
                    )
                    ap = apply_rewritten_prompt_to_task(
                        database_mod=database,
                        muse_worker_mod=muse_worker,
                        task_id=tid,
                        new_prompt=s_res["rewritten_prompt"],
                        rerun_now=rerun_now,
                    )
                    updated_items.append({"task_id": tid, "seq": r.get("seq"), "prompt": ap["prompt"]})
            else:
                batch_res = await asyncio.to_thread(
                    rewrite_prompt_list_consistent,
                    prompts=[str(r.get("prompt") or "") for r in loaded_rows],
                    mode=mode,
                    custom_instruction=custom_instruction,
                    lock_dialogue=lock_dialogue,
                    kind=kind,
                    ratio=ratio,
                    errors_per_item=[str(r.get("error") or "") for r in loaded_rows],
                )
                for r, new_p in zip(loaded_rows, batch_res["prompts"]):
                    tid = str(r["id"])
                    ap = apply_rewritten_prompt_to_task(
                        database_mod=database,
                        muse_worker_mod=muse_worker,
                        task_id=tid,
                        new_prompt=new_p,
                        rerun_now=rerun_now,
                    )
                    updated_items.append({"task_id": tid, "seq": r.get("seq"), "prompt": ap["prompt"]})

            return {
                "ok": True,
                "updated_count": len(updated_items),
                "rerun_started": rerun_now,
                "items": updated_items,
            }
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Lỗi AI sửa hàng loạt Task: {e}")
