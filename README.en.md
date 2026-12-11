# Gesundheitsakte

[Deutsch](README.md)

A self-hosted family health record for lab results, documents, medications, vaccinations, vital signs and medical imaging. ECG metrics, AI comments and check-up reminders support personal record-keeping. The intended use is to consult stored records, without clinical monitoring or automated treatment decisions.

## Install with Docker

With Docker Desktop or Docker Engine and Compose v2, run this command from the repository folder.

```sh
docker compose up --build --wait
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) and create your first account in the browser. Data persists in the dedicated `ga-data` Docker volume. Complete setup locally before making the instance available to other devices.

- [Docker, OCR and demo instance](docs/deploy/docker.md)
- [Native Windows setup](docs/deploy/windows.md)
- [HTTPS and local network access](docs/deploy/https.md)
- [Backup and restore](docs/deploy/backups.md)
- [Home Assistant](docs/home-assistant.md)
- [Vital signs and health trends](docs/vitals-trends.md) (German)

## Android app

[`android/`](android/README.md) (German) contains a lean Android app (Android 10 or later). It shows your own server's web app full screen and adds an app lock, camera and file picker for uploads, and downloads to the Downloads folder. It stores no health data.

## Privacy and licence

Instance operators control access, recipients, retention and backups. Cloud AI is optional and previews the outgoing contents before a transfer. Calendar clients, notifications and Home Assistant can receive information when configured. Keep health data and backups on protected storage.

Source code is licensed under [AGPL-3.0-or-later](LICENSE). The full ICD-10-GM and ATC catalogues are obtained separately. Individual LOINC references are covered by the [catalogue notice](catalog/loinc/NOTICE). Report security issues privately. [Security policy](SECURITY.md)