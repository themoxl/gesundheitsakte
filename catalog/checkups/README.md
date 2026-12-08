# Vorsorge-Katalog (`checkups/v1`)

Regeln für Vorsorge- und Früherkennungsuntersuchungen. Geladen vom Modul `checkups`
(`backend/app/modules/checkups/catalog.py`, strenge pydantic-Modelle, unbekannte Schlüssel sind Fehler).
Das Schema ist eine **Obermenge** der Skizze in [`../README.md`](../README.md).

Prüfen: `cd backend && py -3.12 -m uv run app checkups-catalog-check` bzw. `pytest app/modules/checkups`.

Die App ist **reine Dokumentation**: Sie zeigt „laut Katalog fällig ab …“ mit Quelle, gibt keine Empfehlung
und rechnet keine Schwellen, die hier nicht mit Quelle stehen.

## Datei

```yaml
schema: checkups/v1
source: "G-BA Krebsfrüherkennungs-Richtlinie (KFE-RL, Fassung …)"   # Pflicht
authority: G-BA            # optional: Kurzname für Texte („laut Katalog … (G-BA)“), Vorgabe = source
valid_from: 2026-01-01     # Pflicht
valid_until: null          # optional
rules: [...]
bonus: {...}               # optional, höchstens in einer Datei (Zahn-Bonusheft)
```

Dateien, deren Name mit `_` beginnt, werden ignoriert (Entwürfe).

## Regel

```yaml
- id: skin_cancer_35              # Slug ^[a-z][a-z0-9_]*$, eindeutig über alle Dateien, STABIL
                                  # (Einträge und Erinnerungs-Schlüssel checkups:<id>:<datum> hängen daran)
  names: {de: Hautkrebs-Screening, en: Skin cancer screening}
  group: cancer                   # optional: adult | cancer | child | dental | … (Sortierung im Formular)
  sex: any                        # any | female | male (Person: sex_for_reference)
  age: {min: 35, max: null}       # vollendete Jahre, beide Grenzen inklusive (siehe unten)
  interval: {type: calendar_year_gap, calendar_years: 2}
  source_url: "https://…"         # Pflicht, https
  authority: G-BA                 # optional, überschreibt die Datei
  notes: {de: "…", en: "…"}       # optional; Pflicht in der Praxis, wenn needs_review: true
  needs_review: false             # true = nicht an der Originalquelle gegengeprüft (UI: „ungeprüft“)
  valid_from: 2026-01-01          # optional, schränkt die Datei weiter ein (späteres Datum gilt)
  valid_until: null               # optional (früheres Datum gilt)
  start_unknown: false            # true = beschlossen, Beginn unbekannt -> nie fällig, Hinweis in der UI
  review_by: 2027-12-31           # optional: Überprüfung vorgesehen bis … (Regel bleibt gültig)
```

**Alter:** `age: {min: 18, max: 34}` heißt vom 18. Geburtstag bis zum Tag vor dem 35. Geburtstag.
`max: null` = offen. Einträge außerhalb des Altersbereichs zählen für die Regel nicht (z. B. ein
Hautkrebs-Screening mit 34). Ohne Geburtsdatum: Zustand `not_applicable`, Grund `birth_date_missing`.

**Gültigkeit:** außerhalb von `valid_from`/`valid_until` (Datei und Regel kombiniert) ist die Regel
`not_applicable` (`not_valid_yet` bzw. `expired`). Für Prüfaufträge (G-BA prüft Check-up und
Hautkrebs-Screening bis Ende 2027) **nicht** `valid_until` setzen, sondern `review_by` + Hinweis in `notes`.

### Intervall-Typen

| `type` | Felder | Bedeutung | Beispiel |
|---|---|---|---|
| `once` | – | einmal im Altersbereich; Einträge vor dem Bereich zählen nicht | Check-up 18–34 |
| `every_n_years` | `years`, optional `max_count` | nächste = letzte + `years`; nach `max_count` Einträgen erledigt | Check-up ab 35 (3), iFOBT (2), Koloskopie (10, max 2) |
| `per_calendar_year` | – | einmal je Kalenderjahr, fällig ab 1. Januar (bzw. ab Altersbeginn) | Zahn ab 18 |
| `per_half_year` | – | einmal je Kalenderhalbjahr (Jan–Jun, Jul–Dez) | Zahn unter 18 |
| `calendar_year_gap` | `calendar_years` (Vorgabe 2) | nächste frühestens am 1. Januar von (Jahr der letzten + `calendar_years`) | Hautkrebs-Screening (KFE-RL §29) |
| `child_window` | Regel-Felder `window`, optional `tolerance` | einmal im Zeitraum nach der Geburt; statt `age` | U1–U9, J1 |

`calendar_year_gap`: letzte am 31.12.2024 → fällig ab 01.01.2026; letzte am 01.01.2025 → ab 01.01.2027.
Ohne frühere Untersuchung fällig ab dem Geburtstag, mit dem der Altersbereich beginnt.

### Kinder-Zeiträume (`child_window`)

```yaml
window:    {from: {months: 2}, to: {months: 4}, label: {de: "3.–4. Lebensmonat", en: "month 3–4 of life"}}
tolerance: {from: {months: 1}, to: {months: 4, days: 15}, label: {de: "2.–4½. Lebensmonat", en: "…"}}
```

- Versatz ab Geburt mit `years`, `months`, `weeks`, `days` (kombinierbar); `from` inklusive, `to` exklusive.
- Umrechnung der Richtlinien-Sprache: „n. Lebenstag“ beginnt bei `days: n-1` (Geburtstag = 1. Lebenstag),
  „n. Lebenswoche“ bei `weeks: n-1`, „n. Lebensmonat“ bei `months: n-1`.
- Zustände: vor dem Zeitraum `not_yet`/`due_soon` (Toleranzbeginn vor dem Zeitraum: `tolerance_early`),
  im Zeitraum `due` (`window_open`), danach bis Toleranzende `due` (`tolerance_open`), danach
  `not_applicable` (`window_passed`). Ein Eintrag (egal wann) = `done_once`.
- Unbekannte Toleranz: `tolerance` weglassen, `needs_review: true` und Hinweis in `notes`.

## Zustände und Gründe (Ausgabe von `GET /api/v1/checkups/status`)

`due` (fällig – warnfarben mit Text, nie rot) · `due_soon` (innerhalb von 60 Tagen) · `ok` (erledigt,
nächste später) · `not_yet` (Alter/Zeitraum noch nicht erreicht) · `done_once` (einmalige Regel erledigt
oder `max_count` erreicht) · `not_applicable` (Geschlecht, Gültigkeit, Zeitraum vorbei, Daten fehlen).
Gründe (`reasonCode`): `birth_date_missing`, `sex_missing`, `sex_mismatch`, `not_valid_yet`, `expired`,
`start_unknown`, `age_not_reached`, `window_passed`, `never_done`, `interval_elapsed`, `interval_running`,
`window_ends`, `max_count_reached`, `done_in_window`, `done_this_period`, `due_this_period`, `window_open`,
`tolerance_open`, `tolerance_early`.

Einträge haben eine Genauigkeit (`day | month | year`); gespeichert wird der erste Tag des Zeitraums
(„05/2023“ → 2023-05-01). Ein Eintrag zählt für einen Altersbereich, wenn irgendein Tag seines Zeitraums
darin liegt; die nächste Fälligkeit wird vom ersten Tag aus gerechnet (also eher zu früh als zu spät).

## Zahn-Bonusheft (`bonus`)

```yaml
bonus:
  rules: [dental_adult, dental_child]   # Regeln, deren Einträge zählen (müssen existieren)
  adult_age: 18                          # vor dem Jahr dieses Geburtstags: eine Kontrolle je Halbjahr
  levels: [{years: 0, percent: 60}, {years: 5, percent: 70}, {years: 10, percent: 75}]   # aufsteigend, ab 0
  exempt_years: [2020]                   # fehlendes Jahr ist keine Lücke (zählt zur Serie)
  tolerated_gaps: 1                      # weitere Lücken, die die Serie nicht unterbrechen (BSG 28.05.2026)
  sources: [{label: "§55 SGB V", url: "https://…"}]
  notes: {de: "…", en: "…"}
  unverified_notes: [{de: "… [ungeprüft]", en: "… [unverified]"}]   # nur angezeigt, nie angewendet
  needs_review: false
```

Berechnung (`backend/app/modules/checkups/bonus.py`): Jahre vom ersten Zahn-Eintrag bis heute; das
laufende Jahr ist `open` (keine Lücke), bis es vorbei ist, und zählt erst, wenn erledigt. Die Serie läuft
vom letzten abgeschlossenen (oder schon erledigten laufenden) Jahr rückwärts; toleriert wird die jüngste
Lücke; eine Serie beginnt immer mit einem erledigten Jahr. Die Stufe ist die höchste, deren `years` die
Serie erreicht. Ergebnis ohne Gewähr – maßgeblich ist die Krankenkasse.

## Inhalt (Stand 2026-12-03)

| Datei | Regeln | ungeprüft |
|---|---|---|
| `gesundheitsuntersuchung.yaml` | `checkup_18_34`, `checkup_35` (`review_by` 2027-12-31) | – |
| `krebsfrueherkennung.yaml` | `skin_cancer_35` (`review_by` 2027-12-31), `colorectal_ifobt_50`, `colorectal_colonoscopy_50`, `mammography_50_75`, `mammography_45_49` (`start_unknown`), `prostate_45` | Darmkrebs (Zusatzregeln nach Koloskopie bzw. ab 65 nur als Hinweis), Mammographie 45–49, Prostata |
| `zahn.yaml` | `dental_adult`, `dental_child` + `bonus` | `dental_child` (Altersbeginn 6 nach §22 SGB V) |
| `kinder.yaml` | `u1`–`u9`, `u7a`, `j1` | `j1` (Toleranz, Fundstelle) |

Bewusst **nicht** aufgenommen: Zervix-Screening und Bauchaortenaneurysma-Ultraschall – ihre Fundstelle
(oKFE-RL bzw. Gesundheitsuntersuchungs-Richtlinie) ist nicht die KFE-RL und wurde nicht geprüft.
Vor dem Ergänzen jede Regel an der Originalquelle gegenprüfen; ohne Prüfung `needs_review: true`.
