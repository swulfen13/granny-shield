# The small scam classifier

The rules only find sentences that we thought of before. The classifier can also find new wordings.
It runs **on the device**. The text never leaves the browser.

## How it works

1. A ready-made language model (`Xenova/multilingual-e5-small`, 8 bit) turns the text into 384 numbers
   that describe its meaning. We did not train this model.
2. We learned **one weight per number** (logistic regression, `train_classifier.py`).
   Number × weight, all added up, squeezed between 0 and 1: that is `p`, "how much does this look like a scam?".
3. The app uses the higher one of the rule score and `p * 100`. The classifier can raise the warning, never lower it.

Limit: a text can have 128 tokens (about 80 words). Of a longer live transcript only the **last part** is used.

| File | Job |
|---|---|
| `train/embed.py` | text → 384 numbers, in Python |
| `train/train_classifier.py` | learns the weights, prints the numbers, writes `frontend/model/head.json` |
| `train/parity.mjs` | runs the browser's code in Node, so Python gets the same numbers |
| `frontend/classifier.js` | used by the app: `init`, `predict`, `combine` |
| `frontend/classifier-worker.js` | runs the language model in the background |

## Run it (from the project root)

```
pip install -r train/requirements.txt
npm install --prefix train                      # needs Node; makes train/node_modules (do not commit it)
python train/train_classifier.py --compare      # compare the two language models
python train/train_classifier.py                # train and write head.json
python train/embed.py "Hallo Oma, ich bin's!"   # p for one text
python -m pytest train                          # tests
```

The first run downloads the model (about 135 MB). If `node_modules` is somewhere else, set `OMA_NODE_DIR`
to the folder that contains it.

## Preview and release

`head.json` has a `status`:

- `preview`: off. Nothing is downloaded. Add `?ki=1` to the address to try it.
- `release`: on for everybody. Only possible with the real dataset:
  `python train/train_classifier.py --release`

The script takes `data/oma-schild-scam-calls/train.jsonl` and `val.jsonl` if they exist. Otherwise it takes
our 98 examples, and then the result is always a `preview`. It never opens `data/holdout.json`.

## Numbers so far (preview)

**Development set**, 98 examples that we wrote ourselves (48 scams, 50 harmless; only German and English).
Cross validation: every text is judged by a model that has not seen it. All numbers are small and too friendly,
because the same people wrote all the texts. Holdout: **not measured yet**. Other languages: **not measured yet**.

| Language model | Yellow or red (p ≥ 0.30) | Red (p ≥ 0.60) | Log loss (lower is better) |
|---|---|---|---|
| **multilingual-e5-small** (used) | 48/48 caught, 6/50 false alarms | 47/48 caught, 1/50 false alarms | 0.098 |
| paraphrase-multilingual-MiniLM-L12-v2 | 47/48 caught, 7/50 false alarms | 45/48 caught, 3/50 false alarms | 0.190 |

The rules alone have 0/50 false alarms on this set (but they were tuned on it). So this preview would add
false alarms. That is why it is off.

**Download**, once, then cached by the browser: model 118 MB + tokenizer 17 MB + WebAssembly program 27 MB.
**Speed** on one PC (Ryzen 9 7900X, Chrome 159): about 0.02 seconds per message. Phones: not measured yet.

## Same numbers in Python and in the browser

The 8-bit model is sensitive: tiny rounding differences grow to a few percent. Measured with 109 texts
(98 examples and 11 with strange characters or very long) against a real Chrome 159:

| Python engine | Biggest difference of p | Texts with more than 0.01 |
|---|---|---|
| `wasm` (Node runs the browser's code) | 0.0000 | 0 |
| `native` (onnxruntime for Python) | 0.030 | 3 |

So we use `wasm` for training and testing. `native` is only the way out if Node is missing; then a note is printed.
For the same reason the browser must never use WebGPU for this model.

Check it yourself: open the app with `?ki=1`, open the browser console (F12) and compare with `embed.py`:

```js
const c = await import("./classifier.js"); await c.init(); await c.predict("Hallo Oma, ich bin's!")
```
