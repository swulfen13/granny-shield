"""Build data/seeds.jsonl from data/examples.json (+ optional data/seeds_extra.jsonl).

Run:  python data/build_seeds.py

What it does
- converts each old example into the Phase 2 row format:
  text, lang, country, channel, label, scam_type, explanation_simple
- adds `seed_id` (a stable id like ex-0001). The pipeline uses it later so that
  a seed and its translations never end up in both train and val.
- applies data/seed_notes.json (hand-readable fixes per seed id: group, channel,
  scam_type, explanation). The notes were written with AI help.
- merges data/seeds_extra.jsonl if it exists (rows written by hand, same format)
- rejects rows that contain phone numbers, IBANs or e-mail addresses
- stops if a row is also in data/holdout.json (or the holdout file is broken)
- replaces a few real places and web addresses by invented ones (REPLACEMENTS)
- is deterministic: same input files -> same output file

The same checks (validate_row) are also used by data/adaption/pipeline.py.
"""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE / "examples.json"
EXTRA = HERE / "seeds_extra.jsonl"
NOTES = HERE / "seed_notes.json"
HOLDOUT = HERE / "holdout.json"
OUT = HERE / "seeds.jsonl"
BACKEND = HERE.parent / "backend"

FIELDS = ["text", "lang", "country", "channel", "label", "scam_type", "explanation_simple"]
LANGS = {"de", "en", "tr", "ru", "pl", "ar", "uk"}
CHANNELS = {"call", "whatsapp", "sms"}
LABELS = {"scam", "harmless"}
SCAM_TYPES = {"enkeltrick", "falsche_polizei", "schockanruf", "neue_nummer", "falsche_bank",
              "tech_support", "gewinn", "phishing", "krypto", "none"}

# Old example types (German and English) -> the scam_type values of the spec.
TYPE_MAP = {
    "enkeltrick": "enkeltrick", "grandparent": "enkeltrick",
    "falsche_polizei": "falsche_polizei", "fake_police": "falsche_polizei",
    "schockanruf": "schockanruf",
    "neue_nummer": "neue_nummer", "new_number": "neue_nummer",
    "falsche_bank": "falsche_bank", "bank": "falsche_bank",
    "tech_support": "tech_support",
    "gewinn": "gewinn", "prize": "gewinn",
    "phishing": "phishing",
    "krypto": "krypto",
}

# Real places and real-looking web addresses are swapped for invented ones (generated seeds only).
REPLACEMENTS = {
    "Krankenhaus Rechts der Isar": "Krankenhaus Musterhausen",
    "https://bit.ly/paket-zoll": "https://kurzlink.example/paket-zoll",
    "https://tinyurl.com/parcel-fee": "https://short.example/parcel-fee",
    "http://sparkasse-sicherheit.info": "http://sparkasse-sicherheit.example",
    "https://gewinn-jetzt.de": "https://gewinn-jetzt.example",
    "http://dhl-paket-info.com": "http://dhl-paket-info.example",
    "https://paypal-check.net": "https://paypal-check.example",
}

# Weak assumption: examples in English have no country, they mostly use dollars.
COUNTRY = {"de": "DE", "en": "US"}

# Used when the rule detector gives no explanation.
FALLBACK = {
    ("scam", "de"): "Das klingt nach einem typischen Betrugsversuch.",
    ("scam", "en"): "This sounds like a typical scam attempt.",
    ("harmless", "de"): "Das klingt nach einer normalen Nachricht, ohne Geldforderung und ohne Druck.",
    ("harmless", "en"): "This sounds like a normal message, with no money request and no pressure.",
}

# ---- holdout guard (also used by pipeline.py) -----------------------------
def normalise(text: str) -> str:
    """For comparing texts: lower case, only letters and digits, single spaces."""
    text = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def load_holdout(path: Path) -> list[str]:
    """Normalised holdout texts. Raises ValueError (never with holdout text in the message)."""
    path = Path(path)
    if not path.exists():
        raise ValueError(f"holdout file is missing: {path.name}")
    try:
        items = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        raise ValueError(f"holdout file is not valid JSON: {path.name}") from None
    if not isinstance(items, list):
        raise ValueError("holdout file must be a JSON list")
    texts = []
    for i, item in enumerate(items, 1):
        text = item if isinstance(item, str) else item.get("text") if isinstance(item, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"holdout item {i} has no text")
        texts.append(normalise(text))
    return texts


def overlaps_holdout(text: str, holdout: list[str]) -> bool:
    """Same text, or one text sits inside the other (only for texts of 25+ characters)."""
    n = normalise(text)
    for h in holdout:
        if n == h:
            return True
        short, long_ = (n, h) if len(n) <= len(h) else (h, n)
        if len(short) >= 25 and short in long_:
            return True
    return False


# ---- personal data check --------------------------------------------------
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
IBAN_RE = re.compile(r"\b[A-Za-z]{2}\d{2}(?: ?[A-Za-z0-9]{4}){2,7}(?: ?[A-Za-z0-9]{1,4})?\b")
PHONE_RE = re.compile(r"(?<![\w.,])\+?\(?\d[\d\s()./-]{6,}\d(?![\w])")


def ascii_digits(text: str) -> str:
    """Turn Arabic-Indic and other digits into 0-9 so the phone check sees them."""
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and unicodedata.digit(c, None) is not None else c
                   for c in text)


def personal_data(text: str) -> str | None:
    """Return what was found ('email', 'iban', 'phone') or None."""
    text = ascii_digits(text)
    if EMAIL_RE.search(text):
        return "email"
    for m in IBAN_RE.finditer(text):
        # an IBAN has at least 14 characters; this avoids words like "ab12 cd34"
        if len(re.sub(r"\s", "", m.group())) >= 14:
            return "iban"
    for m in PHONE_RE.finditer(text):
        if sum(c.isdigit() for c in m.group()) >= 8:   # a normal amount like 30000 has 5 digits
            return "phone"
    return None


# ---- row checks -----------------------------------------------------------
def validate_row(row: dict) -> list[str]:
    """Return a list of problems. Empty list = the row is fine."""
    problems = []
    for f in FIELDS:
        if not isinstance(row.get(f), str) or not row[f].strip():
            problems.append(f"missing or empty field: {f}")
    if problems:
        return problems
    if row["lang"] not in LANGS:
        problems.append(f"unknown lang: {row['lang']}")
    if not re.fullmatch(r"[A-Z]{2}", row["country"]):
        problems.append(f"country must be 2 capital letters: {row['country']}")
    if row["channel"] not in CHANNELS:
        problems.append(f"unknown channel: {row['channel']}")
    if row["label"] not in LABELS:
        problems.append(f"unknown label: {row['label']}")
    if row["scam_type"] not in SCAM_TYPES:
        problems.append(f"unknown scam_type: {row['scam_type']}")
    if row["label"] == "scam" and row["scam_type"] == "none":
        problems.append("a scam needs a scam_type")
    if row["label"] == "harmless" and row["scam_type"] != "none":
        problems.append("a harmless row must have scam_type none")
    if len(row["text"]) > 1000:
        problems.append("text longer than 1000 characters")
    for f in ("text", "explanation_simple"):
        found = personal_data(row[f])
        if found:
            problems.append(f"{f} contains a {found}")
    return problems


# ---- conversion -----------------------------------------------------------
def channel_for(text: str, scam_type: str) -> str:
    """Simple rule: a link means sms, 'new number' stories are whatsapp, the rest is a call."""
    if re.search(r"https?://|www\.|bit\.ly|tinyurl", text, re.I):
        return "sms"
    if scam_type == "neue_nummer":
        return "whatsapp"
    return "call"


def explanation_for(text: str, lang: str, label: str, analyze) -> str:
    """Scam: the reason of the strongest rule signal. Harmless: a fixed sentence."""
    if label == "scam":
        signals = [s for s in analyze(text, lang).get("signals", []) if s.get("explanation")]
        if signals:
            # max() keeps the first signal when weights are equal, so the result is stable
            return max(signals, key=lambda s: s.get("weight", 0))["explanation"].strip()
    return FALLBACK[(label, lang)]


def load_analyze():
    sys.path.insert(0, str(BACKEND))
    from detector import analyze  # noqa: E402  (backend/detector.py)
    return analyze


def convert(example: dict, index: int, analyze) -> dict:
    seed_id = f"ex-{index:04d}"
    scam = bool(example["scam"])
    label = "scam" if scam else "harmless"
    if scam and example["type"] not in TYPE_MAP:
        raise ValueError(f"{seed_id}: unknown type {example['type']!r}. Add it to TYPE_MAP in build_seeds.py.")
    if example["lang"] not in COUNTRY:
        raise ValueError(f"{seed_id}: no country known for lang {example['lang']!r}. Add it to COUNTRY in build_seeds.py.")
    scam_type = TYPE_MAP[example["type"]] if scam else "none"
    lang = example["lang"]
    text = example["text"].strip()
    for real, invented in REPLACEMENTS.items():
        text = text.replace(real, invented)
    return {
        "text": text,
        "lang": lang,
        "country": COUNTRY[lang],
        "channel": channel_for(text, scam_type),
        "label": label,
        "scam_type": scam_type,
        "explanation_simple": explanation_for(text, lang, label, analyze),
        "seed_id": seed_id,
    }


def apply_notes(rows: list[dict], notes: dict) -> None:
    """Notes: seed id -> {group, channel, scam_type, explanation}. Only listed keys change."""
    for row in rows:
        note = notes.get(row["seed_id"], {})
        for key in ("channel", "scam_type"):
            if key in note:
                row[key] = note[key]
        if "explanation" in note:
            row["explanation_simple"] = note["explanation"]
        row["group"] = note.get("group") or row["seed_id"]


def read_extra(path: Path) -> list[dict]:
    rows = []
    if not path.exists():
        return rows
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        row["seed_id"] = row.get("seed_id") or f"extra-{len(rows) + 1:04d}"
        row["group"] = row.get("group") or row["seed_id"]
        rows.append(row)
    return rows


def build(examples_path: Path = EXAMPLES, extra_path: Path = EXTRA, analyze=None,
          notes_path: Path | None = NOTES, holdout_path: Path = HOLDOUT) -> list[dict]:
    analyze = analyze or load_analyze()
    examples = json.loads(examples_path.read_text(encoding="utf-8"))
    rows = [convert(e, i + 1, analyze) for i, e in enumerate(examples)]
    if notes_path and Path(notes_path).exists():
        apply_notes(rows, json.loads(Path(notes_path).read_text(encoding="utf-8")))
    else:
        for r in rows:
            r["group"] = r["seed_id"]
    rows += read_extra(extra_path)
    holdout = load_holdout(holdout_path)          # raises ValueError if the file is broken

    errors = []
    seen = set()
    for i, row in enumerate(rows, 1):
        for p in validate_row(row):
            errors.append(f"row {i} ({row.get('seed_id')}): {p}")
        if overlaps_holdout(row.get("text", ""), holdout):
            errors.append(f"row {i} ({row.get('seed_id')}): also in the holdout")
        key = row.get("text", "").strip().lower()
        if key in seen:
            errors.append(f"row {i} ({row.get('seed_id')}): duplicate text")
        seen.add(key)
    if errors:
        raise ValueError("seeds rejected:\n" + "\n".join(errors))
    return [{**{f: r[f] for f in FIELDS}, "seed_id": r["seed_id"], "group": r["group"]} for r in rows]


def write(rows: list[dict], path: Path = OUT) -> None:
    lines = [json.dumps(r, ensure_ascii=False, sort_keys=False) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    try:
        rows = build()
    except ValueError as err:
        print(err)
        return 1
    write(rows)
    if not load_holdout(HOLDOUT):
        print("WARNING: data/holdout.json is empty, so the holdout guard checked nothing yet.")
    scams = sum(r["label"] == "scam" for r in rows)
    print(f"wrote {len(rows)} rows to {OUT} ({scams} scam, {len(rows) - scams} harmless)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
