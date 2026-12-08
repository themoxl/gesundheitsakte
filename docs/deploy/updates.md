# Aktualisieren

Die Gesundheitsakte ist vor Version 1.0. Datenformate, Befehle und Einstellungen können sich noch ändern. Deshalb vor jedem Update kurz lesen, sichern, dann aktualisieren.

## Vorher

1. **Änderungen lesen:** Release-Notes bzw. `CHANGELOG` (sobald vorhanden) und die Commit-Liste seit dem letzten Update. Auf Hinweise zu geänderten Einstellungen (`GA_*`), neuen Voraussetzungen und anderen Breaking Changes achten.
2. **Sicherung anlegen** und den Snapshot wegkopieren, siehe [backups.md](backups.md):

   ```powershell
   cd C:\Apps\gesundheitsakte\backend
   py -3.12 -m uv run app backup
   ```

   Docker: `docker compose exec app app backup`.

3. **Aktuelle Version notieren**, um bei Bedarf zurückzukehren:

   ```bash
   git rev-parse --short HEAD
   ```

## Native Installation (Windows)

Zuerst den Server stoppen. Unter Windows sperrt ein laufender Server Dateien in `backend\.venv`, und `uv sync` schlägt dann fehl.

```powershell
Stop-ScheduledTask -TaskName "Gesundheitsakte"       # bzw. Strg+C im Terminal

cd C:\Apps\gesundheitsakte
git pull

cd C:\Apps\gesundheitsakte\backend
py -3.12 -m uv sync                                  # mit OCR: py -3.12 -m uv sync --extra ocr

cd C:\Apps\gesundheitsakte\frontend
pnpm install
pnpm build

Start-ScheduledTask -TaskName "Gesundheitsakte"      # bzw. py -3.12 -m uv run app serve
```

Wer OCR nutzt, muss `--extra ocr` bei jedem `uv sync` mitgeben; sonst entfernt `uv sync` das Extra wieder.

## Docker

```bash
git pull && docker compose build --pull && docker compose up -d
```

- `--pull` holt dabei auch aktualisierte Basis-Images (Sicherheitsupdates von Python und Debian).
- Mit OCR: `GA_OCR=1` in `.env` eintragen, dann bleibt OCR bei jedem Build dabei.
- `up -d` ersetzt den Container; die Daten im Volume `ga-data` bleiben erhalten.

Optional vor dem Update das bisherige Image unter einem zweiten Namen aufheben. Das macht ein Zurückrollen ohne Neubau möglich:

```bash
docker tag gesundheitsakte:local gesundheitsakte:vorher
```

## Datenbank-Migrationen

Migrationen laufen **automatisch beim Start** der App: Sobald das Projekt Alembic-Revisionen enthält, führt der Start `alembic upgrade head` aus. Ein eigener Befehl ist nicht nötig.

Datenordner aus der Bauphase vor der ersten Revision (erzeugt ohne Migrationen, ohne Tabelle `alembic_version`) übernimmt der Start automatisch, wenn ihr Schema dem aktuellen Stand entspricht. Weicht es ab, bricht der Start mit einem Hinweis ab und ändert nichts – dann einen neuen Datenordner anlegen (Demo-Daten: `app seed-demo --reset`).

Migrationen gehen nur vorwärts. Eine ältere Version kann eine bereits migrierte Datenbank in der Regel nicht mehr lesen. Deshalb gehört zum Zurückrollen immer die Sicherung von **vor** dem Update.

## Nach dem Update prüfen

- Native Installation: `http://127.0.0.1:8000` öffnen; im Log (`%LOCALAPPDATA%\Gesundheitsakte-Logs\server.log` bei Nutzung des Startskripts) nach Fehlern sehen.
- Docker:

  ```bash
  docker compose ps                  # "healthy"?
  docker compose logs --tail 100 app
  ```

- Anmelden, eine Person öffnen, ein Dokument ansehen.

## Zurückrollen

Wenn nach dem Update etwas nicht stimmt:

**Native Installation (Windows):**

```powershell
Stop-ScheduledTask -TaskName "Gesundheitsakte"
cd C:\Apps\gesundheitsakte
git checkout <vorherige-version>                     # notierter Commit oder Tag

cd C:\Apps\gesundheitsakte\backend
py -3.12 -m uv sync
py -3.12 -m uv run app restore <snapshot-von-vor-dem-update>

cd C:\Apps\gesundheitsakte\frontend
pnpm install
pnpm build

Start-ScheduledTask -TaskName "Gesundheitsakte"
```

**Docker:**

```bash
docker compose stop app
git checkout <vorherige-version>
docker compose build                 # oder: docker tag gesundheitsakte:vorher gesundheitsakte:local
docker compose run --rm app app restore /data/backups/<snapshot-von-vor-dem-update>
docker compose up -d
```

Ist das Problem behoben, mit `git checkout main` und einem neuen Update-Versuch zur aktuellen Version zurückkehren. Fehler bitte als Issue melden, ohne echte Gesundheitsdaten, Logs nur nach Prüfung (siehe [CONTRIBUTING.md](../../CONTRIBUTING.md)). Sicherheitslücken nicht öffentlich, sondern wie in [SECURITY.md](../../SECURITY.md) beschrieben.
