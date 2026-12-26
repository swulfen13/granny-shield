// Oma-Schild – helpers for a live call. No browser needed, so Node can test them
// (backend/test_live.py). Used by index.html.

export const SAMPLE_RATE = 16000;

// Collects the audio of a call and builds the growing transcript. Same idea as backend/stt.py:
// the newest audio is recognised again and again; after 12 s its text is final ("committed").
export class LiveTranscriber {
  constructor(stepSeconds = 2.5, windowSeconds = 12) {
    this.step = stepSeconds * SAMPLE_RATE;
    this.window = windowSeconds * SAMPLE_RATE;
    this.pending = new Float32Array(0);   // audio without a final text
    this.chunks = [];                     // newest audio, not yet joined to `pending`
    this.waiting = 0;                     // samples that Whisper has not heard yet
    this.taken = 0;                       // samples in the piece that Whisper is working on
    this.committed = "";
    this.pendingText = "";
  }
  push(chunk) { this.chunks.push(chunk); this.waiting += chunk.length; }
  due() { return this.waiting >= this.step; }

  // the audio for Whisper. It can only hear 30 s at once: after a long wait the rest comes next time
  take() {
    this.join();
    const audio = this.pending.slice(0, 28 * SAMPLE_RATE);
    this.taken = audio.length;
    this.waiting = this.pending.length - this.taken;
    return audio;
  }

  // the text for the audio of the last take(). Audio that arrived in the meantime stays.
  update(text) {
    this.pendingText = text;
    if (this.taken < this.window) return;
    this.committed = this.text;
    this.pendingText = "";
    this.join();
    this.pending = this.pending.slice(this.taken - SAMPLE_RATE / 2);   // 0.5 s twice, so no word is cut in half
  }

  join() {
    const all = new Float32Array(this.pending.length + this.chunks.reduce((sum, c) => sum + c.length, 0));
    all.set(this.pending);
    let at = this.pending.length;
    for (const c of this.chunks) { all.set(c, at); at += c.length; }
    this.pending = all;
    this.chunks = [];
  }
  get text() { return (this.committed + " " + this.pendingText).trim(); }
}

// Is this only something that Whisper likes to invent when nobody speaks? Then ignore it.
// We cut out the invented phrases. If any letter or digit is left, somebody really spoke.
// Only exact phrases, and no repeat inside a repeat: that could freeze the page on a long text.
const TAGS = /\[[^\[\]]{0,40}\]|\([^()]{0,40}\)/g;                     // [Musik], (Applaus)
const INVENTED = new RegExp([
  "untertitel der amara\\.org-community", "untertitel(?:ung)? (?:im auftrag )?des zdf(?: für funk)?(?:, (?:19|20)\\d\\d)?",
  "vielen dank fürs zuschauen", "danke(?:schön)? fürs zuschauen", "vielen dank",
  "thank(?:s| you) for watching",
  "субтитры (?:сделал|делал|создавал|предоставил) dimatorzok", "субтитры подогнал «симон»", "продолжение следует", "спасибо за просмотр",
  "дякую за перегляд", "дякуємо за перегляд",
  "napisy stworzone przez społeczność amara\\.org", "dziękuję za (?:uwagę|oglądanie)",
  "اشتركوا في القناة", "شكرا للمشاهدة", "شكرًا للمشاهدة", "ترجمة نانسي قنقر",
].join("|"), "gi");
export function isInvented(text) { return !/[\p{L}\p{N}]/u.test(text.replace(TAGS, "").replace(INVENTED, "")); }

// During one call the warning never goes down again. The scammer can talk about harmless things later,
// and Whisper sometimes hears the same sentence differently the second time.
export function highest(before, now) { return before && before.score >= now.score ? before : now; }

// Tell the family at most once in 5 minutes (the server does the same, see backend/app.py).
export const ALERT_COOLDOWN_MS = 300 * 1000;
export function mayAlert(lastTime, now) { return !(now - Number(lastTime || 0) < ALERT_COOLDOWN_MS); }
