# How the dataset is built with Adaption

Status: **the pipeline is written and tested with a fake client. No real Adaption run has
been made yet.** All numbers about rows, credits and quality are "not measured yet".

Code: `data/adaption/pipeline.py` (sub-commands), tests: `data/adaption/test_pipeline.py`.
SDK: `adaption` 0.21.0, read from the installed source and docs.adaptionlabs.ai.

## The steps

```
data/examples.json (98)  +  data/seeds_extra.jsonl (the contestant's own cases, optional)
        │  python data/build_seeds.py            (rows in spec format, no personal data)
        ▼
data/seeds.jsonl
        │  pipeline.py upload                    (holdout check first, HARD FAIL on overlap)
        ▼
dataset A ── augment (similar_rows) ──► dataset B ── translate / localize ──► C
        invent (harmless counter-examples) ─────────────────────────────────► D
        │  adapt  (explanation_simple in plain language, dedupe)
        │  evaluate + custom-eval (rubric.md)
        │  combine
        ▼  download → filter → export → native-check
data/oma-schild-scam-calls/{train,val}.jsonl  (+ native-check.csv for native speakers)
```

Example (every paid command first only prints an estimate):

```
python data/build_seeds.py
python data/adaption/pipeline.py upload --run
python data/adaption/pipeline.py augment DATASET_ID                          # estimate
python data/adaption/pipeline.py augment DATASET_ID --run --approved-credits 20
python data/adaption/pipeline.py status NEW_ID --wait
python data/adaption/pipeline.py download NEW_ID
python data/adaption/pipeline.py filter --input data/adaption/downloads/NEW_ID.jsonl --output f.jsonl
python data/adaption/pipeline.py export --input f.jsonl
python data/adaption/pipeline.py native-check
```

| Command | SDK call | Estimate? |
|---|---|---|
| `upload` | `datasets.upload_file(path, name=)` | not paid (dry run unless `--run`) |
| `augment` | `datasets.augment(id, similar_rows=, estimate=)` | yes |
| `invent` | `datasets.invent(dataset_prompt=, rows=, name=, estimate=)` | yes |
| `translate` | `datasets.expand(id, rows=, languages=, estimate=)` (calls `translate`) | yes |
| `localize` | `datasets.expand(id, rows=, pairs=, estimate=)` (calls `localize`) | yes |
| `adapt` | `datasets.adapt(id, column_mapping=, recipe_specification=, job_specification=, brand_controls=, estimate=)` | yes |
| `evaluate` | `datasets.get_evaluation(id)` | read only |
| `custom-eval` | `datasets.custom_evals.create(id, judge_prompt=, name=)` | **no estimate in the SDK** |
| `combine` | `datasets.combine.validate(...)` then `.create(dataset_ids=, name=)` | **no estimate in the SDK** |
| `status` | `get_status` / `wait_for_completion` | read only |
| `download` | `datasets.download(id, file_format="jsonl")` | read only |

Default size of every step is **50 rows**. The adapt step keeps the text as it is
(`prompt_rephrase` off) and only writes `explanation_simple` in plain language, using
`label`, `scam_type`, `lang`, `country`, `channel` as context columns.

## Differences from our first plan

1. **`translate` and `localize` are own methods** with `sample_rate` plus `languages` / `pairs`
   (`datasets.translate`, `datasets.localize`), not options of `augment`. The pipeline uses the
   SDK helper `datasets.expand(rows=...)`, which turns "N new rows" into the right `sample_rate`.
2. **`augment(domain_rows=, general_rows=)` takes rows from Adaption's general pool**, which has
   nothing to do with scam calls. We only use `similar_rows` (rows written in the style of our
   seeds). `--domain-rows` / `--general-rows` exist but default to 0. Look at every row before use.
3. **`adapt` takes `column_mapping`, `recipe_specification`, `job_specification`, `brand_controls`;
   there is no `training_type="instruction_dataset"` need** (it is the default).
4. **Custom evaluation returns one average per sample** (`score_before`, `score_after`,
   `scored_rows`), not a score per row. "Drop rows below a rubric score" therefore works on an
   optional `rubric_score` column (for example from the native speakers), see `rubric.md`.
5. **No estimate exists for `custom_evals.create` and `combine.create`.** The tool says so,
   logs it and requires `--run --approved-credits N`.
6. **`datasets.publish` returns 501** (not implemented): upload to Hugging Face by hand.
7. **`seed_id` and `group`**: `seeds.jsonl` has two extra columns, `seed_id` (`ex-0001` …) and `group`. The final
   `train.jsonl` / `val.jsonl` have exactly the 7 spec columns.
8. `datasets.adapt(estimate=True)` also *saves* the settings on the dataset (documented by the
   SDK). That is free but not "nothing".

## Assumptions that are not tested against a real download yet

Nobody has downloaded a real result yet. `filter` is written for these column names and
reports a problem if rows end up invalid:

- Text is read from `enhanced_prompt`, then `original_prompt`, then `text`, then `prompt`.
  The explanation from `enhanced_completion`, then `explanation_simple`, `original_completion`,
  `completion`.
- After `translate` / `localize`, the language comes from `target_language_code`
  (`ru`, or `es-Latn-MX`: language `es`, country `MX`). Source rows say `original`.
  (Documented in "Expand your data".) Other columns (`label`, `scam_type`, `channel`) are
  expected to be kept. If Adaption drops them, use `filter --default KEY=VALUE`.
- **Split without leakage:** the group key is `seed_id` if the download has it, else
  `translation_join_id` (Adaption's own link between a row and its translations), else the text
  itself. The SDK says context columns "are kept in the dataset", so `seed_id` should survive;
  if it does not, the `translation_join_id` still keeps translations of one row together.
  Rows made by `augment` / `invent` are new rows without a seed: they get their own group, so
  a generated row can still be *similar* to a seed in the other split. That is a limit, not
  something the code can fix.
- `invent` rows have no `label` etc. columns. Use `filter --default label=harmless --default scam_type=none --default lang=de --default country=DE --default channel=call`.

## Seed notes (written with AI help)

`data/seed_notes.json` is read by `build_seeds.py`: per seed id a `group`, a `channel`, one
`scam_type` fix (ex-0048 is a shock call like its twin ex-0017) and the `explanation_simple`
text (the real tell of the scam, or why the message is harmless). Before, harmless rows were
all `call` and the explanations were generic. Now harmless rows use call, whatsapp and sms,
but `call` is still more common among scams (32 of 48). These notes were written by an AI
assistant. Someone from the team must read them.

## Rules that the code enforces

- `--approved-credits` must be a finite number above 0. The step aborts unless
  `estimate <= approved` (a missing or `nan` estimate aborts too).
- An estimate that returns a started run (dataset id, `estimate` not true) stops the program.
- **Ledger** (`data/adaption/ledger.json`): the same step on the same dataset runs only once,
  even with changed settings. A second run needs `--again`. A run that died after it started
  counts as run. A repeat with the same idempotency key is logged as a replay, not as new credits.
- Before the real call a line "about to start ... key ..." goes to the run log. The returned ids
  (dataset id, run id, custom eval id) are printed first; a failing log cannot hide them.
- `custom-eval` runs with `max_retries=0` (the API has no idempotency key there). If the
  connection breaks, look with `custom-eval-get DATASET_ID` before running again.
- `adapt` sends `language_expansion=None`: the SDK source says this clears an expansion saved
  in the dashboard, which would otherwise run (and be billed) too.
- The holdout guard fails closed: a missing, unreadable or malformed `holdout.json` stops
  everything (errors give row numbers, never text). An empty holdout blocks a real upload and
  `export` unless `--allow-empty-holdout`. `build_seeds.py` runs the same guard, and the free
  texts sent to Adaption (invent prompt, judge prompt, blueprint) are checked as well.
- `filter` rejects texts that contain metadata (`label:`, `scam_type`, ...), prints which text
  column it used with 3 samples (`--text-column` to choose), finds the seed of rows that lost
  their `seed_id` by their `original_prompt`, and drops translations identical to their source.
- Split groups: union-find over `seed_id`, `group` and `translation_join_id`. The seeds have a
  `group` column; German/English twins and near twins share one (see `data/seed_notes.json`).
  `export` drops all rows of a text that came with two different labels and reports the count.

### Basic rules



- No paid call without `--run --approved-credits N`. Estimates only, appended to `CREDITS.md`.
- A real run aborts if the fresh estimate is above N.
- Before `upload`: every row is compared with `data/holdout.json` (lower case, only letters and
  digits, or one text inside the other when it is 25+ characters). A match stops the program.
  `export` also drops such rows.
- Rows with phone numbers, IBANs or e-mail addresses are rejected (`build_seeds.validate_row`).
- Real runs get an idempotency key made from their settings, so a retry cannot be charged twice.

## Run log

Filled in by the program with every real step and every `filter` / `export`.
Nothing is written here by hand.

<!-- run log: new lines are added below this line -->
