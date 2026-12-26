"""Oma-Schild dataset pipeline: every Adaption step as a sub-command.

    python data/adaption/pipeline.py upload                 # check holdout, show what would be sent
    python data/adaption/pipeline.py augment DATASET_ID     # estimate only (free)
    python data/adaption/pipeline.py augment DATASET_ID --run --approved-credits 20

Safety rules (they are tested in test_pipeline.py):
- A paid step first asks Adaption for an ESTIMATE and writes it to CREDITS.md.
  It does nothing else unless you add --run --approved-credits N (N must be a real number > 0).
- With --run the step stops if the fresh estimate is higher than N (or is not a number).
- The same step on the same dataset runs only once; a second time needs --again (ledger.json).
- If the SDK has no estimate for a step (custom-eval, combine) it says so and
  still needs --run --approved-credits N.
- Before an upload the rows are compared with data/holdout.json. A match stops everything.
- The API key comes from ADAPTION_API_KEY or backend/.env. It is never printed.

Everything that happens in a real run is logged (with dataset ids) at the end of PIPELINE.md.
"""
from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import json
import math
import os
import random
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent
sys.path.insert(0, str(DATA))
import build_seeds  # noqa: E402  (row checks shared with the seed builder)

# Paths are module variables so the tests can point them at a temp folder.
SEEDS = DATA / "seeds.jsonl"
LEDGER = HERE / "ledger.json"
HOLDOUT = DATA / "holdout.json"
CREDITS_MD = HERE / "CREDITS.md"
PIPELINE_MD = HERE / "PIPELINE.md"
RUBRIC_MD = HERE / "rubric.md"
ENV_FILE = DATA.parent / "backend" / ".env"
DOWNLOADS = HERE / "downloads"
OUT_DIR = DATA / "oma-schild-scam-calls"

DEFAULT_ROWS = 50
LOG_MARKER = "<!-- run log: new lines are added below this line -->"

# What the columns of a download are called (see PIPELINE.md, "assumptions").
TEXT_COLUMNS = ["enhanced_prompt", "original_prompt", "text", "prompt"]
EXPLAIN_COLUMNS = ["enhanced_completion", "explanation_simple", "original_completion", "completion"]

BLUEPRINT = (
    "You write ONE short sentence in very simple language for an 80-year-old person. "
    "It explains why the message is a scam or why it is harmless, using the given label. "
    "Write in the language of the message. Never use real names, phone numbers, "
    "bank accounts or e-mail addresses."
)

HARMLESS_PROMPT = (
    "Write ALL rows in German (Deutsch), as people in Germany would write or say it. "
    "Short phone calls and chat messages that a grandparent could receive and that are "
    "completely harmless, but look a bit like scams at first sight: a grandchild who really "
    "needs help moving, a real invitation to a police talk about fraud, a bank appointment "
    "reminder, a parcel notice from a known shop, 'pick me up from training'. Each row: the "
    "message as the prompt, and one short sentence in simple language saying why it is "
    "harmless as the completion. No real names, phone numbers or bank accounts."
)


# ---------------------------------------------------------------- small helpers
def now() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


normalise = build_seeds.normalise


def read_jsonl(path: Path) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def write_jsonl(path: Path, rows: list[dict]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    Path(path).write_text(text, encoding="utf-8", newline="\n")


def load_api_key() -> str | None:
    """ADAPTION_API_KEY from the environment, else from backend/.env. Never printed."""
    if os.environ.get("ADAPTION_API_KEY"):
        return os.environ["ADAPTION_API_KEY"]
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():   # utf-8-sig drops a BOM
            line = line.strip()
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            if name.strip() != "ADAPTION_API_KEY":
                continue
            value = value.strip()
            if value and value[0] in "\"'" and value[0] in value[1:]:
                value = value[1:].split(value[0])[0]              # quoted: take what is inside
            else:
                value = re.split(r"\s+#", value)[0].strip()      # plain: cut a trailing comment
            return value or None
    return None


def make_client():
    key = load_api_key()
    if not key:
        sys.exit("No API key. Put ADAPTION_API_KEY=... in backend/.env or in the environment.")
    from adaption import Adaption  # imported here: tests and --help work without the SDK
    return Adaption(api_key=key)


# ---------------------------------------------------------------- holdout guard
overlaps_holdout = build_seeds.overlaps_holdout


def holdout_texts(allow_empty: bool = True) -> list[str]:
    """The normalised holdout. Stops the program if the file is missing or broken.
    An empty holdout is only accepted with --allow-empty-holdout (allow_empty=True)."""
    try:
        texts = build_seeds.load_holdout(HOLDOUT)
    except ValueError as err:
        sys.exit(f"STOP: {err}. Nothing was sent.")
    if not texts and not allow_empty:
        sys.exit("STOP: data/holdout.json is empty, so the guard cannot protect anything. "
                 "Fill it first, or add --allow-empty-holdout if you really want this.")
    return texts


def guard_holdout(rows: list[dict], allow_empty: bool = True) -> None:
    """HARD FAIL: stop if any row is also in the holdout. Only row numbers are printed."""
    holdout = holdout_texts(allow_empty)
    bad = [i for i, r in enumerate(rows, 1) if overlaps_holdout(r.get("text") or r.get("prompt") or "", holdout)]
    if bad:
        sys.exit(f"STOP: {len(bad)} row(s) also appear in data/holdout.json (row numbers: {bad[:10]}). Nothing was sent.")


def guard_free_text(*texts: str) -> None:
    """Free text that goes to Adaption (prompts) must not contain a holdout sentence."""
    holdout = holdout_texts(True)
    if any(overlaps_holdout(x, holdout) for x in texts):
        sys.exit("STOP: a text for Adaption contains a sentence from data/holdout.json. Nothing was sent.")


# ---------------------------------------------------------------- logs
def append_credits(step: str, target: str, params: str, estimate: str, decision: str) -> None:
    if not CREDITS_MD.exists():
        CREDITS_MD.write_text("| date | step | dataset | settings | estimated credits | decision |\n"
                              "|---|---|---|---|---|---|\n", encoding="utf-8")
    with CREDITS_MD.open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"| {now()} | {step} | {target} | {params} | {estimate} | {decision} |\n")


def append_log(text: str) -> None:
    """Add a line to the run log at the end of PIPELINE.md."""
    current = PIPELINE_MD.read_text(encoding="utf-8") if PIPELINE_MD.exists() else ""
    if LOG_MARKER not in current:
        current += f"\n{LOG_MARKER}\n"
    PIPELINE_MD.write_text(current.rstrip("\n") + f"\n- {now()} {text}\n", encoding="utf-8", newline="\n")


def credits_of(response) -> float:
    """invent calls it estimated_credits, the other steps estimated_credits_consumed."""
    for name in ("estimated_credits_consumed", "estimated_credits"):
        value = getattr(response, name, None)
        if value is not None:
            return float(value)
    return math.nan                      # no number: treated as "too expensive"


def positive_number(text: str) -> float:
    """argparse type for --approved-credits: a real number above 0 (no nan, no inf)."""
    value = float(text)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("must be a finite number above 0")
    return value


def ids_of(result) -> str:
    """All ids of a response, e.g. 'dataset_id=..., run_id=...'."""
    names = ("dataset_id", "id", "run_id", "custom_eval_id")
    found = [f"{n}={getattr(result, n)}" for n in names if getattr(result, n, None)]
    return ", ".join(found) or "no id in the response"


def safely(write, *a):
    """Logging must never hide an id or stop a step that was already paid for."""
    try:
        write(*a)
    except Exception as err:             # noqa: BLE001
        print(f"WARNING: could not write the log ({err}). The ids are in the lines above.")


def read_ledger() -> dict:
    return json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.exists() else {}


def write_ledger(ledger: dict) -> None:
    LEDGER.write_text(json.dumps(ledger, indent=1), encoding="utf-8", newline="\n")


def paid_step(args, step: str, target: str, params: str, estimate_fn, run_fn, key: str = ""):
    """The one gate every paid step goes through.

    estimate_fn() -> a response with the credit number, or None if the SDK has no estimate.
    run_fn()      -> starts the real run and returns the response.
    """
    estimate = estimate_fn() if estimate_fn else None
    if estimate is None:
        est_text, credits = "no estimate offered by the SDK", None
        print(f"[{step}] The SDK has no estimate for this step. Credits unknown.")
    else:
        if getattr(estimate, "estimate", True) is not True or getattr(estimate, "dataset_id", None) \
                or getattr(estimate, "id", None):
            append_credits(step, target, params, "-", "ERROR: the estimate call looks like it started a run")
            sys.exit(f"STOP: the estimate call returned a started run ({ids_of(estimate)}). Check the Adaption dashboard.")
        credits = credits_of(estimate)
        est_text = f"{credits:g}"
        print(f"[{step}] estimated credits: {est_text}")

    if not args.run:
        append_credits(step, target, params, est_text, "estimate only, nothing started")
        print("Estimate only. Nothing was started. To run: add --run --approved-credits N")
        return None
    if credits is not None and not credits <= args.approved_credits:     # also stops nan
        append_credits(step, target, params, est_text, f"ABORTED: above approved {args.approved_credits:g} (or not a number)")
        sys.exit(f"STOP: estimate {est_text} is not within --approved-credits {args.approved_credits:g}.")

    ledger = read_ledger()
    ledger_key = f"{step}|{target}"
    earlier = ledger.get(ledger_key, [])
    if earlier and not args.again:
        sys.exit(f"STOP: '{step}' already ran on {target} at {earlier[-1]['time']} (key {earlier[-1]['key']}). "
                 "Check the dashboard. To run it again add --again.")
    replay = any(e["key"] == key for e in earlier)
    # write the key down BEFORE the call: if the program dies, we still know it was started
    ledger.setdefault(ledger_key, []).append({"time": now(), "key": key, "settings": params})
    write_ledger(ledger)
    safely(append_log, f"**{step}** about to start on `{target}`; settings: {params}; key `{key}`; "
                       f"estimate {est_text}; approved {args.approved_credits:g}")
    try:
        result = run_fn()
    except Exception as err:
        safely(append_log, f"**{step}** on `{target}` FAILED after start ({type(err).__name__}); "
                           f"the run may exist. Look in the dashboard before trying again. key `{key}`")
        raise
    print(f"[{step}] started. {ids_of(result)}")                 # the id first, logs after
    decision = "replay (same key as an earlier run), no new credits expected" if replay \
        else f"started, approved up to {args.approved_credits:g}"
    safely(append_credits, step, target, params, est_text, decision)
    safely(append_log, f"**{step}** source `{target}` -> {ids_of(result)}; settings: {params}; "
                       f"estimate {est_text}; approved {args.approved_credits:g}")
    return result


def idem(args, *parts) -> str:
    """Same settings -> same key, so a retried request cannot be charged twice."""
    if args.idempotency_key:
        return args.idempotency_key
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:40]


# ---------------------------------------------------------------- sub-commands
def cmd_upload(args, client):
    path = Path(args.file)
    rows = read_jsonl(path)
    guard_holdout(rows, allow_empty=args.allow_empty_holdout or not args.run)   # before anything else
    errors = [f"line {i}: {p}" for i, r in enumerate(rows, 1) for p in build_seeds.validate_row(r)]
    if errors:
        sys.exit("STOP: invalid rows:\n" + "\n".join(errors[:20]))
    print(f"{len(rows)} rows checked: no holdout overlap, no personal data.")
    if not args.run:
        print("Dry run. Nothing uploaded. Add --run to upload (uploading is not a paid step).")
        return
    result = client.datasets.upload_file(str(path), name=args.name)
    print("dataset id:", result.dataset_id)                    # print first, then write the logs
    safely(append_log, f"**upload** `{path.name}` ({len(rows)} rows) -> dataset `{result.dataset_id}`")


def cmd_augment(args, client):
    kw = dict(similar_rows=args.similar_rows)
    if args.domain_rows:
        kw["domain_rows"] = args.domain_rows
    if args.general_rows:
        kw["general_rows"] = args.general_rows
    params = ", ".join(f"{k}={v}" for k, v in kw.items())
    key = idem(args, "augment", args.dataset_id, params)
    paid_step(args, "augment", args.dataset_id, params,
              lambda: client.datasets.augment(args.dataset_id, estimate=True, **kw),
              lambda: client.datasets.augment(args.dataset_id, idempotency_key=key, **kw), key)


def cmd_invent(args, client):
    prompt = args.prompt or HARMLESS_PROMPT
    guard_free_text(prompt)
    kw = dict(dataset_prompt=prompt, rows=args.rows, name=args.name)
    params = f"rows={args.rows}, name={args.name}"
    key = idem(args, "invent", params, prompt)
    paid_step(args, "invent", args.name, params,
              lambda: client.datasets.invent(estimate=True, **kw),
              lambda: client.datasets.invent(idempotency_key=key, **kw), key)


def cmd_translate(args, client):
    langs = [x.strip() for x in args.languages.split(",") if x.strip()]
    params = f"languages={'+'.join(langs)}, new rows={args.rows}"
    key = idem(args, "translate", args.dataset_id, params)
    paid_step(args, "translate", args.dataset_id, params,
              lambda: client.datasets.expand(args.dataset_id, rows=args.rows, languages=langs, estimate=True),
              lambda: client.datasets.expand(args.dataset_id, rows=args.rows, languages=langs, idempotency_key=key), key)


def cmd_localize(args, client):
    pairs = []
    for item in args.pairs.split(","):
        country, language = item.strip().split(":")
        pairs.append({"country": country.upper(), "language": language})
    params = f"pairs={'+'.join(args.pairs.split(','))}, new rows={args.rows}"
    key = idem(args, "localize", args.dataset_id, params)
    paid_step(args, "localize", args.dataset_id, params,
              lambda: client.datasets.expand(args.dataset_id, rows=args.rows, pairs=pairs, estimate=True),
              lambda: client.datasets.expand(args.dataset_id, rows=args.rows, pairs=pairs, idempotency_key=key), key)


def cmd_adapt(args, client):
    guard_free_text(BLUEPRINT)
    kw = dict(
        column_mapping={"prompt": "text", "completion": "explanation_simple",
                        "context": ["label", "scam_type", "lang", "country", "channel"]},
        recipe_specification={"recipes": {"deduplication": True, "prompt_rephrase": False}},
        brand_controls={"length": "minimal", "blueprint": BLUEPRINT},
        # None = "clear any expansion saved in the dashboard" (the SDK documents null this way).
        # Without it a saved translate/localize/expand would run, and be billed, as well.
        language_expansion=None,
    )
    params = f"max_rows={args.max_rows}, prompt_rephrase=off, dedup=on"
    key = idem(args, "adapt", args.dataset_id, params)
    paid_step(args, "adapt", args.dataset_id, params,
              lambda: client.datasets.adapt(args.dataset_id, estimate=True, job_specification={"max_rows": args.max_rows}, **kw),
              lambda: client.datasets.adapt(args.dataset_id, job_specification={"max_rows": args.max_rows, "idempotency_key": key}, **kw),
              key)


def judge_prompt() -> str:
    """The text inside the ```judge fence of rubric.md."""
    m = re.search(r"```judge\n(.*?)```", RUBRIC_MD.read_text(encoding="utf-8"), re.S)
    if not m:
        sys.exit("rubric.md has no ```judge block")
    return m.group(1).strip()


def cmd_custom_eval(args, client):
    prompt = judge_prompt()
    guard_free_text(prompt)
    key = idem(args, "custom-eval", args.dataset_id)
    # The API has no idempotency key here, so a retry could create (and bill) a second eval.
    # max_retries=0: if the connection breaks, we look with custom-eval-get instead.
    paid_step(args, "custom-eval", args.dataset_id, "rubric.md",
              None,   # the SDK has no estimate for custom evals
              lambda: client.with_options(max_retries=0).datasets.custom_evals.create(
                  args.dataset_id, judge_prompt=prompt, name="oma-schild-rubric"), key)


def cmd_custom_eval_get(args, client):
    for e in client.datasets.custom_evals.list(args.dataset_id).items:
        print(f"custom_eval_id={e.custom_eval_id} status={e.status} score_before={e.score_before} "
              f"score_after={e.score_after} scored_rows={e.scored_rows}")


def cmd_combine(args, client):
    ids = args.dataset_ids
    issues = client.datasets.combine.validate(dataset_ids=ids).issues
    errors = [i for i in issues if i.level == "error"]
    for i in issues:
        print(f"  {i.level}: {i.message}")
    if errors:
        sys.exit("STOP: the datasets cannot be combined.")
    key = idem(args, "combine", ids, args.name)
    paid_step(args, "combine", "+".join(ids), f"name={args.name}", None,
              lambda: client.datasets.combine.create(dataset_ids=ids, name=args.name, idempotency_key=key), key)


def cmd_evaluate(args, client):
    ev = client.datasets.get_evaluation(args.dataset_id)
    q = ev.quality
    line = f"status={ev.status}"
    if q:
        line += f", quality {q.score_before} -> {q.score_after} (grade {q.grade_before} -> {q.grade_after})"
    print(line)
    append_log(f"**evaluate** `{args.dataset_id}`: {line}")


def cmd_status(args, client):
    status = (client.datasets.wait_for_completion(args.dataset_id) if args.wait
              else client.datasets.get_status(args.dataset_id))
    print(f"status={status.status} rows={status.row_count}")


def cmd_download(args, client):
    out = Path(args.out or DOWNLOADS / f"{args.dataset_id}.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    body = client.datasets.download(args.dataset_id, file_format="jsonl")
    body.write_to_file(out)               # the SDK streams the bytes into the file
    print("saved", out)


# ---- rows from a download -> the spec format
META_RE = re.compile(r"\b(label|scam_type|lang|country|channel|explanation_simple)\s*[:=]|"
                     r"\b(falsche_polizei|falsche_bank|neue_nummer|tech_support)\b|"
                     r"\blabel\W+(scam|harmless)\b", re.I)


def seed_lookup(path: Path | None) -> dict:
    """normalised seed text -> (seed_id, group), to find the seed of a row whose seed_id was lost."""
    if not path or not Path(path).exists():
        return {}
    return {normalise(r["text"]): (r.get("seed_id", ""), r.get("group", "")) for r in read_jsonl(Path(path))}


def to_spec_row(raw: dict, defaults: dict, text_column: str | None = None, seeds: dict | None = None) -> dict:
    """Turn one downloaded row into the row format of the spec (+ seed_id, group, translation_join_id)."""
    def first(names):
        for n in names:
            if isinstance(raw.get(n), str) and raw[n].strip():
                return n, raw[n].strip()
        return None, ""

    row = {k: raw.get(k) for k in build_seeds.FIELDS}
    row["_column"], row["text"] = first([text_column] if text_column else TEXT_COLUMNS)
    row["explanation_simple"] = first(EXPLAIN_COLUMNS)[1]
    code = raw.get("target_language_code")
    row["_translated"] = bool(code and code != "original")
    if row["_translated"]:                               # a translated or localized row
        parts = code.split("-")
        row["lang"] = parts[0].lower()
        if len(parts) > 1 and re.fullmatch(r"[A-Z]{2}", parts[-1]):
            row["country"] = parts[-1]
    for k, v in defaults.items():
        if not row.get(k):
            row[k] = v
    row["seed_id"] = str(raw.get("seed_id") or "")
    row["group"] = str(raw.get("group") or "")
    row["translation_join_id"] = str(raw.get("translation_join_id") or "")
    if not row["seed_id"] and seeds:                     # seed_id was lost: find it by the original text
        for name in ("original_prompt", "text"):
            if isinstance(raw.get(name), str) and normalise(raw[name]) in seeds:
                row["seed_id"], row["group"] = seeds[normalise(raw[name])]
                break
    if raw.get("rubric_score") not in (None, ""):
        row["rubric_score"] = float(raw["rubric_score"])
    return row


SCRIPTS = {"ru": r"[\u0400-\u04FF]", "uk": r"[\u0400-\u04FF]", "ar": r"[\u0600-\u06FF]",
           "de": r"[A-Za-z\u00C0-\u017F]", "en": r"[A-Za-z]", "pl": r"[A-Za-z\u00C0-\u017F]",
           "tr": r"[A-Za-z\u00C0-\u017F]"}


def wrong_script(text: str, lang: str) -> bool:
    """True if less than half of the letters are in the script the language uses."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True
    ok = sum(bool(re.match(SCRIPTS[lang], c)) for c in letters)
    return ok / len(letters) < 0.5


def cmd_filter(args, client=None):
    defaults = dict(d.split("=", 1) for d in args.default)
    seeds = seed_lookup(args.seeds if args.seeds else SEEDS)
    rows = [to_spec_row(r, defaults, args.text_column, seeds) for r in read_jsonl(Path(args.input))]
    originals = {r["translation_join_id"]: normalise(r["text"])      # source text of each translation group
                 for r in rows if r["translation_join_id"] and not r["_translated"]}
    kept, dropped = [], {}

    def drop(reason):
        dropped[reason] = dropped.get(reason, 0) + 1

    unscored = 0
    for row in rows:
        problems = build_seeds.validate_row(row)
        if problems:
            drop("invalid: " + problems[0].split(":")[0])
        elif META_RE.search(row["text"]):
            drop("metadata inside the text")
        elif wrong_script(row["text"], row["lang"]):
            drop("text in the wrong script for its lang")
        elif row["_translated"] and originals.get(row["translation_join_id"]) == normalise(row["text"]):
            drop("translation identical to its source")
        elif args.min_score is not None and "rubric_score" in row and row["rubric_score"] < args.min_score:
            drop(f"rubric score below {args.min_score}")
        elif args.min_score is not None and "rubric_score" not in row:
            unscored += 1
            if args.drop_unscored:
                drop("no rubric score")
            else:
                kept.append(row)
        else:
            kept.append(row)
    for r in kept:
        r.pop("_translated", None)
    write_jsonl(args.output, [{k: v for k, v in r.items() if k != "_column"} for r in kept])

    columns = {}
    for r in rows:
        columns[r["_column"]] = columns.get(r["_column"], 0) + 1
    print("text column used (rows per column):", json.dumps(columns))
    for r in kept[:3]:
        print("  sample:", r["text"][:100])
    stats = {"in": len(rows), "kept": len(kept), "dropped": dropped, "unscored_kept": 0 if args.drop_unscored else unscored}
    for key in ("lang", "label", "scam_type"):
        stats[key] = {}
        for r in kept:
            stats[key][r[key]] = stats[key].get(r[key], 0) + 1
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    append_log(f"**filter** `{Path(args.input).name}` -> `{Path(args.output).name}` "
               f"(text column: {json.dumps(columns)}): {json.dumps(stats, ensure_ascii=False)}")


def group_keys(rows: list[dict]) -> list[str]:
    """One key per row. Rows are in the same group if they share a seed_id, a group or a
    translation_join_id, also through a chain (union-find). Rows with none get their own group."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    tokens = []
    for r in rows:
        mine = [f"{n}:{r[n]}" for n in ("seed_id", "group", "translation_join_id") if r.get(n)]
        mine = mine or ["text:" + hashlib.sha256(normalise(r["text"]).encode()).hexdigest()]
        find(mine[0])
        for other in mine[1:]:
            parent[find(other)] = find(mine[0])
        tokens.append(mine[0])
    smallest = {}
    for x in parent:
        root = find(x)
        smallest[root] = min(x, smallest.get(root, x))
    return [smallest[find(tok)] for tok in tokens]


def is_val(key: str, val_percent: int) -> bool:
    return int(hashlib.sha256(key.encode()).hexdigest(), 16) % 100 < val_percent


def split_rows(rows: list[dict], val_percent: int = 10) -> tuple[list[dict], list[dict]]:
    train, val = [], []
    for row, key in zip(rows, group_keys(rows)):
        (val if is_val(key, val_percent) else train).append(row)
    return train, val


def cmd_export(args, client=None):
    rows = [r for path in args.input for r in read_jsonl(Path(path))]
    holdout = holdout_texts(args.allow_empty_holdout)
    first_label, conflicts = {}, set()
    for row in rows:                                          # the same text with two different labels
        k = (row["lang"], normalise(row["text"]))
        if first_label.setdefault(k, row["label"]) != row["label"]:
            conflicts.add(k)
    seen, kept, duplicates, held_out, conflicting = set(), [], 0, 0, 0
    for row in sorted(rows, key=lambda r: (r["lang"], normalise(r["text"]))):   # fixed order = deterministic
        problems = build_seeds.validate_row(row)
        if problems:
            sys.exit(f"STOP: invalid row {row.get('text', '')[:40]!r}: {problems[0]}. Run filter first.")
        key = (row["lang"], normalise(row["text"]))
        if key in conflicts:
            conflicting += 1
            continue
        if overlaps_holdout(row["text"], holdout):
            held_out += 1
            continue
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        kept.append(row)
    train, val = split_rows(kept, args.val_percent)
    out = Path(args.out_dir)
    strip = lambda rs: [{f: r[f] for f in build_seeds.FIELDS} for r in rs]
    write_jsonl(out / "train.jsonl", strip(train))
    write_jsonl(out / "val.jsonl", strip(val))
    stats = {"in": len(rows), "duplicates": duplicates, "conflicting_labels": conflicting,
             "holdout_overlap": held_out, "train": len(train), "val": len(val)}
    print(json.dumps(stats))
    if conflicting:
        print(f"WARNING: {len(conflicts)} text(s) came with two different labels; all their rows were dropped.")
    append_log(f"**export** -> `{out.name}/train.jsonl`, `val.jsonl`: {json.dumps(stats)}")


def cmd_native_check(args, client=None):
    rows = [r for path in args.input for r in read_jsonl(Path(path))]
    rng = random.Random(args.seed)
    cols = ["lang", "text", "label", "scam_type", "explanation_simple", "native_ok (yes/no)", "comment"]
    with open(args.out, "w", encoding="utf-8-sig", newline="") as f:     # utf-8-sig: Excel shows it right
        writer = csv.writer(f)
        writer.writerow(cols)
        for lang in sorted({r["lang"] for r in rows}):
            group = sorted((r for r in rows if r["lang"] == lang), key=lambda r: normalise(r["text"]))
            for r in rng.sample(group, min(args.per_lang, len(group))):
                writer.writerow([lang, r["text"], r["label"], r["scam_type"], r["explanation_simple"], "", ""])
    print("wrote", args.out)


# ---------------------------------------------------------------- command line
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)

    def add(name, func, help_, paid=False, dataset_id=True):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(func=func)
        if dataset_id:
            sp.add_argument("dataset_id")
        if paid:
            sp.add_argument("--run", action="store_true", help="really start it (default: estimate only)")
            sp.add_argument("--approved-credits", type=positive_number, help="most credits you accept; needed with --run")
            sp.add_argument("--again", action="store_true", help="allow a second real run of this step on this dataset")
            sp.add_argument("--idempotency-key", help="default: made from the settings")
        return sp

    sp = add("upload", cmd_upload, "upload seeds (holdout check first)", dataset_id=False)
    sp.add_argument("--file", default=str(SEEDS))
    sp.add_argument("--name", default="oma-schild-seeds")
    sp.add_argument("--run", action="store_true", help="really upload")
    sp.add_argument("--allow-empty-holdout", action="store_true", help="upload although holdout.json is empty")

    sp = add("augment", cmd_augment, "generate more rows like the seeds", paid=True)
    sp.add_argument("--similar-rows", type=int, default=DEFAULT_ROWS)
    sp.add_argument("--domain-rows", type=int, default=0, help="rows from Adaption's pool (other topics!)")
    sp.add_argument("--general-rows", type=int, default=0)

    sp = add("invent", cmd_invent, "invent rows from a description (harmless counter-examples)", paid=True, dataset_id=False)
    sp.add_argument("--rows", type=int, default=DEFAULT_ROWS)
    sp.add_argument("--name", default="oma-schild-harmless")
    sp.add_argument("--prompt", help="own description; default: harmless counter-examples")

    sp = add("translate", cmd_translate, "translate rows into more languages", paid=True)
    sp.add_argument("--languages", default="en,tr,ru,pl,ar,uk")
    sp.add_argument("--rows", type=int, default=DEFAULT_ROWS, help="new rows in total, spread over the languages")

    sp = add("localize", cmd_localize, "localize rows to country/language pairs", paid=True)
    sp.add_argument("--pairs", default="TR:tr,RU:ru,PL:pl,UA:uk,EG:ar", help="COUNTRY:language,...")
    sp.add_argument("--rows", type=int, default=DEFAULT_ROWS)

    sp = add("adapt", cmd_adapt, "clean up rows (same row count)", paid=True)
    sp.add_argument("--max-rows", type=int, default=DEFAULT_ROWS)

    add("evaluate", cmd_evaluate, "Adaption's quality evaluation (read only)")
    add("custom-eval", cmd_custom_eval, "run the rubric from rubric.md", paid=True)
    add("custom-eval-get", cmd_custom_eval_get, "show custom evals of a dataset (read only)")

    sp = add("combine", cmd_combine, "merge adapted datasets", paid=True, dataset_id=False)
    sp.add_argument("dataset_ids", nargs="+")
    sp.add_argument("--name", required=True)

    sp = add("status", cmd_status, "status of a dataset")
    sp.add_argument("--wait", action="store_true")
    sp = add("download", cmd_download, "download rows as jsonl")
    sp.add_argument("--out")

    sp = add("filter", cmd_filter, "normalise, check and drop bad rows", dataset_id=False)
    sp.add_argument("--input", required=True)
    sp.add_argument("--output", required=True)
    sp.add_argument("--min-score", type=float, help="drop rows whose rubric_score is lower")
    sp.add_argument("--drop-unscored", action="store_true")
    sp.add_argument("--text-column", help="read the text from this column (default: first of enhanced_prompt, original_prompt, text, prompt)")
    sp.add_argument("--seeds", help="seeds file used to find the seed of rows that lost their seed_id (default: data/seeds.jsonl)")
    sp.add_argument("--default", action="append", default=[], metavar="KEY=VALUE",
                    help="fill a missing column, e.g. --default label=harmless")

    sp = add("export", cmd_export, "dedupe, remove holdout overlap, split train/val", dataset_id=False)
    sp.add_argument("--input", nargs="+", required=True)
    sp.add_argument("--out-dir", default=str(OUT_DIR))
    sp.add_argument("--val-percent", type=int, default=10)
    sp.add_argument("--allow-empty-holdout", action="store_true", help="export although holdout.json is empty")

    sp = add("native-check", cmd_native_check, "CSV with random rows per language for native speakers", dataset_id=False)
    sp.add_argument("--input", nargs="+", default=None)
    sp.add_argument("--out", default=str(HERE / "native-check.csv"))
    sp.add_argument("--per-lang", type=int, default=20)
    sp.add_argument("--seed", type=int, default=1)
    return p


NO_CLIENT = {"filter", "export", "native-check"}


def main(argv=None, client=None) -> int:
    args = build_parser().parse_args(argv)
    if getattr(args, "run", False) and "approved_credits" in args and args.approved_credits is None:
        sys.exit("--run needs --approved-credits N (the most credits you accept for this step).")
    if args.command == "native-check" and not args.input:
        args.input = [str(OUT_DIR / "train.jsonl"), str(OUT_DIR / "val.jsonl")]
    if args.command == "upload" and not args.run:
        client = client or object()           # a dry run never touches the API
    elif args.command not in NO_CLIENT:
        client = client or make_client()
    args.func(args, client)
    return 0


if __name__ == "__main__":
    sys.exit(main())
