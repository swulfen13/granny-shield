// Oma-Schild – the same rule engine as backend/detector.py, running in the browser.
// Both read rules.json, so server and browser always agree.
// Works as an ES module in the browser and in Node (for the parity test).

// JavaScript and Python disagree about \b, \w, \d and \s in Cyrillic or Arabic text.
// So both engines replace them with the same explicit characters from rules.json.
function compilePattern(pattern, letters) {
  // Arabic can be written with or without small vowel signs (فورا = فورًا): allow them after every letter
  pattern = pattern.replace(/\[[^\]]*\]|[\u0621-\u064a](?![?*+{])/g, m => m[0] === "[" ? m : m + "[\\u064b-\\u0652]{0,2}");
  const L = `[${letters}]`;
  const edge = `(?:(?<!${L})(?=${L})|(?<=${L})(?!${L}))`;
  const full = pattern.replaceAll("\\b", edge).replaceAll("\\w", L).replaceAll("\\d", "[0-9]").replaceAll("\\s", "[ \\t\\n]");
  return new RegExp(full, "u");   // "u": an emoji counts as one character, like in Python
}

export function compileRules(rules) {
  return {
    ...rules,
    signals: rules.signals.map(s => ({
      ...s,
      rx: Object.values(s.patterns).flat().map(p => compilePattern(p, rules.letters)),   // always all languages
      requires: new Set(s.requires || []),
    })),
    combos: rules.combos.map(c => ({ set: new Set(c.signals), bonus: c.bonus })),
    // a language counts only when every explanation exists, so a half-finished one can't break the app
    languages: Object.keys(rules.advice).filter(l => rules.signals.every(s => l in s.explain)),
  };
}

export async function loadRules(url = "rules.json") {
  const res = await fetch(url);
  return compileRules(await res.json());
}

// languages for the menu: finished in rules.json AND every text translated in i18n.json
export function completeLanguages(rules, i18n) {
  return rules.languages.filter(l => i18n[l] && Object.keys(i18n.de).every(key => i18n[l][key]));
}

// Lower case and one spelling per letter. Always one character for one character,
// so a position found here is the same position in the original text.
export function normalize(rules, text) {
  return Array.from(text, ch => rules.normalize[ch] ?? ch).join("").toLowerCase();
}

export function analyze(rules, text, lang = "de") {
  if (!rules.languages.includes(lang)) lang = "de";
  const low = normalize(rules, text);
  let hits = [];
  for (const sig of rules.signals) {
    for (const rx of sig.rx) {
      const m = rx.exec(low);
      if (m) { hits.push({ id: sig.id, weight: sig.weight, match: text.slice(m.index, m.index + m[0].length), explanation: sig.explain[lang] }); break; }
    }
  }
  let ids = new Set(hits.map(h => h.id));
  const req = Object.fromEntries(rules.signals.map(s => [s.id, s.requires]));
  hits = hits.filter(h => req[h.id].size === 0 || [...req[h.id]].some(r => ids.has(r)));
  ids = new Set(hits.map(h => h.id));
  let score = hits.reduce((a, h) => a + h.weight, 0);
  for (const c of rules.combos) if ([...c.set].every(s => ids.has(s))) score += c.bonus;
  score = Math.min(score, 100);
  const level = score >= rules.thresholds.red ? "red" : score >= rules.thresholds.yellow ? "yellow" : "green";
  return { score, level, signals: hits, advice: rules.advice[lang][level], source: "rules-browser" };
}
