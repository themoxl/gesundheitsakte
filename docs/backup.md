# Sicherung, Wiederherstellung und Export

Stand: 2026-12-03 · Gilt für `app backup`, `app restore`, `app export` und Einstellungen › „Export & Sicherung“ · Ergänzt plan.md §5

## Kurzfassung

- **Sicherung** = alles, was du brauchst, um die App auf einem anderen Rechner genau so weiterzubetreiben: Datenbank, Originale (`library/`) und abgeleitete Dateien (`derived/`), mit Prüfsummen.
- **Export** = deine Daten in offenen Formaten (JSON, CSV, optional mit Originalen), lesbar ohne die App. Kein Ersatz für die Sicherung.
- Der Datenordner (`GA_DATA_DIR`) gehört **nicht** in OneDrive/Dropbox: SQLite kann in Sync-Ordnern beschädigt werden. Die **Sicherungsdatei** darfst du dorthin oder aufs NAS legen.
- Sicherungen und Exporte enthalten Gesundheitsdaten. Lege sie verschlüsselt ab (z. B. 7-Zip mit AES-256, VeraCrypt-Container, `age`).

## Sicherung erstellen

| Weg | Befehl / Ort | Ergebnis |
|---|---|---|
| Kommandozeile | `cd backend; py -3.12 -m uv run app backup` | `DATA_DIR/backups/gesundheitsakte-backup-JJJJMMTT-HHMMSS.zip` |
| Kommandozeile, eigenes Ziel | `app backup --out D:\Sicherungen\` oder `--out D:\Sicherungen\heute.zip` | Datei im Ordner bzw. genau diese Datei |
| Oberfläche | Einstellungen › Export & Sicherung › „Sicherung jetzt erstellen“ | läuft im Hintergrund (Job `backup.create`), danach Download |
| Automatisch | Einstellungen › Export & Sicherung › Automatische Sicherung (Uhrzeit, Anzahl behalten) | täglich in `DATA_DIR/backups/`, ältere werden gelöscht |

Die Sicherung ist **konsistent, auch wenn die App läuft**: Die Datenbank wird über die SQLite-Backup-API kopiert (WAL-sicher), danach auf `PRAGMA integrity_check` geprüft. Erst dann kommen die Dateien dazu. Originale werden nie verändert, deshalb passen Datenbank und `library/` zusammen.

**Inhalt der ZIP-Datei:**

```
app.db            Schnappschuss der Datenbank (journal_mode=DELETE, eine Datei)
library/…         Originale, Pfade wie im Datenordner
derived/…         Seitenbilder, Vorschaubilder, OCR-PDFs (jederzeit neu erzeugbar)
manifest.json     Format, Version, Zeitpunkt, Anzahl, und für JEDE Datei Größe + SHA-256
```

**Nicht enthalten:** `secret.key` (nur Anmelde-Sitzungen hängen daran – nach einer Wiederherstellung meldest du dich neu an; API-Tokens sind als Hash in der Datenbank und funktionieren weiter), `inbox/` (Eingangsordner), `tmp/`, `backups/`.

`manifest.json` (gekürzt):

```json
{
  "format": "gesundheitsakte-backup",
  "version": 1,
  "app_version": "0.1.0",
  "created_at": "2026-12-03T19:30:00+00:00",
  "database": "app.db",
  "counts": { "library": 42, "derived": 120 },
  "files": [ { "path": "app.db", "size": 1048576, "sha256": "…" }, { "path": "library/…", "size": 0, "sha256": "…" } ]
}
```

## Sicherung prüfen

```powershell
py -3.12 -m uv run app restore D:\Sicherungen\gesundheitsakte-backup-20261203-193000.zip --verify-only
```

Prüft Aufbau, Pfade und **jede** Prüfsumme, ohne etwas wiederherzustellen. In der Oberfläche: „Prüfen“ neben einer Sicherung. Mach das nach dem Kopieren auf NAS/Cloud mindestens einmal.

## Wiederherstellen

Wiederhergestellt wird **nur in einen leeren Datenordner** – nichts wird überschrieben.

1. Server beenden.
2. Leeren Ordner wählen (oder einen, der nur leere Unterordner enthält), z. B. `C:\Users\<du>\AppData\Local\Gesundheitsakte-neu`. Er muss außerhalb des Repos liegen.
3. Wiederherstellen:
   ```powershell
   cd backend
   py -3.12 -m uv run app restore D:\Sicherungen\gesundheitsakte-backup-20261203-193000.zip --data-dir C:\Users\<du>\AppData\Local\Gesundheitsakte-neu
   ```
   Ohne `--data-dir` wird `GA_DATA_DIR` (bzw. der Standardordner) benutzt – auch der muss dann leer sein.
4. `GA_DATA_DIR` auf den neuen Ordner setzen und starten: `$env:GA_DATA_DIR="…\Gesundheitsakte-neu"; py -3.12 -m uv run app serve`.
5. Neu anmelden (Benutzername/Passwort wie zum Zeitpunkt der Sicherung).

Ablauf intern: Die ZIP wird in einen versteckten Unterordner `.restore-…` entpackt, dabei wird jede Datei gegen `manifest.json` geprüft (Inhalt, keine fremden oder zusätzlichen Dateien, keine Pfade mit `..` oder Laufwerksbuchstaben). Danach `PRAGMA integrity_check` auf `app.db`. Erst wenn alles stimmt, werden die Dateien an ihren Platz verschoben; Originale werden wieder schreibgeschützt. Bei einem Fehler bleibt der Zielordner leer.

**Fehlermeldungen:**

| Meldung | Bedeutung |
|---|---|
| `the target data directory is not empty` | Zielordner enthält Dateien – anderen Ordner nehmen |
| `checksum mismatch - the backup is damaged` | Datei beim Kopieren beschädigt – andere Sicherung nehmen |
| `the backup content does not match its manifest` | Datei wurde nachträglich verändert oder ergänzt |
| `not a Gesundheitsakte backup` / `manifest.json is missing` | keine Sicherung dieser App |
| `backup format is newer than this app version` | App aktualisieren |

## Export (offene Formate)

| Weg | Befehl / Ort |
|---|---|
| Kommandozeile | `app export --person <kurzname> --format zip --out D:\Export\` (ohne `--person`: alle Personen) |
| Mit Originalen | `app export --person <kurzname> --format zip --documents --out D:\Export\` |
| Oberfläche | Einstellungen › Export & Sicherung › Export (Person, Format, „Originaldateien beilegen“) |
| API | `GET /api/v1/export/download?person_id=…&format=json|csv|zip&include_documents=true` (Mitglieder: nur freigegebene Personen; „alle“ nur Verwalter) |

**Formate:**

- `json` – eine Datei: `{version, exported_at, person_id, modules: {modul: {tabelle: [zeilen]}}}`. Feldnamen wie in der Datenbank.
- `csv` – ZIP mit `csv/<modul>/<tabelle>.csv` (UTF-8 mit BOM, Komma, JSON-Felder als JSON-Text) und `manifest.json`.
- `zip` – wie `csv`, dazu `data.json` und auf Wunsch `documents/<pfad im library-Ordner>`.

Jeder Modul-Agent liefert seine Tabellen über einen `ExportProvider`; neue Module erscheinen im Export ohne Änderung am Export-Code. Benachrichtigungs-URLs (Apprise, enthalten Zugangsdaten) sind bewusst **nicht** im Export.

## Eingangsordner (zur Einordnung)

`DATA_DIR/inbox/<kurzname>/` wird – wenn unter Einstellungen › Texterkennung & Eingang eingeschaltet – regelmäßig eingelesen. Eine Datei wird erst nach `inbox/.done/<datum>/` verschoben, wenn ihre Kopie in `library/` per SHA-256 geprüft und in der Datenbank gespeichert ist. Unbekannte Kurznamen landen in `inbox/.unassigned/`, nicht unterstützte Dateitypen in `inbox/.failed/`. Der Eingangsordner ist nicht Teil der Sicherung: Was dort noch liegt, ist noch nicht in der Akte.

## Empfehlung

- Automatische Sicherung täglich nachts, 7 behalten.
- Wöchentlich eine Sicherung verschlüsselt auf NAS oder in die Cloud kopieren und mit `--verify-only` prüfen.
- Vor jedem App-Update `app backup` von Hand.
- Einmal im Jahr eine Wiederherstellung in einen Testordner üben.
