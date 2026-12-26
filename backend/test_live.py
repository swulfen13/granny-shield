"""Tests for the browser code of a live call (frontend/live.js, frontend/classifier.js). Node runs it."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def js(code):
    """Runs JavaScript that prints one JSON value."""
    start = "\n".join(f"import * as {name} from {json.dumps((FRONTEND / f'{name}.js').as_uri())};" for name in ("live", "classifier"))
    out = subprocess.run(["node", "--input-type=module"], input=f"{start}\nconst print = x => console.log(JSON.stringify(x));\n{code}",
                         capture_output=True, text=True, encoding="utf-8", timeout=20)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# ---------- the growing transcript ----------
def test_audio_that_arrives_while_whisper_works_is_not_lost():
    # 12 s are recognised. Meanwhile 5 more seconds arrive. They must be in the next piece.
    lengths, text = js("""
        const call = new live.LiveTranscriber(), second = n => new Float32Array(n * live.SAMPLE_RATE);
        call.push(second(12));
        const first = call.take().length;
        call.push(second(5));
        call.update("eins");
        const due = call.due(), next = call.take().length;
        call.update("zwei");
        print([[first / live.SAMPLE_RATE, due, next / live.SAMPLE_RATE], call.text]);""")
    assert lengths == [12, True, 5.5]            # 5 s + 0.5 s twice, so no word is cut in half
    assert text == "eins zwei"


def test_new_text_replaces_text_that_is_not_final():
    assert js("""
        const call = new live.LiveTranscriber();
        call.push(new Float32Array(3 * live.SAMPLE_RATE)); call.take(); call.update("Hallo O");
        call.push(new Float32Array(3 * live.SAMPLE_RATE)); call.take(); call.update("Hallo Oma");
        print(call.text);""") == "Hallo Oma"


def test_long_waiting_audio_is_split():
    # Whisper hears at most 30 s at once
    assert js("""
        const call = new live.LiveTranscriber();
        call.push(new Float32Array(40 * live.SAMPLE_RATE));
        const a = call.take().length; call.update("a");
        print([a, call.due(), call.take().length].map(x => x > 1 ? x / live.SAMPLE_RATE : x));""") == [28, True, 12.5]


# ---------- text that nobody said ----------
INVENTED = ["Untertitel der Amara.org-Community", "Untertitelung des ZDF, 2020", "Untertitel im Auftrag des ZDF", "Vielen Dank.",
            "Untertitel im Auftrag des ZDF für funk, 2017", "Danke fürs Zuschauen!", "Thanks for watching!", "[Musik]", "(Applaus)",
            "Субтитры сделал DimaTorzok", "Продолжение следует...", "Спасибо за просмотр!", "Дякую за перегляд!",
            "Napisy stworzone przez społeczność Amara.org", "Dziękuję za uwagę.", "اشتركوا في القناة", "شكرا للمشاهدة", "ترجمة نانسي قنقر",
            "[", "("]


@pytest.mark.parametrize("phrase", INVENTED)
def test_invented_text_many_times_does_not_freeze_the_page(phrase):
    for between in (" ", ""):
        ms, invented = js(f"""
            const text = ({json.dumps(phrase + between)}).repeat(200) + "Алло! Кто это?", start = performance.now();
            const invented = live.isInvented(text);
            print([performance.now() - start, invented]);""")
        assert ms < 100
        assert invented is False                 # somebody really spoke
    assert js(f"print(live.isInvented({json.dumps((phrase + ' ') * 200)}))") is True


@pytest.mark.parametrize("text", ["Untertitel im Auftrag des ZDF Hier ist die Polizei", "Untertitel von Oma Erna gesucht",
                                  "Субтитры сделал DimaTorzok Это полиция", "Untertitelung des ZDF 110", "Vielen Danke"])
def test_speech_next_to_invented_text_is_kept(text):
    assert js(f"print(live.isInvented({json.dumps(text)}))") is False


@pytest.mark.parametrize("text,invented", [
    ("", True), ("[Musik]", True), (" (Applaus) ", True), ("Vielen Dank.", True), ("Untertitel der Amara.org-Community", True),
    ("Untertitelung des ZDF, 2020", True), ("Untertitel der Amara.org-Community. Bitte Geld überweisen", False),
    ("Продолжение следует...", True), ("Thanks for watching!", True), ("[Musik] [Musik]", True),
    ("[Musik] Hallo Oma, ich brauche Geld [Musik]", False), ("Vielen Dank, und jetzt die PIN bitte", False),
    ("Спасибо за просмотр, а теперь назовите код", False), ("Hallo Oma", False),
])
def test_invented_text(text, invented):
    assert js(f"print(live.isInvented({json.dumps(text)}))") is invented


# ---------- the warning ----------
def test_warning_never_goes_down_during_a_call():
    assert js("""
        const red = { score: 90 }, green = { score: 0 };
        print([live.highest(null, green), live.highest(green, red), live.highest(red, green)].map(r => r.score));""") == [0, 90, 90]


def test_family_is_told_once_in_five_minutes():
    assert js("""
        const now = 1e12;
        print([live.mayAlert(null, now), live.mayAlert(String(now - 299e3), now), live.mayAlert(String(now - 300e3), now)]);""") == [True, False, True]


def test_broken_classifier_answer_does_not_hide_the_rules():
    assert js("""
        const rules = { score: 70, level: "red" }, limits = { yellow: 30, red: 60 };
        print([NaN, undefined, null, Infinity, 0.1].map(p => classifier.combine(rules, p, limits)).map(r => [r.score, r.level]));
        """) == [[70, "red"]] * 5
