# Gesundheitsakte

[English](README.en.md)

Eine selbst gehostete Gesundheitsakte für die Familie. Sie verwaltet Laborwerte, Befunde, Medikamente, Impfungen, Vitalwerte und Bildgebung. Analysen und Erinnerungen dienen der persönlichen Dokumentation. Die bestimmungsgemäße Nutzung umfasst die Einsicht in gespeicherte Daten. Die App bietet keine klinische Überwachung und trifft keine Behandlungsentscheidungen.

## Installation mit Docker

Mit Docker Desktop oder Docker Engine und Compose v2 im Ordner dieses Repositories starten.

```sh
docker compose up --build --wait
```

Danach [http://127.0.0.1:8000](http://127.0.0.1:8000) öffnen und das erste Konto im Browser anlegen. Die Daten bleiben im Docker-Volume `ga-data`. Die Ersteinrichtung lokal abschließen, bevor du den Zugriff aus dem Heimnetz freigibst.

- [Docker, OCR und Demo-Instanz](docs/deploy/docker.md)
- [Native Installation unter Windows](docs/deploy/windows.md)
- [HTTPS und Zugriff im Heimnetz](docs/deploy/https.md)
- [Sicherung und Wiederherstellung](docs/deploy/backups.md)
- [Home Assistant](docs/home-assistant.md)
- [Vitalwerte und Gesundheitsverläufe](docs/vitals-trends.md)

## Android-App

[`android/`](android/README.md) enthält eine schlanke Android-App (ab Android 10). Sie zeigt die Web-App des eigenen Servers im Vollbild und ergänzt App-Sperre, Kamera und Dateiauswahl für Uploads sowie Downloads in den Download-Ordner. Gesundheitsdaten speichert sie nicht.

## Datenschutz und Lizenz

Die Anwendung speichert Daten und Schlüssel im eigenen Datenverzeichnis. Wer eine Instanz betreibt, entscheidet über die eingerichteten Zugänge, Empfänger, Speicherfristen und Sicherungen. Cloud-KI ist optional und zeigt vor einer Übermittlung die ausgehenden Inhalte. Kalender, Benachrichtigungen und Home Assistant können bei entsprechender Konfiguration Informationen erhalten. Gesundheitsdaten und Sicherungen gehören auf geschützte Datenträger.

Der Quellcode steht unter [AGPL-3.0-or-later](LICENSE). Die Vollkataloge von ICD-10-GM und ATC werden separat bezogen. Für einzelne referenzierte LOINC-Codes gelten die [Kataloghinweise](catalog/loinc/NOTICE). Sicherheitsmeldungen bitte vertraulich einreichen. [Sicherheitsrichtlinie](SECURITY.md)