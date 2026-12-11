# Vitalwerte und Gesundheitsverläufe

## Vitalwerte (`/vitals`)

Die Übersicht bietet 7-, 30-, 90- und 365-Tage-Verläufe mit Mini-Diagrammen, letztem Wert und Periodenmittel. Die Detailseiten zeigen Messanzahl, Messabdeckung im Kalender, beobachtete Minima/Maxima sowie die Veränderung zwischen erfassten Tagen. Zeiträume können historisch gewählt werden. Zoombare Diagramme zeigen tatsächliche Messpunkte bzw. aggregierte Werte; ungemessene Zeitabschnitte bleiben Lücken.

## Gesundheitsverläufe (`/trends`)

Eine personengebundene, rein lesende Übersicht mit gemeinsamem Zeitraum für Blutdruck (systolisch/diastolisch), Puls, Ruhepuls, Temperatur und EKG-Untersuchungen. Messwertarten liegen auf getrennten, zeitlich ausgerichteten Diagrammen. Eine EKG-Raute kennzeichnet den Untersuchungstag, nicht eine erfundene Uhrzeit. Falls dokumentiert, wird die EKG-Herzfrequenz separat in der Pulsansicht dargestellt; sie fließt nicht in die Vitalwerte ein.

Ein ausgewählter Tag zeigt bestätigte Tagesmittel, Min–Max und Messanzahl sowie die an diesem Tag archivierten EKGs. Bei einem EKG werden auch die Vitalwerte bis zu sieben Tage davor und danach gegenübergestellt (nur der ausgewählte Zeitraum; keine Bewertung). Links führen zu den jeweiligen Vitalwerten bzw. zum Original-EKG. Vom EKG-Befund führt `/trends?date=YYYY-MM-DD` direkt zum passenden Zeitraum.

Das [Gesundheitsjournal](journal.md) ergänzt die Diagramme durch eigene Ereignismarken und Zeiträume. In den Gesundheitsverläufen gilt die Kalender-Tagesachse, auf den Vitalwert-Detailseiten lassen sich genaue Zeitpunkte bzw. Zeitspannen markieren. Ereignisse öffnen die persönlichen Beobachtungen und Quellen im Journal.

### Rechenregeln und Quellen

- Vitalwerte werden über `/api/v1/vitals/series` in bestätigter kanonischer Einheit und nach Kalendertag geladen. Periodenmittel aus gerundeten Tagesmitteln werden nach Messanzahl gewichtet; Min–Max basieren auf den gemessenen Einzelwerten. Keine Schätzung für fehlende Tage.
- `/api/v1/ecg/trends` liefert für die autorisierte Person ausschließlich EKG-Datum, Art, Titel und dokumentierte Herzfrequenz/QTc einschließlich Methode; keine Befundtexte, Kommentare oder Rohkurven.
- Thea erhält Zeitraumfakten aus bestätigten Beobachtungen und die referenzierten Untersuchungstage. Wenn ein EKG gewählt ist, erhält sie zusätzlich die dokumentierte EKG-Herzfrequenz und tagesbezogene Vitalwertmittel. Die bestehenden KI- und Ausgangsvorschau-Regeln gelten unverändert.
- Die Darstellung ordnet Werte zeitlich ein. Sie stellt keine Korrelation als Ursache, keine eigenen Grenzwerte, Prognosen oder Diagnosen dar.
