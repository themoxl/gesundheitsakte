# Installation mit Docker

Mit Docker läuft die Gesundheitsakte in einem Container mit allem, was sie braucht (auf Wunsch inklusive OCR). Für eine native Installation unter Windows siehe [windows.md](windows.md).

Weitere Anleitungen: [HTTPS im Heimnetz](https.md) · [Sicherung](backups.md) · [Aktualisieren](updates.md)

## Voraussetzungen

- Docker Engine mit Compose v2 (`docker compose …`) unter Linux, oder Docker Desktop unter Windows/macOS
- Git

Alle Befehle werden im Wurzelordner des geklonten Repositorys ausgeführt (dort liegen `Dockerfile` und `compose.yaml`).

## Was im Image steckt

- **Mehrstufiger Build:** Stufe 1 (Node 22, pnpm über Corepack) baut das Frontend mit `pnpm install --frozen-lockfile && pnpm build`. Stufe 2 (`python:3.12-slim` mit uv) installiert das Backend exakt aus `uv.lock` (`uv sync --locked --no-dev`).
- **Optional OCR:** Mit dem Build-Argument `OCR=1` kommen `tesseract-ocr`, `tesseract-ocr-deu`, Ghostscript, qpdf und das Extra `ocr` (OCRmyPDF) dazu.
- **Inhalt:** Backend, gebautes Frontend, Kataloge und Generator für synthetische Testdateien.
- **Laufzeit:** Benutzer `ga` (uid 10001, kein root), `GA_DATA_DIR=/data` (Volume), `GA_HOST=0.0.0.0`, Port 8000, Healthcheck auf `GET /api/v1/health`, Startbefehl `app serve`.
- **Build-Kontext:** `.dockerignore` hält Datenordner, PDFs und DICOM-Dateien aus dem Build-Kontext heraus. Echte Daten gelangen so nicht versehentlich ins Image.

## Bauen

```bash
docker compose build
```

Mit OCR für Scans ohne Textebene:

```bash
GA_OCR=1 docker compose build
```

In PowerShell: `$env:GA_OCR = "1"; docker compose build`. Damit OCR auch bei späteren Builds dabei ist, `GA_OCR=1` in die Datei `.env` schreiben (siehe [Konfiguration](#konfiguration-env)).

## Starten

```bash
docker compose up --build --wait
```

Der Server ist danach unter `http://127.0.0.1:8000` erreichbar. Der Port ist standardmäßig an `127.0.0.1` gebunden. Für einen anderen Host-Port `GA_HOST_PORT` in `.env` setzen.

## Erstes Konto anlegen

Beim ersten Start das Konto im Browser anlegen. Für einen Server ohne Browserzugriff geht das auch im Terminal:

```bash
docker compose exec app app create-user --username admin
```

Das Passwort wird zweimal abgefragt. Das erste Konto ist Verwalter. Weitere Konten: `--role member` (sehen nur freigegebene Personen). Alle Optionen: `docker compose exec app app create-user --help`.

## Status, Healthcheck und Logs

```bash
docker compose ps                 # Status; nach dem Start "healthy"
docker compose logs -f app        # Logs verfolgen (Strg+C beendet nur die Anzeige)
curl -fsS http://127.0.0.1:8000/api/v1/health
```

Der Healthcheck fragt `GET /api/v1/health` ab (ohne Anmeldung). INFO-Logs enthalten nie Gesundheitswerte, Dokumenttexte oder Namen. Die Stufe steuert `GA_LOG_LEVEL`.

## Konfiguration (.env)

Variablen stehen in einer Datei `.env` neben `compose.yaml`. Compose liest sie automatisch. Die Datei wird nie committet (`.gitignore` deckt `.env` und `.env.*` ab).

| Variable | Vorgabe | Bedeutung |
|---|---|---|
| `GA_HOST_PORT` | `8000` | Port auf dem Host (gebunden an `127.0.0.1`) |
| `GA_OCR` | `0` | `1` = Image mit OCR bauen |
| `GA_ALLOWED_HOSTS` | leer | zusätzliche Hostnamen, unter denen die App erreichbar ist (kommagetrennt, `.home.arpa` = alle Unternamen) |
| `GA_ALLOWED_ORIGINS` | leer | zusätzliche erlaubte Origins für schreibende Anfragen, z. B. `https://akte.home.arpa` |
| `GA_SECURE_COOKIES` | `false` | `true` hinter HTTPS: Sitzungs-Cookie mit `Secure`-Flag. `auto`: nur bei Anfragen per HTTPS (auch `X-Forwarded-Proto: https`) |
| `GA_LOCAL_ONLY` | `true` | Startwert des globalen KI-Schalters „Nur lokal“ |
| `GA_LOG_LEVEL` | `INFO` | Log-Stufe |
| `GA_SECRET_KEY` | leer | optional fester Server-Schlüssel; sonst erzeugt die App `/data/secret.key` |
| `TZ` | `Europe/Berlin` | Zeitzone (Erinnerungen, Datumsangaben) |

Beispiel für den Betrieb hinter einem HTTPS-Proxy:

```dotenv
GA_ALLOWED_HOSTS=akte.home.arpa
GA_ALLOWED_ORIGINS=https://akte.home.arpa
GA_SECURE_COOKIES=true
```

Nach Änderungen an `.env`: `docker compose up -d` (erzeugt den Container neu).

## Daten und Volume

- Alle Daten liegen im benannten Volume `ga-data`, eingehängt unter `/data`. Docker stellt den Projektnamen voran: `gesundheitsakte_ga-data` (der Projektname `gesundheitsakte` steht in `compose.yaml`; `-p <name>` ändert ihn). Prüfen mit `docker volume ls`.
- Container und Image lassen sich jederzeit neu bauen; die Daten bleiben im Volume.
- **Vorsicht:** `docker compose down -v` löscht das Volume und damit alle Daten. Für die echte Instanz nie `-v` verwenden.
- Volumes liegen auf der Festplatte des Hosts (bei Docker Desktop in der WSL-2- bzw. VM-Festplatte auf dem Systemlaufwerk). Den Host-Datenträger verschlüsseln (BitLocker, LUKS, FileVault).

## Sicherung

Bevorzugt mit `app backup` (konsistenter Snapshot, Details in [backups.md](backups.md)):

```bash
docker compose exec app app backup
docker compose cp app:/data/backups /pfad/zur/sicherung/gesundheitsakte
```

Unter Windows z. B. `docker compose cp app:/data/backups D:\Sicherung\gesundheitsakte`. Das Ziel liegt **außerhalb des Repo-Ordners**, damit keine Gesundheitsdaten versehentlich in Git landen. Von dort aus auf NAS, externe Festplatte oder (verschlüsselt) in die Cloud kopieren.

Notlösung ohne `app backup`: das Volume bei **gestopptem** Container als Archiv sichern (Volume-Namen vorher mit `docker volume ls` prüfen):

```bash
docker compose stop
docker run --rm -v gesundheitsakte_ga-data:/data:ro -v /pfad/zur/sicherung:/backup alpine \
  tar czf /backup/ga-data-$(date +%F).tar.gz -C /data .
docker compose start
```

## Zugriff aus dem Heimnetz

Der Port ist absichtlich nur an `127.0.0.1` gebunden. Für Handy und andere Geräte gibt es zwei Wege:

1. **Empfohlen: Reverse-Proxy mit HTTPS** auf demselben Host (Caddy, Tailscale serve). Der Proxy leitet an `127.0.0.1:8000` weiter; das Compose-File bleibt unverändert. Die Kamera am Handy funktioniert nur über HTTPS. Anleitung: [https.md](https.md).
2. **Direkt per HTTP im LAN** (ohne Kamera): die Port-Bindung auf `0.0.0.0` ändern, am besten in einer `compose.override.yaml` (wird von Compose automatisch gelesen, ist nicht Teil des Repos, braucht Compose 2.24.4 oder neuer):

   ```yaml
   services:
     app:
       ports: !override
         - "0.0.0.0:8000:8000"
   ```

   Dazu in `.env` den Namen bzw. die IP setzen, unter der die App aufgerufen wird:

   ```dotenv
   GA_ALLOWED_HOSTS=192.168.1.20,akte.home.arpa
   ```

Hinter HTTPS zusätzlich `GA_ALLOWED_ORIGINS=https://<hostname>` und `GA_SECURE_COOKIES=true` setzen. Die App nie per Portfreigabe ins Internet stellen; für unterwegs ein VPN (Tailscale, WireGuard) nutzen.

## Getrennte Demo-Instanz

Für Ausprobieren und Screenshots eine **eigene** Instanz mit synthetischen Daten starten. Der Projektname `-p` gibt ihr ein eigenes Volume (`gesundheitsakte-demo_ga-data`); Demo-Daten vermischen sich so nie mit echten Daten.

```bash
GA_HOST_PORT=8001 docker compose -p gesundheitsakte-demo up --build --wait
docker compose -p gesundheitsakte-demo exec app python /app/demo/generate/build.py --out /data/demo-fixtures
docker compose -p gesundheitsakte-demo exec -e GA_DEMO_DIR=/data/demo-fixtures app app seed-demo
```

- `seed-demo` legt das Konto `admin`, die erfundene „Familie Beispiel“ und die Demo-Dokumente an und gibt das zufällige Passwort **einmal** aus. Kein eigenes Konto vorher anlegen.
- Öffnen unter `http://localhost:8001`. Läuft die echte Instanz unter `http://127.0.0.1:8000`, kommen sich die Sitzungs-Cookies so nicht in die Quere (Browser trennen Cookies nach Hostname, nicht nach Port).
- `GA_HOST_PORT=8001` bei jedem `up` der Demo-Instanz mitgeben. Bequemer: eine Datei `.env.demo` mit `GA_HOST_PORT=8001` anlegen und `docker compose -p gesundheitsakte-demo --env-file .env.demo up -d` verwenden.
- Neu aufsetzen: `docker compose -p gesundheitsakte-demo exec -e GA_DEMO_DIR=/data/demo-fixtures app app seed-demo --reset`.
- Entfernen inklusive Demo-Volume: `docker compose -p gesundheitsakte-demo down -v`. Den Projektnamen dabei **nie** vergessen, sonst trifft `down -v` die echte Instanz.
- `seed-demo` nie in der echten Instanz ausführen. Es verweigert ohnehin Datenverzeichnisse, die bereits echte Daten enthalten.

Weitere Optionen von `seed-demo`: `docker compose -p gesundheitsakte-demo exec app app seed-demo --help`.

## Aktualisieren

```bash
git pull && docker compose build --pull && docker compose up -d
```

Vorher eine Sicherung anlegen. Datenbank-Migrationen laufen beim Start automatisch. Details und Zurückrollen: [updates.md](updates.md).

## Sicherheit des Containers

`compose.yaml` härtet den Container:

- läuft als Benutzer `ga` (uid 10001), nicht als root
- `read_only: true`: Wurzeldateisystem schreibgeschützt; beschreibbar sind nur `/data` (Volume) und `/tmp` (`tmpfs`)
- `security_opt: no-new-privileges:true` und `cap_drop: [ALL]`
- Port nur an `127.0.0.1` gebunden
- `restart: unless-stopped`: startet nach Absturz oder Neustart des Hosts wieder

## Stoppen und entfernen

```bash
docker compose stop        # anhalten
docker compose start       # wieder starten
docker compose down        # Container entfernen, Daten im Volume bleiben erhalten
```
