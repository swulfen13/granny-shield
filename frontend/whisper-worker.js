// Oma-Schild – Whisper speech recognition running INSIDE the browser (Web Worker).
// The audio never leaves the device: the model is downloaded once, cached by the browser,
// and runs locally via WebGPU (fast, about 206 MB) or WebAssembly (about 75 MB).
import { pipeline, env } from "https://cdn.jsdelivr.net/npm/@huggingface/transformers@4.3.2";

env.allowLocalModels = false;
const MODEL = "onnx-community/whisper-base";
let asr = null;
let device = "wasm";

function progress(p) {
  if (p.status === "progress" && p.total) self.postMessage({ type: "progress", file: p.file, loaded: p.loaded, total: p.total });
}

async function load() {
  if (asr) return;
  let adapter = null;
  try { adapter = navigator.gpu ? await navigator.gpu.requestAdapter() : null; } catch {}
  if (adapter) {
    try {
      asr = await pipeline("automatic-speech-recognition", MODEL, {
        device: "webgpu", dtype: { encoder_model: "fp32", decoder_model_merged: "q4" }, progress_callback: progress });
      await asr(new Float32Array(16000), { language: "german", task: "transcribe" }); // does the GPU really work?
      device = "webgpu";
      return;
    } catch (e) { asr = null; }
  }
  asr = await pipeline("automatic-speech-recognition", MODEL, { dtype: "q8", progress_callback: progress });
  device = "wasm";
}

// one job after the other, also when a new call starts while the last one is still being worked on
let queue = Promise.resolve();
self.onmessage = ({ data }) => { queue = queue.then(() => handle(data)); };

async function handle(data) {
  try {
    if (data.type === "load") {
      await load();
      self.postMessage({ type: "ready", device });
    } else if (data.type === "transcribe") {
      await load();
      const out = await asr(data.audio, { language: data.language, task: "transcribe" });
      self.postMessage({ type: "result", id: data.id, text: (out.text || "").trim() });
    }
  } catch (e) {
    self.postMessage({ type: "error", id: data.id, message: String(e && e.message || e) });
  }
}
