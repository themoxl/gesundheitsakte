# Installation unter Windows (nativ)

Die Gesundheitsakte läuft unter Windows als ein einziger Python-Prozess (`app serve`). Er liefert die API und das gebaute Frontend aus. Docker ist nicht nötig; wer Docker bevorzugt, liest [docker.md](docker.md).

Weitere Anleitungen: [HTTPS im Heimnetz](https.md) · [Sicherung](backups.md) · [Aktualisieren](updates.md)

> **Wichtig für gescannte Befunde: Texterkennung (OCR) einrichten.** Ohne OCR haben Scans und Fotos keinen Text:
> Sie sind nicht durchsuchbar, die Prüfung „steht im Text“ läuft nicht, und die Erfassung geht nur mit einem lokalen
> Bildmodell. Die Einrichtung (OCRmyPDF + Tesseract mit Deutsch + Ghostscript) dauert zehn Minuten:
> **[Abschnitt 8](#8-texterkennung-ocr-für-scans-empfohlen)**. Ob OCR bereitsteht, zeigt
> *Einstellungen › Texterkennung & Eingang*.

## Voraussetzungen

| Werkzeug | Zweck | Prüfen |
|---|---|---|
| Git | Repository holen und aktualisieren | `git --version` |
| Python 3.12 mit `py`-Launcher | Backend | `py -3.12 --version` |
| uv (als Python-Modul) | Abhängigkeiten des Backends | `py -3.12 -m uv --version` |
| Node.js 22 oder neuer, pnpm über Corepack | Frontend bauen | `node --version`, `pnpm --version` |
| **Tesseract (mit Deutsch) + Ghostscript** – empfohlen | Texterkennung für Scans ([Abschnitt 8](#8-texterkennung-ocr-für-scans-empfohlen)) | `tesseract --list-langs`, `gswin64c --version` |

Python 3.12 installieren, z. B. mit winget oder dem Installer von python.org (der `py`-Launcher ist dabei):

```powershell
winget install Python.Python.3.12
```

uv als Modul installieren. Es wird immer als `py -3.12 -m uv` aufgerufen; `uv` muss nicht im `PATH` liegen:

```powershell
py -3.12 -m pip install uv
py -3.12 -m uv --version
```

Node.js von nodejs.org installieren (Version 22 oder neuer). pnpm kommt über Corepack; die passende pnpm-Version steht in `frontend/package.json` und wird automatisch geladen:

```powershell
corepack enable        # ggf. in einer PowerShell als Administrator
pnpm --version
```

Node.js 22 und 24 bringen Corepack mit. Fehlt der Befehl `corepack`, zuerst `npm install -g corepack` ausführen.

## 1. Repository holen

Einen Ordner ohne Leerzeichen und außerhalb von OneDrive wählen. Die Beispiele in dieser Anleitung nutzen `C:\Apps\gesundheitsakte`:

```powershell
New-Item -ItemType Directory -Force C:\Apps | Out-Null
cd C:\Apps
git clone <repo-url> gesundheitsakte
cd C:\Apps\gesundheitsakte
```

Hinweis: Unter Windows sind „Dokumente“ und „Desktop“ oft nach OneDrive umgeleitet. Dort weder das Repository noch die Daten ablegen.

## 2. Backend installieren

```powershell
cd C:\Apps\gesundheitsakte\backend
py -3.12 -m uv sync
```

`uv sync` legt die virtuelle Umgebung `backend\.venv` an und installiert die Abhängigkeiten aus `uv.lock`.

## 3. Frontend bauen

```powershell
cd C:\Apps\gesundheitsakte\frontend
pnpm install
pnpm build
```

Das Ergebnis liegt in `frontend\dist` und wird von `app serve` ausgeliefert. Ohne diesen Ordner liefert der Server nur die API aus.

## 4. Datenverzeichnis

Alle Daten (SQLite-Datenbank, Originaldokumente, abgeleitete Dateien, Sicherungen) liegen in einem Datenverzeichnis:

- **Standard:** `%LOCALAPPDATA%\Gesundheitsakte` (z. B. `C:\Users\<name>\AppData\Local\Gesundheitsakte`). Ohne weitere Einstellung wird es beim ersten Start angelegt.
- **Anderer Ort:** über die Umgebungsvariable `GA_DATA_DIR`.
- **Nie im Repository.** Liegt `GA_DATA_DIR` im Repo-Ordner, startet die App nicht. Echte Gesundheitsdaten gehören nie ins Repo.
- **Nicht in OneDrive, Dropbox oder anderen Sync-Ordnern.** Eine SQLite-Datenbank in einem Sync-Ordner kann bei Konflikten beschädigt werden. In die Cloud gehören nur die Snapshots von `app backup` (siehe [backups.md](backups.md)).
- **Datenträger verschlüsseln.** Die App verschlüsselt bewusst nicht selbst. BitLocker (Windows Pro) bzw. die Geräteverschlüsselung (Windows Home, unter Einstellungen › Datenschutz und Sicherheit) schützt die Daten bei Verlust oder Diebstahl des Geräts. Status prüfen (Administrator-PowerShell): `manage-bde -status`.

Einen anderen Ort nur für die aktuelle PowerShell-Sitzung setzen:

```powershell
$env:GA_DATA_DIR = "D:\Gesundheitsakte"
```

Dauerhaft für das eigene Benutzerkonto setzen (gilt für neu geöffnete Terminals):

```powershell
[Environment]::SetEnvironmentVariable("GA_DATA_DIR", "D:\Gesundheitsakte", "User")
```

Wichtig: Alle `app`-Befehle (`serve`, `create-user`, `backup` …) müssen dasselbe `GA_DATA_DIR` sehen. Wer keinen Standardort nutzt, setzt die Variable deshalb am besten dauerhaft.

## 5. Erstes Konto anlegen

```powershell
cd C:\Apps\gesundheitsakte\backend
py -3.12 -m uv run app create-user --username admin
```

Das Passwort wird zweimal abgefragt. Das erste Konto ist Verwalter (`admin`) und sieht alle Personen. Weitere Konten mit der Rolle Mitglied sehen nur die Personen, die ein Verwalter freigibt:

```powershell
py -3.12 -m uv run app create-user --username jonas --role member --display-name "Jonas"
```

Alle Optionen: `py -3.12 -m uv run app create-user --help`.

## 6. Server starten

```powershell
cd C:\Apps\gesundheitsakte\backend
py -3.12 -m uv run app serve
```

Danach im Browser `http://127.0.0.1:8000` öffnen und anmelden. Beenden mit `Strg+C`.

Adresse und Port ändern sich über Parameter oder Umgebungsvariablen:

```powershell
py -3.12 -m uv run app serve --host 127.0.0.1 --port 8080
# gleichwertig:
$env:GA_HOST = "127.0.0.1"; $env:GA_PORT = "8080"; py -3.12 -m uv run app serve
```

## 7. Zugriff aus dem Heimnetz

Standardmäßig hört der Server nur auf `127.0.0.1` und ist nur vom eigenen Rechner aus erreichbar. Für andere Geräte im Heimnetz:

```powershell
$env:GA_HOST = "0.0.0.0"
$env:GA_ALLOWED_HOSTS = "192.168.1.20,akte.home.arpa"
py -3.12 -m uv run app serve
```

- `GA_ALLOWED_HOSTS` listet die Namen und IP-Adressen, unter denen der Server angesprochen wird (kommagetrennt, `.home.arpa` erlaubt alle Unternamen). Andere `Host`-Header lehnt die App mit `host_not_allowed` ab (Schutz gegen DNS-Rebinding). `localhost` und `127.0.0.1` sind immer erlaubt.
- Die Windows-Firewall fragt beim ersten Start nach. Den Zugriff nur für **private Netzwerke** erlauben.
- Über reines `http://` funktioniert die Kamera am Handy nicht (Barcode- und Dokumentscan, Installation als App). Dafür braucht es HTTPS, siehe [https.md](https.md). Läuft der HTTPS-Proxy auf demselben Rechner, bleibt der Server auf `127.0.0.1`.
- Die App nie direkt ins Internet stellen (keine Portfreigabe im Router). Für unterwegs ein VPN wie Tailscale oder WireGuard nutzen.

## 8. Texterkennung (OCR) für Scans (empfohlen)

Scans ohne Textebene (Fotos, eingescannte Befunde, Faxe) brauchen Texterkennung. Ohne sie bleiben solche Dokumente
ohne Text: keine Suche, keine Prüfung „steht wörtlich im Text“ in der Erfassung, keine Seitenmarkierung der Belege.
Dafür gibt es das optionale Extra `ocr` (OCRmyPDF) und zwei externe Programme:

```powershell
cd C:\Apps\gesundheitsakte\backend
py -3.12 -m uv sync --extra ocr
```

Zusätzlich installieren und in den `PATH` aufnehmen:

- **Tesseract** mit deutschen Sprachdaten (z. B. der Windows-Installer der UB Mannheim; bei der Installation unter den zusätzlichen Sprachdaten „German“ auswählen).
- **Ghostscript** (64 Bit).

Ordner zum Benutzer-`PATH` hinzufügen (Pfade an die installierten Versionen anpassen, danach neues Terminal öffnen):

```powershell
$add = "C:\Program Files\Tesseract-OCR;C:\Program Files\gs\gs10.05.1\bin"
[Environment]::SetEnvironmentVariable("Path", [Environment]::GetEnvironmentVariable("Path", "User") + ";" + $add, "User")
```

Prüfen:

```powershell
tesseract --version
tesseract --list-langs     # muss "deu" enthalten
gswin64c --version
```

Wichtig: `uv sync` ohne `--extra ocr` entfernt das Extra wieder. Bei Updates deshalb immer `py -3.12 -m uv sync --extra ocr` verwenden.

Danach den Server neu starten. *Einstellungen › Texterkennung & Eingang* zeigt, ob OCR bereitsteht. Dokumente, die
vorher ohne Text hochgeladen wurden, in der Dokumentliste mit **„Ohne Text neu erkennen“** nachbearbeiten.

**Alternative ohne OCR:** ein lokales Bildmodell (z. B. in LM Studio) unter *Einstellungen › KI* einrichten und
„Scans beim Hochladen mit dem lokalen Bildmodell lesen“ einschalten. Das läuft nur mit einem lokalen Anbieter, nie
in der Cloud. Die Erfassung aus Scans und Fotos (Laborscan, Allergiepass, Impfbuch, Packungsfoto) nutzt das
Bildmodell auch ohne diese Einstellung – dann aber ohne Textprüfung.

## 9. Autostart mit der Aufgabenplanung

Damit der Server bei der Anmeldung startet, ein kleines Startskript anlegen und als geplante Aufgabe registrieren. Das Skript liegt bewusst **außerhalb** des Repositorys, damit `git pull` es nicht berührt.

### Startskript

Datei `C:\Apps\start-gesundheitsakte.ps1`:

```powershell
# Startet den Gesundheitsakte-Server (für die Aufgabenplanung)
$Repo   = "C:\Apps\gesundheitsakte"
$LogDir = Join-Path $env:LOCALAPPDATA "Gesundheitsakte-Logs"

$env:GA_DATA_DIR  = Join-Path $env:LOCALAPPDATA "Gesundheitsakte"
$env:GA_LOG_LEVEL = "INFO"
# Nur bei Zugriff über einen HTTPS-Proxy (siehe https.md):
# $env:GA_ALLOWED_HOSTS   = "akte.home.arpa"
# $env:GA_ALLOWED_ORIGINS = "https://akte.home.arpa"
# $env:GA_SECURE_COOKIES  = "true"

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$p = Start-Process -FilePath "py" -NoNewWindow -Wait -PassThru `
    -ArgumentList "-3.12", "-m", "uv", "run", "--project", "`"$Repo\backend`"", "app", "serve" `
    -RedirectStandardError  (Join-Path $LogDir "server.log") `
    -RedirectStandardOutput (Join-Path $LogDir "access.log")
exit $p.ExitCode
```

Einmal von Hand testen:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File C:\Apps\start-gesundheitsakte.ps1
```

### Variante A: Register-ScheduledTask (empfohlen)

```powershell
$Script = "C:\Apps\start-gesundheitsakte.ps1"
$User   = "$env:USERDOMAIN\$env:USERNAME"

$action    = New-ScheduledTaskAction -Execute "powershell.exe" `
               -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Script`""
$trigger   = New-ScheduledTaskTrigger -AtLogOn -User $User
$principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited
$settings  = New-ScheduledTaskSettingsSet `
               -ExecutionTimeLimit ([TimeSpan]::Zero) `
               -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
               -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName "Gesundheitsakte" -Description "Gesundheitsakte-Server (app serve)" `
  -Action $action -Trigger $trigger -Principal $principal -Settings $settings
```

- Startet bei der Anmeldung des eigenen Benutzers; eine Ausführung ohne Anmeldung ist nicht nötig.
- `-ExecutionTimeLimit ([TimeSpan]::Zero)` hebt die Standardgrenze von 72 Stunden auf.
- Bei einem Fehlschlag startet die Aufgabenplanung bis zu dreimal im Abstand von einer Minute neu.
- Die Akku-Schalter verhindern, dass ein Laptop den Server im Akkubetrieb nicht startet oder beendet.
- Erscheint „Zugriff verweigert“, die PowerShell als Administrator öffnen.

### Variante B: schtasks (Einzeiler)

```powershell
schtasks /Create /TN "Gesundheitsakte" /SC ONLOGON /RU "$env:USERDOMAIN\$env:USERNAME" /IT /RL LIMITED /TR "powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File C:\Apps\start-gesundheitsakte.ps1"
```

`schtasks` kann weder das Zeitlimit noch den Neustart bei Fehlern setzen. Aufgaben enden sonst nach 72 Stunden. Deshalb danach einmal ausführen:

```powershell
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) `
  -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
  -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Set-ScheduledTask -TaskName "Gesundheitsakte" -Settings $settings
```

### Aufgabe steuern und entfernen

```powershell
Start-ScheduledTask   -TaskName "Gesundheitsakte"     # jetzt starten
Stop-ScheduledTask    -TaskName "Gesundheitsakte"     # stoppen
Get-ScheduledTaskInfo -TaskName "Gesundheitsakte"     # letzter Lauf und Ergebnis
Disable-ScheduledTask -TaskName "Gesundheitsakte"     # Autostart vorübergehend aus
Enable-ScheduledTask  -TaskName "Gesundheitsakte"
Unregister-ScheduledTask -TaskName "Gesundheitsakte" -Confirm:$false   # entfernen
```

Mit `schtasks`: `/Run`, `/End`, `/Query /TN "Gesundheitsakte" /V /FO LIST`, `/Delete /TN "Gesundheitsakte" /F`.

Läuft der Server nach dem Stoppen noch (Port belegt), den Prozess gezielt beenden:

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object OwningProcess
Stop-Process -Id <PID>
```

## 10. Logs

- Im Terminal erscheinen die Logs direkt. Mit dem Startskript oben landen sie in `%LOCALAPPDATA%\Gesundheitsakte-Logs\server.log` (Anwendung, Fehler) und `access.log` (Zugriffe). Beide Dateien werden bei jedem Start neu geschrieben.
- Die Stufe steuert `GA_LOG_LEVEL` (`DEBUG`, `INFO`, `WARNING`, `ERROR`; Vorgabe `INFO`).
- **INFO-Logs enthalten nie Gesundheitswerte, Dokumenttexte oder Namen.** `DEBUG` ist nur zur Fehlersuche gedacht; solche Logs vor dem Teilen (z. B. in einem Issue) prüfen.

## 11. Demo-Modus

Der Demo-Modus legt eine erfundene Familie („Familie Beispiel“) mit synthetischen Dokumenten an, ideal zum Ausprobieren und für Screenshots. Immer ein **eigenes** Datenverzeichnis verwenden:

```powershell
cd C:\Apps\gesundheitsakte\backend
$env:GA_DATA_DIR = "$env:TEMP\ga-demo"
py -3.12 -m uv run app seed-demo
py -3.12 -m uv run app serve
```

`seed-demo` legt das Konto `admin` an und gibt das zufällige Passwort **einmal** aus. Es weigert sich, in ein Datenverzeichnis mit echten Daten oder in den Standardort `%LOCALAPPDATA%\Gesundheitsakte` zu schreiben. Optionen und Details: [README › Demo-Modus](../../README.md#demo-modus) und demo/README.md.

Läuft die echte Instanz parallel, die Demo auf einem anderen Port starten und über `localhost` statt `127.0.0.1` öffnen. Browser trennen Cookies nach Hostname, nicht nach Port; so melden sich die beiden Instanzen nicht gegenseitig ab:

```powershell
py -3.12 -m uv run app serve --port 8001     # dann http://localhost:8001 öffnen
```

## Fehlerbehebung

| Meldung / Symptom | Ursache und Abhilfe |
|---|---|
| `GA_DATA_DIR must be outside the repository` | Das Datenverzeichnis liegt im Repo-Ordner. Einen Ort außerhalb wählen. |
| `host_not_allowed` | Der Server wird unter einem Namen aufgerufen, der nicht in `GA_ALLOWED_HOSTS` steht. |
| `origin_mismatch` beim Speichern | Ein Proxy ändert den `Host`-Header. `GA_ALLOWED_ORIGINS=https://<hostname>` setzen (siehe [https.md](https.md)). |
| Anmeldung klappt, aber man ist sofort wieder abgemeldet | `GA_SECURE_COOKIES=true` ohne HTTPS, oder zwei Instanzen unter demselben Hostnamen. |
| Seite leer, nur die API antwortet | `frontend\dist` fehlt: `pnpm build` im Ordner `frontend` ausführen. |
| `uv` wird nicht gefunden | `py -3.12 -m uv …` statt `uv …` verwenden. |
| `Access denied` bei `uv sync` | Der Server läuft noch und sperrt Dateien in `.venv`. Erst den Server stoppen. |
| Port 8000 belegt | Anderen Port wählen (`--port 8080`) oder den alten Prozess beenden (siehe oben). |
