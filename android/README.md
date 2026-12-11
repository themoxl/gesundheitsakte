# Gesundheitsakte – Android-App

Eine schlanke Android-App für die eigene Gesundheitsakte. Sie zeigt die Web-App deines Servers im Vollbild und ergänzt, was ein Browser-Tab nicht kann:

- **Einrichtung:** Serveradresse eingeben; die App prüft über `/api/v1/health`, ob dort eine Gesundheitsakte antwortet. Ohne HTTPS warnt sie vorher.
- **App-Sperre** mit Fingerabdruck, Gesicht oder Displaysperre (beim Start und nach zwei Minuten im Hintergrund). Die Vorschau in „Zuletzt verwendet“ zeigt dann keine Inhalte.
- **Hochladen** von Fotos, Kamerabildern und PDFs aus den Upload-Feldern der Web-App; Kamera auch für den Barcode-Scan.
- **Herunterladen** in den Download-Ordner, mit der Anmeldung der App.
- **Ohne Verbindung** eine Hinweisseite mit „Erneut versuchen“ und „Serveradresse ändern“. Lange auf das App-Symbol drücken führt ebenfalls zur Serveradresse.

Die App speichert keine Gesundheitsdaten. Sie merkt sich nur die Serveradresse, die Einstellung der App-Sperre und die Anmeldung (Cookie). Es gibt kein Backup der App-Daten und keine Übertragung auf andere Geräte. Andere Websites öffnen im Browser, nicht in der App.

Voraussetzung: Android 10 oder neuer. Für die PDF-Ansicht sollte „Android System WebView“ aktuell sein (Play Store).

## Bauen

Voraussetzungen: JDK 17, Android SDK mit Plattform 36.

```powershell
powershell -ExecutionPolicy Bypass -File android\scripts\build-apk.ps1
```

Das Skript legt die signierte APK unter `android/dist/gesundheitsakte-<version>.apk` ab.

**Signaturschlüssel:** `android/release.keystore` und `android/keystore.properties` stehen nicht im Repository. Beide außerhalb sichern. Ohne denselben Schlüssel lässt sich eine installierte App nicht aktualisieren. Beim allerersten Bau erzeugt `build-apk.ps1 -NeuerSchluessel` einen Schlüssel.

Zum Entwickeln: `cd android && ./gradlew assembleDebug` baut eine unsignierte Debug-APK (`app/build/outputs/apk/debug/`). In Debug-Builds ist die WebView über `chrome://inspect` untersuchbar.

## Installieren

APK aufs Handy kopieren, öffnen und die Installation aus dieser Quelle erlauben. Beim ersten Start die Adresse des Servers eingeben, zum Beispiel `https://akte.example.org`. Unterwegs braucht das Handy dafür meist eine VPN-Verbindung ins Heimnetz, etwa Tailscale.

Eine neue Version wird über die alte installiert. Anmeldung und Einstellungen bleiben erhalten, solange derselbe Schlüssel verwendet wird. Vor jeder neuen APK `versionCode` und `versionName` in `app/build.gradle.kts` erhöhen.
