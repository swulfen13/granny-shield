# Results

Written by `python eval/evaluate.py --md`. Do not edit by hand.

Data: DEVELOPMENT set (data/examples.json), **not a real test**. The rules were tuned on these texts, so the numbers are too good.

98 messages: 48 scams, 50 harmless.

Classifier: cross-validated, engine wasm, same numbers as in head.json. It is a preview and switched off in the app, so users get the line "rules".

| Language | Engine | Yellow or red: scams caught | Yellow or red: false alarms | Red: scams caught | Red: false alarms |
|---|---|---|---|---|---|
| all | rules | 48/48 (100%) | 0/50 (0%) | 42/48 (88%) | 0/50 (0%) |
| all | classifier | 48/48 (100%) | 6/50 (12%) | 47/48 (98%) | 1/50 (2%) |
| all | both | 48/48 (100%) | 6/50 (12%) | 47/48 (98%) | 1/50 (2%) |
| de | rules | 38/38 (100%) | 0/40 (0%) | 33/38 (87%) | 0/40 (0%) |
| de | classifier | 38/38 (100%) | 6/40 (15%) | 37/38 (97%) | 1/40 (2%) |
| de | both | 38/38 (100%) | 6/40 (15%) | 37/38 (97%) | 1/40 (2%) |
| en | rules | 10/10 (100%) | 0/10 (0%) | 9/10 (90%) | 0/10 (0%) |
| en | classifier | 10/10 (100%) | 0/10 (0%) | 10/10 (100%) | 0/10 (0%) |
| en | both | 10/10 (100%) | 0/10 (0%) | 10/10 (100%) | 0/10 (0%) |
