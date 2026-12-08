# ATC-GM (amtliche ATC-Klassifikation für Deutschland)

Dieser Ordner enthält **keine Daten**. Die ATC-Klassifikation wird nicht mit der App ausgeliefert, sondern von
jeder Installation selbst geladen und importiert. Sie dient nur der Autovervollständigung im Medikamenten-Formular
(Code ↔ Bezeichnung). Eine Zuordnung PZN ↔ ATC ist kommerziell und wird weder mitgeliefert noch berechnet.

## Bezug

1. Beim BfArM die aktuelle Fassung herunterladen: Kodiersysteme › Klassifikationen › ATC › Downloads
   („ATC-Klassifikation mit DDD-Angaben, amtliche Fassung“, z. B. `atc-ddd-amtlich-2026`).
2. Die Nutzungsbedingungen auf der Download-Seite lesen und beachten (Quellenangabe, unveränderte Weitergabe).
3. Datei **außerhalb des Repos** ablegen (dieser Ordner ignoriert alle Dateien außer README/NOTICE).

## Import

```bash
cd backend
py -3.12 -m uv run app import-atc "C:\Pfad\zur\atc-ddd-amtlich-2026.xlsx" --source-version "ATC-GM 2026"
# --replace löscht vorher alle bisher importierten Codes (beim Jahreswechsel empfohlen)
```

Akzeptierte Formate: `.xlsx`, `.xls`, `.csv`/`.txt` (Trennzeichen `;`, Tab oder `,`; UTF-8 oder Windows-1252) sowie
Textzeilen der Form `<Code> <Bezeichnung>`. Die Spaltenerkennung ist heuristisch: Die erste Zelle, die wie ein
ATC-Code aussieht (`A`, `A02`, `A02B`, `A02BC`, `A02BC01`), ist der Code, die nächste Textzelle die Bezeichnung;
weitere Zellen (DDD, Einheit, Applikationsweg, Hinweise) werden unverändert in `extra` gespeichert.
**Ungeprüft:** Das genaue Spaltenlayout der Fassung 2026 wurde nicht gegen eine Originaldatei getestet – nach dem
Import mit `GET /api/v1/medications/atc-status` die Anzahl prüfen (erwartet: einige Tausend Codes).

Tabelle: `medications_atc` (Code, Bezeichnung, Ebene 1–5, `extra`, `source_version`). Endpunkte:
`GET /api/v1/medications/atc?q=` (Autovervollständigung), `GET /api/v1/medications/atc-status`.
