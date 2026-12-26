// Runs the browser engine in Node, so Python tests can compare it with the server engine.
//   node eval/parity.mjs           → scores of data/examples.json
//   node eval/parity.mjs --stdin   → full results for [{text, lang}, ...] read from stdin
import fs from "fs";
import { compileRules, analyze } from "../frontend/detector.js";
const read = path => JSON.parse(fs.readFileSync(new URL(path, import.meta.url), "utf8"));
const rules = compileRules(read("../frontend/rules.json"));
const out = process.argv[2] === "--stdin"
  ? JSON.parse(fs.readFileSync(0, "utf8")).map(e => analyze(rules, e.text, e.lang))
  : read("../data/examples.json").map(e => analyze(rules, e.text, e.lang).score);
console.log(JSON.stringify(out));
