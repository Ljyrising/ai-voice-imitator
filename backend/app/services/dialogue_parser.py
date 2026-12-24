"""Dialogue text parser: splits lines and detects `角色：台词` patterns."""
from __future__ import annotations

import re
from dataclasses import dataclass

NARRATOR = "旁白"
_SPEAKER_RE = re.compile(r"^(?P<speaker>[^：:\n]{1,18}?)\s*[：:]\s*(?P<text>.+)$")
_BULLET_RE = re.compile(r"^\s*(?:[-*•·]\s+|\d+[.、)）]\s*)")
_INVALID_SPEAKER_RE = re.compile(r"[。！？!?，,；;、“”\"《》()（）\[\]【】]")
_ONLY_NUMBERS_RE = re.compile(r"^[\d\s.:：\-/]+$")


@dataclass(frozen=True)
class ParsedLine:
    speaker_name: str
    text: str


def clean_line(raw: str) -> str:
    line = raw.replace("\u3000", " ").replace("\ufeff", "").strip()
    line = _BULLET_RE.sub("", line).strip()
    return line


def _normalize_speaker(raw: str) -> str | None:
    speaker = raw.strip().strip("[]【】()（）").strip()
    if not speaker or len(speaker) > 16:
        return None
    if _INVALID_SPEAKER_RE.search(speaker):
        return None
    if _ONLY_NUMBERS_RE.match(speaker):
        return None
    if re.search(r"https?$", speaker, re.IGNORECASE):
        return None
    return speaker


def parse_dialogue(raw_text: str) -> list[ParsedLine]:
    """Parse pasted dialogue. Lines without a speaker prefix become narration."""
    entries: list[ParsedLine] = []
    if not raw_text:
        return entries

    for raw_line in raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = clean_line(raw_line)
        if not line:
            continue
        match = _SPEAKER_RE.match(line)
        if match:
            speaker = _normalize_speaker(match.group("speaker"))
            text = match.group("text").strip()
            if speaker and text:
                entries.append(ParsedLine(speaker_name=speaker, text=text))
                continue
        # No valid role prefix: the whole line is a narration segment.
        entries.append(ParsedLine(speaker_name=NARRATOR, text=line))
    return entries
