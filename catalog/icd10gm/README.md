# ICD-10-GM (BfArM) – nur Anleitung, keine Daten

Dieser Ordner enthält **keine** ICD-10-GM-Daten. Die Klassifikation wird lokal importiert und landet nur in
der Datenbank im `GA_DATA_DIR` (Tabelle `conditions_icd10gm_code`). Sie dient der Code-Suche (Autovervoll-
ständigung) und zeigt neben einem gedruckten Code den amtlichen Titel an. Diagnosen bleiben so gespeichert,
wie sie im Befund stehen – der Import ändert keine erfassten Codes.

## Herunterladen

1. BfArM › Kodiersysteme › Klassifikationen › ICD-10-GM › Downloads:
   <https://www.bfarm.de/DE/Kodiersysteme/Klassifikationen/ICD/ICD-10-GM/_node.html>
2. Eine der beiden Fassungen der **Systematik** des gewünschten Jahres herunterladen:
   - **ClaML** (`icd10gm<Jahr>syst-claml.zip`, darin `…syst_claml_<Datum>.xml`), oder
   - **Metadaten/ASCII** (`icd10gm<Jahr>syst-meta.zip`, darin `Klassifikationsdateien/icd10gm<Jahr>syst_kodes.txt`).
3. Die Nutzungsbedingungen des BfArM beachten (siehe `NOTICE`).

## Importieren

```bash
cd backend
py -3.12 -m uv run app import-icd10gm "C:\Downloads\icd10gm2026syst-claml.zip"
# oder direkt die XML- bzw. *_kodes.txt-Datei; Version optional überschreiben:
py -3.12 -m uv run app import-icd10gm icd10gm2026syst_kodes.txt --version 2026
```

- ZIP, XML und TXT werden erkannt. Die Version wird aus dem ClaML-Titel bzw. dem Dateinamen gelesen.
- Ein erneuter Import **ersetzt** die Tabelle vollständig (z. B. beim Jahreswechsel).
- Status in der App: Einstellungen › Diagnosen (Anzahl Codes, Version, Importzeitpunkt);
  API `GET /api/v1/conditions/icd10gm/status`, Suche `GET /api/v1/conditions/icd10gm?q=J45`.

## Was importiert wird

- ClaML: alle Klassen der Art `category` (Drei-, Vier- und Fünfsteller) mit dem bevorzugten Titel
  (`Rubric kind="preferred"`), unverändert. Kapitel und Gruppen werden übersprungen.
- ASCII: Feld 7 (Schlüsselnummer ohne Kreuz/Stern/Ausrufezeichen), Feld 9 (Klassentitel), Feld 2 (terminal).
- Kreuz-/Stern-/Ausrufezeichen-Kennzeichen werden für die Suche entfernt, der Titel bleibt wörtlich.

## Warum nicht im Repo?

Die ICD-10-GM ist ein amtliches Werk (§ 5 Abs. 2 UrhG) und darf unverändert mit Quellenangabe weitergegeben
werden. Damit das Repo klein bleibt und immer die passende Jahresversion genutzt wird, lädt jede Installation
die Datei selbst herunter. Falls die Daten später doch mitgeliefert werden, gehören sie unverändert in diesen
Ordner – unter der eigenen Lizenzangabe in `NOTICE`, nicht unter AGPL.
