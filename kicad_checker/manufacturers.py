"""One way to compare manufacturer names, used by the DigiKey check, sourcing, inventory and parts lists.

Before this, digikey.py and sourcing/providers.py each had a table and they disagreed (for example
"Vishay Dale" = "Vishay" in sourcing but not in digikey-check). `manufacturer_key` gives the
comparison key: accents folded, punctuation dropped, legal and descriptive words removed from the end
("Murata Electronics North America" -> "murata"), then reviewed brand aliases ("TI" -> "texas
instruments", "Vishay Dale" -> "vishay"). Only the end of the name is trimmed, and the exact MPN must
still match wherever this is used, so two different companies are not merged by accident.

`manufacturer_aliases.json` is separate: it decides which *display name* fill-manufacturer writes.
"""

from __future__ import annotations

import re
import unicodedata

SUFFIXES = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "llc", "lp", "plc",
            "gmbh", "ag", "sa", "nv", "bv", "srl", "spa", "kk", "oy", "ab", "technologies", "technology",
            "electronics", "electronic", "semiconductor", "semiconductors", "components", "devices",
            "international", "group", "holdings", "industries", "usa", "america", "north", "europe", "the",
            "elektronik", "products"}
# Key after suffix removal -> canonical key. Reviewed by hand: add a line, never a pattern.
ALIASES = {
    "ti": "texas instruments", "texas instruments": "texas instruments",
    "st": "stmicroelectronics", "stm": "stmicroelectronics", "stmicro": "stmicroelectronics",
    "adi": "analog", "analog": "analog", "linear": "analog", "ltc": "analog", "linear technology": "analog",
    "maxim": "analog", "maxim integrated": "analog", "analog devices maxim integrated": "analog",
    "analog devices inc maxim integrated": "analog",
    "on": "onsemi", "on semiconductor": "onsemi", "on semi": "onsemi", "fairchild": "onsemi",
    "atmel": "microchip", "microsemi": "microchip",
    "international rectifier": "infineon", "ir": "infineon", "cypress": "infineon",
    "intersil": "renesas", "idt": "renesas",
    "avx": "kyocera avx", "kyocera": "kyocera avx",
    "wurth": "wurth", "wuerth": "wurth", "we": "wurth",
    "panasonic": "panasonic", "panasonic industry": "panasonic",
    "samsung": "samsung", "samsung electro mechanics": "samsung", "samsung electromechanics": "samsung",
    "semco": "samsung", "sem": "samsung",
    "vishay dale": "vishay", "vishay beyschlag": "vishay", "vishay siliconix": "vishay", "vishay sfernice": "vishay",
    "vishay bccomponents": "vishay", "vishay bc": "vishay", "vishay draloric": "vishay",
    "yageo group": "yageo", "koa speer": "koa", "nexperia usa": "nexperia",
    "te connectivity passive product": "te connectivity", "te": "te connectivity",
    "micro commercial": "mcc", "global connector": "gct",
    "molex connector": "molex",
}


def fold(text) -> str:
    """Lower case, accents removed (Würth -> wurth), everything but letters and digits as spaces."""
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def manufacturer_key(name) -> str:
    words = fold(name).split()
    while len(words) > 1 and words[-1] in SUFFIXES:
        words.pop()
    key = " ".join(words)
    return ALIASES.get(key, key)


def same_manufacturer(a, b) -> bool:
    return bool(a) and bool(b) and manufacturer_key(a) == manufacturer_key(b)
