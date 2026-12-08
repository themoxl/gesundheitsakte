# Home Assistant anbinden

Die Gesundheitsakte und Home Assistant können lokal in beide Richtungen zusammenarbeiten. Die Gesundheitsakte bleibt die führende Quelle für Befunde, Messwerte, Notizen und medizinische Dokumentation. Home Assistant erhält nur die ausdrücklich freigegebenen Daten und Aktionen.

**Die native Integration ist eine Erweiterung für Home Assistant (`custom_components/gesundheitsakte`), kein eigener Home-Assistant-Server und kein Cloud-Dienst.** Sie ist zusätzlich zur bisherigen YAML-Messwertschnittstelle verfügbar.

## 1. Schnellstart

Du brauchst eine laufende Gesundheitsakte, einen laufenden Home Assistant und Zugriff auf deren Einstellungen.

1. Öffne in der Gesundheitsakte **Home Assistant** (`/home-assistant`) und wähle die Person aus, deren Daten du verbinden möchtest.
2. Lade dort das Installationspaket der nativen Integration herunter. Der Download ist auch in der angemeldeten Gesundheitsakte unter `/api/v1/home_assistant/package` verfügbar.
3. Erstelle auf dieser Seite einen eigenen API-Token für Home Assistant. Aktiviere nur die unten beschriebenen Daten und Aktionen, die du wirklich möchtest. Kopiere den einmalig angezeigten Token und bewahre ihn sicher auf.
4. Entpacke die heruntergeladene ZIP-Datei in das **Konfigurationsverzeichnis von Home Assistant**, sodass die folgende Ordnerstruktur entsteht. Alternativ kopiere aus dem Quellcode den Ordner `integrations/home_assistant/custom_components/gesundheitsakte/` dorthin.

   ```text
   <HA-Konfigurationsverzeichnis>/
   ├── configuration.yaml
   └── custom_components/
       └── gesundheitsakte/
           ├── manifest.json
           ├── __init__.py
           └── …
   ```

5. Starte **Home Assistant** neu. Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen** und suche nach **Gesundheitsakte**.
6. Gib die Basis-URL deiner Akte (z. B. `https://akte.home.arpa`, sofern dieser Name bei dir eingerichtet ist) und den personengebundenen Token ein. Wähle die Kategorien für deine HA-Sensoren und das gewünschte Aktualisierungsintervall.
7. Nach der Einrichtung kannst du die Integration, das zugehörige Gerät und seine Entitäten in **Geräte & Dienste** ansehen. Neue Messwerte werden bei der nächsten Aktualisierung abgeholt. Für weitere Personen wiederholst du die Einrichtung jeweils mit einem eigenen Token.

Die [offizielle Anleitung zum HA-Konfigurationsverzeichnis](https://www.home-assistant.io/docs/configuration/) erklärt, wo du die Dateien bei unterschiedlichen Installationsarten findest. Die [Entwicklerdokumentation zur Integrationsstruktur](https://contributors.home-assistant.io/core/integrations/file-structure/) beschreibt den Standardpfad für `custom_components`.

## 2. Netzwerk und HTTPS

Die URL muss **aus Home Assistant erreichbar sein**, nicht nur aus dem Browser auf deinem Windows-Rechner. `http://127.0.0.1:8000` auf dem Rechner der Gesundheitsakte ist nicht die Adresse, unter der ein anderer Rechner, ein Docker-Container oder HA OS die Akte erreicht. `localhost` bezeichnet stets den jeweiligen Rechner beziehungsweise Container selbst.

Richte im Zweifel zuerst eine sichere Heimnetz-Adresse nach [HTTPS im Heimnetz](deploy/https.md) ein. Die native Integration prüft HTTPS-Zertifikate. Bei einer privaten Zertifizierungsstelle muss auch die HA-Laufzeit der CA vertrauen; dass dein Browser ein Zertifikat akzeptiert, reicht allein nicht aus. HTTP kann nur bewusst für ein vertrauenswürdiges lokales Netz gewählt werden: Es verschlüsselt weder Token noch Messwerte. Für echte Gesundheitsdaten ist HTTPS die empfohlene Verbindung.

- Als Basis-URL nur Schema + Host und ggf. Port verwenden, **nicht** `/api/v1/...`, einen Anmeldepfad oder einen Token in der URL.
- Keine Portfreigabe der Akte ins öffentliche Internet und keine Weiterleitung von Tokens an fremde Dienste. Bei Zugriff von unterwegs ein privates VPN verwenden.
- Bei einem Reverse Proxy die in der HTTPS-Anleitung beschriebenen `GA_ALLOWED_HOSTS`, `GA_ALLOWED_ORIGINS` und Cookie-Einstellungen berücksichtigen.
- Finde zunächst heraus, ob Home Assistant die richtige Adresse auflösen und erreichen kann. DNS, Firewall und Zertifikatsprüfung sind häufigere Fehlerquellen als der Token.

## 3. Datenfreigaben pro Person

Jede native Verbindung wird mit einem **eigenen, personengebundenen Bearer-Token** eingerichtet. Die gewählte Person bleibt serverseitig verbindlich, auch wenn Home Assistant andere Parameter in einem Aufruf mitschicken würde. Ein ungebundener Token oder eine bloße Wildcard-Freigabe ist dafür nicht geeignet. Die Ausgabe eines neuen Tokens erfordert Schreibrechte an der Person. Der Ersteller des Tokens muss auch später noch aktiv und zur betreffenden Person berechtigt sein; Schreibaktionen erfordern weiterhin Schreibrechte.

| Freigabe | Ermöglicht |
|---|---|
| `ha.read` | Verbindungsstatus und Basiszuordnung; erforderlich für die native Integration |
| `ha.vitals` | Letzte bestätigte Vitalmessungen pro Parameter mit Einheit und Messzeit |
| `ha.labs` | Letzte bestätigte Laborwerte pro bekanntem Parameter; Link zum Befund oder Verlauf |
| `ha.reminders` | Erinnerungsübersicht: offene und anstehende bzw. überfällige Einträge |
| `ha.records` | Kompakte Übersicht über Aktenbereiche; keine vollständige Kopie der Akte |
| `ha.journal` | Journalübersicht bzw. Anzahl der dokumentierten Ereignisse |
| `ha.ai` | Manuelle KI-Fragen und Laborberichte über einen lokalen, in der Gesundheitsakte konfigurierten Anbieter; zusätzlich ist die Freigabe der betreffenden Daten erforderlich |
| `ha.ingest` | Übernahme ausdrücklich ausgewählter HA-Gerätemesswerte in die Gesundheitsakte |
| `ha.reminders.write` | Explizites Abhaken einer bestehenden Erinnerung; benötigt auch `ha.reminders` |
| `ha.journal.write` | Explizites Anlegen eines Journalereignisses mit Quelle Home Assistant |

Für den Einstieg genügt `ha.read` + `ha.vitals`, bzw. zusätzlich `ha.ingest`, wenn du direkt Gerätedaten übermitteln möchtest. Die anderen Rechte nur bei Bedarf aktivieren. Die abgerufenen Sensorkategorien lassen sich außerdem in Home Assistant auf eine Teilmenge dieser Freigaben beschränken.

Der Token wird in Home Assistant in der Konfiguration der Integration gespeichert. Behandle ihn genauso wie ein Passwort. Nicht in Automationsnamen, öffentlich geteilten Konfigurationsdateien, Screenshots, Logs oder URLs verwenden. Widerrufst du den Token in der Gesundheitsakte oder entfällt die Personenberechtigung, muss sich Home Assistant neu autorisieren. Erstelle dann bei Bedarf einen neuen Token für dieselbe Person und nutze die erneute Authentifizierung in HA. Die abgerufenen Sensorkategorien und das Intervall kannst du über die Optionen des Integrationseintrags nachträglich ändern.

## 4. Sensoren und Dashboard

Die Integration fragt die ausgewählten, freigegebenen Gesundheitsdaten in einem konfigurierbaren Intervall ab (30–3600 Sekunden, standardmäßig 300 Sekunden). Sie erzeugt HA-Entitäten für die zugänglichen Sensoren. Ein Verbindungsstatus zeigt die Erreichbarkeit an. Wenn du nur Aktionen nutzen möchtest, kannst du die Sensorkategorien in HA auch leer lassen. Typische Sensorkategorien sind:

- Vitalwerte (z. B. `vital_body_weight`, `vital_bp_systolic`, `vital_bp_diastolic`, `vital_heart_rate`, `vital_body_temperature`, `vital_oxygen_saturation`)
- Laborparameter (z. B. `lab_hba1c`, sofern vorhanden und freigegeben)
- Erinnerungen (z. B. `reminders_open`, `reminders_due_soon`, `reminders_overdue`, `reminders_next_due`)
- Kompakte Akten- und Journalübersichten (z. B. `records_documents`, `records_conditions`, `journal_events_total`, `journal_events_last_7_days`); Aktenbereiche werden als Anzahl und Link statt als vollständige Diagnosen-, Medikamenten- oder Befundtexte ausgegeben. Je nach verfügbaren Modulen gehören dazu Allergien, Diagnosen, Medikation, Impfungen, Eingriffe, Vorsorge, EKG, Bildgebung, Krankheitsepisoden, Dokumente, Notizen, persönliche Apothekenbestände, Versicherung, Betreuung, Ausweise und Notfallprofil. Gemeinsame Haushaltsbestände sind nicht enthalten.
- KI-Verfügbarkeit bei `ha.ai` (z. B. `local`, `cloud_required` oder `off`), nicht der Inhalt einer Anfrage oder eines Berichts

Das sind die stabilen **API-Sensor-IDs**. Die Entitäts-IDs in HA (z. B. `sensor.…`) hängen vom dortigen Entitätsregister, dem Personennamen bzw. Gerätenamen und von eigenen Umbenennungen ab. Prüfe sie in **Einstellungen → Geräte & Dienste → Entitäten** oder **Entwicklerwerkzeuge → Zustände**, bevor du sie in Automationen oder YAML verwendest.

Numerische Werte und ihre Einheiten werden von qualitativen Angaben getrennt; ein Laborbefund wie `< 0.1` wird beispielsweise nicht als exakter Zahlenwert `0.1` ausgegeben. Ein fehlender Befund bedeutet „nicht verfügbar“, niemals automatisch Null. In den Entitätsattributen zeigen `measured_at` und gegebenenfalls `source_url`, welcher Messwert vorliegt. Blutdruckkomponenten sind einzelne Sensoren; unterschiedliche Messzeitpunkte dürfen nicht als ein kompletter Blutdruckbefund ausgegeben werden.

### Dashboard einrichten

In Home Assistant kannst du eigene Karten hinzufügen:

- **Entitätenkarte**: ausgewählte Vitalwerte, Messzeitpunkte und Termine
- **Kachel- oder Sensorkarte**: Gewicht, Puls, Temperatur oder ein anderer Einzelwert
- **Verlaufsdiagramm**: wenn du die zusätzliche lokale Aufzeichnung in HA bewusst erlaubst
- **Markdown/Weblink**: Verknüpfungen zur Gesundheitsakte für Laborvergleich, vollständige Verläufe oder Quelldokumente

Die Gesundheitsakte hält den vollständigen Messverlauf. Die Integration kopiert nicht automatisch sämtliche historischen Messungen nach Home Assistant. HA zeichnet gegebenenfalls nur Zustandsänderungen auf, seitdem die Entität dort eingerichtet und ihre Aufzeichnung aktiviert ist. Die Quelle und die vollständige medizinische Ansicht bleiben in der Gesundheitsakte. Laborbefunde ohne zugeordneten Katalogparameter bleiben ebenfalls in der vollständigen Laboransicht der Akte.

#### Kopiervorlage für ein eigenes HA-Dashboard (Lovelace)

Erstelle in **Einstellungen → Dashboards** ein neues, eigenes Dashboard, öffne es im Bearbeitungsmodus und wähle im Dreipunktmenü den Rohkonfigurationseditor. Die folgende YAML-Vorlage ist die vollständige Konfiguration für dieses neue Dashboard; überschreibe damit nicht ein bereits eingerichtetes Dashboard. Sie verwendet nur eingebaute HA-Karten. Ersetze sämtliche `sensor.beispiel_…`-Entitäts-IDs durch die tatsächlichen IDs deiner ausgewählten Person und `https://akte.home.arpa` durch die erreichbare URL deiner Gesundheitsakte. Entferne Zeilen oder ganze Karten für nicht freigegebene bzw. noch nicht vorhandene Messwerte.

```yaml
views:
  - title: Gesundheit
    path: gesundheit
    icon: mdi:heart-pulse
    type: masonry
    cards:
      - type: entities
        title: Vitalwerte · letzte Messungen
        entities:
          - entity: sensor.beispiel_gesundheitsakte_gewicht
            name: Gewicht
          - entity: sensor.beispiel_gesundheitsakte_puls
            name: Puls
          - entity: sensor.beispiel_gesundheitsakte_blutdruck_systolisch
            name: Systolischer Blutdruck
          - entity: sensor.beispiel_gesundheitsakte_blutdruck_diastolisch
            name: Diastolischer Blutdruck
      - type: entities
        title: Labor · letzter bestätigter Befund
        entities:
          - entity: sensor.beispiel_gesundheitsakte_hba1c
            name: HbA1c
      - type: entities
        title: Erinnerungen
        entities:
          - entity: sensor.beispiel_gesundheitsakte_erinnerungen_offen
            name: Offen
          - entity: sensor.beispiel_gesundheitsakte_erinnerungen_ueberfaellig
            name: Überfällig
          - entity: sensor.beispiel_gesundheitsakte_naechste_erinnerung
            name: Nächster Termin
      - type: entities
        title: Gesundheitsjournal
        entities:
          - entity: sensor.beispiel_gesundheitsakte_journal_7_tage
            name: Ereignisse der letzten sieben Tage
      - type: markdown
        title: In der Gesundheitsakte öffnen
        content: |
          [Vitalwerte und Verläufe](https://akte.home.arpa/vitals)

          [Laborvergleich](https://akte.home.arpa/labs/compare) · [KI-Laborbericht](https://akte.home.arpa/labs?tab=report)

          [Erinnerungen](https://akte.home.arpa/reminders) · [Journal](https://akte.home.arpa/journal)
```

Wenn du die zusätzliche Aufzeichnung im HA-Recorder ausdrücklich erlaubst (siehe Abschnitt 7), kannst du im Dashboard eine weitere Karte im YAML-Karteneditor hinzufügen. Auch hier die Beispiel-ID ersetzen:

```yaml
type: history-graph
title: Puls · Verlauf in Home Assistant
hours_to_show: 24
entities:
  - sensor.beispiel_gesundheitsakte_puls
```

Dieser Graph zeigt den in HA aufgezeichneten Verlauf der letzten 24 Stunden, keinen importierten historischen Pulsverlauf der gesamten Akte. Prüfe vor dem Speichern die Zugriffsberechtigungen auf das Dashboard. Details zu den eingebauten Karten findest du in der [HA-Dashboard-Dokumentation](https://www.home-assistant.io/dashboards/views/) und zur [Verlaufskarte](https://www.home-assistant.io/dashboards/history-graph/).

## 5. Aktionen aus Home Assistant

Die folgenden Aktionen stehen nach Installation der nativen Integration in **Entwicklerwerkzeuge → Aktionen** und bei HA-Automationen/Skripten zur Verfügung. Manuelle Aufrufe erfordern einen HA-Administrator; bewusst konfigurierte lokale Automationen können die Aktionen ebenfalls ausführen. Wähle dabei stets den passenden Eintrag deiner Gesundheitsakte (`config_entry_id`). Die Integration führt **keine** KI-Anfrage und **keine** Schreibaktion automatisch aufgrund eines neuen Sensormesswerts aus. Automationen mit ausdrücklicher Aktion kannst du selbst konfigurieren.

Die YAML-Beispiele sind Vorlagen: `HA_AKTEN_EINTRAG` ist die ID des in HA eingerichteten Integrationseintrags, nicht die ID einer Person, eines Sensors oder der API-Token. Am einfachsten benutzt du den Aktionseditor in HA, der die Verbindung zur Auswahl anbietet.

### 5.1 Messwerte aus einem HA-Gerät übernehmen

`gesundheitsakte.send_measurement` braucht `ha.ingest`. Ein geeignetes Messgerät muss in HA bereits einen Sensor bereitstellen. Beispiel für einen einzelnen Gewichtssensor:

```yaml
action: gesundheitsakte.send_measurement
data:
  config_entry_id: HA_AKTEN_EINTRAG
  entity_id: sensor.beispiel_waage
  code: body_weight
```

Möglich sind u. a. `body_weight`, `heart_rate`, `heart_rate_resting`, `bp_systolic`, `bp_diastolic`, `body_temperature`, `oxygen_saturation`, `respiratory_rate`, `body_height` und `bmi`. Maßgeblich sind Typ und tatsächlich gemessene Einheit. Die Gesundheitsakte validiert Werte und Einheiten vor der Übernahme.

Für mehrere Sensoren (maximal 32 je Aktion) kannst du in der Gesundheitsakte unter **Vitalwerte → Integrationen → Home Assistant** die Entitätszuordnung zu Messarten sowie optional eine gemeinsame Gruppe einrichten. Beispiel für systolischen und diastolischen Druck (und optional den dazugehörenden Puls):

```yaml
action: gesundheitsakte.send_measurement
data:
  config_entry_id: HA_AKTEN_EINTRAG
  entity_id:
    - sensor.beispiel_blutdruck_systolisch
    - sensor.beispiel_blutdruck_diastolisch
    - sensor.beispiel_blutdruck_puls
  group_key: beispiel_blutdruck_messung
```

Die medizinische Messzeit muss zusammenpassen: Hat ein Gerät ein Zeitattribut wie `measured_at`, wird es bevorzugt. Andernfalls gilt der HA-Zustandszeitpunkt. Für die Zusammenfassung der Blutdruckkomponenten müssen Gruppe und Messminute übereinstimmen. `unknown`, `unavailable`, unplausible oder nicht zugeordnete Sensordaten sollen nicht als Messung eingetragen werden. Die Akte erkennt Wiederholungen anhand der Herkunft und Zeit.

**Keine Rückkopplung:** Nutze als Eingangsquelle den echten HA-Gerätesensor, nicht eine von der Gesundheitsakte selbst erzeugte Entität. Sonst könnten Synchronisierungsautomationen unnötig erneut ausgelöst werden.

**Automatisch synchronisieren:** Teste die Aktion zunächst manuell mit einem tatsächlichen Gerätewert. Lege dann in HA unter **Einstellungen → Automationen & Szenen** eine Automation an. Wähle als Auslöser den neuen Messzustand bzw. das Messereignis dieses Geräts und als Aktion `gesundheitsakte.send_measurement` mit seiner passenden Entität und Messart. Begrenze die Automation auf gültige Messungen (keine bloßen Verbindungszustände oder simulierten Werte). So werden neue reale Messungen übertragen, ohne dass du bei jeder Wiederholung in die Gesundheitsakte wechseln musst.

### 5.2 Erinnerungen

Mit `ha.reminders` kannst du aus der Anzahl offener/fälliger Erinnerungen eine allgemeine Benachrichtigung wie „Bitte in die Gesundheitsakte schauen“ auslösen. Vermeide auf gemeinsam genutzten Displays und Lautsprechern personenbezogene Details. Die normale Sensorabfrage enthält keine einzelnen Erinnerungstitel. Die ausdrückliche Antwort-Aktion `gesundheitsakte.list_reminders` liefert IDs, Titel und Quellpfade der bis zu 100 zeitlich nächsten offenen Erinnerungen, ohne die einzelnen Erinnerungen als dauerhaft sichtbare HA-Sensoren anzulegen. Die Zähler umfassen alle offenen bzw. fälligen Einträge:

```yaml
action: gesundheitsakte.list_reminders
data:
  config_entry_id: HA_AKTEN_EINTRAG
response_variable: erinnerungen
```

Mit der zusätzlichen Schreibfreigabe `ha.reminders.write` steht die Aktion `gesundheitsakte.complete_reminder` zur Verfügung:

```yaml
action: gesundheitsakte.complete_reminder
data:
  config_entry_id: HA_AKTEN_EINTRAG
  reminder_id: BEISPIEL_ERINNERUNGS_ID
```

Erinnerungs-IDs stammen aus der freigegebenen Erinnerungsübersicht der Gesundheitsakte. **Diese Aktion hakt nur eine Erinnerung ab.** Sie dokumentiert nicht, ob jemand ein Medikament tatsächlich eingenommen hat, und ersetzt auch keine medizinische Entscheidung. Das Abhaken sollte bewusst bestätigt werden; nicht durch bloße Zeitabläufe oder Sensormessungen auslösen.

### 5.3 Ereignis ins Gesundheitsjournal schreiben

`gesundheitsakte.log_event` benötigt `ha.journal.write`. Verwende es beispielsweise für einen bewusst dokumentierten Spaziergang oder die Zeit eines tatsächlichen Ereignisses.

```yaml
action: gesundheitsakte.log_event
data:
  config_entry_id: HA_AKTEN_EINTRAG
  kind: sport
  title: Spaziergang
  start_at: '2026-03-10T16:30:00+01:00'
  end_at: '2026-03-10T17:00:00+01:00'
  description: Aus Home Assistant dokumentiert.
  tags: [Beispiel]
  source_ref: beispiel-spaziergang-2026-03-10
```

Das Ende ist optional (dann ist es ein Einzelereignis) und muss bei Zeitspannen nach dem Start liegen. In YAML möglichst Zeiten mit Zeitzone angeben; lokale Zeitangaben des HA-Zeitwählers interpretiert die Integration in der konfigurierten HA-Zeitzone. Zulässige Ereignisarten für diese Integration: `sport`, `sleep`, `stress`, `coffee`, `meal`, `illness`, `observation`, `other`. Die Medikamenteneinnahme wird bewusst nicht über diese Journal-Aktion dokumentiert. Eine konstante `source_ref` hilft, denselben Eintrag bei wiederholter Ausführung nicht doppelt anzulegen. Das Journal kennzeichnet die Herkunft Home Assistant.

### 5.4 KI fragen und Laborberichte erstellen

Home Assistant kann die **lokale KI der Gesundheitsakte** über zwei Antwort-Aktionen ansprechen. Die Modelle werden wie gewohnt in der Gesundheitsakte konfiguriert. In Home Assistant muss kein zweites KI-Modell eingerichtet werden.

- `gesundheitsakte.ask`: konkrete Frage zur freigegebenen Person und Datenkategorie; zusätzlich zu `ha.ai` sind die passenden Datenrechte erforderlich. Ohne `module` wird `vitals` gewählt.
- `gesundheitsakte.create_lab_report`: zusammenhängender Bericht über die bestätigten Laborwerte, optional mit Zeitraum; braucht `ha.ai` und `ha.labs`.

| `module` bei `ask` | Zusätzlich benötigte Freigabe(n) |
|---|---|
| `labs` | `ha.labs` |
| `vitals` | `ha.vitals` |
| `journal` | `ha.journal` |
| `reminders` | `ha.reminders` |
| `allergies`, `checkups`, `conditions`, `ecg`, `emergency`, `imaging`, `immunizations`, `medications`, `pharmacy`, `procedures`, `profile`, `notes`, `documents` | `ha.records` |
| `episodes`, `trends` | `ha.vitals` + `ha.records` |
| `timeline` | alle fünf Datenfreigaben (`ha.vitals`, `ha.labs`, `ha.records`, `ha.reminders`, `ha.journal`) |

Ein optionaler Datumsbereich `from` / `to` (einschließlich der angegebenen Tage) wird für Laborberichte und Fragen der Module `labs`, `vitals`, `journal`, `trends` und `timeline` unterstützt. Bei anderen Modulen ist eine Frage zum aktuellen Aktenstand möglich; eine zusätzliche Datumsangabe wird dort abgelehnt, damit kein scheinbarer Zeitraumbericht mit ungefilterten Daten entsteht. Die KI erhält keine zufälligen HA-Zustände oder beliebige andere Personen als Kontext.

Beispiel in einem HA-Skript:

```yaml
sequence:
  - action: gesundheitsakte.create_lab_report
    data:
      config_entry_id: HA_AKTEN_EINTRAG
      from: '2025-01-01'
      to: '2026-03-10'
    response_variable: laborbericht
```

Oder eine bewusste Frage zu ausgewählten Vitalwerten:

```yaml
sequence:
  - action: gesundheitsakte.ask
    data:
      config_entry_id: HA_AKTEN_EINTRAG
      module: vitals
      question: Welche bestätigten Messungen wurden im gewählten Zeitraum dokumentiert?
      from: '2026-03-01'
      to: '2026-03-10'
    response_variable: antwort
```

Die Antwort enthält Text, Modell, Quellen, Warnungen, den Status (`done` / `refused`) und gegebenenfalls einen Link zur Gesundheitsakte. Solche Antworten kannst du im Aktionseditor ansehen oder innerhalb deines ausdrücklich gestarteten Skripts weiterverwenden. Lies dazu die [HA-Dokumentation zu Antwortvariablen](https://www.home-assistant.io/docs/automation/action/). Sie werden nicht automatisch als dauerhaft sichtbarer HA-Sensor veröffentlicht oder in der Thea-Konversation gespeichert. Wenn du einen Bericht dauerhaft in der Gesundheitsakte ablegen und interaktiv mit Rückfragen weiterbearbeiten möchtest, verwende den dortigen Berichtsdialog.

**Wichtige Grenzen:** Die KI arbeitet mit den in der Akte bestätigten und erlaubten Daten. Sie erstellt eine Zusammenfassung, keine Diagnose, Therapie-, Einnahme- oder Dringlichkeitsempfehlung. Prüfe die Quellen. Ist in der Gesundheitsakte nur ein Cloud-Anbieter konfiguriert, wird die HA-Anfrage nicht an diesen gesendet. Öffne stattdessen die Gesundheitsakte und bestätige dort nach der gewohnten Datenvorschau die gewünschte Übermittlung an den Anbieter. Eine HA-Automation darf diese Freigabe nicht umgehen.

## 6. Bestehende REST-/YAML-Integration (optional)

Die bisherige Anbindung ist weiterhin verfügbar. Sie ist sinnvoll, wenn du lediglich HA-Messwerte zur Akte senden möchtest, ohne eine native HA-Erweiterung zu installieren.

- **Alter Endpunkt:** `/api/v1/ingest/home-assistant`
- **Altes Token-Recht:** `ingest`
- **Neuer nativer Endpunkt:** `/api/v1/home_assistant/ingest`
- **Neues Token-Recht:** `ha.read` + `ha.ingest`

Die beiden Verfahren sind nicht austauschbar. Verwende für die native Integration den Token des neuen Einrichtungsassistenten, nicht einen ungebundenen alten Token. Für die alte YAML-Konfiguration gibt es weiterhin Kopiervorlagen unter **Vitalwerte → Integrationen**. [RESTful Command](https://www.home-assistant.io/integrations/rest_command/) beschreibt das entsprechende HA-Feature. Wenn du eine YAML-Integration nutzt, speichere den Token getrennt in `secrets.yaml` (siehe [Storing secrets in YAML](https://www.home-assistant.io/docs/configuration/secrets/)); schütze die Konfigurationsdateien und Backups trotzdem wie Passwörter.

## 7. Datenschutz in Home Assistant

Die Gesundheitsakte speichert die eigentliche medizinische Akte. Sobald du Gesundheitsdaten an HA überträgst, können dort jedoch weitere Kopien entstehen: Entitätszustände, Verlauf, Automations-Traces, Benachrichtigungen, Backups oder von dir installierte andere Integrationen.

- Gib nur benötigte Datenkategorien pro Person frei. Nutze getrennte personengebundene Tokens. Keine Vollfreigaben mit Wildcard.
- Stelle besonders sensible Entitäten nicht auf gemeinsam genutzten Dashboards, Tablets, Sprachassistenten oder öffentlichen Ansichten bereit. Das bloße Verbergen einer Karte ist keine separate Zugriffsbeschränkung.
- Leite Berichte und Antworten nicht automatisch an andere KI-Systeme, externe Benachrichtigungsdienste oder Sprachassistenten weiter. Gerade Antwortvariablen können medizinische Inhalte enthalten.
- Entscheide bewusst, ob Home Assistant zusätzlich einen Gesundheitsverlauf im **Recorder** speichern soll. Falls nicht, schließe die betreffenden Entitäten mithilfe der [Recorder-Konfiguration](https://www.home-assistant.io/integrations/recorder/) von der Aufzeichnung aus. Ein Beispiel mit Platzhalter-Entitäts-IDs:

  ```yaml
  recorder:
    exclude:
      entities:
        - sensor.beispiel_gesundheitsakte_gewicht
        - sensor.beispiel_gesundheitsakte_hba1c
  ```

  Ersetze die Platzhalter durch die tatsächlichen IDs oder konfiguriere passende `entity_globs`. Führe die Einstellung mit einem vorhandenen `recorder:`-Abschnitt zusammen; lege keinen zweiten gleichnamigen Abschnitt an. Der Ausschluss verhindert nicht den aktuellen Zustand im HA-Dashboard und entfernt auch nicht rückwirkend alle bereits gespeicherten Daten. Eine gezielte Löschung vorhandener Historie ist eine separate und potenziell irreversible Entscheidung, die du erst nach Prüfung und Sicherung vornehmen solltest.

## 8. Fehler finden und Verbindung widerrufen

| Symptom | Was prüfen? |
|---|---|
| Integration erscheint nicht | Ordner liegt wirklich unter `<HA-Konfigurationsverzeichnis>/custom_components/gesundheitsakte`, `manifest.json` direkt darin? Neustart von HA erfolgt? |
| Verbindung fehlgeschlagen | Akte läuft? Richtige, von HA aus erreichbare Basis-URL? Hostname, Firewall oder Zertifikat korrekt? |
| Token abgelehnt / 401 | Token einmalig vollständig kopiert? Nicht widerrufen? Richtige Gesundheitsakte? |
| Zugriff verweigert / 403 | Personengebundener Token, `ha.read` und benötigte Freigabe? Token-Ersteller aktiv und weiterhin berechtigt? |
| Sensor fehlt oder nicht verfügbar | Datenkategorie in Token und HA ausgewählt? Hat der Parameter einen bestätigten Messwert? Abholintervall abwarten. |
| Kein neuer importierter Wert | Richtiger HA-Gerätesensor mit gültigem Messzeitpunkt und Einheit? Messart zugeordnet? Vielleicht wurde dieselbe Messung bereits gespeichert. |
| KI meldet Cloud oder „nicht eingerichtet“ | Lokales KI-Modell in der Gesundheitsakte konfigurieren oder dort selbst den bestätigten Cloud-Aufruf starten. |
| Keine Verbindung mehr erwünscht | Token in der Gesundheitsakte widerrufen; Integration in HA entfernen oder deaktivieren. |

Zum Update die neue ZIP-Datei aus der aktualisierten Gesundheitsakte herunterladen, die Dateien der eigenen Custom-Integration ersetzen und HA neu starten. Bestehende GA-Daten und Tokens bleiben dabei grundsätzlich erhalten. Bewahre keine alten zusätzlichen Python-Dateien im Integrationsordner auf, die nicht zur neuen Version gehören.

## 9. Schnittstellenreferenz

Für eigene lokale Skripte oder zur Diagnose stehen diese Wege bereit. Sie werden normalerweise durch die Integration bedient; API-Tokens gehören in den `Authorization: Bearer …`-Header, nicht in die URL.

| Endpunkt (unter `/api/v1/home_assistant`) | Methode | Zweck |
|---|---|---|
| `/package` | GET | Installationspaket aus einer angemeldeten Akte laden |
| `/status` | GET | Verbindungsprüfung, freigegebene Person und Fähigkeiten |
| `/snapshot` | GET | Sensordaten gemäß Freigaben; optionale wiederholte `category`-Filter; Erinnerungstitel nur bei ausdrücklicher Abfrage (`category=reminders&include_reminders=true`) |
| `/ingest` | POST | HA-Gerätemesswerte übernehmen |
| `/reminders/{reminder_id}/complete` | POST | Eine vorhandene Erinnerung bewusst abschließen |
| `/journal` | POST | Ein explizites Ereignis dokumentieren |
| `/ai` | POST | Antwort auf eine Frage oder Laborbericht, ausschließlich mit lokalem KI-Anbieter |

Die vollständigen Request- und Response-Schemata stehen im OpenAPI-Schema der Gesundheitsakte. Ein HA-Token erlaubt keine beliebigen Aufrufe anderer Gesundheitsakte-Endpunkte.

## 10. Die ganze Akte in der HA-Seitenleiste

Die Integration liefert Sensoren, keine Kopie der Akte. Wer die vollständige Gesundheitsakte – Befunde, Dokumente, Bilder, Verläufe – direkt in Home Assistant öffnen möchte, bindet die Akte selbst als Webseiten-Dashboard ein. Die Daten bleiben dabei ausschließlich in der Akte; HA zeigt nur das Fenster.

1. Akte und Home Assistant müssen unter **derselben HTTPS-Adresse** laufen, nur mit unterschiedlichem Port – etwa `https://akte.example.ts.net` (Akte) und `https://akte.example.ts.net:8443` (Home Assistant). Sonst schickt der Browser das Anmelde-Cookie der Akte (`SameSite=Strict`) im eingebetteten Fenster nicht mit. Mit Tailscale: `tailscale serve --bg --https=8443 http://127.0.0.1:8123`; Home Assistant muss dem Proxy dann vertrauen: `use_x_forwarded_for: true` und `trusted_proxies: [127.0.0.1, ::1]`. Ältere Versionen lesen das aus `http:` in `configuration.yaml`; neuere speichern die HTTP-Einstellungen selbst und ignorieren den YAML-Abschnitt (Änderung über die HTTP-Einstellungen von HA).
2. In der Akte genau diese HA-Adresse erlauben: `GA_FRAME_ANCESTORS=https://akte.example.ts.net:8443` (siehe [HTTPS im Heimnetz](deploy/https.md)). Ohne diese Einstellung verweigert die Akte jedes Einbetten.
3. In der Akte unter **Einstellungen → Home Assistant** eine Verbindung mit **„Ganze Akte in der Seitenleiste“** erstellen (oder dafür eine eigene). Dieses Recht (`ha.login`) erlaubt Home Assistant, Einmal-Links zur Anmeldung zu holen – mit dem Konto, das das Token erstellt hat, und genau dessen Rechten. Nur für ein Home Assistant, das ausschließlich du verwaltest.
4. Home Assistant über die HTTPS-Adresse aus Schritt 1 öffnen, auch in der Companion-App. Über eine andere Adresse (z. B. `http://192.168.…:8123`) bleibt das Fenster leer oder bei der Anmeldung hängen – außer, die Akte ist dort auch erreichbar (siehe „Zu Hause ohne HTTPS“ unten).
5. In HA bei der Integration **Konfigurieren** wählen, **„Ganze Gesundheitsakte in der Seitenleiste zeigen“** einschalten und die **Adresse der Akte im Browser** eintragen (aus Schritt 1, z. B. `https://akte.example.ts.net` – oft nicht die Adresse, über die HA selbst die Akte erreicht). Die Integration legt dann den Eintrag **Gesundheitsakte** in der Seitenleiste an (nur für Admins, Pfad `/gesundheitsakte`).

So läuft die Anmeldung: Beim Öffnen fragt das Panel Home Assistant nach einem Link, Home Assistant fragt die Akte (`POST /api/v1/home_assistant/login-link`), und der Browser bekommt einen Pfad `/api/v1/auth/ticket?ticket=…`, der genau einmal und nur 60 Sekunden funktioniert. Das Token selbst verlässt Home Assistant nie. Ist der Browser schon angemeldet, behält die Akte die bestehende Sitzung, statt eine neue anzulegen. Klappt der Link nicht (Recht fehlt, Akte nicht erreichbar), zeigt das Panel einen Hinweis und die normale Anmeldeseite. Token widerrufen oder Konto deaktivieren beendet auch offene Links.

**Zu Hause ohne HTTPS (optional).** Wer Home Assistant zu Hause unter einer reinen HTTP-Adresse öffnet (z. B. `http://192.168.1.10:8123`), braucht die Akte unter **demselben Namen** per HTTP, etwa `http://192.168.1.10:8090` – sonst kommt das Anmelde-Cookie im Fenster nicht an. Dafür:

- Den Port der Akte im Heimnetz veröffentlichen (Docker: `ports: ["0.0.0.0:8090:8000"]` statt nur `127.0.0.1`). Nie per Portfreigabe ins Internet; die Daten gehen im Heimnetz unverschlüsselt.
- `GA_ALLOWED_HOSTS` um die Heimnetz-Namen ergänzen (z. B. `192.168.1.10,nas.fritz.box`), `GA_FRAME_ANCESTORS` um die HA-Adressen (z. B. `http://192.168.1.10:8123,http://nas.fritz.box:8123`).
- `GA_SECURE_COOKIES=auto`: Über HTTPS bekommt das Cookie weiter `Secure` (der Proxy meldet das mit `X-Forwarded-Proto: https`, Tailscale serve und Caddy tun das). Über HTTP gibt es ein eigenes Cookie `ga_session_http` ohne `Secure` – so gehen HTTPS und HTTP auch unter demselben Namen nebeneinander (z. B. `https://akte.example.ts.net` und `http://akte.example.ts.net:8090` für HA unter `http://akte.example.ts.net:8123`).
- In HA bei der Integration unter **Konfigurieren → Weitere Browser-Adressen** diese Adressen eintragen, eine pro Zeile (`http://192.168.1.10:8090`, `http://nas.fritz.box:8090`). Das Panel nimmt die Adresse mit demselben Hostnamen und Schema wie die HA-Seite, sonst die Hauptadresse. Ist HA per HTTP offen und keine Adresse passt, zeigt das Panel einen Hinweis.

Ohne `ha.login` geht es weiter wie früher: in HA unter **Einstellungen → Dashboards → Dashboard hinzufügen → Webseite** die Adresse der Akte eintragen, „Nur für Administratoren“ wählen und sich im Fenster einmal anmelden.
