"""Optional second opinion from an LLM (Claude).

Only used when ANTHROPIC_API_KEY is set. The rule engine always runs
first, so the app keeps working offline and stays explainable.
Privacy: only the transcript TEXT is sent, never audio, and nothing is stored.
"""
from __future__ import annotations

import json
import os

from detector import ui_texts

MODEL = os.getenv("OMA_SCHILD_MODEL", "claude-haiku-5-5")

PROMPT = """You protect elderly people from phone and messenger scams
(grandchild trick, fake police, shock calls, "new number" messages).
Read the transcript (any language) and answer ONLY with JSON:
{{"score": 0-100, "reasons": ["short plain-language reason", ...], "advice": "one calm sentence"}}
Write reasons and advice in {lang_name}, simple words, for an 80-year-old.
Do not invent facts. If it looks harmless, give a low score.

Transcript:
\"\"\"{text}\"\"\""""


def build_prompt(text: str, lang: str) -> str:
    # a long call: keep the END, that is what was just said
    return PROMPT.format(text=text[-4000:], lang_name=ui_texts(lang)["whisper"].capitalize())  # "russian" → "Russian"


def available() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY"))


def second_opinion(text: str, lang: str = "de") -> dict | None:
    if not available():
        return None
    try:
        import anthropic

        client = anthropic.Anthropic()
        msg = client.messages.create(
            model=MODEL,
            max_tokens=400,
            messages=[{"role": "user", "content": build_prompt(text, lang)}],
        )
        raw = msg.content[0].text.strip()
        raw = raw[raw.find("{"): raw.rfind("}") + 1]
        data = json.loads(raw)
        return {
            "score": max(0, min(100, int(data.get("score", 0)))),
            "reasons": [str(r) for r in data.get("reasons", [])][:5],
            "advice": str(data.get("advice", "")),
        }
    except Exception as exc:  # never break the app because of the LLM
        print(f"[llm] skipped: {exc}")
        return None
