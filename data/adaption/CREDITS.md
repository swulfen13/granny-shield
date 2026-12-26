# Credits log

Every paid Adaption step asks for an **estimate first**. `pipeline.py` appends each estimate
(and what was decided) to the table at the end of this file. A real run needs
`--run --approved-credits N` and stops if the fresh estimate is higher than N.

**Credits spent so far: not measured yet.** (No real run has been made. The numbers below
are filled in by the program, never by hand.)

Rules:
- Start small (50 rows). Look at the result. Only then scale up.
- Ask the team before the first `--run` of each step.
- `custom-eval` and `combine` have no estimate in the SDK. The log says so. You still
  need `--run --approved-credits N`; N is then only your own upper limit, the program
  cannot check it.

| date | step | dataset | settings | estimated credits | decision |
|---|---|---|---|---|---|
| 2026-12-27 00:40 | invent | oma-schild-harmless | rows=50, name=oma-schild-harmless | 5 | estimate only, nothing started |
| 2026-12-27 00:40 | invent | oma-schild-harmless | rows=1500, name=oma-schild-harmless | 150 | estimate only, nothing started |
