# Mitmachen

Danke für das Interesse an der Gesundheitsakte. Beiträge sind willkommen: Module, Katalog-Einträge, Integrationen, Übersetzungen, Fehlerberichte.

*English speakers: issues and pull requests in English are welcome. The rules below apply to everyone; the most important one is the first section – never any real health data.*

## 1. Datenhygiene zuerst

Das Projekt verwaltet Gesundheitsdaten. Deshalb gilt ohne Ausnahme:

- **Keine echten Gesundheitsdaten im Repository oder auf GitHub:** nicht im Code, nicht in Tests oder Fixtures, nicht in Screenshots, Logs, Commit-Nachrichten, Issues oder Pull Requests. Auch nicht „anonymisiert“ oder „nur kurz“. Das gilt für eigene Daten ebenso wie für die anderer.
- **Nur synthetische Daten** aus `demo/` verwenden. Tests erzeugen ihre Daten selbst (`backend/tests/helpers.py`: `make_pdf`, `make_scanned_pdf`, `make_png` …).
- **Screenshots nur aus dem Demo-Modus** (`app seed-demo`, siehe [README](README.md#demo-modus)).
- **Logs vor dem Teilen prüfen.** INFO-Logs enthalten keine Werte, DEBUG-Logs unter Umständen schon.
- **Datenverzeichnis außerhalb des Repos.** Die App startet nicht, wenn `GA_DATA_DIR` im Repo liegt. Private Eval-Dokumente liegen in einem eigenen Ordner außerhalb (`PRIVATE_EVAL_DIR`).

### Hygiene-Hook installieren

Einmal pro Klon (gilt auch in Git-Worktrees):

```powershell
py -3.12 scripts/install_hooks.py
```

Der Pre-commit-Hook (`scripts/hygiene_check.py`) blockiert außerhalb von `demo/`:

- PDF-Dateien
- Dateien mit DICOM-Signatur
- Dateien größer als 1 MB

Zusätzlich blockiert er überall Zeilen, die einen Eintrag der **lokalen Sperrliste** enthalten: `~/.config/gesundheitsakte/denylist.txt` (unter Windows `%USERPROFILE%\.config\gesundheitsakte\denylist.txt`). Dort stehen, ein Eintrag pro Zeile, Begriffe, die nie in einem Commit auftauchen dürfen: eigene Namen, Geburtsdaten, Versichertennummern. `#` leitet einen Kommentar ein. Die Datei wird nie committet. Die CI prüft PDFs, DICOM und Dateigrößen zusätzlich für alle Dateien im Repository.

Falls doch einmal etwas Echtes committet wurde: nicht pushen bzw. sofort melden. Ein späterer Commit, der die Datei löscht, entfernt sie nicht aus der Git-Historie.

## 2. Entwicklungsumgebung

Voraussetzungen und Befehle unter Windows stehen in docs/architecture.md §9. Kurz:

```powershell
cd backend;  py -3.12 -m uv sync
cd ..\frontend;  pnpm install
cd ..\backend
$env:GA_DATA_DIR = "$env:TEMP\ga-dev"
py -3.12 -m uv run app seed-demo
py -3.12 -m uv run app serve --reload       # http://127.0.0.1:8000
```

`uv` ist meist nicht im `PATH`; deshalb immer `py -3.12 -m uv …`. Für das Frontend mit Hot Reload: `pnpm dev` im Ordner `frontend` (`http://127.0.0.1:5173`).

## 3. Ein Modul hinzufügen

Die Gesundheitsakte besteht aus einem schlanken Kern und vielen Modulen. Ein neues Modul ist ein neuer Ordner, kein Eingriff in den Kern. Verbindlich ist docs/architecture.md, vor allem §3 (Backend-Modulvertrag) und §6 (Frontend-Modulvertrag); die Optik regelt docs/design.md, Thea docs/thea.md.

1. **Vorlagen kopieren:** `backend/app/modules/_template/` nach `backend/app/modules/<name>/` und `frontend/src/modules/_template/` nach `frontend/src/modules/<name>/`. Ordner mit führendem `_` werden ignoriert.
2. **Ein Ordner pro Modul**, im Backend mit `plugin.py` (`plugin = Plugin(...)`), im Frontend mit `index.ts` (`export default defineModule({...})`). Beides wird automatisch gefunden.
3. **Nie** `main.py`, `plugins.py`, `cli.py` oder `App.tsx` ändern. Ein Modul braucht das nicht; alles läuft über das `Plugin`-Objekt (Router, Tabellen, Zeitleiste, Thea, Export, Erinnerungen, CLI-Befehle …).
4. **Code anderer Module nie importieren.** Querverbindungen laufen über die Verträge (Zeitleiste, Entity-Typen, Verknüpfungen, Erinnerungen, Zusammenfassung).
5. **Demodaten:** Jedes Modul liefert eine Datei `demo.py` mit `seed_demo(session, persons, today)`. `app seed-demo` ruft sie für alle Module auf. Nur erfundene Werte, relativ zu `today`.
6. **Fertig ist ein Modul**, wenn es kann: Handeingabe, Liste und Detail, Einträge in der Zeitleiste, Export, Regel-Aussagen für Thea (`TheaProvider`, `useTheaContext` auf jeder Route), Tests mit synthetischen Daten (CRUD, Personenzugriff: Mitglied ohne Freigabe → 403, Thea, Zeitleiste, Export), Texte auf Deutsch und Englisch.
7. **Datenbank:** Tabellennamen `<modul>_<ding>`, Personendaten mit `PersonOwnedMixin`, Messwerte (Labor, Vitalwerte) in die gemeinsame Tabelle `observation`. Rohwerte (`raw_*`) werden nie überschrieben.

Neue Ideen, die über das laufende Modul hinausgehen, gehören zuerst nach docs/ideas.md bzw. in ein Issue.

## 4. Kataloge

Fachwissen (Labor- und Vitalwert-Codes, Aliase, berechnete Marker, Vorsorge-Regeln, Impf-Intervalle) liegt als YAML in `catalog/` und lässt sich per Pull Request ergänzen, ohne Python zu schreiben. Schema und Regeln: [catalog/README.md](catalog/README.md).

- Jede Datei und jede Regel nennt ihre **offizielle Quelle** (`source`, bei Regeln auch `source_url` und Gültigkeitszeitraum). Vor dem Eintragen an der Originalquelle gegenprüfen.
- **Keine erfundenen medizinischen Grenzwerte.** Referenzbereiche gehören zur Messung, nicht in den Katalog.
- Texte immer zweisprachig (`{de: …, en: …}`).
- Prüfen: `cd backend; py -3.12 -m uv run app catalog-check`.
- LOINC-, ICD-10-GM- und ATC-Rohdaten bleiben unverändert in eigenen Unterordnern mit eigener Lizenzdatei.

## 5. Integrationen

Fremde Datenquellen (Handy-Apps, Home Assistant, Messgeräte) docken über **Ingest-Adapter** an (`IngestAdapter`, docs/architecture.md §3.3):

- Ein Adapter übersetzt nur das Fremdformat in das interne Format, z. B. `observation`. Er gehört zu dem Modul, dessen Daten er liefert, und wird über `Plugin(ingest_adapters=[...])` registriert.
- Erreichbar unter `POST /api/v1/ingest/<adapter>` mit einem API-Token (Scope `ingest`).
- Mehrfaches Senden muss harmlos sein: Doppelte über `source_ref` bzw. Quelle + Code + Zeitpunkt + Wert erkennen.
- Referenz: `backend/app/core/ingest/adapters.py`.
- Beispieldateien für Tests nur synthetisch, unter `demo/`.

## 6. Übersetzungen

- **Deutsch zuerst, Englisch vollständig.** Jedes Modul hat `i18n/de.json` und `i18n/en.json` (Backend im Modulordner, Frontend unter `frontend/src/modules/<name>/i18n/`).
- Keine Texte fest im Code. Zahlen und Daten über die Formatierungsfunktionen (`format_number`, `format_date` bzw. `formatNumber`, `formatDate`).

## 7. Grenzen für KI und Thea

- **Keine Diagnosen, keine Dosierempfehlungen, keine Wechselwirkungsprüfung.** Das gilt für KI-Funktionen, Thea-Aussagen und reine Regel-Logik.
- KI ordnet, extrahiert, fasst zusammen, erklärt Begriffe und bereitet Fragen für den Arzt vor. Jede Zahl braucht ihre Quelle.
- **Rohwerte werden nie überschrieben;** Normalisierung ist eine abgeleitete Sicht.
- KI-Ergebnisse werden erst übernommen, wenn ein Mensch sie in „Erfassen und Prüfen“ bestätigt.
- Cloud-Aufrufe nur nach Ausgangsvorschau; „Nur lokal“ wird serverseitig durchgesetzt. Keine Umgehungen.

## 8. Qualitätsprüfungen

Vor jedem Pull Request müssen diese Befehle grün sein (dieselben Prüfungen laufen in der CI):

```bash
cd backend && py -3.12 -m uv run pytest -q && py -3.12 -m uv run ruff check . && py -3.12 -m uv run ruff format --check . && py -3.12 -m uv run pyright
cd frontend && pnpm gen:api && pnpm typecheck && pnpm test && pnpm build
```

`&&` funktioniert in PowerShell 7 und Git Bash; in Windows PowerShell 5.1 die Befehle einzeln ausführen. `pnpm gen:api` erzeugt die TypeScript-Typen aus dem Backend und ist nach jeder Backend-Änderung nötig.

**Demo-Dokumente** neu erzeugen (deterministisch, vom Wurzelordner des Repos aus):

```powershell
py -3.12 -m uv run --project backend python demo/generate/build.py
```

Geänderte Demo-Dokumente zusammen mit ihrem Soll-JSON committen.

**Evals:** `app eval` misst, wie gut die Extraktion Felder aus den Demo-Dokumenten (oder einem privaten Satz außerhalb des Repos) erkennt, z. B. `py -3.12 -m uv run app eval --set demo`. Optionen und Auswertung: [evals/README.md](evals/README.md). Ergebnisse aus privaten Dokumenten nie committen.

## 9. Abhängigkeiten

Neue Abhängigkeiten nur, wenn die vorhandenen wirklich nicht reichen, und bitte vorher in einem Issue ansprechen. Die Lizenz muss mit AGPL-3.0 vereinbar sein. Modelle oder Gewichte mit einschränkenden Lizenzen (z. B. OpenRAIL-M mit Umsatzgrenze) werden nicht mitgeliefert. Übernommener Fremdcode braucht eine kompatible Lizenz und eine Namensnennung.

## 10. Commits und Pull Requests

- **Logische Commits:** eine Änderung pro Commit, keine Sammel-Commits mit Unzusammenhängendem.
- **Aussagekräftige Nachrichten:** kurze Betreffzeile im Imperativ, z. B. „Labor: Einheit µmol/l als Alias ergänzen“; darunter bei Bedarf das Warum.
- Nie echte Daten in Commit-Nachrichten, Branch-Namen, Issues oder PR-Beschreibungen.
- Ein Pull Request beschreibt, was sich ändert und wie es getestet wurde. Screenshots nur aus dem Demo-Modus.
- Sicherheitslücken nicht als öffentliches Issue melden, sondern wie in [SECURITY.md](SECURITY.md) beschrieben.

## 11. Lizenz der Beiträge

Beiträge stehen unter der Lizenz des Projekts: **AGPL-3.0-or-later** ([LICENSE](LICENSE)). Wer einen Pull Request einreicht, stimmt dem zu und bestätigt, dass er die Rechte am Beitrag hat. Die Vollkataloge von ICD-10-GM und ATC werden separat bezogen. Für einzelne referenzierte LOINC-Codes gelten die Hinweise unter `catalog/loinc/`.
