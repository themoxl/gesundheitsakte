# Evals

Extraktions-Benchmark (plan.md §7): misst pro Modell und Strategie (Textebene, OCR, Bildmodell, Barcode), wie viele Felder richtig erkannt werden. Für deutsche Befunde gibt es keinen öffentlichen Benchmark – deshalb zwei eigene Sätze:

- **Demo-Satz** im Repo: synthetische Dokumente aus `demo/` mit Soll-JSON in `demo/golden/`.
- **Privater Satz** außerhalb des Repos: `PRIVATE_EVAL_DIR` mit echten, bestätigten Werten (Ziel etwa 30 Seiten). Gleicher Aufbau wie der Demo-Satz: Dokumente beliebig im Ordner, je Dokument ein Soll-JSON in `golden/<datei>.json` mit `"file": "<relativer Pfad>"`. Ergebnisse daraus werden nie committet.

## Aufruf

```bash
cd backend
py -3.12 -m uv run app eval                                   # Demo-Satz, App im Prozess mit temporärem DATA_DIR
py -3.12 -m uv run app eval --only "labor-*" --show-values    # nur Laborbefunde, Abweichungen mit Werten
py -3.12 -m uv run app eval --ai-url http://127.0.0.1:1234/v1 --ai-model <modell> --ai-vision   # lokales Modell (LM Studio)
py -3.12 -m uv run app eval --settings-json ki.json         # weitere Einstellungen für den Lauf setzen
$env:PRIVATE_EVAL_DIR="D:\Eval"; py -3.12 -m uv run app eval --set private
$env:GA_EVAL_PASSWORD="…"; py -3.12 -m uv run app eval --provider http --url http://127.0.0.1:8000 --person-id <id>
py -3.12 -m uv run app eval --provider replay --replay <ergebnisordner>   # gespeicherte Antworten neu bewerten
```

| Option | Bedeutung |
|---|---|
| `--set demo\|private` | Demo-Satz (Standard) oder `PRIVATE_EVAL_DIR` (auch `GA_PRIVATE_EVAL_DIR`) |
| `--dir PATH` | anderer Satz-Ordner |
| `--provider inprocess` | Standard: startet die App im Prozess mit einem **temporären** DATA_DIR (wird danach gelöscht), legt die Demo-Familie an, lädt jedes Dokument hoch und ruft die Extraktion über die HTTP-API auf. Der eigene DATA_DIR wird nie angefasst. |
| `--provider http` | gegen einen laufenden Server (`--url`, `--username`, Passwort über `--password-stdin` oder `GA_EVAL_PASSWORD`); alle Dokumente landen bei `--person-id` – am besten eine eigene Eval-Instanz verwenden |
| `--provider replay` | bewertet die gespeicherten Antworten eines früheren Laufs (`--replay <ordner>`) neu, z. B. nach einer Änderung an `mapping.yaml` |
| `--ai-url URL`, `--ai-model ID`, `--ai-vision` | inprocess: legt einen OpenAI-kompatiblen KI-Anbieter als Standard an (ohne `--ai-model`: erstes Modell aus `/models`; `--ai-vision`: kann Bilder lesen, für Scans und Fotos) |
| `--settings-json FILE` | JSON `{"schlüssel": wert}`, wird vor dem Lauf mit `set_setting` in den temporären DATA_DIR geschrieben (z. B. die `ai.*`-Einstellungen des KI-Anbieters; für ein Cloud-Modell zusätzlich `"ai.local_only": false`) |
| `--only`, `--kind` | Auswahl nach Dateimuster bzw. Dokumentart |
| `--out DIR` | Ergebnisordner (Standard: Temp-Ordner bzw. `PRIVATE_EVAL_DIR/_results/<zeit>`); muss außerhalb des Repos liegen |
| `--no-values` | `report.json` ohne Werte, keine gespeicherten Antworten |
| `--show-values` | Abweichungen mit Werten im Terminal – nur beim Demo-Satz |
| `--timeout`, `--fail-under` | Sekunden je Dokument; Exit 1, wenn F1 gesamt unter dem Wert liegt |

Exit-Codes: 0 ok, 1 unter `--fail-under`, 2 Abbruch (Satz/Ordner/Anmeldung), 3 nichts ausgewertet (kein Erfassungs-Schema oder `POST /capture/extract` antwortet 501).

## Was gemessen wird

Ablauf je Dokument und Ziel (`targets` im Soll-JSON):

1. Erfassungs-Schema wählen: ein Vorschlag aus `captureKinds`, sonst das Schema des Moduls, das die Dokumentart kann (`GET /api/v1/capture/schemas`).
2. Dokument hochladen, Textextraktion abwarten (`textSource` zeigt den Weg: `text_layer`, `ocr`, `vision`, `none`).
3. `POST /api/v1/capture/extract {documentId, kind}` und warten, bis die Erfassung im Status `review` ist.
4. Nutzlast mit dem Soll vergleichen:
   - Kopf-Felder nach Namen, Einträge (z. B. Laborwerte) über die `itemKey`-Felder zugeordnet (Zahlen/Daten exakt, Text unscharf).
   - Je Feld: `correct`, `wrong`, `missing` (erwartet, nicht erkannt), `extra` (erkannt, aber nicht erwartet) oder `unsupported` (das Schema hat kein solches Feld – aus der Wertung genommen und gesondert gelistet).
   - **Präzision** = richtig / erkannt, **Recall** = richtig / erwartet, **Werte** = Anteil exakt richtiger Messwerte unter den zugeordneten Einträgen, **Einheiten** = Anteil richtiger Einheiten.
   - Normalisierung: Dezimalkomma/-punkt, Vergleichszeichen (`< 0,6`), Bereiche (`12,0 – 15,4` = `12.0-15.4`), Datumsformate (`12.03.2026` = `2026-03-12`, Monatsgenauigkeit), Einheiten-Schreibweisen (`µl`/`ul`, `mm[Hg]`/`mmHg`). Keine medizinische Bewertung.
5. Ausgabe: Tabelle je Dokument, Zusammenfassung je Dokumentart und je Weg, `report.json` und `predictions/<datei>/<ziel>.json` im Ergebnisordner.

Ziele ohne Schema oder ohne verfügbare Extraktion werden gelistet, aber nicht bewertet. Fehler und Zeitüberschreitungen zählen als „nichts erkannt“.

## Stand-in (Prüfung von Harness und Zuordnung)

`backend/tests/standin.py` ist ein kleiner OpenAI-kompatibler Server, der aus `demo/golden/` antwortet (Textdokumente über ihre gedruckten Werte, Scans und Fotos über einen Bild-Fingerabdruck). Mit ihm muss der Demo-Satz 100 % erreichen – sonst passt `mapping.yaml` oder ein `captureKinds`-Hinweis nicht mehr zu den Erfassungs-Schemas:

```bash
cd backend
py -3.12 -m uv run python -m tests.standin --port 18953        # eigenes Terminal
py -3.12 -m uv run app eval --ai-url http://127.0.0.1:18953/v1 --ai-vision --fail-under 0.99
```

Dasselbe prüft `backend/tests/test_e2e_capture.py` automatisch (dazu Hochladen → Extraktion → Übernahme je Erfassungsart).

## Zuordnung der Felder (`mapping.yaml`)

Die Soll-Felder sind neutral (`name`, `value`, `unit`, `reference`, `documentDate` …). Welcher Schlüssel der Nutzlast eines Moduls dazu passt, steht als Alias-Liste in [`mapping.yaml`](mapping.yaml) (zusätzlich zu den eingebauten Aliasen). Aliase können in Listen greifen (`ingredients.0.name`), Werte verbinden (`quantity+unit`) oder per Regex zerlegen (`icd10_code|^(\S+)`). Kopf-Felder zählen nur als „im Schema“, wenn das Schema sie auf oberster Ebene hat. Ändert ein Modul sein Payload-Modell, reicht ein Eintrag dort – mit `--provider replay` lässt sich ein früherer Lauf sofort neu bewerten.

## Datenschutz

- Der private Satz und alle Ergebnisse liegen außerhalb des Repos (`app eval` bricht sonst ab).
- Das Terminal zeigt nur Zahlen. Werte erscheinen nur mit `--show-values` und nur beim Demo-Satz; Logs auf INFO enthalten keine Werte.
- `report.json` enthält erwartete und erkannte Werte (für die Fehlersuche), außer mit `--no-values`. Nur aggregierte Zahlen ohne Werte dürfen geteilt werden.

## Thea-Evals

`evals/thea/` (feste Fragen mit erwarteten Grenzen, docs/thea.md §12) gehört zu Agent B.

Zuständig: Agent H (demo-ops).
