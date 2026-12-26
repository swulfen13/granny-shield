"""Tests for the pipeline. No network: a fake client records every call.

Run:  python -m pytest data/adaption/test_pipeline.py
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import build_seeds  # noqa: E402
import pipeline  # noqa: E402


# ---------------------------------------------------------------- the fake SDK
class FakeDatasets:
    def __init__(self, credits=12.0):
        self.calls = []            # (name, kwargs)
        self.credits = credits
        self.estimate_started = False
        self.on_real = None        # called right before a real (non-estimate) call
        self.custom_evals = NS(create=lambda *a, **k: self._rec("custom_evals.create", k, NS(custom_eval_id="ce1")),
                               list=lambda *a, **k: self._rec("custom_evals.list", {"estimate": True}, NS(items=[
                                   NS(custom_eval_id="ce1", status="succeeded", score_before=3.0, score_after=4.0, scored_rows=10)])))
        self.combine = NS(validate=lambda **k: self._rec("combine.validate", k, NS(issues=[])),
                          create=lambda **k: self._rec("combine.create", k, NS(dataset_id="ds_combined")))

    def _rec(self, name, kw, result):
        if self.on_real and not kw.get("estimate"):
            self.on_real()
        self.calls.append((name, kw))
        return result

    def _paid(self, name, kw):
        if self.on_real and not kw.get("estimate"):
            self.on_real()
        self.calls.append((name, kw))
        if kw.get("estimate"):
            # estimate_started: a broken API that starts a run although we asked for an estimate
            return NS(estimated_credits_consumed=self.credits, estimate=not self.estimate_started,
                      dataset_id="ds_oops" if self.estimate_started else None)
        return NS(estimated_credits_consumed=self.credits, estimate=False, dataset_id="ds_new", run_id="run_7")

    def augment(self, dataset_id, **kw): return self._paid("augment", kw)
    def expand(self, dataset_id, **kw): return self._paid("expand", kw)
    def adapt(self, dataset_id, **kw): return self._paid("adapt", kw)

    def invent(self, **kw):
        self.calls.append(("invent", kw))
        if kw.get("estimate"):
            return NS(estimated_credits=self.credits, estimate=True, id=None)
        return NS(estimated_credits=self.credits, estimate=False, id="ds_invented")

    def upload_file(self, path, name=None):
        self.calls.append(("upload_file", {"path": path}))
        return NS(dataset_id="ds_uploaded", status="awaiting_input")

    def real_calls(self):
        """Every call that could cost credits or change something."""
        return [n for n, kw in self.calls if not kw.get("estimate") and n != "combine.validate"]


class FakeClient:
    def __init__(self, credits=12.0):
        self.datasets = FakeDatasets(credits)
        self.options = []

    def with_options(self, **kw):
        self.options.append(kw)
        return self


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Point every path of the pipeline at a temp folder."""
    monkeypatch.setattr(pipeline, "CREDITS_MD", tmp_path / "CREDITS.md")
    monkeypatch.setattr(pipeline, "PIPELINE_MD", tmp_path / "PIPELINE.md")
    monkeypatch.setattr(pipeline, "HOLDOUT", tmp_path / "holdout.json")
    monkeypatch.setattr(pipeline, "LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(pipeline, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setattr(pipeline, "RUBRIC_MD", HERE / "rubric.md")
    monkeypatch.delenv("ADAPTION_API_KEY", raising=False)
    (tmp_path / "holdout.json").write_text(json.dumps([{"text": "Ein Holdout-Satz nur für die Tests."}]), encoding="utf-8")
    return tmp_path


def row(text, lang="de", label="scam", seed_id="", **kw):
    r = {"text": text, "lang": lang, "country": "DE", "channel": "call", "label": label,
         "scam_type": "enkeltrick" if label == "scam" else "none",
         "explanation_simple": "Ein Satz.", "seed_id": seed_id}
    r.update(kw)
    return r


PAID_COMMANDS = [
    ["augment", "ds1"],
    ["invent"],
    ["translate", "ds1"],
    ["localize", "ds1"],
    ["adapt", "ds1"],
    ["custom-eval", "ds1"],
    ["combine", "ds1", "ds2", "--name", "all"],
]


# ---------------------------------------------------------------- paid steps
@pytest.mark.parametrize("cmd", PAID_COMMANDS)
def test_no_paid_call_without_flags(env, cmd):
    client = FakeClient()
    pipeline.main(cmd, client)
    assert client.datasets.real_calls() == []                 # only estimates (or nothing)
    assert "estimate only" in (env / "CREDITS.md").read_text(encoding="utf-8")
    assert not (env / "PIPELINE.md").exists()                 # nothing was run, nothing logged


@pytest.mark.parametrize("cmd", PAID_COMMANDS)
def test_run_without_approved_credits_stops_before_any_call(env, cmd):
    client = FakeClient()
    with pytest.raises(SystemExit):
        pipeline.main(cmd + ["--run"], client)
    assert client.datasets.calls == []


@pytest.mark.parametrize("cmd", [c for c in PAID_COMMANDS if c[0] not in ("custom-eval", "combine")])
def test_abort_when_estimate_is_above_budget(env, cmd):
    client = FakeClient(credits=40)
    with pytest.raises(SystemExit) as stop:
        pipeline.main(cmd + ["--run", "--approved-credits", "10"], client)
    assert "not within" in str(stop.value)
    assert client.datasets.real_calls() == []
    assert "ABORTED" in (env / "CREDITS.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("cmd", [c for c in PAID_COMMANDS if c[0] not in ("custom-eval", "combine")])
def test_real_run_inside_budget_starts_once_and_is_logged(env, cmd):
    client = FakeClient(credits=8)
    pipeline.main(cmd + ["--run", "--approved-credits", "10"], client)
    assert len(client.datasets.real_calls()) == 1
    log = (env / "PIPELINE.md").read_text(encoding="utf-8")
    assert "ds_new" in log or "ds_invented" in log


def test_steps_without_estimate_need_explicit_flag_and_say_so(env):
    client = FakeClient()
    pipeline.main(["custom-eval", "ds1"], client)
    assert client.datasets.calls == []
    assert "no estimate offered by the SDK" in (env / "CREDITS.md").read_text(encoding="utf-8")
    pipeline.main(["custom-eval", "ds1", "--run", "--approved-credits", "5"], client)
    assert client.datasets.real_calls() == ["custom_evals.create"]
    assert "judge" not in client.datasets.calls[0][1]["judge_prompt"][:5]    # the fence is cut off


def test_translate_uses_row_count_and_languages(env):
    client = FakeClient()
    pipeline.main(["translate", "ds1", "--languages", "ru,pl", "--rows", "30"], client)
    name, kw = client.datasets.calls[0]
    assert name == "expand" and kw["languages"] == ["ru", "pl"] and kw["rows"] == 30 and kw["estimate"] is True


def test_api_key_from_env_file_is_never_printed(env, capsys):
    (env / ".env").write_text('# comment\nOTHER=1\nADAPTION_API_KEY="secret-key-123"\n', encoding="utf-8")
    assert pipeline.load_api_key() == "secret-key-123"
    pipeline.main(["augment", "ds1"], FakeClient())
    out = capsys.readouterr()
    assert "secret-key-123" not in out.out + out.err
    assert "secret-key-123" not in (env / "CREDITS.md").read_text(encoding="utf-8")


# ---------------------------------------------------------------- holdout guard
def test_upload_hard_fails_on_holdout_overlap_even_in_dry_run(env):
    (env / "holdout.json").write_text(json.dumps([{"text": "Hallo Oma, ich bin's! Schick Geld.", "source": "x"}]),
                                      encoding="utf-8")
    seeds = env / "seeds.jsonl"
    pipeline.write_jsonl(seeds, [row("Ganz anderer Text für den Test."),
                                 row("HALLO OMA ich bin's -- schick Geld!")])   # same text, other case and marks
    client = FakeClient()
    for extra in ([], ["--run"]):
        with pytest.raises(SystemExit) as stop:
            pipeline.main(["upload", "--file", str(seeds)] + extra, client)
        assert "holdout" in str(stop.value)
    assert client.datasets.calls == []


def test_upload_works_when_clean(env):
    seeds = env / "seeds.jsonl"
    pipeline.write_jsonl(seeds, [row("Ein Text.")])
    client = FakeClient()
    pipeline.main(["upload", "--file", str(seeds)], client)
    assert client.datasets.calls == []                         # dry run
    pipeline.main(["upload", "--file", str(seeds), "--run"], client)
    assert client.datasets.real_calls() == ["upload_file"]


def test_export_drops_holdout_rows(env, tmp_path):
    (env / "holdout.json").write_text(json.dumps(["Dieser Satz steht im Holdout und darf nie ins Training."]),
                                      encoding="utf-8")
    src = tmp_path / "in.jsonl"
    pipeline.write_jsonl(src, [row("Dieser Satz steht im Holdout und darf nie ins Training!", seed_id="a"),
                               row("Ein anderer Satz.", seed_id="b")])
    pipeline.main(["export", "--input", str(src), "--out-dir", str(tmp_path / "out")])
    texts = [r["text"] for f in ("train", "val") for r in pipeline.read_jsonl(tmp_path / "out" / f"{f}.jsonl")]
    assert texts == ["Ein anderer Satz."]


# ---------------------------------------------------------------- seeds
def test_seeds_build_is_valid_and_deterministic():
    a = build_seeds.build()
    b = build_seeds.build()
    assert a == b
    assert len(a) >= 98
    for r in a:
        assert build_seeds.validate_row(r) == [], r
    assert {r["label"] for r in a} == {"scam", "harmless"}
    assert all(r["scam_type"] == "none" for r in a if r["label"] == "harmless")


def test_seeds_file_matches_examples_and_not_holdout():
    path = build_seeds.OUT
    if not path.exists():
        pytest.skip("run python data/build_seeds.py first")
    rows = pipeline.read_jsonl(path)
    examples = json.loads(build_seeds.EXAMPLES.read_text(encoding="utf-8"))
    def invented(text):                       # the same place/domain swaps as build_seeds.py
        for real, fake in build_seeds.REPLACEMENTS.items():
            text = text.replace(real, fake)
        return text
    assert [r["text"] for r in rows[:len(examples)]] == [invented(e["text"].strip()) for e in examples]
    holdout = pipeline.holdout_texts() if build_seeds.HERE / "holdout.json" == pipeline.HOLDOUT else []
    assert not [r for r in rows if pipeline.overlaps_holdout(r["text"], holdout)]


@pytest.mark.parametrize("bad", [
    "Ruf mich an unter 0171 2345678", "Meine IBAN ist DE89 3704 0044 0532 0130 00",
    "Schreib an oma.mueller@example.com", "Call +49 151 12345678", "اتصل بي ٠١٧١٢٣٤٥٦٧٨٩",
])
def test_personal_data_is_rejected(bad):
    assert build_seeds.validate_row(row(bad)) != []


def test_amounts_and_prices_are_not_personal_data():
    assert build_seeds.validate_row(row("Ich brauche 30000 Euro und 1,99 Euro Zoll.")) == []


def test_validate_row_catches_label_mismatch():
    assert build_seeds.validate_row(row("x text", label="scam", scam_type="none")) != []
    assert build_seeds.validate_row(row("x text", label="harmless", scam_type="phishing")) != []
    assert build_seeds.validate_row(row("x text", lang="xx")) != []


def test_extra_seeds_are_merged_and_checked(tmp_path):
    (tmp_path / "h.json").write_text("[]", encoding="utf-8")
    ex = tmp_path / "e.json"
    ex.write_text(json.dumps([{"lang": "de", "scam": False, "type": "alltag", "text": "Bis morgen, Oma!"}]), encoding="utf-8")
    extra = tmp_path / "x.jsonl"
    good = row("Eine eigene Zeile.")
    del good["seed_id"]
    extra.write_text(json.dumps(good) + "\n", encoding="utf-8")
    fake = lambda text, lang: {"signals": [{"explanation": "Grund", "weight": 1}]}
    rows = build_seeds.build(ex, extra, analyze=fake, notes_path=None, holdout_path=tmp_path / "h.json")
    assert [r["seed_id"] for r in rows] == ["ex-0001", "extra-0001"]
    extra.write_text(json.dumps(row("Ruf an: 0171 2345678")) + "\n", encoding="utf-8")
    with pytest.raises(ValueError):
        build_seeds.build(ex, extra, analyze=fake, notes_path=None, holdout_path=tmp_path / "h.json")


# ---------------------------------------------------------------- filter / split / export
def test_filter_normalises_downloads_and_drops_bad_rows(env, tmp_path):
    src = tmp_path / "dl.jsonl"
    base = {"lang": "de", "country": "DE", "channel": "call", "label": "scam", "scam_type": "phishing"}
    pipeline.write_jsonl(src, [
        {**base, "enhanced_prompt": "Ihr Paket wartet, zahlen Sie hier.", "enhanced_completion": "Ein Link und Geld.", "seed_id": "s1"},
        {**base, "target_language_code": "ru-Cyrl-RU", "enhanced_prompt": "Ваша посылка ждёт, оплатите здесь.",
         "enhanced_completion": "Ссылка и деньги.", "seed_id": "s1"},
        {**base, "target_language_code": "ru", "enhanced_prompt": "Your parcel is waiting.", "enhanced_completion": "Latin text in a Russian row."},
        {**base, "enhanced_prompt": "Ruf 0171 2345678 an", "enhanced_completion": "Nummer."},
        {**base, "enhanced_prompt": "Schlecht bewertet.", "enhanced_completion": "Ok.", "rubric_score": 2},
        {**base, "enhanced_prompt": "Gut bewertet.", "enhanced_completion": "Ok.", "rubric_score": 5},
    ])
    out = tmp_path / "f.jsonl"
    pipeline.main(["filter", "--input", str(src), "--output", str(out), "--min-score", "4"])
    rows = pipeline.read_jsonl(out)
    assert [r["text"] for r in rows] == ["Ihr Paket wartet, zahlen Sie hier.", "Ваша посылка ждёт, оплатите здесь.", "Gut bewertet."]
    assert rows[1]["lang"] == "ru" and rows[1]["country"] == "RU" and rows[1]["seed_id"] == "s1"


def test_filter_default_fills_missing_columns(env, tmp_path):
    src = tmp_path / "inv.jsonl"
    pipeline.write_jsonl(src, [{"enhanced_prompt": "Der Arzt erinnert an Ihren Termin.", "enhanced_completion": "Normale Erinnerung."}])
    out = tmp_path / "f.jsonl"
    pipeline.main(["filter", "--input", str(src), "--output", str(out), "--default", "lang=de", "--default", "country=DE",
                   "--default", "channel=call", "--default", "label=harmless", "--default", "scam_type=none"])
    assert len(pipeline.read_jsonl(out)) == 1


def test_split_keeps_one_seed_together_and_is_deterministic():
    rows = []
    for s in range(200):
        for lang in ("de", "ru", "pl", "ar"):
            rows.append(row(f"text {s} {lang}", lang=lang, seed_id=f"seed-{s}"))
    train, val = pipeline.split_rows(rows, 10)
    assert {r["seed_id"] for r in train}.isdisjoint({r["seed_id"] for r in val})
    assert 5 <= len({r["seed_id"] for r in val}) <= 40
    assert pipeline.split_rows(rows, 10) == (train, val)
    assert len(train) + len(val) == len(rows)


def test_export_has_no_leakage_and_only_spec_columns(env, tmp_path):
    rows = [row(f"satz {s} {lang}", lang=lang, seed_id=f"s{s}") for s in range(120) for lang in ("de", "tr", "uk")]
    rows.append(row("satz 1 de", seed_id="other"))             # exact duplicate -> dropped
    src = tmp_path / "in.jsonl"
    pipeline.write_jsonl(src, rows)
    out = tmp_path / "out"
    pipeline.main(["export", "--input", str(src), "--out-dir", str(out)])
    train, val = pipeline.read_jsonl(out / "train.jsonl"), pipeline.read_jsonl(out / "val.jsonl")
    seed_of = {r["text"]: r["seed_id"] for r in rows}
    assert {seed_of[r["text"]] for r in train}.isdisjoint({seed_of[r["text"]] for r in val})
    assert len(train) + len(val) == 360
    assert set(train[0]) == set(build_seeds.FIELDS)
    first = (out / "train.jsonl").read_bytes()
    pipeline.main(["export", "--input", str(src), "--out-dir", str(out)])
    assert (out / "train.jsonl").read_bytes() == first          # same input -> same files


def test_native_check_has_20_rows_per_language(env, tmp_path):
    rows = [row(f"t {i} {lang}", lang=lang, seed_id=str(i)) for lang in ("de", "ru") for i in range(30)]
    rows += [row(f"kurz {i}", lang="pl") for i in range(5)]
    src = tmp_path / "in.jsonl"
    pipeline.write_jsonl(src, rows)
    csv_path = tmp_path / "n.csv"
    pipeline.main(["native-check", "--input", str(src), "--out", str(csv_path)])
    import csv
    lines = list(csv.DictReader(open(csv_path, encoding="utf-8-sig")))
    counts = {}
    for l in lines:
        counts[l["lang"]] = counts.get(l["lang"], 0) + 1
    assert counts == {"de": 20, "ru": 20, "pl": 5}


# ================================================================ review fixes
# ---- 1. budget: nan / inf / 0 must not bypass the cap
@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "0", "-5"])
def test_approved_credits_must_be_finite_and_positive(env, bad):
    client = FakeClient(credits=999)
    with pytest.raises(SystemExit):
        pipeline.main(["augment", "ds1", "--run", "--approved-credits", bad], client)
    assert client.datasets.calls == []


def test_nan_estimate_aborts_a_real_run(env):
    client = FakeClient(credits=float("nan"))
    with pytest.raises(SystemExit):
        pipeline.main(["augment", "ds1", "--run", "--approved-credits", "10"], client)
    assert client.datasets.real_calls() == []


def test_estimate_that_started_a_run_is_an_error(env):
    client = FakeClient()
    client.datasets.estimate_started = True
    with pytest.raises(SystemExit) as stop:
        pipeline.main(["augment", "ds1"], client)
    assert "ds_oops" in str(stop.value)


# ---- 2. holdout guard fails closed
def set_holdout(env, content):
    (env / "holdout.json").write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))


@pytest.mark.parametrize("content", ['{"a": 1}', '[{"txt": "GEHEIMER SATZ"}]', '[42]', '[{"text": ""}]', "not json"])
def test_malformed_holdout_stops_everything_without_leaking_text(env, content):
    set_holdout(env, content)
    seeds = env / "s.jsonl"
    pipeline.write_jsonl(seeds, [row("Ein Text.")])
    with pytest.raises(SystemExit) as stop:
        pipeline.main(["upload", "--file", str(seeds)], FakeClient())
    assert "GEHEIMER" not in str(stop.value)


def test_missing_holdout_stops(env):
    (env / "holdout.json").unlink()
    seeds = env / "s.jsonl"
    pipeline.write_jsonl(seeds, [row("Ein Text.")])
    with pytest.raises(SystemExit):
        pipeline.main(["upload", "--file", str(seeds)], FakeClient())


def test_holdout_with_bom_is_read(env):
    set_holdout(env, b"\xef\xbb\xbf" + json.dumps([{"text": "Geheimer Holdout Satz hier."}]).encode("utf-8"))
    seeds = env / "s.jsonl"
    pipeline.write_jsonl(seeds, [row("Geheimer Holdout Satz hier.")])
    with pytest.raises(SystemExit) as stop:
        pipeline.main(["upload", "--file", str(seeds)], FakeClient())
    assert "Geheimer" not in str(stop.value) and "[1]" in str(stop.value)      # row number, never the text


def test_empty_holdout_blocks_real_upload_and_export_without_flag(env):
    set_holdout(env, "[]")
    seeds = env / "s.jsonl"
    pipeline.write_jsonl(seeds, [row("Ein Text.", seed_id="a")])
    client = FakeClient()
    with pytest.raises(SystemExit):
        pipeline.main(["upload", "--file", str(seeds), "--run"], client)
    with pytest.raises(SystemExit):
        pipeline.main(["export", "--input", str(seeds), "--out-dir", str(env / "o")])
    assert client.datasets.calls == []
    pipeline.main(["upload", "--file", str(seeds), "--run", "--allow-empty-holdout"], client)
    pipeline.main(["export", "--input", str(seeds), "--out-dir", str(env / "o"), "--allow-empty-holdout"])
    assert client.datasets.real_calls() == ["upload_file"]


def test_holdout_guard_in_build_seeds(tmp_path):
    ex = tmp_path / "e.json"
    ex.write_text(json.dumps([{"lang": "de", "scam": False, "type": "alltag", "text": "Bis morgen, Oma!"}]), encoding="utf-8")
    h = tmp_path / "h.json"
    fake = lambda text, lang: {"signals": []}
    h.write_text(json.dumps([{"text": "bis morgen oma"}]), encoding="utf-8")
    with pytest.raises(ValueError) as err:
        build_seeds.build(ex, tmp_path / "none.jsonl", analyze=fake, notes_path=None, holdout_path=h)
    assert "holdout" in str(err.value)
    h.write_text("oops", encoding="utf-8")
    with pytest.raises(ValueError):
        build_seeds.build(ex, tmp_path / "none.jsonl", analyze=fake, notes_path=None, holdout_path=h)


def test_free_text_sent_to_adaption_is_checked_against_holdout(env):
    set_holdout(env, json.dumps([{"text": "Dieser lange Holdout Satz darf nirgends auftauchen."}]))
    client = FakeClient()
    with pytest.raises(SystemExit):
        pipeline.main(["invent", "--prompt", "Schreibe: Dieser lange Holdout Satz darf nirgends auftauchen. Danke"], client)
    assert client.datasets.calls == []


# ---- 3. ids are never lost after paying
def test_about_to_start_is_logged_before_the_call_and_id_survives_log_failure(env, capsys, monkeypatch):
    client = FakeClient(credits=5)
    seen = {}
    client.datasets.on_real = lambda: seen.update(log=(env / "PIPELINE.md").read_text(encoding="utf-8"))
    pipeline.main(["adapt", "ds1", "--run", "--approved-credits", "10"], client)
    assert "about to start" in seen["log"] and "key" in seen["log"]
    assert "run_7" in (env / "PIPELINE.md").read_text(encoding="utf-8")      # adapt: run_id is logged
    # now the log breaks after the call: the id must still be printed
    monkeypatch.setattr(pipeline, "LEDGER", env / "l2.json")
    calls = {"n": 0}
    real = pipeline.append_log

    def flaky(text):
        calls["n"] += 1
        if "about to start" not in text:
            raise OSError("disk full")
        real(text)
    monkeypatch.setattr(pipeline, "append_log", flaky)
    capsys.readouterr()
    pipeline.main(["augment", "ds9", "--run", "--approved-credits", "10"], client)
    assert "ds_new" in capsys.readouterr().out


def test_custom_eval_id_is_logged_and_no_retries(env):
    client = FakeClient()
    pipeline.main(["custom-eval", "ds1", "--run", "--approved-credits", "5"], client)
    assert {"max_retries": 0} in client.options
    assert "ce1" in (env / "PIPELINE.md").read_text(encoding="utf-8")


def test_custom_eval_get_is_read_only(env, capsys):
    client = FakeClient()
    pipeline.main(["custom-eval-get", "ds1"], client)
    assert client.datasets.real_calls() == []
    assert "ce1" in capsys.readouterr().out


def test_upload_id_is_logged(env):
    seeds = env / "s.jsonl"
    pipeline.write_jsonl(seeds, [row("Ein Text.")])
    pipeline.main(["upload", "--file", str(seeds), "--run"], FakeClient())
    assert "ds_uploaded" in (env / "PIPELINE.md").read_text(encoding="utf-8")


# ---- 5. a second real run needs --again
def test_second_run_of_same_step_and_dataset_is_refused_even_with_new_settings(env):
    client = FakeClient(credits=5)
    pipeline.main(["augment", "ds1", "--run", "--approved-credits", "10"], client)
    with pytest.raises(SystemExit) as stop:
        pipeline.main(["augment", "ds1", "--similar-rows", "70", "--run", "--approved-credits", "10"], client)
    assert "--again" in str(stop.value)
    assert len(client.datasets.real_calls()) == 1
    pipeline.main(["augment", "ds1", "--similar-rows", "70", "--run", "--approved-credits", "10", "--again"], client)
    assert len(client.datasets.real_calls()) == 2
    pipeline.main(["augment", "ds2", "--run", "--approved-credits", "10"], client)      # other dataset: fine


def test_run_that_failed_after_start_still_counts_as_run(env):
    client = FakeClient(credits=5)
    client.datasets.on_real = lambda: (_ for _ in ()).throw(ConnectionError("timeout"))
    with pytest.raises(ConnectionError):
        pipeline.main(["augment", "ds1", "--run", "--approved-credits", "10"], client)
    client.datasets.on_real = None
    with pytest.raises(SystemExit) as stop:
        pipeline.main(["augment", "ds1", "--run", "--approved-credits", "10"], client)
    assert "--again" in str(stop.value)


def test_replay_with_same_key_is_not_counted_twice(env):
    client = FakeClient(credits=5)
    args = ["augment", "ds1", "--run", "--approved-credits", "10", "--idempotency-key", "k1"]
    pipeline.main(args, client)
    pipeline.main(args + ["--again"], client)
    text = (env / "CREDITS.md").read_text(encoding="utf-8")
    assert text.count("started, approved") == 1 and "replay" in text


# ---- 6. adapt clears a dashboard-saved expansion
def test_adapt_clears_saved_language_expansion(env):
    client = FakeClient()
    pipeline.main(["adapt", "ds1"], client)
    assert client.datasets.calls[0][1]["language_expansion"] is None


# ---- 9. invent asks for German
def test_invent_prompt_asks_for_german():
    assert "German" in pipeline.HARMLESS_PROMPT and "Deutsch" in pipeline.HARMLESS_PROMPT


# ---- 8. split groups: seed twins and translations
def test_union_find_groups_chain_through_group_and_join_id():
    rows = [row("a", seed_id="s1", group="g1"), row("b", seed_id="s2", group="g1"),
            row("c", seed_id="", group="", translation_join_id="j1"),
            row("d", seed_id="s2", group="", translation_join_id="j1"),
            row("e", seed_id="s9")]
    keys = pipeline.group_keys(rows)
    assert keys[0] == keys[1] == keys[2] == keys[3] != keys[4]


def test_seed_twins_land_on_the_same_side():
    seeds = build_seeds.build()
    train, val = pipeline.split_rows(seeds, 30)
    side = {r["seed_id"]: "val" for r in val}
    side.update({r["seed_id"]: "train" for r in train})
    for a, b in [(42, 24), (43, 26), (44, 36), (47, 7), (97, 65), (95, 52), (94, 68), (98, 54), (93, 61), (48, 17)]:
        assert side[f"ex-{a:04d}"] == side[f"ex-{b:04d}"], (a, b)


def test_filter_maps_downloaded_rows_back_to_seeds_by_original_text(env, tmp_path):
    seeds = tmp_path / "seeds.jsonl"
    pipeline.write_jsonl(seeds, [row("Original Satz eins.", seed_id="ex-9", group="g9")])
    src = tmp_path / "dl.jsonl"
    pipeline.write_jsonl(src, [{"original_prompt": "Original Satz eins.", "enhanced_prompt": "Umformulierter Satz eins.",
                                "enhanced_completion": "Ein Satz.", "lang": "de", "country": "DE", "channel": "call",
                                "label": "scam", "scam_type": "phishing"}])
    out = tmp_path / "f.jsonl"
    pipeline.main(["filter", "--input", str(src), "--output", str(out), "--seeds", str(seeds)])
    r = pipeline.read_jsonl(out)[0]
    assert r["seed_id"] == "ex-9" and r["group"] == "g9"


# ---- 10. filter: metadata in text, text column
def test_filter_rejects_metadata_in_text_and_reports_column(env, tmp_path, capsys):
    src = tmp_path / "dl.jsonl"
    base = {"lang": "de", "country": "DE", "channel": "call", "label": "scam", "scam_type": "phishing", "enhanced_completion": "Grund."}
    pipeline.write_jsonl(src, [{**base, "enhanced_prompt": "label: scam, Ihr Paket wartet"},
                               {**base, "enhanced_prompt": "Text mit scam_type falsche_polizei drin"},
                               {**base, "enhanced_prompt": "Ihr Paket wartet wirklich."}])
    out = tmp_path / "f.jsonl"
    pipeline.main(["filter", "--input", str(src), "--output", str(out)])
    assert len(pipeline.read_jsonl(out)) == 1
    shown = capsys.readouterr().out
    assert "enhanced_prompt" in shown and "Ihr Paket wartet wirklich." in shown


def test_filter_text_column_option(env, tmp_path):
    src = tmp_path / "dl.jsonl"
    pipeline.write_jsonl(src, [{"lang": "de", "country": "DE", "channel": "call", "label": "scam", "scam_type": "phishing",
                                "enhanced_prompt": "Eins.", "my_col": "Zwei hier.", "enhanced_completion": "Grund."}])
    out = tmp_path / "f.jsonl"
    pipeline.main(["filter", "--input", str(src), "--output", str(out), "--text-column", "my_col"])
    assert pipeline.read_jsonl(out)[0]["text"] == "Zwei hier."


def test_filter_drops_translation_identical_to_source(env, tmp_path):
    src = tmp_path / "dl.jsonl"
    base = {"lang": "de", "country": "DE", "channel": "call", "label": "scam", "scam_type": "phishing",
            "enhanced_completion": "Grund.", "translation_join_id": "j1"}
    pipeline.write_jsonl(src, [{**base, "target_language_code": "original", "enhanced_prompt": "Ihr Paket wartet."},
                               {**base, "target_language_code": "pl", "enhanced_prompt": "Ihr Paket wartet."}])
    out = tmp_path / "f.jsonl"
    pipeline.main(["filter", "--input", str(src), "--output", str(out)])
    assert len(pipeline.read_jsonl(out)) == 1


# ---- minor
@pytest.mark.parametrize("line", ['export ADAPTION_API_KEY=abc123', 'ADAPTION_API_KEY=abc123 # my key',
                                  '\ufeffADAPTION_API_KEY="abc123" # c', "ADAPTION_API_KEY='abc123'"])
def test_env_parser_variants(env, line):
    (env / ".env").write_text("X=1\n" + line.lstrip("\ufeff") + "\n", encoding="utf-8")
    assert pipeline.load_api_key() == "abc123"
    (env / ".env").write_bytes(("\ufeff" + line.lstrip("\ufeff") + "\n").encode("utf-8"))
    assert pipeline.load_api_key() == "abc123"


def test_export_reports_and_drops_conflicting_labels(env, tmp_path, capsys):
    a = row("Gleicher Satz.", seed_id="a")
    b = row("Gleicher Satz.", seed_id="b", label="harmless")
    src = tmp_path / "in.jsonl"
    pipeline.write_jsonl(src, [a, b, row("Anderer Satz.", seed_id="c")])
    pipeline.main(["export", "--input", str(src), "--out-dir", str(tmp_path / "o")])
    texts = [r["text"] for f in ("train", "val") for r in pipeline.read_jsonl(tmp_path / "o" / f"{f}.jsonl")]
    assert texts == ["Anderer Satz."]
    assert "conflicting_labels" in capsys.readouterr().out


def test_unknown_type_gives_readable_error(tmp_path):
    ex = tmp_path / "e.json"
    ex.write_text(json.dumps([{"lang": "de", "scam": True, "type": "wasauchimmer", "text": "x y z"}]), encoding="utf-8")
    (tmp_path / "h.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError) as err:
        build_seeds.build(ex, tmp_path / "n.jsonl", analyze=lambda t, l: {}, notes_path=None, holdout_path=tmp_path / "h.json")
    assert "wasauchimmer" in str(err.value) and "TYPE_MAP" in str(err.value)


# ---- 11-14: notes, channels, fictional places
def seeds_by_id():
    return {r["seed_id"]: r for r in build_seeds.build()}


def test_seed_notes_fix_channels_and_explanations():
    s = seeds_by_id()
    harmless = [r for r in s.values() if r["label"] == "harmless"]
    assert len({r["channel"] for r in harmless}) >= 3          # channel must not give the label away
    assert "ohne Geldforderung" not in s["ex-0087"]["explanation_simple"]
    assert s["ex-0048"]["scam_type"] == s["ex-0017"]["scam_type"] == "schockanruf"
    for n in (7, 22, 27, 29, 30, 47):
        assert s[f"ex-{n:04d}"]["channel"] == "sms"
    for r in harmless:                                         # every harmless row explains itself
        assert r["explanation_simple"] not in build_seeds.FALLBACK.values()
    generic = "Es geht um Geld oder Wertsachen."
    assert not [r for r in s.values() if r["explanation_simple"] == generic]


def test_seeds_have_no_real_town_hospital_or_domains():
    text = json.dumps(list(seeds_by_id().values()), ensure_ascii=False)
    for real in ("Rechts der Isar", "bit.ly", "tinyurl", "sparkasse-sicherheit.info", "paypal-check.net",
                 "dhl-paket-info.com", "gewinn-jetzt.de"):
        assert real not in text
    assert ".example" in text
