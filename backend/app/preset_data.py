"""Built-in preset voice definitions.

All preset reference clips are generated specifically for this project with an
open-source TTS engine and are bundled under app/assets/presets. No celebrity,
broadcaster, film character, or other real person's voice is used.
"""
from __future__ import annotations

PRESET_VOICES = [
    {
        "slug": "warm_female",
        "asset": "preset_warm_female.wav",
        "name": "温和女声",
        "description": "温暖柔和的中文女声，语调平稳亲切，适合叙事、情感对白与生活类内容。",
        "scenario": "故事旁白 · 情感对白 · 生活分享",
        "reference_text": "你好，欢迎来到声音工作台。今天天气很舒服，我们慢慢把故事讲完。",
    },
    {
        "slug": "clear_male",
        "asset": "preset_clear_male.wav",
        "name": "清晰男声",
        "description": "吐字清晰的青年男声，节奏明快，适合知识讲解、产品介绍与理性角色。",
        "scenario": "知识讲解 · 产品介绍 · 理性对白",
        "reference_text": "欢迎收听本期内容。接下来，我们会用几分钟时间，把这件事讲清楚。",
    },
    {
        "slug": "young_female",
        "asset": "preset_young_female.wav",
        "name": "年轻女声",
        "description": "明亮活泼的年轻女声，语气轻盈自然，适合短视频、轻松对白与青春题材。",
        "scenario": "短视频 · 轻松对白 · 青春故事",
        "reference_text": "嗨，今天过得怎么样？我发现了一家特别有趣的小店，改天一起去看一看吧。",
    },
    {
        "slug": "steady_male",
        "asset": "preset_steady_male.wav",
        "name": "沉稳男声",
        "description": "低沉稳重的成熟男声，气息厚实，适合纪录片旁白、商业旁白与权威角色。",
        "scenario": "纪录片旁白 · 商业旁白 · 权威角色",
        "reference_text": "夜色渐深，城市慢慢安静下来。每一段被认真记录的声音，都值得被听见。",
    },
]
