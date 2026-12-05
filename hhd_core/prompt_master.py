"""
Prompt Master 3-Layer Engine & Conflict Linter for Meta Muse (hhd_voice_slide.py).

Layers:
  1. Sensitive-term softener: converts Reddit/drama trigger words into safe cinematic visuals.
  2. Prompt Master condenser: deduplicates boilerplate and keeps prompts concise & clear.
  3. Conflict Linter: detects & resolves contradictory rules (e.g. "mouth closed" vs "laugh/talk",
     "no text" vs "phone text message") before sending to Muse.
"""
from __future__ import annotations

import re
from typing import Dict, List, Tuple

_SENSITIVE_REPLACEMENTS: List[Tuple[str, str]] = [
    (r"\b(blood|bloody|bleeding)\b", "dramatic red-lit tension"),
    (r"\b(kill|killed|killing|murder|murdered|suicide|suicidal)\b", "solemn dramatic confrontation"),
    (r"\b(dead body|corpse)\b", "empty silent room"),
    (r"\b(gun|pistol|rifle|knife|blade|weapon|stab|stabbed|shoot|shot)\b", "tense standoff"),
    (r"\b(punch|punched|slap|slapped|beat up|assault|abuse|abused)\b", "heated argument and shock"),
    (r"\b(naked|nude|nudity)\b", "dimly lit silhouette"),
    (r"\b(fuck|fucking|shit|bitch|asshole|bastard|whore|slut)\b", "heated frustration"),
    (r"\b(overdose|cocaine|heroin|meth)\b", "exhausted late-night collapse"),
    (r"\bexplosive\b", "vibrant high-energy"),
    (r"\bexplosion(?:s)?\b", "radiant light burst"),
]

_ORAL_ACTION_RE = re.compile(
    r"\b(laugh|laughing|laughs|smile|smiling|smiles|grin|talk|talking|talks|speak|speaking|speaks|"
    r"whisper|whispering|whispers|yell|yelling|yells|scream|screaming|screams|shout|shouting|shouts|"
    r"cry|crying|cries|sob|sobbing|sobs|sing|singing|sings|gasp|gasping|sigh|sighing|argue|arguing)\b",
    re.IGNORECASE,
)

_PROP_TEXT_RE = re.compile(
    r"\b(phone|smartphone|text message|sms|chat|screen|letter|note|paper|document|receipt|book|sign|newspaper)\b",
    re.IGNORECASE,
)


def soften_sensitive_terms(text: str) -> str:
    s = str(text or "")
    for pat, repl in _SENSITIVE_REPLACEMENTS:
        s = re.sub(pat, repl, s, flags=re.IGNORECASE)
    return s


def lint_and_fix_prompt_conflicts(prompt: str, singer_muse_mode: bool = False) -> Tuple[str, List[str]]:
    """
    Scan a Muse prompt for internal rule conflicts and resolve them automatically.
    Returns (cleaned_prompt, list_of_fixes_applied).
    """
    s = str(prompt or "").strip()
    if not s:
        return "", []

    fixes: List[str] = []

    # 1. Resolve mouth-closed vs expressive facial/oral actions
    if _ORAL_ACTION_RE.search(s):
        before = s
        s = re.sub(
            r"(?:keeping\s+(?:her|his|their)?\s*mouths?\s+closed|mouths?\s+closed|non-speaking|"
            r"NO\s+(?:random\s+)?lip-sync\s+talking\s+movements|NO\s+singing\s+mouth\s+movement)",
            "natural expressive facial emotion",
            s,
            flags=re.IGNORECASE,
        )
        if s != before:
            fixes.append("resolved_mouth_conflict")

    # 2. Resolve rigid "no text" vs props like phone/text message/letter
    if _PROP_TEXT_RE.search(s):
        before = s
        s = re.sub(r"\bno\s+text(?:\s+overlays)?\b", "no burnt-in subtitles", s, flags=re.IGNORECASE)
        s = re.sub(r"\bZero\s+burnt-in\s+text\b", "Zero burnt-in subtitles", s, flags=re.IGNORECASE)
        if s != before:
            fixes.append("resolved_prop_text_conflict")

    # 3. Soften sensitive Reddit/drama terms
    softened = soften_sensitive_terms(s)
    if softened != s:
        s = softened
        fixes.append("softened_sensitive_terms")

    # 4. Deduplicate repeated adjacent clauses and collapse whitespace
    s = re.sub(r"\s{2,}", " ", s).strip()
    if len(s) > 1550 and not singer_muse_mode:
        # Keep the opening framing + character lock + action/timing, trim trailing verbose Avoid lists
        s = re.sub(r"\s*Avoid:[^.]{60,}\.?", "", s, flags=re.IGNORECASE).strip()
        fixes.append("trimmed_excess_boilerplate")

    return s, fixes


def build_master_prompt_summary(
    raw_prompt: str,
    subtitle: str = "",
    ratio: str = "9:16",
    clip_dur: int = 10,
    singer_muse_mode: bool = False,
) -> Dict[str, str]:
    cleaned, fixes = lint_and_fix_prompt_conflicts(raw_prompt, singer_muse_mode=singer_muse_mode)
    return {
        "prompt": cleaned,
        "fixes": ", ".join(fixes),
        "ratio": ratio,
        "clip_dur": str(clip_dur),
    }
