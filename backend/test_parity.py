"""The browser (detector.js) and the server (detector.py) must give the same results."""
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from detector import RULES, analyze
from test_languages import SENTENCES

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = json.loads((ROOT / "data" / "examples.json").read_text(encoding="utf-8"))

# Things that Python and JavaScript handle differently if nobody takes care
TRAPS = [
    "😀😀 Hallo Oma, ich brauche Geld 👮‍♀️ sofort",           # emoji = 2 characters in JavaScript, 1 in Python
    "Sag 😀😀😀😀😀😀😀😀😀😀😀😀 das nichts",                 # .{0,20} must count emoji the same way
    "İİİ Hallo Oma, ich bin’s",                              # Turkish İ gets longer when lower-cased; curly apostrophe
    "İBAN, PİN ve TAN",
    "ПОЛИЦИЯ! ЕЁ СЫНА ЗАДЕРЖАЛИ",                            # capital Cyrillic, ё
    "Это не пинг-понг и не шпинат",                          # "пин" inside other words
    "أريد المال: ٥٠٠ يورو، والشرطة",                         # Arabic letters, digits and comma
    "أَحتاجُ المالَ فورًا، لا تُخبِري أحدًا",                        # Arabic with vowel signs
    "8000\u00a0Euro\r\nheute\u202fnoch\u2028Geld",           # invisible spaces and line ends
    "sag\rnichts", "Bitte überweisen Sie 5 000 €", "Tan̈ TANß tan_ ătan", "", "😀",
]


def same_in_browser(cases):
    out = subprocess.run(["node", str(ROOT / "eval" / "parity.mjs"), "--stdin"], input=json.dumps(cases),
                         capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    for case, js in zip(cases, json.loads(out.stdout), strict=True):
        assert js | {"source": "rules"} == analyze(case["text"], case["lang"]), case


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


@needs_node
def test_examples_have_the_same_scores():
    out = subprocess.run(["node", str(ROOT / "eval" / "parity.mjs")], capture_output=True, text=True, check=True)
    assert json.loads(out.stdout) == [analyze(e["text"], e["lang"])["score"] for e in EXAMPLES]


@needs_node
def test_examples_and_sentences_have_the_same_results():
    same_in_browser([{"text": e["text"], "lang": e["lang"]} for e in EXAMPLES]
                    + [{"text": text, "lang": lang} for lang, _, text in SENTENCES])


@needs_node
def test_traps():
    same_in_browser([{"text": text, "lang": lang} for text in TRAPS for lang in ("de", "ar", "xx", "")])


@needs_node
def test_random_mixtures():
    """Words of all languages, glued together with strange separators."""
    rng = random.Random(1)
    words = [w for _, _, text in SENTENCES for w in text.split()]
    separators = [" ", " ", " ", "  ", "\u00a0", "\n", "\r\n", "-", "", "😀", "،", "’", ", "]
    cases = []
    for _ in range(400):
        text = "".join(rng.choice(words) + rng.choice(separators) for _ in range(rng.randint(3, 25)))
        cases.append({"text": rng.choice([text, text.upper()]), "lang": rng.choice(list(RULES["advice"]))})
    same_in_browser(cases)
