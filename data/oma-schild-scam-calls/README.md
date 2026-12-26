---
# TEMPLATE. Fill the TODO markers before publishing on Hugging Face.
pretty_name: Oma-Schild Scam Calls
license: cc-by-4.0
task_categories:
  - text-classification
language:           # TODO: keep only the languages that are really in train.jsonl
  - de
  - en
  - tr
  - ru
  - pl
  - ar
  - uk
tags:
  - scam-detection
  - fraud
  - elder-protection
  - synthetic
  - multilingual
size_categories:
  - n<1K              # TODO: set after the final export, e.g. 1K<n<10K
configs:
  - config_name: default
    data_files:
      - split: train
        path: train.jsonl
      - split: validation
        path: val.jsonl
---

# Oma-Schild Scam Calls

A small multilingual dataset of phone calls and chat messages that are sent to older people,
labelled `scam` or `harmless`, each with a one-sentence explanation in simple language.
It was made for **Oma-Schild**, an open app that warns grandparents on the device itself.

> Status: **TODO** (template, no final dataset exported yet).

## Purpose

Protecting older people from fraud (grandchild trick, fake police, shock calls, fake bank
calls, tech support, prize and parcel phishing). The data trains and tests a small classifier
that runs in the browser and shows a warning with a reason.

## Fields

| field | meaning |
|---|---|
| `text` | the message or what the caller says |
| `lang` | `de`, `en`, `tr`, `ru`, `pl`, `ar`, `uk` |
| `country` | ISO country the text is written for (users mostly live in Germany) |
| `channel` | `call`, `whatsapp` or `sms` |
| `label` | `scam` or `harmless` |
| `scam_type` | `enkeltrick`, `falsche_polizei`, `schockanruf`, `neue_nummer`, `falsche_bank`, `tech_support`, `gewinn`, `phishing`, `krypto`, or `none` |
| `explanation_simple` | one sentence for an 80-year-old: why it is (not) a scam |

Splits: `train.jsonl`, `val.jsonl` (deterministic). Rows that share a seed id, a hand-made
"twin" group (the same case in German and English) or an Adaption translation id are put on
the same side. Rows that Adaption generated freely have no seed and can still look similar
to a row on the other side, so `val` is a little too easy. There is **no test split here**.
TODO: once the project's own evaluation set (holdout) is written, say here that it was kept
out and how this was checked.

## How it was made

1. **Seeds:** 98 starting examples that are the project's own development examples
   (`data/examples.json`). AI coding tools helped to write them. TODO (the team must confirm):
   where the texts really come from. TODO: add the cases the contestant writes
   (`data/seeds_extra.jsonl`) and their sources. Real places and web addresses in the seeds
   were replaced by invented ones (`Musterhausen`, `.example`). No real victim or offender data.
   The per-seed notes (`data/seed_notes.json`: twin groups, channel, one scam type, the
   `explanation_simple` texts of the seeds) were **written by an AI assistant** and only
   checked by the project team (TODO: who checked them).
2. **Adaption** (adaptionlabs.ai): rows were extended, translated or localized and the
   explanations were written/cleaned with the Adaption SDK. TODO: numbers of rows per step
   and credits used, from `data/adaption/PIPELINE.md` and `CREDITS.md`.
3. **Filtering:** invalid rows, personal data, wrong-script rows and translations identical to
   their source are removed; duplicates and rows with conflicting labels are removed; rows that
   match the evaluation set (holdout) exactly are removed. **There is no per-row quality
   score**: Adaption's custom evaluation only gives an average for a sample of rows.
   TODO: the average scores, once measured.
4. **Native speaker check:** TODO: for each language 20 random rows were checked by a native
   speaker; result per language: TODO.

## Synthetic data

Most rows are **synthetic** (machine generated or machine translated). They look like real
scam scripts, but no row is a recording or a copy of a real conversation. Machine translation
can sound unnatural. Quality differs by language: TODO state the weakest languages.

## Limits

- Small. A model trained on it will miss scam stories that are not in it, and will
  raise false alarms on harmless messages that look similar (a real police talk invitation,
  a grandchild who really needs help).
- Scams change. The data is a snapshot (TODO date).
- `country` and `channel` are simple assumptions for many rows (see `PIPELINE.md`). For the
  98 seeds the channel was chosen by hand and is **not** from real data; in the scam rows
  `call` is still more common than in the harmless rows. Do not train a model to predict the
  label from `channel`. Rows made by Adaption keep the channel of their source row.
- Texts and explanations were checked by the team only in part. TODO: result of the native
  speaker check per language.
- Do not use it to judge a real person or as the only protection. The advice to hang up and
  call back on a known number is always better than any model.

## Dual use

The data contains typical scam scripts. These scripts are already published in police and
consumer-protection warnings. The purpose is defence. Please do not use the data to write or
improve scam messages.

## License and citation

CC BY 4.0. TODO before publishing: read Adaption's terms and confirm that rows produced with
Adaption may be published under CC BY 4.0. TODO: citation text and link to the code repository.
