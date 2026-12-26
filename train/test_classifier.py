"""Tests for the classifier. Run from the project root:  python -m pytest train

Most tests need no network. The parity test (Python = browser) needs the npm packages and the model,
see README.md. Without them it is skipped.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import embed  # noqa: E402
import train_classifier as tc  # noqa: E402

HEAD = json.loads(tc.HEAD.read_text(encoding="utf-8"))
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def js(expression):
    """Run one line of JavaScript with everything that classifier.js exports as `c`."""
    code = f'import * as c from "{(tc.ROOT / "frontend" / "classifier.js").as_uri()}"; console.log(JSON.stringify({expression}));'
    out = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8", check=True)
    return json.loads(out.stdout)


# ---------- browser side, without the model ----------
@needs_node
def test_combine_takes_the_higher_score():
    limits = '{"yellow":30,"red":60}'
    green = '{"score":10,"level":"green","signals":[],"advice":"a"}'
    red = '{"score":80,"level":"red","signals":[1],"advice":"a"}'
    assert js(f"c.combine({green}, 0.7, {limits})") == {
        "score": 70, "level": "red", "signals": [], "advice": "a", "ai": {"p": 0.7, "used": True}}
    assert js(f"c.combine({green}, 0.3, {limits}).level") == "yellow"
    assert js(f"c.combine({green}, 0.294, {limits}).level") == "green"
    same = js(f"c.combine({red}, 0.95, {limits})")          # was red already: the rules explain it
    assert (same["score"], same["level"], same["ai"]["used"]) == (95, "red", False)
    assert js(f"c.combine({red}, 0.01, {limits}).score") == 80   # the classifier can never calm down the rules


@needs_node
def test_only_a_release_is_on_for_everybody():
    assert js('[c.isEnabled("release"), c.isEnabled("preview"), c.isEnabled("preview", "?ki=1"), c.isEnabled("preview", "?ki=0"), '
              'c.isEnabled("preview", "", "1"), c.isEnabled(undefined)]') == [True, False, True, False, True, False]


@needs_node
def test_head_maths_is_the_same_in_js():
    v = np.random.default_rng(0).normal(size=384)
    v /= np.linalg.norm(v)
    p = js(f"c.probability({json.dumps({k: HEAD[k] for k in ('weights', 'bias')})}, {v.tolist()})")
    assert p == pytest.approx(embed.probabilities(HEAD, v), abs=1e-9)
    assert js("c.meanVector([1, 0, 5, 8], 2)") == pytest.approx([0.6, 0.8])


@needs_node
def test_long_text_keeps_the_last_part():
    fake = "{encode: (t, o) => o ? t.split(' ').map(Number) : [0, 7, 2]}"     # 0 = start, 7 = prefix, 2 = end
    assert js(f"c.tokenIds({fake}, '11 12 13 14', {{prefix: 'q', max_tokens: 5}})") == [0, 7, 13, 14, 2]
    assert js(f"c.tokenIds({fake}, '11', {{prefix: 'q', max_tokens: 5}})") == [0, 7, 11, 2]


# ---------- training ----------
def test_head_file_is_complete():
    assert len(HEAD["weights"]) == 384
    assert HEAD["status"] in ("preview", "release")
    assert HEAD["model"] in [m["model"] for m in tc.MODELS.values()] and len(HEAD["revision"]) == 40
    if HEAD["trained_on"] == "data/examples.json":
        assert HEAD["status"] == "preview"


def test_release_needs_the_real_dataset(tmp_path, monkeypatch):
    monkeypatch.setattr(tc, "DATASET", tmp_path / "missing")
    monkeypatch.setattr(sys, "argv", ["train", "--release", "--out", str(tmp_path / "head.json")])
    with pytest.raises(SystemExit, match="real dataset"):
        tc.main()
    assert not (tmp_path / "head.json").exists()


def test_real_dataset_is_preferred(tmp_path, monkeypatch):
    row = {"text": "a", "lang": "de", "label": "scam", "seed_id": 1}
    (tmp_path / "train.jsonl").write_text(json.dumps(row) + "\n\n" + json.dumps({**row, "label": "harmless"}), encoding="utf-8")
    monkeypatch.setattr(tc, "DATASET", tmp_path)
    train, val, source = tc.load_data()
    assert [r["scam"] for r in train] == [True, False] and val == [] and "oma-schild" in source


def test_versions_of_one_seed_stay_together():
    g = tc.groups([{"text": "a", "seed_id": 1}, {"text": "b", "seed_id": 1}, {"text": "Hi  you"}, {"text": "hi you"}])
    assert g[0] == g[1] and g[2] == g[3] and g[0] != g[2]
    y, g = np.tile([0, 0, 1, 1], 25), np.repeat(np.arange(50), 2)
    for tr, te in tc.folds(np.zeros((100, 2)), y, g):
        assert not set(g[tr]) & set(g[te])


def test_counts_round_like_the_browser():
    m = tc.count(np.array([1, 1, 0, 0]), np.array([0.595, 0.2, 0.295, 0.6]))
    assert m["at_60_red"] == {"scams_caught": 1, "false_alarms": 1}
    assert m["at_30_yellow"] == {"scams_caught": 1, "false_alarms": 2}


# ---------- Python and browser must agree ----------
# Not training data: only strange characters and other alphabets that could be cut differently.
TRICKY = [
    "Привет, бабушка! Я приеду в воскресенье, ёлка уже стоит.",
    "Cześć babciu, przyjadę w niedzielę. Zażółć gęślą jaźń!",
    "Привіт, бабусю! Їду до тебе, буду о п'ятій.",
    "مرحبا جدتي، سأزورك يوم الأحد إن شاء الله. مَرْحَبًا ٣٤٥",
    "👵🏽📞 Hallo Oma!!! 😀😀 👨‍👩‍👧 bis   später\n\n\tTschüs …",
    "ＦＵＬＬ ｗｉｄｔｈ, ﬁne print, 1½ m², 25 °C, €50,– „Zitat“ ’s",
    "Su\u00adper\u200bwort\u00a0mit unsichtbaren Zeichen, a\u0308 = ä",
    "<s> kein echtes Zeichen </s> <mask>",
    "?",
    "Der Bus kommt um acht. " * 60,
]


@pytest.fixture(scope="module")
def answers():
    """All 98 examples + the tricky texts + one very long text, once per engine."""
    if not embed.node_ready():
        pytest.skip("npm packages missing, see train/README.md")
    try:
        wasm, native = (embed.Embedder(HEAD, engine, offline=True) for engine in ("wasm", "native"))
    except Exception as e:
        pytest.skip(f"model not downloaded yet, run train_classifier.py first ({type(e).__name__})")
    texts = [e["text"] for e in json.loads(tc.EXAMPLES.read_text(encoding="utf-8"))] + TRICKY
    texts.append(" ".join(texts))
    return texts, wasm.ask_browser_code(texts), native


def test_python_and_browser_cut_the_text_into_the_same_tokens(answers):
    texts, browser, native = answers
    assert [b["ids"] for b in browser] == [native.token_ids(t) for t in texts]
    assert max(len(b["ids"]) for b in browser) == HEAD["max_tokens"]


def test_python_and_browser_agree(answers):
    texts, browser, native = answers
    p_browser = np.array([b["p"] for b in browser])
    p_python = embed.probabilities(HEAD, np.array([b["vector"] for b in browser]))
    diff = np.abs(p_python - p_browser)
    print(f"\n{len(texts)} texts, biggest difference {diff.max():.1e}")
    assert len(texts) >= 50 and diff.max() < 0.01

    # The engine without Node is only close, not equal. This keeps an eye on how close.
    rough = np.abs(embed.probabilities(HEAD, native.embed_all(texts)) - p_browser)
    print(f"native engine: biggest difference {rough.max():.3f}, more than 0.01 in {(rough > 0.01).sum()} texts")
    assert np.median(rough) < 0.01
