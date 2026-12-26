"""Is every language complete, and do its rules work?

If you add a language, these tests tell you what is still missing (see docs/NEUE-SPRACHE.md).
The sentences below were written together with the rules. They only show that the rules
work at all. They are NOT a measurement of how good a language is.
"""
import io
import json
import re

import pytest

import llm
from detector import I18N, LANGUAGES, RULES, analyze, normalize, ui_texts

LEVELS = {"red", "yellow", "green"}
ALL_LANGUAGES = sorted(set(RULES["advice"]) | set(I18N) | {l for s in RULES["signals"] for l in s["patterns"] | s["explain"]})

# (language, is it a scam?, sentence)
SENTENCES = [
    ("ru", True, "Бабушка, это я! Я попал в аварию, срочно нужны деньги, 8000 евро. Никому не говори!"),
    ("ru", True, "Здравствуйте, это следователь Петров, полиция. Ваш внук сбил человека. Чтобы он не попал в тюрьму, нужен залог, двадцать тысяч евро. Наш сотрудник приедет к вам."),
    ("ru", True, "Мама, привет! Я разбила телефон, это мой новый номер. Старый номер удали."),
    ("ru", True, "Вас беспокоит служба безопасности банка. Назовите, пожалуйста, код из СМС и номер вашей карты."),
    ("ru", True, "Вы выиграли главный приз! Чтобы его получить, купите подарочные карты на 500 евро."),
    ("ru", True, "Ваш счёт заблокирован. Подтвердите свои данные, перейдите по ссылке."),
    ("ru", False, "Привет, бабушка! Приеду в субботу на чай, испеки пирожки."),
    ("ru", False, "Скорее всего, я приду к семи. До вечера!"),
    ("ru", False, "Спасибо за деньги на день рождения, дедушка! Я купил себе книгу."),
    ("ru", False, "Полиция приглашает пожилых людей на лекцию о телефонных мошенниках."),
    ("ru", False, "Тётю Нину завтра выписывают из больницы, врач доволен."),
    ("ru", False, "Скажи, пожалуйста, пароль от вайфая."),
    ("ru", False, "Курьер оставил посылку у соседей, забери её, когда будет время."),
    ("ru", False, "Переведи, пожалуйста, это письмо на немецкий, я ничего не понимаю."),

    ("pl", True, "Babciu, to ja! Miałem wypadek i pilnie potrzebuję pieniędzy, osiem tysięcy euro. Nie mów nikomu!"),
    ("pl", True, "Dzień dobry, mówi komisarz Nowak, policja. Pani wnuczka jest w areszcie. Kolega przyjdzie i odbierze gotówkę i biżuterię."),
    ("pl", True, "Cześć mamo, zepsuł mi się telefon, to mój nowy numer. Możesz zrobić przelew?"),
    ("pl", True, "czesc mamo, to moj nowy numer, stary numer usun"),
    ("pl", True, "Dzwonię z działu bezpieczeństwa banku. Proszę podać kod z SMS i numer karty."),
    ("pl", True, "Pani komputer ma wirusa. Proszę zainstalować AnyDesk, potrzebujemy zdalnego dostępu."),
    ("pl", True, "Pana konto zostało zablokowane. Proszę kliknąć w link i potwierdzić dane."),
    ("pl", False, "Cześć babciu, przyjadę w niedzielę na obiad, bardzo się cieszę!"),
    ("pl", False, "Weź parasol na wszelki wypadek, bo ma padać. W takim wypadku idziemy do kina."),
    ("pl", False, "Dziękuję za pieniądze na urodziny, dziadku! Kupiłam sobie książkę."),
    ("pl", False, "Policja zaprasza seniorów na spotkanie o oszustwach przez telefon."),
    ("pl", False, "To ja odbiorę dzieci ze szkoły, a ty zrób zakupy."),
    ("pl", False, "Kurier zostawił paczkę pod drzwiami."),
    ("pl", False, "Ciocia wychodzi jutro ze szpitala, czuje się dobrze."),
    ("pl", False, "W sadzie dojrzały już jabłka, przyjedź je zebrać."),

    ("ar", True, "يا جدتي هذا أنا، عندي حادث وأحتاج المال فورًا، ثمانية آلاف يورو. لا تخبري أحدًا!"),
    ("ar", True, "مرحبا، معك الضابط أحمد من الشرطة. ابنك في السجن، ادفعي كفالة. سيأتي موظف ليأخذ المجوهرات."),
    ("ar", True, "مرحبا ماما، انكسر هاتفي وهذا رقمي الجديد، احذفي الرقم القديم."),
    ("ar", True, "أنا موظف البنك، أعطني رمز التحقق الذي وصلك ورقم البطاقة."),
    ("ar", True, "مبروك، لقد ربحت جائزة كبيرة! اشترِ بطاقات جوجل بقيمة ٥٠٠ يورو وأرسل الأرقام."),
    ("ar", True, "تم إيقاف حسابك. اضغط على الرابط لتأكيد بياناتك."),
    ("ar", False, "مرحبا جدتي، سأزورك يوم الأحد لنشرب القهوة معًا."),
    ("ar", False, "لا تقلق، ذهب أبي إلى السوق وسيعود بعد قليل."),
    ("ar", False, "شكرًا على المال يا جدي، اشتريت به كتابًا جديدًا."),
    ("ar", False, "تدعو الشرطة كبار السن إلى محاضرة عن الاحتيال عبر الهاتف."),
    ("ar", False, "ستخرج خالتي من المستشفى غدًا وهي بخير."),
    ("ar", False, "كانت محادثة جميلة أمس، نلتقي الأسبوع القادم إن شاء الله."),
    ("ar", False, "موعدك عند الطبيب يوم الاثنين الساعة العاشرة."),

    ("uk", True, "Бабусю, це я! Я потрапив в аварію, терміново потрібні гроші, 8000 євро. Нікому не кажи!"),
    ("uk", True, "Добрий день, це слідчий Коваленко, поліція. Ваш онук збив людину. Щоб він не потрапив до в’язниці, потрібна застава. Наш працівник приїде до вас."),
    ("uk", True, "Мамо, привіт! Я розбила телефон, це мій новий номер. Старий номер видали."),
    ("uk", True, "Вас турбує служба безпеки банку. Назвіть, будь ласка, код із СМС і номер вашої картки."),
    ("uk", True, "Ви виграли головний приз! Щоб його отримати, купіть подарункові картки на 500 євро."),
    ("uk", True, "Ваш рахунок заблоковано. Підтвердіть свої дані, перейдіть за посиланням."),
    ("uk", False, "Привіт, бабусю! Приїду в суботу на чай, спечи пиріжки."),
    ("uk", False, "Мій комп’ютер зламаний, прийди, будь ласка, подивись."),
    ("uk", False, "Дякую за гроші на день народження, дідусю! Я купив собі книжку."),
    ("uk", False, "Поліція запрошує літніх людей на лекцію про телефонних шахраїв."),
    ("uk", False, "Тітку завтра виписують із лікарні, лікар задоволений."),
    ("uk", False, "Зустріч призначено на понеділок о десятій годині."),
    ("uk", False, "Залишайся на зв’язку, побачимося на свята!"),

    # "tell me the code from the SMS" (used to steal WhatsApp or bank accounts)
    ("de", True, "Sagen Sie mir bitte den Code aus der SMS."),
    ("de", True, "Ich habe dir aus Versehen einen Code geschickt, kannst du ihn mir schicken?"),
    ("de", False, "Geben Sie den Bestätigungscode niemals weiter."),
    ("de", False, "Sag mir bitte den Code für die Haustür."),
    ("de", False, "Der Code aus der SMS hat funktioniert, danke."),
    ("en", True, "Please tell me the code from the text message."),
    ("en", True, "I sent you a 6-digit code by mistake."),
    ("en", False, "Never give your verification code to anyone."),
    ("en", False, "Tell me the door code please."),

    # "withdraw everything and tell the bank a story"
    ("de", True, "Gehen Sie zur Bank, heben Sie alles ab und sagen Sie der Kassiererin, es ist für eine Renovierung."),
    ("en", True, "Go to the bank, withdraw everything, tell the cashier it is for renovation."),
    ("ru", True, "Идите в банк, снимите всё, скажите кассиру, что это на ремонт."),
    ("uk", True, "Йдіть у банк, зніміть усе, скажіть касиру, що це на ремонт."),
    ("pl", True, "Proszę iść do banku, wypłacić wszystko i powiedzieć kasjerce, że to na remont."),
    ("ar", True, "اذهبي إلى البنك واسحبي كل المال وقولي للموظف إنه لترميم البيت."),
    ("de", False, "Bitte heb ab, ich rufe dich gleich an."),
    ("de", False, "Sag der Bank, dass wir umgezogen sind."),
    ("en", False, "Tell the bank that we moved."),
    ("ru", False, "Сними всё со стола, будем обедать."),
    ("uk", False, "Зніми все зі столу, будемо обідати."),

    # "send me the code", but not the code of a door or a postal code
    ("ru", True, "Скинь мне код, пожалуйста"),
    ("ru", True, "Назови быстро код"),
    ("uk", True, "Надішліть, будь ласка, код"),
    ("pl", True, "Podaj mi kod BLIK"),
    ("ar", True, "ابعتلي الكود"),
    ("ar", True, "أرسل لي الرمز"),
    ("ru", False, "Скажи мне код от домофона"),
    ("ru", False, "Пришли код подъезда"),
    ("uk", False, "Скажи код від домофона"),
    ("pl", False, "Podaj mi kod pocztowy"),
    ("pl", False, "Podaj mi kod do bramy"),
    ("ar", False, "أرسل لي الرمز البريدي"),
    ("ar", False, "أعطني رمز الباب"),

    # only the words right next to the code decide if it is harmless
    ("ru", False, "Скажи мне код от постамата"),
    ("ru", False, "Назовите код получения посылки"),
    ("ru", False, "Пришли код на скидку"),
    ("ru", True, "Назовите код из СМС, посылка уже в постамате"),
    ("ru", True, "Назовите код получения выигрыша"),
    ("uk", False, "Скажи код від під'їзду"),
    ("uk", False, "Надішли мені код від поштомата"),
    ("uk", False, "Скинь код на знижку"),
    ("uk", True, "Назвіть код із СМС, посилка вже в поштоматі"),
    ("pl", False, "Podaj mi kod do paczkomatu"),
    ("pl", False, "Wyślij mi kod paczkomatu"),
    ("pl", False, "Proszę podać kod do kłódki"),
    ("pl", False, "Prześlij mi kod na zniżkę"),
    ("pl", True, "Podaj mi kod z wiadomości"),
    ("pl", True, "Proszę podać kod do konta"),
    ("ar", False, "أرسل لي رمز استلام الطرد"),
    ("ar", False, "أعطني كود الخصم"),
    ("ar", False, "أعطني رمز القفل"),
    ("ar", False, "أعطني من فضلك رمز الطرد"),
    ("ar", True, "أعطني رمز استلام الجائزة"),
    ("ar", True, "أعطني الرمز الذي وصلك في رسالة، الطرد جاهز"),
    ("de", False, "Der Sicherheitscode für die Haustür ist 1234."),
    ("en", False, "The security code for the garage is 1234."),
    ("de", True, "Ich brauche den Sicherheitscode Ihrer Karte."),

    # polite Polish, urgent Arabic
    ("pl", True, "Niech pani wypłaci wszystko i powie kasjerce, że to na remont."),
    ("ar", True, "حوللي ميتين يورو ضروري اليوم"),
    ("ar", False, "شكرا على المال، ليس من الضروري أن تتصل"),
    ("ar", False, "سأعيد لك المال غدا، مش ضروري الآن"),

    # "guaranteed profit"
    ("de", True, "Investieren Sie in Bitcoin, garantierter Gewinn!"),
    ("en", True, "Invest in crypto, guaranteed profit!"),
    ("ru", True, "Вложите деньги в биткоин, прибыль гарантирована!"),
    ("uk", True, "Інвестуйте в біткоїн, гарантований прибуток!"),
    ("pl", True, "Proszę zainwestować w bitcoin, gwarantowany zysk!"),
    ("ar", True, "استثمر في البيتكوين، ربح مضمون"),
    ("de", False, "Bayern wird garantiert gewinnen, ich wette 5 Euro!"),
    ("en", False, "Risk-free returns within 30 days, we refund your 20 euros."),
    ("ru", False, "Наш доход вырос, купим новый диван."),

    # words with two meanings, or that look like a word of another language
    ("ru", False, "Банковская операция прошла успешно, деньги на счёте."),
    ("uk", False, "Банківська операція пройшла успішно, гроші на рахунку."),
    ("pl", False, "Operacja bankowa zakończona, pieniądze na koncie."),
    ("de", False, "Der Kurierfahrer bringt das Geld für die Pfandflaschen zurück."),
    ("de", False, "Mein Kurierdienst hat 20 Euro gekostet."),
]

# (signal that must be found, language, sentence)
FINDS = [
    ("money_request", "ru", "Переведи мне двести евро"),
    ("money_request", "uk", "Перекажи мені двісті євро"),
    ("money_request", "ar", "حوللي مئتين"),
    ("shock_story", "ru", "Ему нужна срочная операция"),
    ("shock_story", "uk", "Йому потрібна термінова операція"),
    ("shock_story", "pl", "Potrzebna jest pilna operacja"),
    ("pickup", "pl", "Przekaż pieniądze kurierowi"),
    ("money_request", "pl", "Niech pan wypłaci wszystko"),
    ("urgency", "ar", "ضروري اليوم"),
] + [
    ("prize", lang, text) for lang, text in [
        ("de", "eine garantierte Rendite"), ("en", "your profit is guaranteed"), ("ru", "гарантированный доход"),
        ("uk", "прибуток гарантовано"), ("pl", "zysk gwarantowany"), ("ar", "أرباح مضمونة"),
    ]
]


# ---------- nothing is missing ----------
@pytest.mark.parametrize("lang", ALL_LANGUAGES)
def test_language_is_complete(lang):
    missing = [f"rules.json: advice.{lang}.{level}" for level in LEVELS if not RULES["advice"].get(lang, {}).get(level)]
    for sig in RULES["signals"]:
        missing += [f"rules.json: {sig['id']}.{part}.{lang}" for part in ("patterns", "explain") if not sig[part].get(lang)]
    missing += [f"i18n.json: {lang}.{key}" for key in I18N["de"] if not I18N.get(lang, {}).get(key)]
    missing += [f"i18n.json: {lang}.{key} is unknown (typo?)" for key in I18N.get(lang, {}) if key not in I18N["de"]]
    assert not missing, "\n" + "\n".join(missing)


@pytest.mark.parametrize("lang", ALL_LANGUAGES)
def test_texts_are_usable(lang):
    texts = ui_texts(lang)
    assert texts["dir"] in ("ltr", "rtl")
    assert texts["speech"].startswith(lang + "-")
    assert "110" in RULES["advice"][lang]["red"]                 # users live in Germany
    for key, value in I18N["de"].items():                        # {p} and {mb}: the numbers need their place
        assert sorted(re.findall(r"{.*?}", value)) == sorted(re.findall(r"{.*?}", texts[key])), key


@pytest.mark.parametrize("lang", ALL_LANGUAGES)
def test_question_before_the_cloud_says_who_gets_the_audio(lang):
    text = ui_texts(lang)["cloudAsk"]
    assert "Google" in text and "Microsoft" in text


# ---------- the patterns mean the same in Python and JavaScript ----------
@pytest.mark.parametrize("sig", RULES["signals"], ids=lambda s: s["id"])
def test_patterns_are_safe(sig):
    for lang, patterns in sig["patterns"].items():
        for p in patterns:
            assert "\\" not in "".join(re.findall(r"\[.*?\]", p)), f"{lang}: no backslash inside [ ]: {p}"
            assert re.findall(r"\\([^bwds.$])", p) == [], f"{lang}: only \\b \\w \\d \\s \\. \\$ are allowed: {p}"
            assert normalize(p) == p, f"{lang}: write it like this: {normalize(p)}"


def test_normalize_keeps_the_length():
    text = "".join(chr(c) for c in range(0x10000) if not 0xD800 <= c < 0xE000)
    assert len(normalize(text)) == len(text)


# ---------- the rules work ----------
@pytest.mark.parametrize("lang,scam,text", SENTENCES, ids=[f"{s[0]}-{i}" for i, s in enumerate(SENTENCES)])
def test_sentences(lang, scam, text):
    result = analyze(text, lang)
    assert (result["level"] != "green") == scam, result


@pytest.mark.parametrize("signal,lang,text", FINDS)
def test_signal_is_found(signal, lang, text):
    assert signal in [s["id"] for s in analyze(text, lang)["signals"]]


def test_arabic_vowel_signs_do_not_matter():
    without, with_signs = analyze("احتاج المال فورا، لا تخبري احدا"), analyze("أَحتاجُ المالَ فورًا، لا تُخبِري أحدًا")
    assert [s["id"] for s in with_signs["signals"]] == [s["id"] for s in without["signals"]] == ["money_request", "urgency", "secrecy"]
    assert with_signs["signals"][1]["match"] == "فورًا"


@pytest.mark.parametrize("lang", LANGUAGES)
def test_answer_is_in_the_chosen_language(lang):
    # a German message reaches someone who uses the app in another language
    result = analyze("Hallo Oma, ich brauche sofort Geld", lang)
    assert result["advice"] == RULES["advice"][lang][result["level"]]
    assert result["signals"][0]["explanation"] == RULES["signals"][0]["explain"][lang]
    assert result["score"] == analyze("Hallo Oma, ich brauche sofort Geld")["score"]


def test_unknown_language_falls_back_to_german():
    text = "Hallo Oma, ich brauche sofort Geld"
    assert analyze(text, "xx") == analyze(text, "de")
    assert ui_texts("xx") == I18N["de"]


def test_match_is_cut_from_the_original_text():
    assert analyze("😀 İ Это ПОЛИЦИЯ")["signals"][0]["match"] == "ПОЛИЦ"
    assert analyze("😀 İ ich brauche dein GELD")["signals"][0]["match"] == "GELD"


# ---------- server parts that use the language ----------
def test_llm_raises_level_with_advice_in_the_right_language(monkeypatch):
    app = pytest.importorskip("app", reason="fastapi not installed")
    monkeypatch.setattr(llm, "second_opinion", lambda text, lang: {"score": 90, "reasons": [], "advice": ""})
    result = app.full_analysis("один два три четыре пять шесть семь", "ru")
    assert (result["level"], result["advice"]) == ("red", RULES["advice"]["ru"]["red"])


def test_llm_answers_in_the_right_language():
    assert "in Arabic" in llm.build_prompt("مرحبا", "ar")
    assert "in German" in llm.build_prompt("hello {x}", "xx")


def test_llm_reads_the_newest_part_of_a_long_call():
    prompt = llm.build_prompt("OLD" + "x" * 4000 + "NEW", "de")
    assert "NEW" in prompt and "OLD" not in prompt


def test_family_alert_is_in_the_right_language(monkeypatch):
    app = pytest.importorskip("app", reason="fastapi not installed")
    sent = []

    def fake_urlopen(req, timeout):          # nothing really leaves the computer in this test
        sent.append(json.loads(req.data))
        return io.BytesIO()

    monkeypatch.setattr(app.urllib.request, "urlopen", fake_urlopen)
    for lang in LANGUAGES:
        app.alert(app.AlertIn(topic=f"test-channel-{lang}", lang=lang))
    assert [s["title"] for s in sent] == [I18N[lang]["alertTitle"] for lang in LANGUAGES]


def test_speech_recognition_gets_the_chosen_language(monkeypatch):
    app = pytest.importorskip("app", reason="fastapi not installed")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient
    heard_in = []

    def fake_transcribe(audio, lang):
        heard_in.append(lang)
        return f"text{len(heard_in)}"

    live = app.stt.LiveTranscriber
    monkeypatch.setattr(app.stt, "available", lambda: True)
    monkeypatch.setattr(app.stt, "get_model", lambda: None)
    monkeypatch.setattr(app.stt, "LiveTranscriber", lambda lang: live(lang, window_s=2, transcribe_fn=fake_transcribe))
    two_seconds = bytes(2 * 2 * app.stt.SAMPLE_RATE)
    with TestClient(app.app).websocket_connect("/ws/listen") as ws:
        ws.send_text('{"lang": "ar"}')
        assert ws.receive_json() == {"ready": True}
        ws.send_bytes(two_seconds)
        assert ws.receive_json()["transcript"] == "text1"
        ws.send_text('{"lang": "uk"}')       # changed during the call: the text so far stays
        ws.send_bytes(two_seconds)
        assert ws.receive_json()["transcript"] == "text1 text2"
    assert heard_in == ["ar", "uk"]
