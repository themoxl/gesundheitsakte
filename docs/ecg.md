# Herz & EKG

Das Modul `/ecg` erfasst Ruhe-, Belastungs-, Langzeit- und Wearable-EKGs sowie sonstige EKG-Untersuchungen pro Person. Es trennt übernommene Messwerte („laut Befund“), wörtlichen Befundtext, persönliche Notizen, Originalbefunde, Kurven und automatisch berechnete Signalwerte voneinander. Fehlende Messwerte bleiben leer; es gibt keine berechneten QTc-Werte, keine Grenzwerte, keine Rhythmus- oder Krankheitsbezeichnungen und keine automatische Diagnose.

PDFs und Bilder werden über die Dokumentenakte hochgeladen oder mit bestehenden Dokumenten verknüpft. Beim Löschen eines EKG-Eintrags werden seine Kurven und Kommentare gelöscht; verknüpfte Originalbefunde bleiben erhalten.

## Aufbau der Detailansicht

| Bereich | Inhalt |
|---|---|
| **Befund** | Gruppierte dokumentierte Messwerte, kompakte Liste fehlender Angaben, wörtlicher Text mit ausklappbarem Volltext, verknüpfte Originale und Notizen; Link zu Gesundheitsverläufen am Untersuchungstag |
| **Original** | Seiten der verknüpften Befunde (Scan, Foto, PDF-Seite). Ziehen markiert einen Bereich, ein Klick setzt einen Punkt. Ein Bereich lässt sich **übersetzen** (Kurve rekonstruieren), als **Vektorkurve** lesen (PDF), **kommentieren** oder **zur KI-Auswahl** geben. Kommentare und rekonstruierte Bereiche sind auf der Seite eingezeichnet. |
| **Kurven** | Alle Kurven des EKGs auf EKG-Papier (25 mm/s · 10 mm/mV, 1-mm-/5-mm-Raster) mit Zoom, Schlagmarken und Kommentarbereichen. Rekonstruierte und Vektorkurven zeigen **Original \| Rekonstruiert** – übereinander (zeitgleich, eine Bildlaufleiste) oder nebeneinander (synchronisiert). Ziehen wählt ein Zeitfenster, ein Klick einen Zeitpunkt. Dazu Herkunft und Parameter, Import von Smartwatch-Export und CSV. |
| **Analyse** | Signalanalyse je Kurve und Ableitung – „automatisch berechnet (Signalanalyse) – keine Diagnose“ – neben den Werten „laut Befund“, dazu das RR-Tachogramm |
| **Kommentare** | Alle Kommentare (Originalseiten, Kurven, ganzes EKG) mit Filtern nach Bezug, Stufe, Schlagwort und Art (eigene / KI); ein Klick springt zur Stelle |
| **KI-Auswahl** | Bis zu sechs Seitenausschnitte und Kurvenfenster, eine Frage, Ausgangsvorschau, Antwort mit Antwortprüfung; speicherbar als Kommentar der Art „KI“ |

Die Archivansicht bietet zusätzlich **Smartwatch-EKG importieren**: aus einem Apple-Health-Export entsteht ein neuer Eintrag (Art „Smartwatch-EKG“, Datum aus der Aufzeichnung, Gerät als „Praxis / Gerät“).

Im Befund erscheint das [Gesundheitsjournal](journal.md) für den Untersuchungstag mit den überlappenden dokumentierten Ereignissen. Da das EKG-Datum keine Uhrzeit voraussetzt, wird keine zeitliche Reihenfolge innerhalb dieses Tages erfunden.

## Kurven als eigene Daten

Jede Kurve ist eine Zeile in `ecg_trace` mit einer oder mehreren Ableitungen:

| `source` | Herkunft | Kennzeichnung |
|---|---|---|
| `csv` | explizites CSV-Austauschformat (unten); das Original bleibt am EKG archiviert und herunterladbar | Messdaten |
| `digitized` | aus einem Scan oder Foto eines Papierausdrucks rekonstruiert | immer „rekonstruiert aus Scan – keine Originaldaten, nicht diagnostisch“ |
| `pdf_vector` | Linienzüge eines vom Gerät erzeugten PDFs | Vektorkurve aus PDF |
| `smartwatch` | Geräteexport (Apple Health) | Smartwatch-Export |

Gespeichert werden die Abtastwerte (`time_ms`, mV, Lücken als `null`), die Abtastrate und die Herkunft: Dokument, Seite, Ausschnitt (Anteile der Seite), Parameter (Papiervorschub, Verstärkung, Raster, Eichzacke, Warnungen), Verfahren mit Version, technische Qualität (0–1) und wer die Kurve angelegt hat. Bestehende CSV-Kurven wurden mit der Revision `f5e24c57856f` in `ecg_trace` übernommen; die Original-CSV bleibt am EKG.

### Übersetzen (Scan/Foto → Kurve)

Ablauf in `backend/app/modules/ecg/digitize.py` (nur numpy/Pillow):

1. **Papier und Raster:** Die Helligkeit des Papiers wird blockweise geschätzt (Schatten im Handyfoto). Rote/rosa Rasterpixel (Rötung über dem Papierton) werden auf beide Achsen projiziert; die Autokorrelation liefert die 1-mm-Periode (geprüft an ihren Vielfachen, verfeinert an einem fernen Vielfachen; ein Raster nur aus 5-mm-Linien wird erkannt). Eine leichte Drehung des Fotos (bis ±4°) wird über die Schärfe gedrehter Projektionen ermittelt und ausgeglichen.
2. **Tinte:** dunkle, nicht rote Pixel (adaptive Schwelle) – das Raster gelangt nie in die Kurve.
3. **Streifen:** mehrere Ableitungen in einem Ausschnitt (z. B. I/II/III eines Langzeit-EKG-Ausdrucks) werden aus dem Zeilenprofil erkannt oder als Anzahl vorgegeben.
4. **Kurve:** Die Tinte wird auf ein Pixel Breite ausgedünnt; senkrechte Läufe werden zu Komponenten verbunden, kurze Komponenten (Handschrift, Buchstaben) verworfen, und eine dynamische Programmierung wählt Spalte für Spalte den Lauf, der die Kurve stetig fortsetzt. Steile Flanken behalten ihre Spitzen.
5. **Grundlinie und Eichzacke:** isoelektrische Linie über Histogramm-Modi (auch bei leicht schrägem Scan); die rechteckige 1-mV-Eichzacke wird gefunden, liefert die Verstärkung (wenn nicht vorgegeben) und wird ausgeblendet.
6. **Einheiten:** px → mm → ms/mV (Papiervorschub, Verstärkung), Neuabtastung auf 500 Hz; Lücken über 1,5 mm bleiben Lücken.
7. **Qualität:** Abdeckung × Stetigkeit × Rastersicherheit × (1 − Mehrdeutigkeit).

Ohne erkennbares Raster wird bei PDF-Seiten die Render-Auflösung (Maßstab 1:1) genutzt, sonst lässt sich das Raster in Pixel je mm angeben. Jede Übersetzung zeigt zuerst eine Vorschau (nichts wird gespeichert), dann „Speichern“.

### Vektorkurven aus PDFs

`vector.py` liest mit pdfplumber die Linienzüge einer PDF-Seite: achsenparallele Linien ergeben das Raster (ohne Raster gilt der Maßstab des PDFs), dunkle, von links nach rechts laufende Linienzüge (auch aus vielen Teilstücken zusammengesetzt) werden zu Zeilen gruppiert. Zeilen sind entweder gleichzeitige Ableitungen oder aufeinanderfolgende Abschnitte einer Ableitung (z. B. 3 × 10 s eines Smartwatch-PDFs). Eichzacke, Grundlinie und 500 Hz wie beim Scan.

### Smartwatch-Export (Apple Health)

`smartwatch.py` liest `electrocardiograms/ecg_*.csv` auf Deutsch und Englisch: Kopfzeilen (Aufzeichnungsdatum, Klassifizierung, Symptome, Software-Version, Gerät, Abtastrate „512 Hertz“, Ableitung, Einheit), dann ein Wert je Zeile in µV (Dezimalkomma wird erkannt). Die **Klassifizierung des Geräts wird wörtlich** als „Geräteklassifizierung laut Export“ gespeichert – sie ist eine Aussage des Geräts, keine Bewertung der App. **Name und Geburtsdatum aus dem Export werden nicht gespeichert.**

## Signalanalyse

`analysis.py` (eigenständig, numpy): QRS-Erkennung nach Pan-Tompkins-Art (Bandpass 5–15 Hz, Ableitung, Quadrierung, 150-ms-Fenster, adaptive Signal-/Rauschschwellen, 200-ms-Refraktärzeit, T-Wellen-Prüfung, Rücksuche), verfeinert auf die R-Zacke der vorherrschenden Polarität. Daraus: Zahl der Schläge, RR-Abstände, mittlere/kleinste/größte Herzfrequenz aus den RR-Abständen, SDNN, RMSSD, Signalqualität (Korrelation jedes Schlags mit dem Median-Schlag, 0–1) und Anteil nutzbaren Signals. Segmente unter zwei Sekunden werden nicht ausgewertet. Die Ergebnisse werden versioniert an der Kurve zwischengespeichert. **Nicht** enthalten: Rhythmus- oder Krankheitsbezeichnungen, QTc, Grenzwerte, Bewertungen.

## Kommentare

`ecg_comment` hängt an der ganzen Untersuchung, an einer Seite eines Originalbefunds (optional Punkt oder Rechteck) oder an einer Kurve (optional Ableitung und Zeitpunkt bzw. Zeitfenster). Stufen wie in der Bildgebung: Notiz · Interessant · Auffällig · Frage an Arzt; dazu Schlagwörter. KI-Antworten lassen sich nur mit der Server-Signatur aus `/ecg/ai/ask` als Kommentar der Art „KI“ speichern; ihr Text bleibt unverändert.

## KI-Auswahl

Wie in der Bildgebung: Der Server rendert die Auswahl (Seitenausschnitte; Kurvenfenster bis 12 s auf EKG-Papier, rekonstruierte im Bild als solche beschriftet), fügt auf Wunsch die Messwerte laut Befund, die Signalanalyse und eigene Kommentare als Text hinzu und legt das Paket über `egress.create_preview` ab (Zweck `ecg.selection`). Die Ausgangsvorschau zeigt genau dieses Paket; „Nur lokal“ wird serverseitig geprüft. Nie im Paket: Namen, Befund- und Rhythmustext, Geräteklassifizierung. Die Antwortprüfung (Theas `grenzen.yaml` + EKG-Wortschatz: Rhythmus-/Krankheitsbezeichnungen, Befundbegriffe, Wertungen wie „normal“, „auffällig“, „zu hoch“) ersetzt jede Bewertung durch einen festen Hinweis.

## Thea, Suche, Zeitleiste, Export

Thea erhält zu einem gewählten EKG Kurven-Metadaten, Zusammenfassungen der Signalanalyse (als berechnete Quelle) und eigene Kommentare – nie Rohsignale. Die Suche findet Kommentartexte, die Zeitleiste nennt die Zahl der Kurven, der Export enthält Untersuchungen, Kurven (mit Abtastwerten) und Kommentare.

## API (Auszug, `/api/v1/ecg`)

| Route | Zweck |
|---|---|
| `GET /{exam_id}/sources`, `GET /{exam_id}/sources/{document_id}/pages/{page_no}/crop` | verknüpfte Befunde, Seitenausschnitt als PNG |
| `GET /{exam_id}/traces`, `GET/PATCH/DELETE /traces/{id}` | Kurven (Metadaten), umbenennen, löschen |
| `GET /traces/{id}/data`, `/analysis`, `/original`, `/plot` | Abtastwerte, Signalanalyse, Original-Ausschnitt, Kurvenfenster als PNG |
| `POST /{exam_id}/traces/digitize`, `POST /{exam_id}/traces/vector` | Übersetzen bzw. Vektorkurven lesen (`save: false` = Vorschau) |
| `POST /{exam_id}/traces/smartwatch`, `POST /import/smartwatch` | Apple-Health-Export zu einem EKG bzw. als neues EKG |
| `GET/POST /{exam_id}/comments`, `PATCH/DELETE /comments/{id}`, `GET /comments/tags` | Kommentare |
| `POST /ai/preview`, `POST /ai/ask` | KI-Auswahl mit Ausgangsvorschau |

## CSV-Austauschformat

Der Kurvenimport akzeptiert UTF-8-CSV-Dateien im expliziten Austauschformat:

```csv
time_ms,I_mV,II_mV
0,0.12,0
2,-0.01,0.3
4,0.03,-0.2
```

Erste Spalte: Zeit in Millisekunden (nicht negativ, streng steigend). Weitere Spalten: Spannung in Millivolt mit Ableitungsnamen `ECG`, `I`, `II`, `III`, `aVR`, `aVL`, `aVF`, `V1` bis `V6` und Suffix `_mV`. Maximal zwölf Ableitungen, 50.000 Zeitpunkte und 8 MiB je Datei. Keine fehlenden oder nicht-endlichen Werte. Das Beispiel enthält rein synthetische Testwerte. Die Datei wird unverändert archiviert und bleibt herunterladbar; ihre Werte stehen zusätzlich als Kurve (`csv`) zur Verfügung.

## Grenzen

- Rekonstruktionen sind Näherungen: perspektivisch verzerrte Fotos (Trapez), stark verblasstes Thermopapier, farbige Kurven auf farbigem Raster, sich überlappende Ableitungen oder Handschrift, die die Kurve kreuzt, verschlechtern das Ergebnis; die technische Qualität und die Warnungen weisen darauf hin.
- Es handelt sich nicht um ein diagnostisches EKG-Gerät. Andere Geräteexporte als Apple Health und Rohformate (z. B. SCP-ECG, DICOM-Waveform, HL7 aECG) werden noch nicht gelesen.
- Testdaten sind ausschließlich synthetisch (`app/modules/ecg/synthetic.py`); die Demo legt einen synthetischen Langzeit-EKG-Ausdruck (Foto) mit rekonstruierter Kurve und einen fiktiven Smartwatch-Export an.
