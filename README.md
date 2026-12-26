# 🛡️ Oma-Schild – an AI shield against scam calls for grandparents

> Built for the **Teens in AI Global Challenge 2027** · Track: *AI for Health, Safety & Inclusion*
>
> **Live demo:** TODO (link after the first deployment: `https://YOUR-GITHUB-NAME.github.io/granny-shield/`) – runs in your browser, no install, speech is recognised on your device.
>
> Built with help from AI coding tools (Claude Code).

Every year, older people lose their savings to a single phone call: the "grandchild trick", fake police officers, shock calls about an accident, or WhatsApp messages saying *"Hi Mum, this is my new number"*.

**Oma-Schild** ("Grandma Shield") listens along during a suspicious call on speakerphone, or checks a pasted message, and warns in **big, simple words** – with a traffic light, sound and vibration, the **reasons** for the warning, and one large button: *call my trusted person*.

## How it works
```
microphone ─► speech AI (Whisper) ─► text ─┬─► rules (explainable, always on) ────────────┐
message ───────────────────────────► text ─┘                                              ├─► highest score
                                           ├─► AI classifier (preview, off by default) ───┤   ─► traffic light
                                           └─► Claude (optional, own server only) ────────┘      + reasons + advice

Normally everything except Claude runs on the user's own device.
```
- **Rules** (`frontend/rules.json`): 15 explainable scam signals (money request, urgency, secrecy, fake police/bank/support, shock story, "I'll put the officer on", courier pickup, gift cards/crypto, PIN/TAN, remote access, prizes, links, "confirm your data", new number, family impersonation) plus bonus points for dangerous combinations. **One rules file** is used by both the Python server (`backend/detector.py`) and the browser (`frontend/detector.js`); tests make sure both give identical results.
- **Classifier** (`frontend/classifier.js`, [details](train/README.md)): rules only find wordings we thought of. A ready-made multilingual language model (`multilingual-e5-small`) turns the text into 384 numbers, and one learned weight per number gives a probability. It runs inside the browser. The app takes the higher score of rules and classifier, so the classifier can raise a warning but never lower one. If only the classifier raised the warning, the app says so. **Status: preview, switched off by default**, because it is trained on our 98 examples only and adds false alarms. To try it, add `?ki=1` to the address.
- **Speech recognition** – the app picks the best option automatically:
  1. **Own computer** (`start.bat`): faster-whisper on the local server (GPU if available). The browser streams raw audio to `localhost` only.
  2. **Inside the browser** (live demo): Whisper runs in a Web Worker via transformers.js (WebGPU or WebAssembly).
  3. Only if neither works: the browser's built-in speech recognition. It sends audio to the browser vendor (Google or Microsoft), so the app **asks first, every time**. Without a yes, it does not listen.
- **LLM second opinion** (`backend/llm.py`, own server only, optional): with `ANTHROPIC_API_KEY` set, Claude can catch reworded scams that the rules miss. Then the text (never audio) is sent to Anthropic; we do not store it. The app always takes the more cautious result.
- **Family features**: trusted-person call button, family code word reminder, optional push alert to family via ntfy on a red warning – only with consent and never with what was said.
- **Senior-friendly UI**: huge text, high contrast, one action per screen, installable as an app (PWA).

## Languages
German, English, Russian, Polish, Arabic (right to left) and Ukrainian. Turkish is coming next; the contestant will add it himself.

The patterns of all languages are always checked, because a German message can also reach a grandmother who uses the app in Russian.

**Add a language:** only two JSON files change, no code.
1. `frontend/i18n.json`: copy a language block and translate the texts of the app.
2. `frontend/rules.json`: add patterns and an explanation to every signal, and the three pieces of advice.
3. Run the tests: they list everything that is still missing. The language appears in the menu when both files are complete.

Step-by-step guide (German): [docs/NEUE-SPRACHE.md](docs/NEUE-SPRACHE.md)

## Run it
**Easiest:** open the live demo (once it is online), or run `python -m http.server 8000` in the folder `frontend` and open http://localhost:8000.

**With the local server** (adds faster-whisper and the optional Claude second opinion). Windows: double-click `start.bat`. Other systems:
```bash
cd backend
pip install -r requirements.txt
OMA_SCHILD_WHISPER=small uvicorn app:app
# open http://localhost:8000 in Chrome or Edge
```
Optional: `ANTHROPIC_API_KEY` for the Claude second opinion, `OMA_SCHILD_NTFY_TOPIC` for a default family alert channel.

**Tests** (Node.js is needed for the tests that compare browser and server):
```bash
pip install pytest fastapi httpx -r train/requirements.txt
cd backend && python -m pytest && cd ..
python -m pytest data/adaption eval train
```
Two classifier tests are skipped until the language model is on your computer, see [train/README.md](train/README.md).

**Deployment:** `deploy/pages.yml` runs the tests and then publishes `frontend/` on GitHub Pages. To switch it on, move it to `.github/workflows/pages.yml`.

## Results
**Honest test (holdout): not measured yet.** `data/holdout.json` is still empty. The contestant will fill it with real cases in his own words, and we will never tune on them. TODO: add the holdout table per language.

**Development set only**, 98 messages we wrote ourselves (48 scams, 50 harmless, only German and English):

| | Yellow or red: scams caught | Yellow or red: false alarms | Red: scams caught | Red: false alarms |
|---|---|---|---|---|
| Rules (what the app uses today) | 48/48 (100%) | 0/50 (0%) | 42/48 (88%) | 0/50 (0%) |
| Classifier (preview, cross-validated) | 48/48 (100%) | 6/50 (12%) | 47/48 (98%) | 1/50 (2%) |
| Both together | 48/48 (100%) | 6/50 (12%) | 47/48 (98%) | 1/50 (2%) |

⚠️ These numbers are too good. The rules were tuned on exactly these messages, and the same people wrote all of them. "Cross-validated" means that every message was judged by a model that had not seen it. Russian, Polish, Arabic and Ukrainian are **not measured yet**.

Per language: [eval/results.md](eval/results.md). Measure it yourself:
```bash
python eval/evaluate.py             # rules only need Python; the classifier needs train/README.md
python eval/evaluate.py --holdout   # the honest score, as soon as there are cases
```
We publish the false-alarm rate on purpose: a warning that cries wolf too often stops being trusted.

## How we used Adaption
> **Status: the pipeline is written and tested with a fake client. It has NOT been run on Adaption yet.** There is no Adaption data in this repo, no credits have been spent, and the classifier above was trained without Adaption.

The goal is an open, multilingual dataset of scam calls and harmless look-alikes, made with [Adaption](https://adaptionlabs.ai), to train a classifier that is good enough to switch on. The pipeline is `data/adaption/pipeline.py`:

| Step | What it does |
|---|---|
| `data/build_seeds.py` | our own examples → seeds in one format; rejects phone numbers, IBANs and e-mail addresses |
| `upload` | stops if any row is also in our holdout test |
| `augment` | more versions of our scam stories |
| `invent` | harmless messages that look suspicious (a real police talk, a grandson who needs help moving) |
| `translate`, `localize` | other languages; local names of authorities and currencies instead of word-for-word translation |
| `adapt` | clearer explanations in simple language |
| `evaluate`, `custom-eval` | quality check with [our own rubric](data/adaption/rubric.md) |
| `combine`, `download`, `filter`, `export` | one clean dataset; translations of the same row stay on one side of the train/validation split |
| `native-check` | 20 random rows per language for a native speaker to check |

Steps that cost credits only print an estimate first. They run only with an approved credit limit, and stop if the estimate is higher. For `custom-eval` and `combine` the SDK offers no estimate, so they only ask for the approval.

- Rows before and after each step: TODO (from [PIPELINE.md](data/adaption/PIPELINE.md))
- Credits used: TODO (from [CREDITS.md](data/adaption/CREDITS.md))
- Quality score and native speaker check: TODO
- Dataset on Hugging Face (CC BY 4.0): TODO link
- Classifier before and after Adaption, on the holdout: TODO

## Ethics & privacy
- **Audio stays on the device.** Speech is recognised by faster-whisper on the local server or by Whisper inside the browser. Only if both are unavailable does the app offer the browser's cloud speech recognition, and it asks for permission every time.
- **Text stays on the device**, too: rules and classifier run locally. The only exception is the optional Claude second opinion, which somebody has to set up on their own server.
- Conversations are not recorded or stored. Only the settings (trusted number, code word, language) are saved, on the device.
- The person turns listening on themselves; it is never always-on.
- Every rule warning explains *why*.
- Oma-Schild gives advice: hang up, call back on the number you already know, call 110 if in doubt. It does not replace the police. It never blocks calls or contacts anyone without consent.
- **Dual use:** the examples contain typical scam phrases. The same phrases are in public police warnings. They are here to protect people.

## Limits
- **A green light is not a guarantee.** New scam stories can be missed, and harmless calls can cause a warning.
- There is no honest test result yet (see Results).
- The Russian, Polish, Arabic and Ukrainian texts and patterns were written with AI help and are **not checked by native speakers yet**.
- The classifier is a preview: trained on 98 German and English messages, off by default.
- **Downloads, once, then kept by the browser:** speech model about 77 MB, or about 206 MB on devices with WebGPU. The classifier (only with `?ki=1`) about 160 MB more. The files come from Hugging Face and jsDelivr, so these services see that a browser downloads them, but never what was said.
- **Safari / iPhone / iPad:** needs version 16.4 or newer (untested).
- Speed on phones and tests with real grandparents: not done yet.

## UN Sustainable Development Goals
SDG 16 (peace, justice – protection from crime) · SDG 10 (reduced inequalities – digital inclusion of older people) · SDG 3 (good health and well-being)

## License
MIT
