"""Split the text of an ingredient list into ingredients, their parts and the printed percentages."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

_OPEN, _CLOSE = "([{", ")]}"
_PERCENT = re.compile(r"(?<![\d.])(\d{1,3}(?:[.,]\d{1,3})?)\s*%")
_ABOUT = re.compile(r"(?:<|>|min|max|up\s*to|at\s*least|less|more|rda|dv)\W*$", re.I)
# The list ends where another sentence of the pack begins.
_END = re.compile(
    r"\ballerg|\bcontains?\b(?!\s*:?\s*[(\[{])"
    r"|\bmay\s*contain|\bnumbers?\s+(?:in|referred)|\bas\s+per\s+int|\binternational\s+numbering|\bnutri(?:tion|ent)"
    r"|\bstore\s+in|\bproprietary\s+food|\bused\s+as\s+(?:a\s+)?(?:natural\s+)?(?:flavou?ring|seasoning)|\bmanufactured|\bmarketed"
    r"|\bbest\s+before|\bpermitted\s+",
    re.I,
)
_HEADING = re.compile(r"^.{0,60}?\bing?red[il1]ents?\b\s*(?:used)?\s*[:;.\-]*", re.I | re.S)


@dataclass
class Ingredient:
    name: str
    percent: float | None = None
    decimals: int = 0  # how precisely the percentage is printed
    parts: list[Ingredient] = field(default_factory=list)


def _split(text: str) -> list[str]:
    """Split at commas that are outside brackets. A bracket that is never closed ends with the text."""
    pieces, depth, start = [], 0, 0
    for i, char in enumerate(text):
        if char in _OPEN:
            depth += 1
        elif char in _CLOSE:
            depth = max(0, depth - 1)
        elif depth == 0 and (char in ",;" or (char == "." and text[i + 1 : i + 2] in ("", " ", "\n"))):
            if char == "," and text[i - 1 : i].isdigit() and re.match(r"\d+\s*%", text[i + 1 : i + 6]):
                continue  # a decimal comma: "2,5%"
            pieces.append(text[start:i])
            start = i + 1
    return [*pieces, text[start:]]


def _ingredient(text: str) -> Ingredient | None:
    opening = next((i for i, char in enumerate(text) if char in _OPEN), len(text))
    name, rest = text[:opening], text[opening:]
    percent, decimals = None, 0
    parts: list[Ingredient] = []
    match = _PERCENT.search(name)
    outside, inside, depth = name, [""], 0
    for char in rest:
        if char in _OPEN:
            depth += 1
            if depth == 1:
                inside.append("")
                continue
        elif char in _CLOSE:
            depth -= 1
            if depth <= 0:
                depth = 0
                continue
        if depth:
            inside[-1] += char
        else:
            outside += char
    if not match:
        match = _PERCENT.search(outside)
    used = match is not None
    for block in inside:
        only = re.fullmatch(r"\W*(?:min\w*\W*)?(\d{1,3}(?:[.,]\d{1,3})?)\s*%\W*", block)
        if only and not used:
            match, used = _PERCENT.search(block), True
        elif not only and block.strip():
            found = [part for piece in _split(block) if (part := _ingredient(piece))]
            parts.extend(found)
    if match and not _ABOUT.search(match.string[: match.start()]):
        number = match[1].replace(",", ".")
        if 0 < float(number) <= 100:
            percent = float(number)
            decimals = len(number.partition(".")[2])
    name = re.sub(r"\s+", " ", _PERCENT.sub(" ", outside)).strip(" .:*-&'\"#/_|")
    if not re.search(r"[a-z]{2}", name, re.I):
        if not parts:
            return None
        name = ""
    return Ingredient(name, percent, decimals, parts)


def parse_ingredients(text: str) -> list[Ingredient]:
    text = html.unescape(html.unescape(text)).replace("\n", " ").replace("_", "")
    text = _HEADING.sub("", text, count=1)
    depth = 0
    # Only a sentence that starts outside brackets ends the list.
    stops = {match.start() for match in _END.finditer(text) if match.start() > 3}
    for i, char in enumerate(text):
        if i in stops and depth == 0:
            text = text[:i]
            break
        depth = max(0, depth + (char in _OPEN) - (char in _CLOSE))
    return [found for piece in _split(text) if (found := _ingredient(piece))]
