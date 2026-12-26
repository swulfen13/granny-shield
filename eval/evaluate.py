"""Measure how often Oma-Schild is right – and how often it cries wolf.

Run from the project root:
    python eval/evaluate.py                # development set: rules, classifier, both
    python eval/evaluate.py --holdout      # honest score on data/holdout.json (never tune on it!)
    python eval/evaluate.py --md           # also write eval/results.md
    python eval/evaluate.py --llm          # also rules + Claude second opinion (needs ANTHROPIC_API_KEY)
    python eval/evaluate.py --rules-only   # skip the classifier

The rules need only Python. The classifier needs the packages from train/requirements.txt
(see train/README.md). Without them only the rules are measured, and the output says so.
"""
import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "train")]
import detector  # noqa: E402
import llm  # noqa: E402

EXAMPLES = ROOT / "data" / "examples.json"
HOLDOUT = ROOT / "data" / "holdout.json"
HEAD = ROOT / "frontend" / "model" / "head.json"
RESULTS = ROOT / "eval" / "results.md"


# ---------- data ----------
def is_scam(row):
    """Two spellings are allowed: "scam": true/false or "label": "scam"/"harmless"."""
    answers = {row[key] for key in ("scam", "label") if key in row}
    if answers and answers <= {True, "scam"}:
        return True
    if answers and answers <= {False, "harmless"}:
        return False
    sys.exit(f'needs "scam": true/false or "label": "scam"/"harmless": {row}')


def load(path):
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not rows:
        sys.exit(f"{path.name} is empty, so there is nothing to measure yet. Add examples first.")
    for row in rows:
        if not row.get("text") or not row.get("lang"):
            sys.exit(f'needs "text" and "lang": {row}')
        row["scam"] = is_scam(row)
    return rows


# ---------- one score from 0 to 100 per text ----------
def rule_scores(rows):
    return [detector.analyze(r["text"], r["lang"])["score"] for r in rows]


def to_score(p):
    return math.floor(p * 100 + 0.5)      # rounds like Math.round in the browser


def classifier_scores(rows, holdout):
    """Returns (scores, note). The scores are None when the classifier cannot be measured fairly."""
    try:
        import embed
        engine = "wasm" if embed.node_ready() else "native"
        head = json.loads(HEAD.read_text(encoding="utf-8"))
        if holdout:
            return [to_score(p) for p in embed.predict_all([r["text"] for r in rows])], f"engine {engine}"
        # The classifier has learned from the examples. Asking it about them again would be cheating.
        # So we use cross validation: every text is judged by a model that has not seen this text.
        if head["trained_on"] != "data/examples.json":
            return None, "the development set is part of the training data, use --holdout"
        import train_classifier as tc
        X = embed.Embedder(head).embed_all([r["text"] for r in rows])
        p = tc.cross_validate(X, tc.labels(rows), tc.groups(rows))
        same = tc.report(rows, p) == head["metrics"]["cross_validation"]
        return [to_score(x) for x in p], (f"cross-validated, engine {engine}, "
                                          f"{'same numbers as' if same else 'WARNING: other numbers than'} in head.json")
    except Exception as e:      # packages missing, no internet, Node problem: the rules can still be measured
        return None, f"{type(e).__name__}: {str(e).strip().splitlines()[0] if str(e).strip() else 'no details'}"


def llm_scores(rows, rules):
    if not llm.available():
        sys.exit("--llm needs ANTHROPIC_API_KEY")
    answers = [llm.second_opinion(r["text"], r["lang"]) for r in rows]
    failed = answers.count(None)
    if failed:
        sys.exit(f"--llm: {failed} of {len(rows)} questions got no answer, so this would not be a fair result")
    return [max(s, a["score"]) for s, a in zip(rules, answers)]


# ---------- counting ----------
def share(hits, total):
    return f"{hits}/{total} ({hits / total:.0%})" if total else "no examples"


def count(rows, scores, limit):
    """(scams caught, false alarms) as text, e.g. ("42/48 (88%)", "0/50 (0%)")."""
    scam = [s >= limit for r, s in zip(rows, scores) if r["scam"]]
    harmless = [s >= limit for r, s in zip(rows, scores) if not r["scam"]]
    return share(sum(scam), len(scam)), share(sum(harmless), len(harmless))


def table(rows, engines):
    """One line per language and engine, as a Markdown table."""
    lines = ["| Language | Engine | Yellow or red: scams caught | Yellow or red: false alarms | Red: scams caught | Red: false alarms |",
             "|---|---|---|---|---|---|"]
    for lang in ["all", *sorted({r["lang"] for r in rows})]:
        for name, scores in engines.items():
            picked = [(r, s) for r, s in zip(rows, scores) if lang in ("all", r["lang"])]
            cells = [c for limit in (detector.YELLOW, detector.RED) for c in count(*zip(*picked), limit)]
            lines.append(f"| {lang} | {name} | {' | '.join(cells)} |")
    return "\n".join(lines)


def show_mistakes(rows, engines):
    for name, scores in engines.items():
        print(f"\nMistakes of: {name}")
        for r, s in zip(rows, scores):
            if r["scam"] != (s >= detector.YELLOW):
                print(f"  {'missed scam' if r['scam'] else 'false alarm'} ({s}) [{r['lang']}] {r['text'][:80]}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--holdout", action="store_true", help="measure on data/holdout.json")
    ap.add_argument("--rules-only", action="store_true", help="skip the classifier")
    ap.add_argument("--llm", action="store_true", help="also measure rules + Claude")
    ap.add_argument("--md", action="store_true", help="write eval/results.md")
    args = ap.parse_args(argv)

    path = HOLDOUT if args.holdout else EXAMPLES
    rows = load(path)
    scams = sum(r["scam"] for r in rows)
    engines = {"rules": rule_scores(rows)}
    clf, note = (None, "skipped with --rules-only") if args.rules_only else classifier_scores(rows, args.holdout)
    if clf:
        engines["classifier"] = clf
        engines["both"] = [max(a, b) for a, b in zip(engines["rules"], clf)]      # like combine() in classifier.js
    if args.llm:
        engines["rules + Claude"] = llm_scores(rows, engines["rules"])

    if args.holdout:
        about = f"HOLDOUT (data/{path.name}). Never tune the rules or the classifier on these texts."
    else:
        about = (f"DEVELOPMENT set (data/{path.name}), **not a real test**. The rules were tuned on these texts, "
                 "so the numbers are too good.")
    about += f"\n\n{len(rows)} messages: {scams} scams, {len(rows) - scams} harmless."
    about += f"\n\nClassifier: {note}." if clf else f"\n\n**Rules only, classifier NOT measured** ({note})."
    if clf and json.loads(HEAD.read_text(encoding="utf-8"))["status"] == "preview":
        about += ' It is a preview and switched off in the app, so users get the line "rules".'
    text = f"{about}\n\n{table(rows, engines)}\n"
    print(text)

    if args.holdout:
        print("The mistakes are not listed: whoever reads them starts to tune on the holdout.")
    else:
        show_mistakes(rows, engines)
    if args.md:
        RESULTS.write_text("# Results\n\nWritten by `python eval/evaluate.py --md`. Do not edit by hand.\n\n"
                           f"Data: {text}", encoding="utf-8", newline="\n")
        print("\nwrote eval/results.md")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")      # Windows consoles cannot print every alphabet otherwise
    main()
