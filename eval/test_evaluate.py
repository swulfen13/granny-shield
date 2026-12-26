"""Tests for evaluate.py. No network, no model. Run from the project root:  python -m pytest eval"""
import json
import subprocess
import sys

import pytest

import evaluate

SCAM = "Hallo Oma, ich bin's! Ich hatte einen Unfall und brauche sofort 8000 Euro. Sag niemandem was!"
HARMLESS = "Hallo Oma, ich komme am Sonntag zum Kaffee."
ROWS = [
    {"text": SCAM, "lang": "de", "scam": True},
    {"text": HARMLESS, "lang": "de", "label": "harmless"},
    {"text": "Привет, бабушка! Приеду в субботу на чай.", "lang": "ru", "label": "harmless"},
]


@pytest.fixture
def files(tmp_path, monkeypatch):
    """Test files instead of the real ones, so no test can touch data/holdout.json or results.md."""
    for name in ("EXAMPLES", "HOLDOUT"):
        monkeypatch.setattr(evaluate, name, tmp_path / f"{name.lower()}.json")
        (tmp_path / f"{name.lower()}.json").write_text(json.dumps(ROWS), encoding="utf-8")
    monkeypatch.setattr(evaluate, "RESULTS", tmp_path / "results.md")
    return tmp_path


def test_both_label_styles():
    assert [evaluate.is_scam(r) for r in ({"scam": True}, {"scam": False}, {"label": "scam"}, {"label": "harmless"})] == [True, False, True, False]
    for wrong in ({}, {"label": "Scam?"}, {"scam": "false"}, {"scam": True, "label": "harmless"}):
        with pytest.raises(SystemExit, match="needs"):
            evaluate.is_scam(wrong)


def test_counts_at_the_limits():
    rows = [{"scam": True}, {"scam": True}, {"scam": False}, {"scam": False}]
    assert evaluate.count(rows, [30, 29, 30, 0], 30) == ("1/2 (50%)", "1/2 (50%)")
    assert evaluate.count(rows[:1], [60], 60) == ("1/1 (100%)", "no examples")
    assert [evaluate.to_score(p) for p in (0.294, 0.295, 0.595)] == [29, 30, 60]


def test_both_takes_the_higher_score_per_language(files, monkeypatch, capsys):
    monkeypatch.setattr(evaluate, "classifier_scores", lambda rows, holdout: ([10, 45, 0], "fake"))
    evaluate.main(["--holdout", "--md"])
    out = (files / "results.md").read_text(encoding="utf-8")
    assert "Data: HOLDOUT" in out and "DEVELOPMENT" not in out
    assert "| de | rules | 1/1 (100%) | 0/1 (0%) | 1/1 (100%) | 0/1 (0%) |" in out
    assert "| de | classifier | 0/1 (0%) | 1/1 (100%) | 0/1 (0%) | 0/1 (0%) |" in out
    assert "| de | both | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) | 0/1 (0%) |" in out
    assert "| ru | both | no examples | 0/1 (0%) | no examples | 0/1 (0%) |" in out
    assert HARMLESS not in capsys.readouterr().out      # mistakes in the holdout stay secret


def test_without_the_classifier_only_rules_and_it_says_so(files, monkeypatch):
    monkeypatch.setitem(sys.modules, "embed", None)     # None = "import embed" fails, as if packages were missing
    evaluate.main(["--md"])
    out = (files / "results.md").read_text(encoding="utf-8")
    assert "Data: DEVELOPMENT set" in out and "classifier NOT measured" in out
    assert "| rules |" in out and "| classifier |" not in out and "| both |" not in out


def test_empty_holdout_stops_with_a_clear_message(files):
    (files / "holdout.json").write_text("[]", encoding="utf-8")
    with pytest.raises(SystemExit, match="holdout.json is empty"):
        evaluate.main(["--holdout", "--md"])
    assert not (files / "results.md").exists()


def test_llm_needs_a_key(files, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        evaluate.main(["--llm", "--rules-only"])


def test_runs_with_plain_python():
    """-S switches off all installed packages: only the standard library is left."""
    out = subprocess.run([sys.executable, "-S", evaluate.__file__], capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    assert "classifier NOT measured" in out.stdout and "| all | rules |" in out.stdout
