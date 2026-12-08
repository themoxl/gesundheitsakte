# Hausapotheke (pharmacy)

## Haushaltsartikel – Zugriffsregel

Eine Packung ohne Person (`person_id = NULL`) ist ein **Haushaltsartikel** (z. B. Ibuprofen im Badschrank für alle).

| Aktion | Wer darf |
|---|---|
| lesen (Liste, Detail, Suche, Thea auf Familien-/Personenseiten) | jede angemeldete Person – wie die Kernregel für personenlose Einträge bei Notizen, Verknüpfungen und Suche |
| anlegen, ändern, löschen, einer Person zuordnen | Verwalter und Mitglieder mit **Schreibrecht für mindestens eine Person** (`household_write_denied` sonst) |
| einer Person zuordnen / von einer Person lösen | zusätzlich Schreibrecht für die betroffene Person |

Personenpackungen folgen der normalen Personenregel (lesen/schreiben je Freigabe). Umgesetzt in
`app/modules/medcommon/access.py`; der Kern muss dafür nicht geändert werden.

Erinnerungen hängen im Kern immer an einer Person. Ablauf-Erinnerungen für Haushaltsartikel bekommt deshalb nur die
Person, die unter Einstellungen › Hausapotheke gewählt ist (`pharmacy.household_person_id`, global, Verwalter);
ohne Auswahl gibt es keine Haushalts-Erinnerungen (Zähler und Thea-Aussagen gibt es trotzdem).

Zeitleiste und Export pro Person enthalten nur Personenpackungen; der Export aller Personen enthält auch die
Haushaltsartikel.

## Ablaufzustände

`expired` (wirksames Datum vor heute) · `soon` (≤ 3 Monate) · `ok` · `unknown` (ohne Datum). Wirksames Datum =
früheres von aufgedrucktem Verfall (bei Monatsangabe der Monatsletzte) und „nach Anbruch N Tage“. Die App sagt nie,
ob etwas „noch verwendbar“ ist.

## Reichweite

Bestand der verknüpften, nicht abgelaufenen Packungen (Rest bzw. volle Packung) ÷ Tagesmenge des aktuellen Schemas
(gleiche Einheit, z. B. Stück ↔ Tabletten), ab dem Tag der letzten Zählung. „Rezept holen bis“ = Ende minus
Vorlauf (`pharmacy.reorder_lead_days`, Vorgabe 7). Reine Rechnung auf Basis der Eingaben, keine Empfehlung.
