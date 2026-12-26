"""Turn a text into 384 numbers (an "embedding") that describe its meaning.

Python must work with the same numbers as the browser. The 8-bit model is very sensitive: a rounding
difference in the 7th digit grows to a few percent, so the same model file gives slightly different
numbers in every program. WebAssembly rounds the same way on every computer. So there are two ways:

  "wasm"   = Node runs the browser's own code (parity.mjs). Exactly the numbers of the browser.
  "native" = onnxruntime + tokenizers in Python. Needs no Node, but p can be a few percent off.

"wasm" is used when the npm packages are installed (see README.md), otherwise "native".

    python train/embed.py "Hallo Oma, ich bin's!"     # print p for one text
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

HERE = Path(__file__).resolve().parent
HEAD = HERE.parent / "frontend" / "model" / "head.json"
NODE_DIR = Path(os.environ.get("OMA_NODE_DIR", HERE))      # the folder that contains node_modules

# The two models we compared. "revision" pins one exact version, so the file can never change.
MODELS = {
    "e5": {
        "model": "Xenova/multilingual-e5-small",
        "revision": "761b726dd34fb83930e26aab4e9ac3899aa1fa78",
        "prefix": "query:",      # e5 was trained with this word in front of every text
    },
    "minilm": {
        "model": "Xenova/paraphrase-multilingual-MiniLM-L12-v2",
        "revision": "2c4055b12046f11709e9df2c122e59ffbdc2f900",
        "prefix": "",
    },
}
# The same for both models. These values also go into head.json, where the browser reads them.
COMMON = {"dtype": "q8", "pooling": "mean", "normalize": True, "max_tokens": 128}
FILES = ["tokenizer.json", "tokenizer_config.json", "config.json", "onnx/model_quantized.onnx"]


def node_ready():
    return shutil.which("node") is not None and (NODE_DIR / "node_modules" / "@huggingface" / "transformers").exists()


class Embedder:
    """`spec` is one of MODELS + COMMON, or the content of head.json."""

    def __init__(self, spec, engine=None, offline=False):
        self.spec = spec
        self.engine = engine or ("wasm" if node_ready() else "native")
        if engine is None and self.engine == "native":
            print("Note: npm packages not found, so p can differ from the browser by a few percent (train/README.md).", file=sys.stderr)
        # Downloaded once (about 135 MB), then taken from the Hugging Face cache on this computer.
        files = [hf_hub_download(spec["model"], name, revision=spec["revision"], local_files_only=offline) for name in FILES]
        self.folder = Path(files[0]).parent
        if self.engine == "native":
            self.tokenizer = Tokenizer.from_file(files[0]).compile()
            self.session = ort.InferenceSession(files[-1], providers=["CPUExecutionProvider"])

    def embed_all(self, texts):
        if self.engine == "wasm":
            return np.array([row["vector"] for row in self.ask_browser_code(texts)])
        # One by one, never as a batch: with 8-bit models the filling of a batch changes the numbers.
        return np.array([self.embed(t) for t in texts])

    # ---------- "wasm": the browser's code in Node ----------
    def ask_browser_code(self, texts):
        """One result per text: {"ids", "vector", "p"} (p only if the spec has weights)."""
        question = json.dumps({"folder": str(self.folder), "head": self.spec, "texts": texts})
        out = subprocess.run(["node", str(HERE / "parity.mjs")], input=question, capture_output=True,
                             text=True, encoding="utf-8", env={**os.environ, "OMA_NODE_DIR": str(NODE_DIR)})
        if out.returncode:
            raise RuntimeError(out.stderr)
        return [json.loads(line) for line in out.stdout.splitlines()]

    # ---------- "native": the same steps as frontend/classifier.js, in Python ----------
    def token_ids(self, text):
        """Start + prefix, the text, the end token. Of a long live transcript we keep the LAST part."""
        def encode(t, special):
            return self.tokenizer.encode(t, add_special_tokens=special, padding=None, truncation=None).ids

        frame = encode(self.spec["prefix"], True)
        start, end = frame[:-1], frame[-1:]
        return start + encode(text, False)[-(self.spec["max_tokens"] - len(start) - len(end)):] + end

    def embed(self, text):
        ids = np.array([self.token_ids(text)], dtype=np.int64)
        out = self.session.run(None, {
            "input_ids": ids, "attention_mask": np.ones_like(ids), "token_type_ids": np.zeros_like(ids)})[0][0]
        mean = out.astype(np.float64).mean(axis=0)
        return mean / np.linalg.norm(mean)


def probabilities(head, vectors):
    """Logistic regression: add up number x weight, then squeeze the sum between 0 and 1."""
    return 1 / (1 + np.exp(-(vectors @ np.array(head["weights"]) + head["bias"])))


def predict_all(texts, engine=None):
    """p for every text, with the classifier from frontend/model/head.json."""
    head = json.loads(HEAD.read_text(encoding="utf-8"))
    return probabilities(head, Embedder(head, engine).embed_all(texts))


if __name__ == "__main__":
    for text, p in zip(sys.argv[1:], predict_all(sys.argv[1:])):
        print(f"{p:.4f}  {text}")
