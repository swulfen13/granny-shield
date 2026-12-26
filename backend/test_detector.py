from detector import analyze


def test_grandchild_trick_is_red():
    r = analyze("Hallo Oma, ich bin's! Ich hatte einen Unfall und brauche sofort 8000 Euro. Sag niemandem was!")
    assert r["level"] == "red"
    assert {"money_request", "shock_story", "secrecy"} <= {s["id"] for s in r["signals"]}


def test_fake_police_is_red():
    r = analyze("Hier ist die Kriminalpolizei. Einbrecher sind in Ihrer Straße, ein Kollege kommt vorbei und holt Ihr Bargeld und Ihren Schmuck ab.")
    assert r["level"] == "red"


def test_new_number_whatsapp_is_not_green():
    r = analyze("Hallo Mama, das ist meine neue Nummer, die alte kannst du löschen.")
    assert r["level"] in ("yellow", "red")


def test_harmless_is_green():
    r = analyze("Hallo Oma, ich komme am Sonntag zum Kaffee, freu mich schon!")
    assert r["level"] == "green"


def test_english():
    r = analyze("Hi mum, it's me, new number. I need you to pay a bill urgently, can you transfer 900 dollars?", "en")
    assert r["level"] == "red"
    assert r["advice"].startswith("Don't")
