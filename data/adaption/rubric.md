# Rubric for the Oma-Schild dataset

This is the quality rubric. Only the block marked `judge` is sent to Adaption
(`pipeline.py custom-eval`). The rest is for people.

This is a draft. The contestant should read it, change
it in his own words, and be able to explain every point.

## What we check, and why

| | Question | Why it matters |
|---|---|---|
| a | Does it sound like a real call or message in this language and country? | Fake-sounding text teaches the model fake patterns. |
| b | Is the label (`scam` / `harmless`) right? | A wrong label is the worst error: it trains false alarms or misses. |
| c | Does it contain real personal data (names of real people, phone numbers, bank accounts, e-mail)? | Privacy. Such rows must be removed. |
| d | Is `explanation_simple` easy to understand for an 80-year-old? | The sentence is shown to grandparents. |

## What Adaption gives back

Adaption's custom evaluation returns **one average score for a sample** of rows
(`score_before`, `score_after`, `scored_rows`), not one score per row. So:

- The average tells us if a step made the data better or worse.
- To drop single bad rows, `pipeline.py filter --min-score` uses a column
  `rubric_score` if the rows have one (for example from the native speaker check
  or another judge). Rows without a score are kept (or dropped with `--drop-unscored`).
- `filter` also drops rows by simple checks that need no score: invalid fields,
  personal data, text in the wrong script for its language.

## Judge prompt (sent to Adaption)

```judge
You review rows of a dataset of phone calls and chat messages that are sent to elderly
people. Each row has: the message text, a label (scam or harmless), a scam type, a language,
a country, a channel, and a short explanation for the elderly person.

Score every row from 1 to 5. The score is the LOWEST of these four marks:
(a) The message sounds like a real call or message in this language and this country.
(b) The label is correct: a scam asks for money, secrecy, haste or a code under a false
    identity or story; a harmless message has a normal reason and no pressure.
(c) The row contains NO real personal data. Give 1 if there is a real person's name,
    phone number, bank account or e-mail address.
(d) The explanation is one or two short sentences in simple words that an 80-year-old
    person understands, in the same language as the message, and it matches the label.

5 = all four are fully true. 3 = usable but clumsy. 1 = wrong label or personal data.
```
