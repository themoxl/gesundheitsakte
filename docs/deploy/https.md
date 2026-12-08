# HTTPS im Heimnetz

## Warum HTTPS?

Browser geben die Kamera (`getUserMedia`) nur in einem sicheren Kontext frei: über HTTPS oder auf `localhost`. Ohne HTTPS funktionieren am Handy deshalb nicht:

- Packungs- und Medikationsplan-Scan (Barcode, DataMatrix)
- Dokumentfotos direkt aus der App
- Installation als App auf dem Startbildschirm (PWA) und später Web-Push

Auf dem Rechner, auf dem der Server läuft, genügt `http://127.0.0.1:8000`. Für alle anderen Geräte braucht es eine der folgenden Varianten.

> **Nie direkt ins Internet.** Die App ist für das Heimnetz gebaut. Keine Portfreigabe im Router, kein `tailscale funnel`. Für den Zugriff von unterwegs ein VPN nutzen (Tailscale, WireGuard).

## Überblick

| Variante | Zertifikat | CA auf Geräten installieren? | Aufwand |
|---|---|---|---|
| [A. Tailscale serve](#a-tailscale-serve) | echtes Zertifikat für `*.ts.net` | nein | gering |
| [B. Caddy mit `tls internal`](#b-caddy-mit-tls-internal) | eigene Caddy-CA | ja, auf jedem Gerät | mittel |
| [C. mkcert](#c-mkcert) | eigene mkcert-CA | ja, auf jedem Gerät | mittel |
| [D. Eigene Domain mit Let's Encrypt (DNS-01)](#d-eigene-domain-mit-lets-encrypt-dns-01) | echtes Zertifikat | nein | mittel, braucht eine Domain |

## Einstellungen der App (gelten für alle Varianten)

| Variable | Wert | Warum |
|---|---|---|
| `GA_ALLOWED_HOSTS` | `<hostname>` | Die App antwortet nur auf bekannte Hostnamen (Schutz gegen DNS-Rebinding). |
| `GA_ALLOWED_ORIGINS` | `https://<hostname>` | Nötig, wenn der Proxy den `Host`-Header umschreibt. Sonst lehnt die App Speichern, Hochladen usw. mit `origin_mismatch` ab. Schadet nicht, wenn er ihn nicht umschreibt. |
| `GA_SECURE_COOKIES` | `true` | Das Sitzungs-Cookie bekommt das `Secure`-Flag und wird nur über HTTPS gesendet. Anmelden dann nur noch über die HTTPS-Adresse. `auto`: `Secure` nur für Anfragen, die per HTTPS kamen (direkt oder laut `X-Forwarded-Proto: https` vom Proxy); über HTTP ein eigenes Cookie `ga_session_http` – für eine HTTPS-Adresse plus eine reine HTTP-Adresse zu Hause ([Home Assistant](../home-assistant.md#10-die-ganze-akte-in-der-ha-seitenleiste)). |
| `GA_FRAME_ANCESTORS` | leer, oder z. B. `https://<hostname>:8443` | Optional. Nur diese Adressen dürfen die Akte in einem Rahmen einbetten, etwa als Seitenleisten-Eintrag in Home Assistant ([Anleitung](../home-assistant.md#10-die-ganze-akte-in-der-ha-seitenleiste)). Leer heißt: niemand (Schutz gegen Clickjacking). Nur reine Adressen `https://host:port`, mehrere mit Komma. |

- **Proxy auf demselben Rechner:** Die App bleibt an `127.0.0.1` gebunden (Vorgabe). Nur der Proxy ist im Netz erreichbar.
- **Proxy auf einem anderen Gerät** (z. B. NAS): App mit `GA_HOST=0.0.0.0` starten und Port 8000 in der Firewall nur für die IP des Proxys öffnen.
- Native Installation: Variablen im Startskript setzen (siehe [windows.md](windows.md#startskript)). Docker: in `.env` (siehe [docker.md](docker.md#konfiguration-env)).

Beispiel (PowerShell, native Installation):

```powershell
$env:GA_ALLOWED_HOSTS   = "akte.home.arpa"
$env:GA_ALLOWED_ORIGINS = "https://akte.home.arpa"
$env:GA_SECURE_COOKIES  = "true"
py -3.12 -m uv run app serve
```

## A. Tailscale serve

Am einfachsten: Tailscale stellt ein echtes Zertifikat für den Gerätenamen im eigenen Tailnet aus. Auf den Geräten muss keine CA installiert werden. Erreichbar ist die App nur für Geräte im eigenen Tailnet, auch von unterwegs.

1. Tailscale auf dem Server und auf allen Geräten installieren und im selben Tailnet anmelden.
2. In der Tailscale-Verwaltung unter DNS „MagicDNS“ und „HTTPS Certificates“ aktivieren.
3. Auf dem Server:

   ```bash
   tailscale serve --bg 8000
   ```

   Die App ist dann unter `https://<gerät>.<tailnet>.ts.net` erreichbar. `tailscale serve status` zeigt die Adresse, `tailscale serve reset` beendet die Freigabe.

4. App-Einstellungen:

   ```dotenv
   GA_ALLOWED_HOSTS=<gerät>.<tailnet>.ts.net
   GA_ALLOWED_ORIGINS=https://<gerät>.<tailnet>.ts.net
   GA_SECURE_COOKIES=true
   ```

Hinweis: Für jedes Zertifikat landet der Gerätename in den öffentlichen Certificate-Transparency-Logs. Den Gerätenamen deshalb neutral wählen (z. B. nicht den eigenen Namen).

`tailscale funnel` macht einen Dienst öffentlich im Internet erreichbar und ist für die Gesundheitsakte **tabu**.

## B. Caddy mit `tls internal`

Caddy betreibt eine eigene kleine Zertifizierungsstelle (CA) und stellt damit Zertifikate für Namen im Heimnetz aus.

1. **Namen auflösen:** `akte.home.arpa` muss im Heimnetz auf die IP des Servers zeigen (z. B. `192.168.1.20`). Am besten als lokaler DNS-Eintrag im Router oder in Pi-hole/AdGuard Home; die Hosts-Datei reicht nur für Rechner, nicht für Handys. `home.arpa` ist für Heimnetze reserviert (RFC 8375).
2. **Caddyfile:**

   ```caddyfile
   akte.home.arpa {
       tls internal
       reverse_proxy 127.0.0.1:8000
   }
   ```

   Caddy starten (`caddy run` im Ordner des Caddyfiles oder als Dienst). In der Firewall Port 443 für das private Netz öffnen.

3. **Root-CA verteilen:** Caddy legt das Root-Zertifikat `root.crt` in seinem Datenordner unter `pki/authorities/local/` ab, z. B.:
   - Linux: `~/.local/share/caddy/pki/authorities/local/root.crt` (als Dienst: im Home des Caddy-Benutzers)
   - Windows: `%AppData%\Caddy\pki\authorities\local\root.crt`
   - Caddy im Container: `/data/caddy/pki/authorities/local/root.crt`

   Nur `root.crt` weitergeben, **nie** `root.key`. Auf dem Server selbst installiert `caddy trust` die CA.

4. **App-Einstellungen:** `GA_ALLOWED_HOSTS=akte.home.arpa`, `GA_ALLOWED_ORIGINS=https://akte.home.arpa`, `GA_SECURE_COOKIES=true`.

### Root-CA auf den Geräten installieren

- **iPhone/iPad:** `root.crt` per AirDrop, Mail oder Download in Safari übertragen. In Einstellungen erscheint „Profil geladen“; das Profil installieren (Einstellungen › Allgemein › VPN und Geräteverwaltung). **Danach zusätzlich** unter Einstellungen › Allgemein › Info › Zertifikatsvertrauenseinstellungen das volle Vertrauen für das Zertifikat einschalten. Ohne diesen zweiten Schritt vertraut Safari dem Zertifikat nicht.
- **Android:** Einstellungen › Sicherheit (je nach Hersteller „Verschlüsselung und Anmeldedaten“) › Zertifikat installieren › CA-Zertifikat. Chrome vertraut solchen Nutzer-Zertifikaten; andere Browser unter Umständen nicht.
- **Windows:** Doppelklick auf `root.crt` › Zertifikat installieren › Speicher „Vertrauenswürdige Stammzertifizierungsstellen“. Oder: `Import-Certificate -FilePath root.crt -CertStoreLocation Cert:\CurrentUser\Root`.
- **macOS:** `root.crt` in der Schlüsselbundverwaltung importieren und auf „Immer vertrauen“ stellen.
- **Firefox** (Desktop) nutzt je nach Einstellung einen eigenen Zertifikatsspeicher: Einstellungen › Datenschutz & Sicherheit › Zertifikate.

## C. mkcert

mkcert erzeugt eine lokale CA und Zertifikate dafür. Das Zertifikat wird dann in Caddy (oder einem anderen Proxy) eingebunden.

1. CA anlegen und auf dem eigenen Rechner installieren:

   ```bash
   mkcert -install
   ```

2. Zertifikat für Hostname und IP erzeugen:

   ```bash
   mkcert -cert-file cert.pem -key-file key.pem akte.home.arpa 192.168.1.20
   ```

   (Ohne `-cert-file`/`-key-file` heißen die Dateien `akte.home.arpa+1.pem` und `akte.home.arpa+1-key.pem`.)

3. In Caddy einbinden:

   ```caddyfile
   akte.home.arpa, 192.168.1.20 {
       tls cert.pem key.pem
       reverse_proxy 127.0.0.1:8000
   }
   ```

4. **Root-CA verteilen:** `mkcert -CAROOT` zeigt den Ordner mit `rootCA.pem`. Diese Datei wie in Variante B auf allen Geräten installieren (für iOS ggf. in `rootCA.crt` umbenennen). `rootCA-key.pem` **nie** weitergeben.
5. **App-Einstellungen:** `GA_ALLOWED_HOSTS=akte.home.arpa,192.168.1.20`, `GA_ALLOWED_ORIGINS=https://akte.home.arpa,https://192.168.1.20`, `GA_SECURE_COOKIES=true`.

mkcert-Zertifikate gelten gut zwei Jahre. Rechtzeitig neu erzeugen.

## D. Eigene Domain mit Let's Encrypt (DNS-01)

Wer eine eigene Domain hat, bekommt über die DNS-01-Challenge ein echtes Zertifikat, ohne dass der Server aus dem Internet erreichbar sein muss. Auf den Geräten ist keine CA-Installation nötig.

1. Einen Namen wie `akte.example.org` im Heimnetz auf die Server-IP auflösen lassen (lokaler DNS-Eintrag, oder ein öffentlicher A-Eintrag auf die private IP).
2. Caddy mit dem DNS-Modul des eigenen DNS-Anbieters verwenden (Caddy-Build mit z. B. `caddy-dns/cloudflare`). Caddyfile:

   ```caddyfile
   akte.example.org {
       tls {
           dns <anbieter> {env.DNS_API_TOKEN}
       }
       reverse_proxy 127.0.0.1:8000
   }
   ```

   Den API-Token des DNS-Anbieters auf die nötigsten Rechte beschränken (nur DNS-Einträge dieser Zone).

3. **App-Einstellungen:** `GA_ALLOWED_HOSTS=akte.example.org`, `GA_ALLOWED_ORIGINS=https://akte.example.org`, `GA_SECURE_COOKIES=true`.

Hinweise:
- Auch hier landen die Namen in den Certificate-Transparency-Logs. Ein Wildcard-Zertifikat (`*.example.org`, über DNS-01 möglich) verrät den einzelnen Hostnamen nicht.
- Manche Router verwerfen öffentliche DNS-Antworten mit privaten IP-Adressen (DNS-Rebind-Schutz). Dann die Domain im Router als Ausnahme eintragen oder lokal auflösen.

## Prüfen

1. `https://<hostname>` am Handy öffnen: Das Schloss-Symbol erscheint ohne Warnung.
2. Anmelden, eine Kleinigkeit speichern (prüft `GA_ALLOWED_ORIGINS`).
3. Einen Scan öffnen: Der Browser fragt nach der Kamera.

Typische Fehler:

| Meldung | Abhilfe |
|---|---|
| `host_not_allowed` | Hostname in `GA_ALLOWED_HOSTS` eintragen. |
| `origin_mismatch` | `GA_ALLOWED_ORIGINS=https://<hostname>` setzen. |
| Zertifikatswarnung | Root-CA auf dem Gerät fehlt oder (iOS) volles Vertrauen nicht eingeschaltet. |
| Anmeldung geht, Sitzung bleibt aber nicht bestehen | Zugriff über `http://` bei `GA_SECURE_COOKIES=true`; die HTTPS-Adresse verwenden. |
