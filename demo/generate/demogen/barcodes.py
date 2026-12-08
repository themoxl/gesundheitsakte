"""Barcode payloads (PZN, PPN, IFA securPharm, Code 39) and renderers (DataMatrix, Code 39).

* PZN8: 7 digits + check digit = (sum of digit_i * i, i = 1..7) mod 11; a remainder of 10 is not allowed.
* PPN (IFA): ``11`` + PZN8 + two check digits = (sum of ASCII(char_i) * (i + 1), i = 1..n) mod 97.
* IFA DataMatrix (ISO/IEC 15434 format 06, ASC MH10 data identifiers)::

      [)><RS>06<GS>9N<PPN><GS>1T<batch><GS>D<YYMMDD><GS>S<serial><RS><EOT>

* Code 39 for OTC packs: ``-`` + PZN8, no Code 39 check character.

DataMatrix symbols are built with ``ppf-datamatrix`` (pure Python, ECC 200). Its ASCII codec does not
support characters above 127, so a Latin-1 capable ASCII encodation (Upper Shift, codeword 235) is
registered here - the Bundeseinheitlicher Medikationsplan is ISO-8859-1.
"""

from __future__ import annotations

import codecs
from collections.abc import Sequence
from datetime import date
from typing import Any

RS = "\x1e"
GS = "\x1d"
EOT = "\x04"
IFA_HEADER = f"[)>{RS}06{GS}"
IFA_TRAILER = f"{RS}{EOT}"

# --- PZN / PPN -------------------------------------------------------------------------------------


def pzn_check_digit(first7: str) -> int | None:
    """Check digit for a PZN8 (``None`` if the remainder is 10 - such numbers are never issued)."""
    if len(first7) != 7 or not first7.isdigit():
        raise ValueError("PZN base must be 7 digits")
    remainder = sum(int(d) * w for d, w in zip(first7, range(1, 8), strict=True)) % 11
    return None if remainder == 10 else remainder


def make_pzn(first7: str) -> str:
    check = pzn_check_digit(first7)
    if check is None:
        raise ValueError(f"{first7} has no valid PZN check digit")
    return f"{first7}{check}"


def is_valid_pzn(pzn: str) -> bool:
    if len(pzn) != 8 or not pzn.isdigit():
        return False
    check = pzn_check_digit(pzn[:7])
    return check is not None and check == int(pzn[7])


def ppn_check_digits(body: str) -> str:
    """Two-digit check of a PPN body (``11`` + PZN8), IFA specification."""
    total = sum(ord(ch) * weight for ch, weight in zip(body, range(2, len(body) + 2), strict=True))
    return f"{total % 97:02d}"


def make_ppn(pzn: str) -> str:
    if not is_valid_pzn(pzn):
        raise ValueError("invalid PZN")
    body = f"11{pzn}"
    return body + ppn_check_digits(body)


def is_valid_ppn(ppn: str) -> bool:
    return len(ppn) == 12 and ppn.startswith("11") and ppn_check_digits(ppn[:10]) == ppn[10:]


# --- IFA securPharm payload ----------------------------------------------------------------------------


def ifa_payload(pzn: str, batch: str, expiry: date, serial: str) -> str:
    """IFA format 06 string with PPN, batch (1T), expiry (D, YYMMDD) and serial number (S)."""
    fields = [f"9N{make_ppn(pzn)}", f"1T{batch}", f"D{expiry:%y%m%d}", f"S{serial}"]
    return IFA_HEADER + GS.join(fields) + IFA_TRAILER


def parse_ifa_payload(text: str) -> dict[str, str]:
    """Split an IFA format 06 string into data identifiers (``{"9N": ..., "1T": ..., "D": ..., "S": ...}``)."""
    if not (text.startswith(IFA_HEADER) and text.endswith(IFA_TRAILER)):
        raise ValueError("not an IFA format 06 payload")
    body = text[len(IFA_HEADER) : -len(IFA_TRAILER)]
    result: dict[str, str] = {}
    for part in body.split(GS):
        for identifier in ("9N", "1T", "D", "S"):
            if part.startswith(identifier):
                result[identifier] = part[len(identifier) :]
                break
        else:
            raise ValueError("unknown data identifier")
    return result


# --- Code 39 -------------------------------------------------------------------------------------------
# Patterns are derived from the classic structure: 4 groups of 10 characters share the position of the
# wide space, and inside a group the 5 bars follow the same 2-of-5 pattern. n = narrow, w = wide;
# elements alternate bar, space, bar ... (9 elements, 3 wide).
_BAR_PATTERNS = ("10001", "01001", "11000", "00101", "10100", "01100", "00011", "10010", "01010", "00110")
_GROUPS = (("1234567890", 1), ("ABCDEFGHIJ", 2), ("KLMNOPQRST", 3), ("UVWXYZ-. *", 0))


def _code39_table() -> dict[str, str]:
    table: dict[str, str] = {}
    for chars, wide_space in _GROUPS:
        for ch, bars in zip(chars, _BAR_PATTERNS, strict=True):
            elements = []
            for i in range(5):
                elements.append("w" if bars[i] == "1" else "n")
                if i < 4:
                    elements.append("w" if i == wide_space else "n")
            table[ch] = "".join(elements)
    # $ / + % : three wide spaces, all bars narrow
    for ch, spaces in (("$", "1110"), ("/", "1101"), ("+", "1011"), ("%", "0111")):
        elements = []
        for i in range(5):
            elements.append("n")
            if i < 4:
                elements.append("w" if spaces[i] == "1" else "n")
        table[ch] = "".join(elements)
    return table


CODE39 = _code39_table()


def code39_pzn_text(pzn: str) -> str:
    if not is_valid_pzn(pzn):
        raise ValueError("invalid PZN")
    return f"-{pzn}"


def code39_modules(text: str, narrow: int = 3, wide: int = 8) -> list[int]:
    """Bar/space widths in pixels for ``*text*`` (start/stop added), with one narrow gap between characters."""
    widths: list[int] = []
    for index, ch in enumerate(f"*{text}*"):
        pattern = CODE39[ch]
        widths.extend(wide if e == "w" else narrow for e in pattern)
        if index < len(text) + 1:
            widths.append(narrow)  # inter-character gap (a space)
    return widths


def render_code39(text: str, *, narrow: int = 3, wide: int = 8, height: int = 90, quiet: int = 30) -> Any:
    """PIL ``L`` image of a Code 39 symbol (black bars on white), no human-readable line."""
    from PIL import Image, ImageDraw

    widths = code39_modules(text, narrow, wide)
    total = sum(widths) + 2 * quiet
    image = Image.new("L", (total, height), 255)
    draw = ImageDraw.Draw(image)
    x = quiet
    for i, width in enumerate(widths):
        if i % 2 == 0:  # bars sit at even positions; inter-character gaps (every 10th element) are odd
            draw.rectangle((x, 0, x + width - 1, height - 1), fill=0)
        x += width
    return image


def decode_code39_row(row: Sequence[int], threshold: int = 128) -> str:
    """Decode one scan line (grey values) of a Code 39 symbol. Used by tests; raises ``ValueError``."""
    runs: list[tuple[bool, int]] = []
    for value in row:
        dark = value < threshold
        if runs and runs[-1][0] == dark:
            runs[-1] = (dark, runs[-1][1] + 1)
        else:
            runs.append((dark, 1))
    while runs and not runs[0][0]:
        runs.pop(0)
    while runs and not runs[-1][0]:
        runs.pop()
    widths = [w for _, w in runs]
    if len(widths) < 9:
        raise ValueError("no barcode found")
    limit = (min(widths) + max(widths)) / 2
    reverse = {pattern: ch for ch, pattern in CODE39.items()}
    chars: list[str] = []
    for start in range(0, len(widths), 10):
        chunk = widths[start : start + 9]
        if len(chunk) < 9:
            raise ValueError("truncated symbol")
        pattern = "".join("w" if w > limit else "n" for w in chunk)
        if pattern not in reverse:
            raise ValueError("unknown Code 39 pattern")
        chars.append(reverse[pattern])
    text = "".join(chars)
    if not (text.startswith("*") and text.endswith("*")):
        raise ValueError("missing start/stop character")
    return text[1:-1]


# --- DataMatrix ---------------------------------------------------------------------------------------
_DIGITS = "0123456789"


def encode_ascii_latin1(message: str, errors: str = "strict") -> tuple[bytes, int]:
    """Data Matrix ASCII encodation incl. Upper Shift for ISO-8859-1 characters 128..255."""
    out: list[int] = []
    i = 0
    while i < len(message):
        ch = message[i]
        if ch in _DIGITS and i + 1 < len(message) and message[i + 1] in _DIGITS:
            out.append(130 + int(message[i : i + 2]))
            i += 2
            continue
        code = ord(ch)
        if code < 128:
            out.append(code + 1)
        elif code < 256:
            out.extend((235, code - 128 + 1))
        else:
            raise ValueError("character outside ISO-8859-1")
        i += 1
    return bytes(out), len(message)


def decode_ascii_latin1(data: bytes, errors: str = "strict") -> tuple[str, int]:
    chars: list[str] = []
    shift = False
    for codeword in data:
        if shift:
            chars.append(chr(codeword - 1 + 128))
            shift = False
        elif codeword == 235:
            shift = True
        elif 130 <= codeword < 230:
            chars.append(f"{codeword - 130:02d}")
        elif codeword == 129:  # pad
            break
        else:
            chars.append(chr(codeword - 1))
    return "".join(chars), len(data)


def _search_codec(name: str) -> codecs.CodecInfo | None:
    if name != "datamatrix.latin1":
        return None
    return codecs.CodecInfo(encode_ascii_latin1, decode_ascii_latin1, name="datamatrix.latin1")  # type: ignore[arg-type]


codecs.register(_search_codec)


def datamatrix_matrix(message: str) -> list[list[int]]:
    """Square ECC 200 symbol as rows of 0/1 (without quiet zone)."""
    from ppf.datamatrix import DataMatrix

    symbol = DataMatrix(message)
    symbol.codecs = ["datamatrix.latin1"]  # Latin-1 capable ASCII encodation only
    return symbol.matrix


def render_datamatrix(message: str, module: int = 8, quiet: int = 2) -> Any:
    """PIL ``L`` image: ``module`` pixels per module, ``quiet`` modules of white border."""
    from PIL import Image

    matrix = datamatrix_matrix(message)
    rows, cols = len(matrix), len(matrix[0])
    small = Image.new("L", (cols + 2 * quiet, rows + 2 * quiet), 255)
    pixels = small.load()
    assert pixels is not None
    for y, row in enumerate(matrix):
        for x, bit in enumerate(row):
            if bit:
                pixels[x + quiet, y + quiet] = 0
    return small.resize((small.width * module, small.height * module), resample=0)


def draw_datamatrix_pdf(pdf: Any, message: str, x: float, y: float, size: float) -> tuple[int, int]:
    """Draw the symbol as vector squares on a reportlab canvas (lower-left corner at x, y)."""
    matrix = datamatrix_matrix(message)
    rows, cols = len(matrix), len(matrix[0])
    cell = size / max(rows, cols)
    pdf.saveState()
    pdf.setFillGray(1)
    pdf.rect(x - 2 * cell, y - 2 * cell, cols * cell + 4 * cell, rows * cell + 4 * cell, stroke=0, fill=1)
    pdf.setFillGray(0)
    for r, row in enumerate(matrix):
        top = y + (rows - 1 - r) * cell
        c = 0
        while c < cols:
            if row[c]:
                start = c
                while c < cols and row[c]:
                    c += 1
                pdf.rect(x + start * cell, top, (c - start) * cell, cell, stroke=0, fill=1)
            else:
                c += 1
    pdf.restoreState()
    return rows, cols
