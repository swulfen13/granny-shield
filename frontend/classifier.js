// Oma-Schild – small scam classifier that runs on the device and adds to the rules.
// Text → language model (in classifier-worker.js) → 384 numbers → one weight each → p between 0 and 1.
// The weights come from train/train_classifier.py and are stored in model/head.json.
//
// Used by index.html:
//   const clf = await import("./classifier.js");
//   if (await clf.init({ onProgress })) result = clf.combine(result, await clf.predict(text), thresholds);

let head = null;          // head.json
let worker = null;
let started = null;       // promise of init(), so the model is loaded only once
let lastId = 0;
const waiting = new Map(); // question id → { resolve, reject }

// "release" = on for everybody. "preview" = only with ?ki=1 in the address (or localStorage ki = "1").
export function isEnabled(status, search = "", stored = null) {
  return status === "release" || new URLSearchParams(search).get("ki") === "1" || stored === "1";
}

// Returns true when the classifier is ready. Returns false when it is switched off (then nothing is
// downloaded) or when loading failed (then the app simply goes on with the rules).
// onProgress gets { loaded, total, percent } while the model is downloaded the first time.
export function init({ onProgress } = {}) {
  started = started || start(onProgress).catch(e => {
    console.warn("classifier not available:", e);
    stop(e);
    return false;
  });
  return started;
}

async function start(onProgress) {
  const res = await fetch(new URL("./model/head.json", import.meta.url));
  if (!res.ok) throw new Error("no head.json");
  head = await res.json();
  let stored = null;
  try { stored = localStorage.getItem("ki"); } catch {}
  if (!isEnabled(head.status, location.search, stored)) return false;

  worker = new Worker(new URL("./classifier-worker.js", import.meta.url), { type: "module" });
  await new Promise((resolve, reject) => {
    worker.onerror = e => { const err = new Error(e.message || "worker failed"); reject(err); stop(err); };
    worker.onmessage = ({ data }) => {
      if (data.type === "progress") onProgress?.({ loaded: data.loaded, total: data.total, percent: Math.round(100 * data.loaded / data.total) });
      else if (data.type === "ready") resolve();
      else if (data.type === "failed") reject(new Error(data.message));
      else answer(data);
    };
    worker.postMessage({ type: "load", head });
  });
  return true;
}

function stop(error) {
  worker?.terminate();
  worker = null;
  started = null;          // a later init() may try again
  for (const w of waiting.values()) w.reject(error);
  waiting.clear();
}

function answer({ id, vector, message }) {
  const w = waiting.get(id);
  waiting.delete(id);
  if (vector) w?.resolve(probability(head, vector)); else w?.reject(new Error(message));
}

// How sure is the model that this text is a scam? 0 = harmless, 1 = scam.
export function predict(text) {
  if (!text.trim()) return Promise.resolve(0);
  if (!worker) return Promise.reject(new Error("call init() first"));
  return new Promise((resolve, reject) => {
    waiting.set(++lastId, { resolve, reject });
    worker.postMessage({ type: "embed", id: lastId, text });
  });
}

// Rules and classifier together: the higher score wins. `ai.used` = the classifier raised the traffic light.
export function combine(result, p, thresholds) {
  if (!Number.isFinite(p)) return result;      // broken answer: only the rules count
  const score = Math.max(result.score, Math.round(p * 100));
  const level = score >= thresholds.red ? "red" : score >= thresholds.yellow ? "yellow" : "green";
  return { ...result, score, level, ai: { p, used: level !== result.level } };
}

// ---------- the maths (also used by the worker and by train/parity.mjs) ----------

// Logistic regression: add up number × weight, then squeeze the sum between 0 and 1.
export function probability({ weights, bias }, vector) {
  if (vector.length !== weights.length) throw new Error("model and head.json do not fit together");
  let sum = bias;
  for (let i = 0; i < weights.length; i++) sum += weights[i] * vector[i];
  return 1 / (1 + Math.exp(-sum));
}

// Start + prefix, then the text, then the end token. A long live transcript does not fit:
// then we keep its LAST part, because that is what was just said. Same as token_ids() in train/embed.py.
export function tokenIds(tokenizer, text, { prefix, max_tokens }) {
  const frame = tokenizer.encode(prefix);
  const start = frame.slice(0, -1), end = frame.slice(-1);
  const ids = tokenizer.encode(text, { add_special_tokens: false });
  return [...start, ...ids.slice(-(max_tokens - start.length - end.length)), ...end];
}

// The model gives 384 numbers per token. Take the average and scale it to length 1.
export function meanVector(data, size) {
  const mean = new Array(size).fill(0);
  for (let i = 0; i < data.length; i++) mean[i % size] += data[i];
  const length = Math.hypot(...mean);
  return mean.map(x => x / length);
}
