"""Dialogue parsing tests: role detection, narration fallback, bullet cleanup."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.dialogue_parser import ParsedLine, clean_line, parse_dialogue  # noqa: E402

SAMPLE = """小明：你今天去哪里了？
小红：我去图书馆看书了。
小明：那我们晚上一起吃饭吧。
小红：好呀，六点半在老地方见。
小明：不见不散，记得带上你借的那本书。"""


def test_parses_standard_role_lines():
    parsed = parse_dialogue(SAMPLE)
    assert len(parsed) == 5
    assert [p.speaker_name for p in parsed] == ["小明", "小红", "小明", "小红", "小明"]
    assert parsed[0].text == "你今天去哪里了？"
    assert parsed[3].text == "好呀，六点半在老地方见。"


def test_supports_ascii_colon_and_mixed_whitespace():
    parsed = parse_dialogue("  Alice: Hello there\nBob ： 你好呀 ")
    assert parsed == [ParsedLine("Alice", "Hello there"), ParsedLine("Bob", "你好呀")]


def test_lines_without_speaker_become_narration():
    parsed = parse_dialogue("夜色渐深，雨停了。\n旁白：故事从这里开始。\n\n   \n最后一句。")
    assert [p.speaker_name for p in parsed] == ["旁白", "旁白", "旁白"]
    assert parsed[0].text == "夜色渐深，雨停了。"
    assert parsed[1].text == "故事从这里开始。"
    assert parsed[2].text == "最后一句。"


def test_invalid_speaker_prefixes_fall_back_to_narration():
    # Punctuation, numeric-only or URL-like prefixes are not plausible character names.
    raw_lines = ["今天天气不错，适合出门：真的吗", "12:30 出发", "https://example.com"]
    parsed = parse_dialogue("\n".join(raw_lines))
    assert [p.speaker_name for p in parsed] == ["旁白", "旁白", "旁白"]
    assert [p.text for p in parsed] == raw_lines


def test_bracket_wrapped_role_name_and_too_long_prefix():
    parsed = parse_dialogue("【小明】：清晨的街道\n这是一个超过十六个字符的非常非常长的角色名称：台词")
    assert parsed[0] == ParsedLine("小明", "清晨的街道")
    # A prefix longer than a plausible role name is kept as narration text.
    assert parsed[1].speaker_name == "旁白"
    assert parsed[1].text.startswith("这是一个超过十六个字符")


def test_bullets_and_numbering_are_stripped():
    parsed = parse_dialogue("- 小明：第一句\n2. 小红：第二句\n• 旁白描述\n1、 张三：第三句")
    assert [p.speaker_name for p in parsed] == ["小明", "小红", "旁白", "张三"]
    assert [p.text for p in parsed] == ["第一句", "第二句", "旁白描述", "第三句"]


def test_empty_or_blank_input_returns_empty_list():
    assert parse_dialogue("") == []
    assert parse_dialogue("   \n\n\t") == []
    assert clean_line("\u3000 - 小明：你好 \ufeff") == "小明：你好"


def test_windows_line_endings_are_handled():
    parsed = parse_dialogue("小明：你好\r\n小红：再见\r尾巴")
    assert len(parsed) == 3
    assert parsed[1].text == "再见"
    assert parsed[2] == ParsedLine("旁白", "尾巴")
