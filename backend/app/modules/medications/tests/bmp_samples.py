"""Synthetic BMP (KBV Anlage 3 v2.8) XML for tests - fictional persons, synthetic PZNs."""

from __future__ import annotations

import base64

from app.modules.medications.demo import synthetic_pzn

PZN_A = synthetic_pzn(101)
PZN_B = synthetic_pzn(102)
PZN_C = synthetic_pzn(103)
INSTANCE = "0A1B2C3D4E5F40718293A4B5C6D7E8F9"


def single_page() -> str:
    return (
        '<?xml version="1.0" encoding="ISO-8859-1"?>'
        f'<MP v="028" U="{INSTANCE}" l="de-DE">'
        '<P g="Jonas" f="Beispiel" b="19810902" s="M" egk="X000000000"/>'
        '<A lanr="999999901" n="Hausarztpraxis Müller-Lüdenscheidt" s="Musterweg 1" z="00000" c="Beispielstadt" '
        'p="0000-0000" t="2026-11-20T09:30:00"/>'
        '<O ai="Pflasterallergie (laut Plan)" w="80"/>'
        "<S>"
        '<M a="Testpril Beispiel" f="TAB" m="1" du="1" i="zum Frühstück" r="Blutdruck"><W w="Testpril" s="5 mg"/></M>'
        f'<M p="{PZN_A}" m="0" v="1" du="1" r="Blutfette"/>'
        f'<M p="{PZN_B}" m="20" v="10" du="p" i="unter die Haut" r="Zucker"/>'
        "</S>"
        '<S c="425">'
        f'<M p="{PZN_C}" wo="1" m="1" du="1" r="Gelenke"/>'
        "</S>"
        '<S c="411">'
        '<M a="Schmerzmittel Beispiel" t="max. 3x täglich" du="1" r="Schmerzen"><W w="Ibuprofen" s="400 mg"/></M>'
        '<X t="Bitte Plan zu jedem Termin mitbringen"/>'
        "</S>"
        "</MP>"
    )


def multi_page(page: int, total: int = 2, instance: str = INSTANCE) -> str:
    bodies = {
        1: '<S c="412"><M a="Erstmittel Beispiel" m="1" du="1" r="Herz"><W w="Erststoff" s="2,5 mg"/></M></S>',
        2: '<S c="412"><M a="Zweitmittel Beispiel" m="0" d="0" v="1" du="1"/></S>'
        '<S c="418"><M a="Magnesium Beispiel" t="abends" dud="Brausetablette"/></S>',
        3: '<S c="411"><M a="Drittmittel Beispiel" t="bei Bedarf" du="6"/></S>',
    }
    return (
        f'<MP v="028" U="{instance}" a="{page}" z="{total}" l="de-DE">'
        '<P g="Mara" f="Beispiel" b="19840514" s="W"/>'
        '<A n="Klinik Beispiel" t="2026-11-02T10:00:00"/>'
        f"{bodies[page]}"
        "</MP>"
    )


def latin1_b64(xml: str) -> str:
    return base64.b64encode(xml.encode("latin-1")).decode("ascii")
