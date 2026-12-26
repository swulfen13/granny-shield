// Runs the browser's classifier code in Node, so that Python can use exactly the browser's numbers.
// Called by train/embed.py. It uses the same npm versions as the browser and WebAssembly, like the browser.
// Input (stdin): {"folder": model folder, "head": head.json or a part of it, "texts": [...]}
// Output: one line of JSON per text: {"ids": [...], "vector": [...], "p": 0.97}
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { meanVector, probability, tokenIds } from "../frontend/classifier.js";

// The npm packages are in train/node_modules, or in $OMA_NODE_DIR/node_modules.
const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(path.join(process.env.OMA_NODE_DIR || here, "package.json"));
const { AutoTokenizer, env } = require("@huggingface/transformers");
const ort = require("onnxruntime-web");

const { folder, head, texts } = JSON.parse(fs.readFileSync(0, "utf8"));
env.allowRemoteModels = false;
env.localModelPath = path.dirname(folder);
const tokenizer = await AutoTokenizer.from_pretrained(path.basename(folder));
const session = await ort.InferenceSession.create(
  fs.readFileSync(path.join(folder, "onnx/model_quantized.onnx")), { executionProviders: ["wasm"] });

for (const text of texts) {
  const ids = tokenIds(tokenizer, text, head);
  const tensor = value => new ort.Tensor("int64", BigInt64Array.from(ids, value), [1, ids.length]);
  const { last_hidden_state } = await session.run({
    input_ids: tensor(id => BigInt(id)), attention_mask: tensor(() => 1n), token_type_ids: tensor(() => 0n) });
  const vector = meanVector(last_hidden_state.data, last_hidden_state.dims[2]);
  fs.writeSync(1, JSON.stringify({ ids, vector, p: head.weights ? probability(head, vector) : null }) + "\n");
}
process.exit(0);          // otherwise the WebAssembly threads keep Node running
