# Kataloge

Fachliches Wissen liegt als YAML im Repo, nicht im Code (plan.md §13). Contributors ergänzen Aliase, Codes, Vorsorge- und Impfregeln per Pull Request, ohne Python zu schreiben.

**Regeln für alle Kataloge**

- Jede Datei nennt ihre **Quelle** (`source`), Regeln zusätzlich `source_url` und einen **Gültigkeitszeitraum** (`valid_from`, optional `valid_until`). Vor dem Eintragen an der Originalquelle gegenprüfen.
- **Keine erfundenen medizinischen Grenzwerte.** Schwellen nur mit belegter Quelle.
- Kennungen (`id`) sind Slugs: `^[a-z][a-z0-9_]*$`, stabil (Datenbank und Erinnerungs-Schlüssel hängen daran).
- Texte immer zweisprachig: `{de: …, en: …}`.
- Dateien, deren Name mit `_` beginnt, werden ignoriert (Entwürfe).
- LOINC-, ICD-10-GM- und ATC-Rohdaten gehören in eigene Ordner mit eigener Lizenzdatei (`loinc/`, `icd10gm/`, `atc/`), unverändert.
- Validierung: `cd backend && py -3.12 -m uv run app catalog-check` (Beobachtungen) bzw. die Tests des jeweiligen Moduls.

| Ordner | Schema | Geladen von | Fachlich |
|---|---|---|---|
| `observations/` | `observations/v1` | Kern (`app/core/observations/catalog.py`, beim Start) | Labor (`labs*.yaml`), Vitalwerte (`vitals*.yaml`) |
| `derived/` | `derived/v1` | Modul `labs` | berechnete Labormarker |
| `checkups/` | `checkups/v1` (Obermenge, siehe [checkups/README.md](checkups/README.md)) | Modul `checkups` | Vorsorge (G-BA) |
| `immunizations/` | `immunizations/v1` | Modul `immunizations` | Impfungen (STIKO) |
| `thea/` | `thea-grenzen/v1` (`grenzen.yaml`) | Kern `thea` (Antwortprüfung) | Grenzen der Assistentin |

Allgemeiner Lader für Module: `from app.catalog import load_catalog` (pydantic-validiert, siehe `backend/app/catalog.py`).

---

## `observations/*.yaml` – Labor- und Vitalwert-Codes (`observations/v1`)

Wird beim Start in `observation_code`, `code_alias` und `unit_alias` übernommen (Upsert; Benutzer-Aliase bleiben erhalten).

```yaml
schema: observations/v1
category: laboratory            # laboratory | vital-signs | activity | survey | other (Vorgabe für die Datei)
panel: blutbild                 # optional: Gruppe für Matrix/Navigation
source: "LOINC 2.78; Aliase aus synthetischen Befunden"
codes:
  - id: hb                      # Slug, eindeutig über ALLE Dateien
    loinc: "718-7"              # offizieller Code oder eigener mit Präfix X (z. B. "XGA0001")
    names: {de: Hämoglobin, en: Hemoglobin}       # beide Pflicht; werden automatisch Aliase
    canonical_unit: g/dL        # UCUM
    molar_mass: null            # g/mol, nur für Masse <-> Stoffmenge (mg/dL <-> mmol/L)
    plausible: {min: 3, max: 25}   # Plausibilitätsprüfung beim Erfassen, KEIN Referenzbereich
    decimals: 1
    value_type: quantity        # quantity | text | ordinal
    category: laboratory        # optional, überschreibt die Datei-Vorgabe
    panel: blutbild             # optional
    sort_order: 10              # optional
    description: {de: "…", en: "…"}   # optional, neutral, keine Wertungen
    aliases:                    # Schreibweisen in Befunden, je Sprache
      de: [Hb, HGB, "Hämoglobin (Hb)"]
      en: [Haemoglobin]
units:                          # optional: Schreibweisen -> UCUM
  - {raw: "g/dl", ucum: "g/dL"}
  - {raw: "Tsd/µl", ucum: "10*3/uL"}
  - {raw: "G/l", ucum: "10*9/L", exact: true}   # genaue Schreibweise (Groß-/Kleinschreibung zählt)
```

Referenzbereiche gehören **nicht** in den Katalog, sondern zur Messung (Labor, Methode, Alter, Geschlecht).
Alias-Normalisierung: NFKC, Kleinschreibung (`casefold`), Leerraum zusammengefasst, `.:;,*` am Rand entfernt.
Ein Name darf bei mehreren Codes stehen, wenn Befunde ihn für verschiedene Größen drucken (Elektrophorese-Fraktion
in % und in g/dl, HbA1c in % und in mmol/mol). Die Codes brauchen dann verschiedene kanonische Einheiten; das
Labor-Modul wählt nach der gedruckten Einheit (Regel im Kopf von `observations/labs.yaml`).
Einheiten mit `exact: true` werden **nicht** normalisiert und vor allen anderen Aliasen mit genauer Schreibweise
verglichen (`G/l` = 10⁹/l Zellzahl, `g/l` = Gramm je Liter).

## `derived/*.yaml` – berechnete Marker (`derived/v1`)

Werden nicht gespeichert, sondern aus Messungen desselben Tages berechnet und zeigen ihre Formel (plan.md §6).

```yaml
schema: derived/v1
source: "Formeln aus Labor-CSV; Literaturangaben je Marker"
markers:
  - id: tg_hdl_ratio
    names: {de: TG/HDL-Quotient, en: TG/HDL ratio}
    inputs: [triglycerides, hdl]          # observation code ids
    input_units: {triglycerides: mg/dL, hdl: mg/dL}   # Einheiten, in denen die Formel rechnet
    formula: "triglycerides / hdl"        # Ausdruck über die Input-IDs: + - * / ( ) ln() log10() sqrt()
    unit: "1"                             # UCUM des Ergebnisses
    decimals: 2
    window: same_day                      # same_day | same_week (z. B. Blutdruck-Wochenmittel)
    description: {de: "…", en: "…"}
    reference: "Quelle der Formel"        # Pflicht
    source_url: "https://…"               # optional: Link zur Quelle der Formel
    fallback_inputs: {glucose_fasting: [glucose]}   # optional: Ersatz-Codes, wenn ein Eingang am Tag fehlt
```

`same_week` rechnet derzeit wie `same_day` (Fenster gleicher Tag); siehe `docs/plan.md` Status.

## `checkups/*.yaml` – Vorsorge-Regeln (`checkups/v1`)

Das verbindliche Schema steht in **[checkups/README.md](checkups/README.md)** (Obermenge des ursprünglichen
Entwurfs: Intervall-Typen `once`, `every_n_years`, `per_calendar_year`, `per_half_year`, `calendar_year_gap`,
`child_window` für U1–U9/J1, Zahn-Bonusheft, `needs_review`, `review_by`). Der frühere Schlüssel `once: true`
wird abgelehnt – einmalig heißt jetzt `interval: {type: once}`. Kurzform:

```yaml
schema: checkups/v1
source: "G-BA Gesundheitsuntersuchungs-Richtlinie (Stand 2026)"
valid_from: 2026-01-01
valid_until: 2027-12-31          # optional
rules:
  - id: checkup_35
    names: {de: Check-up ab 35, en: Health check-up 35+}
    source_url: "https://www.g-ba.de/…"
    sex: any                     # any | female | male
    age: {min: 35, max: null}    # vollendete Jahre
    interval: {type: every_n_years, years: 3}
```

## `immunizations/*.yaml` – Impfziele und Auffrischungen (`immunizations/v1`)

```yaml
schema: immunizations/v1
source: "STIKO-Empfehlungen 2026"
valid_from: 2026-01-01
targets:                         # Ziel-Krankheiten
  - id: tetanus
    names: {de: Tetanus, en: Tetanus}
  - id: diphtheria
    names: {de: Diphtherie, en: Diphtheria}
products:                        # optional: Impfstoffe -> Ziele (Erkennung im Impfpass)
  - id: td_combo
    names: {de: Td-Kombinationsimpfstoff, en: Td combination vaccine}
    aliases: [Td-pur, Td-IMMUN]
    targets: [tetanus, diphtheria]
rules:                           # Auffrischungen -> Erinnerungen
  - id: td_booster
    targets: [tetanus, diphtheria]
    age: {min: 18, max: null}
    interval: {years: 10}
    notes: {de: "Nächste Auffrischung einmalig als Tdap.", en: "Next booster once as Tdap."}
    source_url: "https://www.rki.de/…"
```

## `thea/` – Grenzen der Assistentin

`thea/grenzen.yaml`: Sprachmuster (DE/EN, mit Wortformen und Gegenbeispielen als Testfälle), die die Antwortprüfung als Grenzverstoß erkennt (docs/thea.md §5). Schema und Lader liegen beim Thea-Kern (Agent B).
