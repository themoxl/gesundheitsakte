# Impfkatalog (`immunizations/v1`)

Geladen vom Modul `immunizations` (`backend/app/modules/immunizations/catalog.py`) beim Start und bei
Dateiänderungen. Fehlerhafte Dateien brechen den Start nicht ab, sondern werden im Log gemeldet; die
Tests des Moduls prüfen den Repo-Katalog.

- `stiko.yaml` – Zielkrankheiten (`targets`) und Regeln (`rules`) nach den STIKO-Empfehlungen
  (Epidemiologisches Bulletin 4/2026). Regeln mit `needs_review: true` sind noch nicht am Originaltext
  gegengeprüft; die App kennzeichnet sie überall als „Regel ungeprüft“.
- `vaccines.yaml` – Handelsnamen (`products`) → Zielkrankheiten. Dient der Erkennung im Impfbuch
  (Erfassen) und beim Eintragen. Die Auswahl enthält auch Reiseimpfungen und historische Einträge.
  Impfstoffnamen außerhalb des Katalogs lassen sich als Freitext erfassen. Quellen für die Zuordnungen
  sind die [Impfstofflisten des PEI](https://www.pei.de/impfstoffe), die [Reiseimpfempfehlungen
  von STIKO und DTG](https://edoc.rki.de/handle/176904/13778) sowie die Produktinformationen der EMA
  und für [Vivotif](https://www.fda.gov/vaccines-blood-biologics/vaccines/vivotif) der FDA.

Die Regeln decken einen Teil der Standardimpfungen ab. Altersfenster in Monaten, produktabhängige
Impfschemata sowie Regeln für Reise, Beruf und individuelle Risiken werden nicht ausgewertet.
Für die saisonale COVID-19-Empfehlung im [Epidemiologischen Bulletin 28/2026](https://edoc.rki.de/handle/176904/13784)
wird ab dem 9. Juli 2026 kein Fälligkeitstermin berechnet. Impfungen gegen COVID-19 können weiterhin
erfasst werden.

Ergänzungen zum Schema in `catalog/README.md`:

| Feld | Ebene | Bedeutung |
|---|---|---|
| `source_url`, `valid_until`, `needs_review` | Datei | Vorgaben für alle Regeln der Datei |
| `due_soon_days` | Datei | Anzeige „bald fällig“ (Erinnerungsfenster der App, keine medizinische Schwelle; Vorgabe 60) |
| `aliases` | Ziel | Schreibweisen im Impfbuch („Keuchhusten“) |
| `names` | Regel | Anzeigename („Td-Auffrischung“) |
| `kind` | Regel | `booster` = Auffrischung mit `interval` nach der letzten Dosis (erzeugt Erinnerungen); `window` = `doses` Dosen im Altersfenster `age` (Status im Impfbuch und bei Thea) |
| `doses` | Regel | benötigte Dosen im Altersfenster (`window`) |
| `needs_review`, `valid_from`, `valid_until`, `source_url` | Regel | überschreiben die Datei-Vorgaben |

**Auswertung je Zielkrankheit** (`backend/app/modules/immunizations/rules.py`):

- Eine Dosis zählt für jede Zielkrankheit ihres Impfstoffs (Katalog-Zuordnung oder von Hand gewählt).
- `booster`: fällig am Datum der letzten Dosis + Intervall. Die Regel gilt, wenn das Alter heute oder am
  Fälligkeitstag im Altersfenster liegt. Zustände: aktuell · bald fällig (`due_soon_days`) · fällig · kein Eintrag.
- `window`: erfüllt, wenn im Altersfenster genug Dosen eingetragen sind; offen, solange das Fenster läuft;
  danach „nicht eingetragen“. Vor Beginn des Fensters erscheint die Regel nicht.
- Ohne Geburtsdatum der Person werden keine Regeln ausgewertet.
- Die App gibt keine Empfehlungen über den Katalog hinaus.
