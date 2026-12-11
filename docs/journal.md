# Gesundheitsjournal

Das personengebundene Modul `/journal` speichert dokumentierte Zeitpunkte und geschlossene Zeitspannen. Kategorien: Sport, Schlaf, Stress, Kaffee, Mahlzeit, Medikament (Dokumentation, keine Dosierungsfunktion), Krankheit, Beobachtung und Sonstiges. Ein Ereignis hat einen Titel, eine optionale Beschreibung, Schlagwörter und die Quelle. Über die Notiz- und Dokumentenfunktionen lassen sich weitere Informationen und Originalbefunde verknüpfen.

## Bedienung

- **Vitalwerte:** Ereignisse sind als Markierungen bzw. Zeitflächen im Diagramm sichtbar; eine Liste öffnet den Eintrag. Einzelmessungen können weiterhin kommentiert werden. Im Markiermodus lassen sich zwei tatsächliche Messpunkte wählen oder genaue Anfangs-/Endzeiten eingeben.
- **Gesundheitsverläufe:** eigene Ereignisspur, gemeinsame Tagesachse, Tagesdetails und Markierung eines oder mehrerer Kalendertage. Das Journal öffnet die gewählte Tageszeitspanne zur Prüfung und Bearbeitung.
- **Herz & EKG:** Ereignisse am Untersuchungstag und Verknüpfung zum Journal. Die tatsächliche Uhrzeit eines EKGs wird nicht aus einem Datum abgeleitet.
- **Journal:** Ereignis auswählen, Details betrachten, Zeiten und Kategorie bei manuellen Einträgen bearbeiten, Beschreibung und Tags ergänzen, Notizen und Dokumente verknüpfen. Eine Löschung verändert weder Vitalwerte noch die Originaldateien der Dokumentenakte.

## Import von Aktivitäten und Schlaf

Der Import lädt lokale Dateien für die ausgewählte Person. Er zeigt vor der Übernahme eine Vorschau (bis zu 100 Einträge) und Anzahlen neuer, doppelter, ungültiger und nicht unterstützter Datensätze.

| Quelle | Unterstützt |
|---|---|
| Apple Health `export.xml` oder Export-ZIP | `Workout` und `SleepAnalysis` mit aufgezeichnetem Beginn/Ende. Schlafsegmente werden als solche erhalten, auch wenn sie sich überschneiden; Wach-/Im-Bett-Angaben sind nicht automatisch Schlafzeit. |
| Health Connect JSON | Explizite ExerciseSession- und SleepSession-Datensätze der Android-Export-/Begleit-App. |

Die Herkunft und relevante Original-Metadaten bleiben erhalten. Ein wiederholter Import derselben Quelle erkennt bekannte Einträge; bei ihnen werden persönliche Notizen nicht überschrieben. Importierte Anfangs-/Endzeiten und Kategorie sind schreibgeschützt. Unbekannte oder nicht unterstützte Datensätze (z. B. einzelne Pulswerte, Schritte oder Kalorien) werden nicht als Ereignisse erfunden; Vitalwerte werden separat über **Vitalwerte → Import** erfasst. Direkte Google-, Fitbit- oder andere Cloud-Kontoanbindungen sind nicht Teil dieses Imports. Der Import ist lokal, ohne Cloud-Übertragung.

## Messwertkontext und Thea

Für ein Ereignis mit Anfang und Ende bildet die Akte drei exakt bezeichnete Zeitfenster: unmittelbar davor (gleiche Dauer), währenddessen und danach (gleiche Dauer, bis höchstens zum aktuellen Zeitpunkt). Zeitgrenzen sind halboffen `[Beginn, Ende)`, sodass ein Messpunkt am Ende nur zum nächsten Fenster gehört. Nur bestätigte Vitalwerte mit tatsächlicher Zeitangabe und kanonischer Einheit werden aggregiert. Angezeigt werden Mittelwert, gemessenes Minimum/Maximum und Stichprobenanzahl; fehlende Werte bleiben leer. Ein einzelner Ereigniszeitpunkt erhält keine erfundene Dauer.

Thea sieht dokumentierte Ereignisse, ihre Beschreibung und Notizen im ausgewählten Zeitraum der Vitalwerte, Gesundheitsverläufe und EKG-Ansicht. Relevante ausgewählte Ereignisse erhalten Vorrang. Zusätzlich kennt sie Notizen am ausgewählten Messwert und dessen tatsächlich hinterlegte Werte. Die gewöhnlichen Regeln für Personenzugriff, „Nur lokal“ und die Ausgangsvorschau gelten unverändert.

Die Darstellung macht zeitliches Zusammentreffen sichtbar; sie beweist keine Ursache. Es gibt keine automatische Sport- oder Schlaf-Erkennung allein aus Puls, Bewertung der Fitness, Diagnosen oder medizinische Belastungs-/Pausenempfehlungen.

## Technik

`journal_event` ist eine personengebundene Tabelle mit unveränderlichen Importreferenzen; die Alembic-Migration `75f0c4ad35f3` legt sie beim nächsten Start an. Über die Modulverträge sind Ereignisse außerdem in Zeitleiste, Suche, Export, Notizen und Thea eingebunden. Die Demo enthält ausschließlich fiktive Ereignisse.
