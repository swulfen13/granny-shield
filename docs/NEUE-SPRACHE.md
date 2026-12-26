# Eine neue Sprache einbauen (Beispiel: Türkisch)

Du brauchst dafür **nur zwei Dateien**. Am Programm selbst änderst du nichts.

| Datei | Was drinsteht |
|---|---|
| `frontend/i18n.json` | alle Texte der App (Knöpfe, Überschriften, Familien-Nachricht) |
| `frontend/rules.json` | die Betrugs-Muster, die Begründungen und die Ratschläge |

Jede Sprache hat ein Kürzel: `de`, `en`, `ru`, `pl`, `ar`, `uk`. Türkisch ist `tr`.

Die Sprache erscheint erst im Menü, wenn sie in **beiden** Dateien vollständig ist. Du kannst also in Ruhe zwischendurch speichern. Achte nur darauf, dass die Datei gültiges JSON bleibt (Kommas!), sonst startet die App nicht.

## Schritt 1: Die Texte der App (`i18n.json`)

1. Kopiere den ganzen Block `"en": { … }` ans Ende, setze ein Komma davor und nenne ihn `"tr"`.
2. Ändere die ersten vier Zeilen:

   ```json
   "name": "Türkçe",
   "dir": "ltr",
   "speech": "tr-TR",
   "whisper": "turkish",
   ```

   - `name`: So steht die Sprache im Menü, immer in der Sprache selbst.
   - `dir`: Schreibrichtung. `ltr` = von links nach rechts, `rtl` = von rechts nach links (zum Beispiel Arabisch).
   - `speech`: Sprache für die Spracherkennung des Browsers.
   - `whisper`: englischer Name der Sprache, klein geschrieben. Den braucht unsere Sprach-KI.
3. Übersetze alle anderen Zeilen. Links vom Doppelpunkt bleibt alles, wie es ist.
4. `{p}` und `{mb}` müssen stehen bleiben. Dort setzt die App Zahlen ein (Prozent und Megabyte).

Schreib so, dass es deine Oma versteht: kurze Sätze, höfliche Anrede, keine Fachwörter.

## Schritt 2: Begründungen und Ratschläge (`rules.json`)

- Jedes der 15 Signale hat einen Block `"explain"`. Ergänze dort eine Zeile `"tr": "…"`.
- Ganz unten bei `"advice"` ergänzt du einen Block `"tr"` mit `red`, `yellow` und `green`.
- In `red` muss die **110** stehen. Unsere Nutzer leben in Deutschland.

## Schritt 3: Die Betrugs-Muster (`rules.json`)

Jedes Signal hat einen Block `"patterns"`. Ergänze dort `"tr": [ … ]` mit mindestens einem Muster.

**Ein Muster ist eine Suche nach einem Textstück.** Du kennst das von „Suchen“ im Browser, nur mit ein paar Extras. Beispiele auf Deutsch:

| Muster | findet | erklärt |
|---|---|---|
| `überweis` | überweisen, Überweisung | ein Wortstamm, egal was danach kommt |
| `\\bgeld\\b` | Geld, aber nicht „Geldbeutel“ | `\\b` = hier beginnt oder endet ein Wort |
| `(mama\|papa)` | mama oder papa | `\|` = oder (in der Datei ohne den Schrägstrich davor) |
| `neue (handy)?nummer` | neue nummer, neue handynummer | `?` = darf fehlen |
| `sag .{0,20}nichts` | sag bitte der Mama nichts | bis zu 20 beliebige Zeichen dazwischen |
| `\\d+ euro` | 500 euro | `\\d+` = eine oder mehrere Ziffern |

In JSON schreibt man den Rückwärts-Schrägstrich **doppelt**: `\\b`, nicht `\b`.

Erlaubt sind nur `\\b`, `\\w` (ein Buchstabe oder eine Ziffer), `\\d`, `\\s` (Leerzeichen), `\\.` (Punkt) und `\\$`. In eckigen Klammern `[ ]` darf kein Schrägstrich stehen. So verstehen Python und JavaScript die Muster gleich.

### So findest du gute Muster
1. Lies echte Warnungen der Polizei und frag Leute, die Türkisch sprechen: Was sagen die Betrüger wörtlich?
2. Schau dir an, was beim selben Signal bei `de` steht. Überlege, wie man das **wirklich sagt**. Übersetze nicht Wort für Wort.
3. Türkische Wörter bekommen viele Endungen. Nimm deshalb meistens den Wortstamm mit `\\b` davor und ohne `\\b` danach.
4. Überlege bei jedem Muster: **Welcher harmlose Satz würde das auch auslösen?** Ist das Wort zu häufig, nimm ein Wort dazu.
5. Alle Muster aller Sprachen laufen immer gleichzeitig. Ein kurzes türkisches Wort darf also kein normales deutsches Wort sein.

### Groß, klein und besondere Buchstaben
Vor der Suche macht die App alles klein und vereinheitlicht manche Zeichen (Block `"normalize"` oben in `rules.json`). Schreib Muster deshalb **klein**.

Türkisch hat zwei verschiedene i:
- Aus `İ` macht die App `i`. Das klappt von allein.
- Aus dem großen `I` wird immer `i`, auch wenn im Türkischen `ı` gemeint ist. Schreib deshalb in Mustern `[ıi]` statt `ı`. Dann passt beides.
- Viele Leute tippen ohne Sonderzeichen, also `s` statt `ş`. Mit `[şs]`, `[çc]`, `[ğg]`, `[üu]`, `[öo]` findest du auch das.

Arabische Muster sehen im Editor oft durcheinander aus, weil links und rechts gemischt wird. Das ist nur die Anzeige.

## Schritt 4: Testen

```bash
cd backend
python -m pytest
```

- `test_language_is_complete` listet genau auf, was noch fehlt.
- `test_patterns_are_safe` sagt dir, wie du ein Muster richtig schreibst.
- `test_parity` prüft, dass Browser und Server dasselbe Ergebnis haben. Dafür muss Node.js installiert sein.

Schreib danach eigene Testsätze in die Liste `SENTENCES` in `backend/test_languages.py`, zum Beispiel sechs Betrugssätze (`True`) und sechs harmlose (`False`). Nimm gerade harmlose Sätze, die gefährlich klingen: ein Enkel, der sich für Geburtstagsgeld bedankt, oder eine Einladung der Polizei zu einem Vortrag.

Einen einzelnen Satz prüfst du so:

```bash
python detector.py "dein Satz"
```

## Schritt 5: In der App ansehen

```bash
cd frontend
python -m http.server 8000
```

Öffne `http://localhost:8000`, wähle deine Sprache im Menü und prüfe:
- Passen alle Texte auf die Knöpfe, auch auf dem Handy?
- Kommt bei einem Betrugssatz eine rote Warnung mit verständlicher Begründung?
- Bleibt ein harmloser Satz grün?

## Zum Schluss

- Lass eine Person, deren Muttersprache das ist, alles lesen. Am besten auch jemanden über 70.
- Deine Testsätze zeigen nur, dass die Regeln funktionieren. Wie gut sie wirklich sind, misst erst `data/holdout.json`. **Passe nie Regeln an die Sätze aus `holdout.json` an**, sonst ist die Messung wertlos.
