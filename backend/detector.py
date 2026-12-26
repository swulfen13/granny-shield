"""Oma-Schild – explainable rule-based scam detector in several languages.

The rules live in ONE file, frontend/rules.json, which is used by this
Python server AND by the browser (frontend/detector.js), so both always
give the same result. Every hit is a *signal* with a weight and a
plain-language explanation, so the app can always say WHY it warns.
The patterns of ALL languages are always tried: a German message can reach
a grandma who uses the app in Russian. `lang` only picks the explanation.
llm.py can add a second opinion when an API key is set.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, asdict
from pathlib import Path

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
RULES_FILE = FRONTEND / "rules.json"
I18N_FILE = FRONTEND / "i18n.json"


def compile_pattern(pattern: str, letters: str) -> re.Pattern:
    r"""Python and JavaScript disagree about \b, \w, \d and \s in Cyrillic or Arabic text.

    So both engines replace them with the same explicit characters from rules.json.
    """
    # Arabic can be written with or without small vowel signs (فورا = فورًا): allow them after every letter
    pattern = re.sub(r"\[[^\]]*\]|[\u0621-\u064a](?![?*+{])",
                     lambda m: m[0] if m[0][0] == "[" else m[0] + r"[\u064b-\u0652]{0,2}", pattern)
    edge = f"(?:(?<![{letters}])(?=[{letters}])|(?<=[{letters}])(?![{letters}]))"
    for short, full in ((r"\b", edge), (r"\w", f"[{letters}]"), (r"\d", "[0-9]"), (r"\s", "[ \\t\\n]")):
        pattern = pattern.replace(short, full)
    return re.compile(pattern)


def load_rules(path: Path = RULES_FILE) -> dict:
    rules = json.loads(path.read_text(encoding="utf-8"))
    for sig in rules["signals"]:
        sig["_compiled"] = [compile_pattern(p, rules["letters"]) for ps in sig["patterns"].values() for p in ps]
        sig["requires"] = set(sig.get("requires", []))
    rules["combos"] = [(set(c["signals"]), c["bonus"]) for c in rules["combos"]]
    return rules


RULES = load_rules()
SIGNALS = RULES["signals"]
COMBOS = RULES["combos"]
ADVICE = RULES["advice"]
# a language counts only when every explanation exists, so a half-finished one can't break the app
LANGUAGES = [lang for lang in ADVICE if all(lang in sig["explain"] for sig in SIGNALS)]
NORMALIZE = str.maketrans(RULES["normalize"])
YELLOW = RULES["thresholds"]["yellow"]
RED = RULES["thresholds"]["red"]
I18N = json.loads(I18N_FILE.read_text(encoding="utf-8"))


@dataclass
class Hit:
    id: str
    weight: int
    match: str
    explanation: str


def pick_lang(lang: str) -> str:
    return lang if lang in LANGUAGES else "de"


def ui_texts(lang: str) -> dict:
    """The app's texts (frontend/i18n.json) in this language, German where one is missing."""
    return {**I18N["de"], **I18N.get(pick_lang(lang), {})}


def normalize(text: str) -> str:
    """Lower case and one spelling per letter. Always one character for one character,
    so a position found here is the same position in the original text."""
    return text.translate(NORMALIZE).lower()


def level_for(score: int) -> str:
    return "red" if score >= RED else "yellow" if score >= YELLOW else "green"


def analyze(text: str, lang: str = "de") -> dict:
    lang = pick_lang(lang)
    low = normalize(text)
    hits: list[Hit] = []
    for sig in SIGNALS:
        for rx in sig["_compiled"]:
            m = rx.search(low)
            if m:
                hits.append(Hit(sig["id"], sig["weight"], text[m.start():m.end()], sig["explain"][lang]))
                break
    ids = {h.id for h in hits}
    # signals that only matter in context (e.g. "abholen" is harmless without money)
    req = {sig["id"]: sig["requires"] for sig in SIGNALS}
    hits = [h for h in hits if not req[h.id] or req[h.id] & ids]
    ids = {h.id for h in hits}
    score = sum(h.weight for h in hits)
    for combo, bonus in COMBOS:
        if combo <= ids:
            score += bonus
    score = min(score, 100)
    level = level_for(score)
    return {
        "score": score,
        "level": level,
        "signals": [asdict(h) for h in hits],
        "advice": ADVICE[lang][level],
        "source": "rules",
    }


if __name__ == "__main__":
    import sys
    print(json.dumps(analyze(" ".join(sys.argv[1:]) or "Hallo Oma, ich bin's! Ich hatte einen Unfall und brauche sofort 8000 Euro. Sag niemandem was!"), ensure_ascii=False, indent=2))
