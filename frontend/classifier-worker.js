// Oma-Schild – language model for the scam classifier, running INSIDE the browser (Web Worker).
// The text never leaves the device: the model (~135 MB) is downloaded once and cached by the browser.
import { AutoModel, AutoTokenizer, Tensor, env } from "https://cdn.jsdelivr.net/npm/@huggingface/transformers@4.3.2";
import { meanVector, tokenIds } from "./classifier.js";

env.allowLocalModels = false;
let head, tokenizer, model;

async function load() {
  const { revision, dtype } = head;      // the same model file as in training
  [tokenizer, model] = await Promise.all([
    AutoTokenizer.from_pretrained(head.model, { revision }),
    AutoModel.from_pretrained(head.model, {
      revision, dtype,
      device: "wasm",                    // never WebGPU: it gives slightly different numbers than in training
      progress_callback: p => {
        if (p.status === "progress_total" && p.total) self.postMessage({ type: "progress", loaded: p.loaded, total: p.total });
      },
    }),
  ]);
}

async function embed(text) {
  const ids = tokenIds(tokenizer, text, head);
  const tensor = value => new Tensor("int64", BigInt64Array.from(ids, value), [1, ids.length]);
  const { last_hidden_state } = await model({
    input_ids: tensor(id => BigInt(id)), attention_mask: tensor(() => 1n), token_type_ids: tensor(() => 0n) });
  return meanVector(last_hidden_state.data, last_hidden_state.dims[2]);
}

self.onmessage = async ({ data }) => {
  if (data.type === "load") {
    head = data.head;
    try { await load(); self.postMessage({ type: "ready" }); }
    catch (e) { self.postMessage({ type: "failed", message: String(e?.message || e) }); }
  } else {
    try { self.postMessage({ type: "result", id: data.id, vector: await embed(data.text) }); }
    catch (e) { self.postMessage({ type: "result", id: data.id, message: String(e?.message || e) }); }
  }
};
