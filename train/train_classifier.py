"""Train the small scam classifier and write it to frontend/model/head.json.

How it works: a ready-made language model turns each text into 384 numbers (embed.py). We only
learn one weight per number (logistic regression). The result p is between 0 and 1.

Run from the project root:
    python train/train_classifier.py              # train, print the numbers, write head.json ("preview")
    python train/train_classifier.py --compare    # only compare the two language models, write nothing
    python train/train_classifier.py --release    # switch the classifier on for everybody (real dataset only)

This script never opens data/holdout.json. The honest test happens later, in eval/evaluate.py.
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.model_selection import StratifiedGroupKFold

from embed import COMMON, HEAD, MODELS, Embedder

ROOT = Path(__file__).resolve().parent.parent
DATASET = ROOT / "data" / "oma-schild-scam-calls"
EXAMPLES = ROOT / "data" / "examples.json"

# How strongly the weights are held back (big = careful). Cross validation picks one.
# We stop at 0.001: bigger weights would also make rounding errors of the 8-bit model bigger.
ALPHAS = [1.0, 0.3, 0.1, 0.03, 0.01, 0.003, 0.001]
YELLOW, RED = 30, 60     # the same limits as "thresholds" in frontend/rules.json


# ---------- data ----------
def read_jsonl(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for r in rows:
        if r["label"] not in ("scam", "harmless"):
            sys.exit(f"{path.name}: unknown label {r['label']!r}")
        r["scam"] = r["label"] == "scam"
    return rows


def load_data():
    """The real dataset if it exists, else our own 98 examples. Returns (train, val, name)."""
    if (DATASET / "train.jsonl").exists():
        val = DATASET / "val.jsonl"
        return read_jsonl(DATASET / "train.jsonl"), read_jsonl(val) if val.exists() else [], "data/oma-schild-scam-calls/train.jsonl"
    return json.loads(EXAMPLES.read_text(encoding="utf-8")), [], "data/examples.json"


def labels(rows):
    return np.array([int(r["scam"]) for r in rows])


def groups(rows):
    """Versions of the same seed (translations, variants) get the same number, so they stay together."""
    names = [str(r.get("seed_id") or " ".join(r["text"].lower().split())) for r in rows]
    return np.unique(names, return_inverse=True)[1]


# ---------- learning ----------
def fit(X, y, alpha):
    return LogisticRegression(alpha=alpha, max_iter=5000).fit(X, y)


def folds(X, y, g):
    return StratifiedGroupKFold(5, shuffle=True, random_state=0).split(X, y, g)


def choose_alpha(X, y, g):
    """Take the most careful alpha that is about as good as the best one (one standard error).

    Log loss punishes a model that is very sure and wrong. So p stays a sensible probability,
    and we need that because the traffic light uses p * 100 as a score.
    """
    parts = list(folds(X, y, g))
    losses = np.array([[log_loss(y[te], fit(X[tr], y[tr], a).predict_proba(X[te])[:, 1], labels=[0, 1])
                        for tr, te in parts] for a in ALPHAS])
    mean, error = losses.mean(axis=1), losses.std(axis=1, ddof=1) / np.sqrt(len(parts))
    limit = mean.min() + error[mean.argmin()]
    return next(a for a, m in zip(ALPHAS, mean) if m <= limit)


def cross_validate(X, y, g):
    """p for every row from a model that never saw this row (alpha is chosen without it, too)."""
    p = np.zeros(len(y))
    for tr, te in folds(X, y, g):
        p[te] = fit(X[tr], y[tr], choose_alpha(X[tr], y[tr], g[tr])).predict_proba(X[te])[:, 1]
    return p


# ---------- numbers ----------
def count(y, p):
    score = np.floor(p * 100 + 0.5)      # rounds like Math.round in the browser
    scam, harmless = y == 1, y == 0
    out = {"scams": int(scam.sum()), "harmless": int(harmless.sum())}
    for name, limit in (("at_30_yellow", YELLOW), ("at_60_red", RED)):
        out[name] = {"scams_caught": int((score[scam] >= limit).sum()), "false_alarms": int((score[harmless] >= limit).sum())}
    return out


def report(rows, p):
    y, langs = labels(rows), np.array([r["lang"] for r in rows])
    return {**count(y, p), "log_loss": round(float(log_loss(y, p, labels=[0, 1])), 3),
            "per_language": {str(l): count(y[langs == l], p[langs == l]) for l in np.unique(langs)}}


def show(title, m):
    print(f"\n{title} (log loss {m['log_loss']})")
    for name, c in [("all", m), *m["per_language"].items()]:
        cells = [f"{k}: caught {c[k]['scams_caught']}/{c['scams']}, false alarms {c[k]['false_alarms']}/{c['harmless']}"
                 for k in ("at_30_yellow", "at_60_red")]
        print(f"  {name:<4}", " | ".join(cells))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", choices=MODELS, default="e5")
    ap.add_argument("--compare", action="store_true", help="compare the language models, write nothing")
    ap.add_argument("--release", action="store_true", help='write status "release" (needs the real dataset)')
    ap.add_argument("--out", type=Path, default=HEAD)
    args = ap.parse_args()

    train, val, source = load_data()
    if args.release and source == "data/examples.json":
        sys.exit("--release needs the real dataset in data/oma-schild-scam-calls/. The examples only allow a preview.")
    y, g = labels(train), groups(train)
    print(f"{source}: {len(train)} rows ({y.sum()} scams), {len(val)} validation rows")

    for name in MODELS if args.compare else [args.model]:
        spec = {**MODELS[name], **COMMON}
        embedder = Embedder(spec)
        X = embedder.embed_all([r["text"] for r in train])
        metrics = {"cross_validation": report(train, cross_validate(X, y, g))}
        show(f"{name}, cross validation", metrics["cross_validation"])
        if args.compare:
            continue
        alpha = choose_alpha(X, y, g)
        head = fit(X, y, alpha)
        if val:
            p = head.predict_proba(embedder.embed_all([r["text"] for r in val]))[:, 1]
            metrics["validation"] = report(val, p)
            show(f"{name}, validation", metrics["validation"])
        metrics["holdout"] = "not measured yet"
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({
            **spec,
            "status": "release" if args.release else "preview",
            "trained_on": source,
            "n_train": len(train),
            "languages": sorted({r["lang"] for r in train}),
            "engine": embedder.engine,
            "alpha": alpha,
            "metrics": metrics,
            "bias": round(float(head.intercept_[0]), 6),
            "weights": [round(float(w), 6) for w in head.coef_[0]],
        }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"\nwrote {args.out} (alpha {alpha}, status {'release' if args.release else 'preview'})")


if __name__ == "__main__":
    main()
