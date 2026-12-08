# Sicherung und Wiederherstellung

Eine Gesundheitsakte ist nur so gut wie ihre Sicherung. Diese Anleitung beschreibt, was gesichert wird, wie und wohin. Hintergrund zu Format und Prüfsummen: [docs/backup.md](../backup.md).

**Befehle auf einen Blick** (Stand der Integration; `--help` zeigt dasselbe):

| Befehl | Optionen | Wirkung |
|---|---|---|
| `app backup` | `--out <datei.zip oder ordner>` (Standard `DATA_DIR/backups/`) | ZIP mit Datenbank (SQLite-Backup-API), `library/`, `derived/` und Prüfsummen-Manifest; geht auch bei laufendem Server |
| `app restore <datei.zip>` | `--data-dir <leerer ordner>` (Standard `GA_DATA_DIR`), `--verify-only` | prüft alle Prüfsummen und stellt **nur in einen leeren Datenordner** wieder her – nichts wird überschrieben |
| `app export` | `--out <ziel>` (Pflicht), `--format json\|csv\|zip` (Standard `zip`), `--person <slug oder id>`, `--documents` | strukturierter Export, siehe unten |

Im Browser (nur Verwalter): **Einstellungen › Export & Sicherung** startet eine Sicherung, lädt Snapshots herunter, prüft sie und schaltet die automatische tägliche Sicherung ein (Uhrzeit, Anzahl aufbewahrter Snapshots, Vorgabe 7). Die automatische Sicherung läuft im Server-Prozess und legt die Snapshots in `DATA_DIR/backups/` ab – wegkopieren muss man sie trotzdem (Grundregel 2).

## Was im Datenverzeichnis liegt

Das Datenverzeichnis (`GA_DATA_DIR`, Standard unter Windows `%LOCALAPPDATA%\Gesundheitsakte`, im Docker-Container `/data`) enthält:

| Pfad | Inhalt | Sichern? |
|---|---|---|
| `app.db` (+ `app.db-wal`, `app.db-shm` im Betrieb) | SQLite-Datenbank mit allen strukturierten Daten | ja, aber nur über `app backup` |
| `library/` | Originaldokumente, unverändert und schreibgeschützt, lesbar benannt (`<person>/<jahr>/…`) | ja |
| `derived/` | abgeleitete Dateien (OCR-Text, Seitenbilder, Vorschaubilder, DICOM-Vorschauen), neu erzeugbar | `app backup` nimmt sie mit |
| `backups/` | Snapshots von `app backup` | diese wegkopieren |
| `tmp/` | temporäre Dateien | nein |
| `secret.key` | Server-Schlüssel, signiert die Sitzungs-Cookies | optional |
| `secrets/ai.key` | Schlüssel für gespeicherte KI-Zugänge | separat geschützt sichern, falls dieselbe Installation wiederhergestellt werden soll |

Zu `secret.key`: Geht die Datei verloren, erzeugt die App beim nächsten Start eine neue. Alle müssen sich dann neu anmelden; Daten gehen dabei nicht verloren. Der Schlüssel ist **kein** Verschlüsselungsschlüssel für die Daten. Mit `GA_SECRET_KEY` lässt er sich auch fest vorgeben.

Das Backup-ZIP enthält keinen der beiden Schlüssel. Beim Wechsel von Windows zu Linux-Docker die KI-API-Schlüssel auf der Zielinstanz neu hinterlegen, wenn der Windows-Schlüssel mit DPAPI geschützt ist.

## Grundregeln

1. **Nie das laufende Datenverzeichnis synchronisieren oder kopieren.** Eine SQLite-Datenbank im Betrieb (WAL-Modus) lässt sich nicht zuverlässig per Dateikopie sichern, und Sync-Dienste wie OneDrive können sie bei Konflikten beschädigen. Immer zuerst einen Snapshot mit `app backup` erstellen und **diesen** wegkopieren.
2. **3-2-1-Regel:** drei Kopien der Daten, auf zwei verschiedenen Medien, eine davon außer Haus. Zum Beispiel: Original auf dem Rechner, Snapshot auf einer externen Festplatte oder dem NAS, ein weiterer Snapshot verschlüsselt in der Cloud oder bei Verwandten. Der Ordner `backups/` liegt auf demselben Datenträger wie die Daten und zählt deshalb nicht als eigene Kopie.
3. **Wiederherstellung testen.** Eine Sicherung, die nie zurückgespielt wurde, ist eine Hoffnung. Siehe [Wiederherstellung testen](#wiederherstellung-testen).
4. **Verschlüsseln.** Die App verschlüsselt bewusst nicht selbst; ein verlorener App-Schlüssel würde sonst alle Daten unbrauchbar machen. Den Datenträger mit BitLocker (Windows), LUKS (Linux) oder FileVault (macOS) verschlüsseln, ebenso externe Sicherungsplatten (z. B. BitLocker To Go). Snapshots vor dem Hochladen in eine Cloud verschlüsseln (z. B. 7-Zip-Archiv mit AES-256 oder Cryptomator), denn sie enthalten Gesundheitsdaten im Klartext.
5. **Nie in den Repo-Ordner.** Snapshots und Exporte gehören nicht in das Git-Repository, auch nicht vorübergehend.

## Sicherung erstellen

`app backup` erzeugt einen konsistenten Snapshot (Datenbank über die SQLite-Backup-API plus Originaldateien) in `DATA_DIR/backups/`. Das geht auch, während der Server läuft.

**Native Installation (Windows):**

```powershell
cd C:\Apps\gesundheitsakte\backend
py -3.12 -m uv run app backup
```

Liegt das Datenverzeichnis nicht am Standardort, vorher `$env:GA_DATA_DIR` setzen (oder die Variable dauerhaft setzen, siehe [windows.md](windows.md#4-datenverzeichnis)).

**Docker:**

```bash
docker compose exec app app backup
docker compose cp app:/data/backups /pfad/zur/sicherung/gesundheitsakte
```

## Snapshot wegkopieren

Beispiel unter Windows: alle Snapshots auf eine externe Festplatte `E:` kopieren, ohne dort ältere Snapshots zu löschen:

```powershell
robocopy "$env:LOCALAPPDATA\Gesundheitsakte\backups" "E:\Sicherung\Gesundheitsakte" /E
```

Für ein NAS statt `E:\…` einen Netzwerkpfad wie `\\nas\sicherung\gesundheitsakte` verwenden. In einen OneDrive- oder Dropbox-Ordner gehören nur Snapshots, nie das laufende Datenverzeichnis, und am besten verschlüsselt (siehe Grundregel 4).

Den Platz im Blick behalten: Alte Snapshots in `backups/` und am Ziel regelmäßig aufräumen.

### Automatisch sichern (Windows)

Ein Skript `C:\Apps\sichern-gesundheitsakte.ps1`:

```powershell
$Repo = "C:\Apps\gesundheitsakte"
$env:GA_DATA_DIR = Join-Path $env:LOCALAPPDATA "Gesundheitsakte"
py -3.12 -m uv run --project "$Repo\backend" app backup
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
robocopy (Join-Path $env:GA_DATA_DIR "backups") "E:\Sicherung\Gesundheitsakte" /E | Out-Null
if ($LASTEXITCODE -ge 8) { exit $LASTEXITCODE }   # robocopy: 0-7 = Erfolg
exit 0
```

Täglich um 3 Uhr ausführen (verpasste Läufe werden nachgeholt):

```powershell
$action  = New-ScheduledTaskAction -Execute "powershell.exe" `
             -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File C:\Apps\sichern-gesundheitsakte.ps1"
$trigger = New-ScheduledTaskTrigger -Daily -At 03:00
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "Gesundheitsakte-Sicherung" -Action $action -Trigger $trigger -Settings $settings
```

Ob die Sicherung läuft, zeigt `Get-ScheduledTaskInfo -TaskName "Gesundheitsakte-Sicherung"` (`LastTaskResult` = 0).

## Wiederherstellen

`app restore <snapshot.zip>` prüft zuerst jede Prüfsumme und schreibt dann **nur in einen leeren Datenordner** (`--data-dir`, sonst `GA_DATA_DIR`). Ein bestehender Datenordner wird nie überschrieben. Nur prüfen, ohne etwas zu schreiben: `app restore <snapshot.zip> --verify-only`. Nach der Wiederherstellung müssen sich alle neu anmelden; API-Tokens gelten weiter.

**Native Installation (Windows):** den alten Datenordner beiseitelegen, in einen neuen leeren Ordner wiederherstellen, dann starten:

```powershell
Stop-ScheduledTask -TaskName "Gesundheitsakte"       # bzw. den Server mit Strg+C beenden
cd C:\Apps\gesundheitsakte\backend
py -3.12 -m uv run app restore E:\Sicherung\Gesundheitsakte\<snapshot>.zip --verify-only
Rename-Item "$env:LOCALAPPDATA\Gesundheitsakte" "Gesundheitsakte-alt"
py -3.12 -m uv run app restore E:\Sicherung\Gesundheitsakte\<snapshot>.zip --data-dir "$env:LOCALAPPDATA\Gesundheitsakte"
Start-ScheduledTask -TaskName "Gesundheitsakte"
```

Läuft alles, den Ordner `Gesundheitsakte-alt` löschen (er enthält echte Gesundheitsdaten).

**Docker:** Den Server-Container anhalten und die Wiederherstellung in einem einmaligen Container mit demselben Volume ausführen. Ein Snapshot von außerhalb wird schreibgeschützt eingehängt (der Ordner muss für uid 10001 lesbar sein):

```bash
docker compose stop app
docker volume create ga-data-restored
docker compose run --rm -v /pfad/zur/sicherung:/restore:ro -v ga-data-restored:/restored app \
  app restore /restore/<snapshot>.zip --data-dir /restored
```

Danach in `compose.yaml` das Volume `ga-data-restored` als `/data` einhängen (oder das alte Volume nach Prüfung ersetzen) und `docker compose up -d` ausführen. Das Ziel muss leer sein; in das laufende `/data` wird nie zurückgespielt.

## Wiederherstellung testen

Regelmäßig (z. B. jedes Quartal und nach größeren Updates) einen Snapshot in ein **leeres, temporäres** Datenverzeichnis zurückspielen und kurz ansehen:

```powershell
cd C:\Apps\gesundheitsakte\backend
$env:GA_DATA_DIR = "$env:TEMP\ga-restore-test"
py -3.12 -m uv run app restore <snapshot>.zip --data-dir $env:GA_DATA_DIR
py -3.12 -m uv run app serve --port 8002      # http://localhost:8002 öffnen
```

Prüfen: Anmeldung klappt, Personen sind da, einige Dokumente öffnen sich, Laborwerte und Zeitleiste sind vollständig. Danach den Server beenden und den Testordner löschen, denn er enthält echte Gesundheitsdaten:

```powershell
Remove-Item -Recurse -Force "$env:TEMP\ga-restore-test"
Remove-Item Env:GA_DATA_DIR
```

Docker: mit einem eigenen Projektnamen testen (`docker compose -p ga-restore-test …`), danach mit `docker compose -p ga-restore-test down -v` entfernen.

## Strukturierter Export

`app export` schreibt alle strukturierten Daten als JSON und CSV, lesbar ohne die App. Der Export ist der Weg aus der App heraus (kein Lock-in), zum Weiterverarbeiten oder für einen Umzug. Er ersetzt **keine** Sicherung: Wiederherstellen lässt sich nur ein Snapshot von `app backup`. Die Originaldokumente in `library/` sind ohnehin ohne die App auffindbar.

```powershell
py -3.12 -m uv run app export --out E:\Export\akte.zip                      # alle Personen, JSON + CSV im ZIP
py -3.12 -m uv run app export --person mara --format json --out E:\Export\mara.json
py -3.12 -m uv run app export --person mara --documents --out E:\Export\mara-mit-originalen.zip
```

`data.json` hat oben die Schlüssel in snake_case (`modules`, je Modul die Tabellen); `--documents` legt die Originale dazu.

Auch ein Export enthält Gesundheitsdaten und gehört nie in das Repository oder unverschlüsselt in eine Cloud.
