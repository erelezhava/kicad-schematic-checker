"""DigiKey lookup by exact MPN, cached, and checks against the saved schematic.

Two steps, kept apart so reviews are offline and reproducible:

* fetch: query DigiKey Product Information v4 keyword search for every MPN in a
  circuit and store the exact matches in a cache folder (needs credentials).
* audit: compare cached DigiKey data with the schematic (no network).

Statuses follow the rest of the checker: a deterministic contradiction between
DigiKey data and a declared field is `fail`; not found, ambiguous, lifecycle
warnings, manufacturer naming differences and unreadable values are
`needs_review`; parts without an MPN are `not_checked` (identification already
reports them); DNP and exempt parts are `not_applicable`.
DigiKey is catalog data from a distributor, not manufacturer-authored evidence.
"""

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import credentials
from .paths import CACHE_ROOT
from .core import component_exemption, identity_candidates
from .description import (DIMENSION, RATING_FIELDS, component_class, field_by_keys,
                          footprint_size, normalize_description, percent_values, power_values, same_power,
                          size_codes, DESCRIPTION_KEYS)
from .units import dielectric, dielectric_in_text, format_quantity, schematic_quantity

API = "https://api.digikey.com"
LOCALE = {"X-DIGIKEY-Locale-Site": "US", "X-DIGIKEY-Locale-Language": "en", "X-DIGIKEY-Locale-Currency": "USD"}
CACHE_SCHEMA = 1
DEFAULT_CACHE = CACHE_ROOT / "digikey"
MAX_AGE_DAYS = 30        # digikey-fetch asks again for answers older than this (lifecycle changes)
RATE_LIMIT_WAIT = 90     # longest pause (s) honoured after HTTP 429; a longer Retry-After stops the fetch
ACTIVE = {"active"}


# --- credentials and HTTP ---------------------------------------------------------

def load_credentials(files=None):
    """Your own DigiKey keys from the environment, .env, or ~/.config/kicad_checker/credentials.env."""
    return tuple(credentials.require(("DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET"), "DigiKey", files))


class DigiKeyClient:
    """Minimal Product Information v4 client: OAuth2 client credentials + keyword search."""

    def __init__(self, client_id, secret, api=API, min_interval=0.6, opener=urllib.request.urlopen):
        self.client_id, self.secret, self.api = client_id, secret, api
        self.min_interval, self.opener = min_interval, opener
        self.token, self.last_call = None, 0.0
        self.retry_after = None  # seconds asked for by the last HTTP 429 (Retry-After header), if any

    def _request(self, request):
        wait = self.min_interval - (time.monotonic() - self.last_call)
        if wait > 0:
            time.sleep(wait)  # stay under ~120 requests/minute
        self.last_call = time.monotonic()
        try:
            with self.opener(request, timeout=30) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                text = error.read().decode(errors="replace")
                if error.code == 429:
                    self.retry_after = _seconds((error.headers or {}).get("Retry-After"))
            try:
                body = json.loads(text)
            except json.JSONDecodeError:
                body = {"raw": text[:500]}
            return error.code, body

    def authenticate(self):
        body = urllib.parse.urlencode({"client_id": self.client_id, "client_secret": self.secret,
                                       "grant_type": "client_credentials"}).encode()
        request = urllib.request.Request(f"{self.api}/v1/oauth2/token", data=body,
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
        status, data = self._request(request)
        if status != 200 or "access_token" not in data:
            reason = data.get("error_description") or data.get("detail") or data.get("title") or "no reason given"
            raise ValueError(f"DigiKey authentication failed (HTTP {status}): {str(reason)[:200]}")
        self.token = data["access_token"]

    def categories(self, retried=False):
        """Full category tree (GET /products/v4/search/categories), used to turn names into IDs."""
        if not self.token:
            self.authenticate()
        request = urllib.request.Request(f"{self.api}/products/v4/search/categories", method="GET", headers={
            "X-DIGIKEY-Client-Id": self.client_id, "Authorization": f"Bearer {self.token}",
            "Accept": "application/json", **LOCALE})
        status, body = self._request(request)
        if status == 401 and not retried:
            self.token = None
            return self.categories(retried=True)
        return status, body

    def keyword(self, mpn, retried=False, *, limit=10, offset=0, filters=None, sort=None):
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("DigiKey limit must be 1–50")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("DigiKey offset must be a nonnegative integer")
        if not self.token:
            self.authenticate()
        query = {"Keywords": mpn, "Limit": limit, "Offset": offset}
        if filters is not None:
            query["FilterOptionsRequest"] = filters
        if sort is not None:
            query["SortOptions"] = sort
        payload = json.dumps(query).encode()
        request = urllib.request.Request(f"{self.api}/products/v4/search/keyword", data=payload, method="POST", headers={
            "X-DIGIKEY-Client-Id": self.client_id, "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json", "Accept": "application/json", **LOCALE})
        status, body = self._request(request)
        if status == 401 and not retried:
            self.token = None
            return self.keyword(mpn, retried=True, limit=limit, offset=offset, filters=filters, sort=sort)
        if status == 429 and not retried:
            wait = 60 if self.retry_after is None else self.retry_after
            if wait <= RATE_LIMIT_WAIT:  # a short burst limit: wait once. A daily quota is not worth waiting for.
                time.sleep(wait)
                return self.keyword(mpn, retried=True, limit=limit, offset=offset, filters=filters, sort=sort)
        return status, body


def _seconds(value):
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return None


# --- cache ------------------------------------------------------------------------

def mpn_key(mpn):
    return " ".join(str(mpn).split()).casefold()


def punct_key(mpn):
    """MPN without spaces and punctuation: ERJ2GEJ330X and ERJ-2GEJ330X give the same key."""
    return re.sub(r"[^A-Z0-9]", "", str(mpn).upper())


def cache_path(cache_dir, mpn):
    digest = hashlib.sha256(mpn_key(mpn).encode()).hexdigest()[:16]
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", mpn_key(mpn).upper())[:60]
    return Path(cache_dir) / f"{safe}.{digest}.json"


def trim_product(product):
    """Keep what the checks and the reader need; drop images and volatile clutter."""
    drop = {"PhotoUrl", "PrimaryVideoUrl", "OtherNames"}
    return {k: v for k, v in product.items() if k not in drop and "accountid" not in k.casefold() and "customerid" not in k.casefold()}


def store(cache_dir, mpn, status, body):
    entry = {"schema_version": CACHE_SCHEMA, "source": "DigiKey Product Information v4 keyword search",
             "mpn": mpn, "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "http_status": status}
    if status == 200:
        entry["products_count"] = body.get("ProductsCount")
        entry["exact_matches"] = [trim_product(p) for p in body.get("ExactMatches") or []]
        # Same characters, other punctuation (ERJ2GEJ330X typed for ERJ-2GEJ330X): kept to suggest the exact MPN.
        entry["close_matches"] = [trim_product(p) for p in (body.get("Products") or [])
                                  if punct_key(p.get("ManufacturerProductNumber", "")) == punct_key(mpn)
                                  and mpn_key(p.get("ManufacturerProductNumber", "")) != mpn_key(mpn)][:5]
    else:
        entry["error"] = {k: body.get(k) for k in ("title", "detail", "status")} if isinstance(body, dict) else str(body)
    path = cache_path(cache_dir, mpn)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entry, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return entry


def load(cache_dir, mpn):
    path = cache_path(cache_dir, mpn)
    if not path.is_file():
        return None
    entry = json.loads(path.read_text(encoding="utf-8"))
    return entry if entry.get("schema_version") == CACHE_SCHEMA and mpn_key(entry.get("mpn", "")) == mpn_key(mpn) else None


def circuit_mpns(circuit):
    """Unique declared MPNs of populated, non-exempt parts (conflicting MPNs are skipped)."""
    mpns = {}
    for ref, component in sorted(circuit["components"].items()):
        if component_exemption(ref, component):
            continue
        values = list(dict.fromkeys(identity_candidates(component, "part_number").values()))
        if len(values) == 1:
            mpns.setdefault(values[0], []).append(ref)
    return mpns


def entry_age_days(entry, now=None):
    """Age of a cache entry in days; None when it carries no readable fetched_at."""
    try:
        fetched = datetime.fromisoformat(str(entry.get("fetched_at")))
    except (TypeError, ValueError):
        return None
    if fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=timezone.utc)
    return ((now or datetime.now(timezone.utc)) - fetched).total_seconds() / 86400


def usable(entry, max_age_days=MAX_AGE_DAYS, now=None):
    """A cached answer fetch may keep: a successful lookup that is not older than max_age_days.

    Failed lookups (401, 429, 5xx ...) stay in the cache so the report can say why a part has no
    data, but they are never treated as an answer: the next fetch asks again.
    max_age_days None or 0 = any age.
    """
    if entry is None or entry.get("http_status") != 200:
        return False
    if not entry.get("exact_matches") and "close_matches" not in entry:
        return False  # "not found" stored before close matches were kept: ask once more
    if not max_age_days:
        return True
    age = entry_age_days(entry, now)
    return age is not None and age <= max_age_days


def fetch(circuit, cache_dir, client, refresh=False, log=print, max_age_days=MAX_AGE_DAYS):
    summary = {"fetched": 0, "cached": 0, "errors": 0, "not_attempted": 0}
    mpns = list(circuit_mpns(circuit))
    for index, mpn in enumerate(mpns):
        old = load(cache_dir, mpn)
        if not refresh and usable(old, max_age_days):
            summary["cached"] += 1
            continue
        status, body = client.keyword(mpn)
        if status == 200:
            entry = store(cache_dir, mpn, status, body)
            summary["fetched"] += 1
            log(f"{mpn}: {len(entry['exact_matches'])} exact match(es)")
            continue
        summary["errors"] += 1
        if old is not None and old.get("http_status") == 200:
            # keep the older good answer rather than replace it with an error
            log(f"{mpn}: HTTP {status}; keeping the answer of {old.get('fetched_at')}")
        else:
            entry = store(cache_dir, mpn, status, body)
            log(f"{mpn}: HTTP {status} {entry.get('error')}")
        if status == 429:
            # Still limited after the one wait in keyword(): the remaining parts would fail the same way.
            summary["not_attempted"] = sum(1 for m in mpns[index + 1:]
                                           if refresh or not usable(load(cache_dir, m), max_age_days))
            log(f"DigiKey rate limit reached (HTTP 429): stopped, {summary['not_attempted']} part(s) not asked. "
                "Run digikey-fetch again later; answers already cached are kept.")
            break
    return summary


# --- manufacturer names -----------------------------------------------------------

MANUFACTURER_STOPWORDS = {"inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "llc",
                          "gmbh", "nv", "bv", "ag", "sa", "plc", "kk", "usa", "the", "group", "international",
                          "technologies", "technology", "electronics", "electronic", "components", "semiconductor",
                          "semiconductors", "devices"}
MANUFACTURER_ALIASES = {
    "ti": "texas instruments", "adi": "analog", "analog": "analog", "linear": "analog", "ltc": "analog",
    "maxim integrated": "analog", "maxim": "analog", "st": "stmicroelectronics", "stm": "stmicroelectronics",
    "atmel": "microchip", "microsemi": "microchip", "on": "onsemi", "fairchild": "onsemi",
    "international rectifier": "infineon", "ir": "infineon", "cypress": "infineon",
    "intersil": "renesas", "idt": "renesas", "avx": "kyocera avx", "kyocera": "kyocera avx",
    "wurth": "würth elektronik", "würth": "würth elektronik", "wurth elektronik": "würth elektronik", "we": "würth elektronik",
    "panasonic": "panasonic", "samsung": "samsung electro mechanics", "sem": "samsung electro mechanics",
}


def manufacturer_key(name):
    words = [w for w in re.sub(r"[^\w]+", " ", str(name).casefold()).split() if w not in MANUFACTURER_STOPWORDS]
    key = " ".join(words)
    return MANUFACTURER_ALIASES.get(key, key)


def manufacturer_matches(declared, products):
    """Products whose manufacturer equals the declared one; fall back to word-prefix matches."""
    wanted = manufacturer_key(declared)
    if not wanted:
        return []
    exact = [p for p in products if manufacturer_key(p["Manufacturer"]["Name"]) == wanted]
    if exact:
        return exact
    return [p for p in products if manufacturer_key(p["Manufacturer"]["Name"]).split()[:len(wanted.split())] == wanted.split()]


# --- product helpers --------------------------------------------------------------

def parameter(product, *names):
    wanted = {n.casefold() for n in names}
    for item in product.get("Parameters", []):
        if str(item.get("ParameterText", "")).casefold() in wanted:
            value = str(item.get("ValueText", "")).strip()
            return None if value in ("", "-") else value
    return None


def category_path(product):
    names, node = [], product.get("Category") or {}
    while node:
        names.append(node.get("Name", ""))
        children = node.get("ChildCategories") or []
        node = children[0] if children else None
    return names


def lifecycle(product):
    status = (product.get("ProductStatus") or {}).get("Status") or "unknown"
    flags = [name for name, key in (("discontinued", "Discontinued"), ("end of life", "EndOfLife")) if product.get(key)]
    return status, flags


def same_parameters(products):
    keys = lambda p: sorted((x.get("ParameterText"), x.get("ValueText")) for x in p.get("Parameters", []))
    return all(keys(p) == keys(products[0]) for p in products[1:])


# --- audit ------------------------------------------------------------------------

class Checks:
    def __init__(self):
        self.items = []

    def add(self, check, status, reason, **details):
        self.items.append({"check": check, "status": status, "reason": reason, **details})


def compare_class(checks, cls, product):
    path = " / ".join(category_path(product)).casefold()
    stated = {c for c, word in (("capacitor", "capacitor"), ("resistor", "resistor"), ("inductor", "inductor")) if word in path}
    if stated and cls not in stated and not (cls == "inductor" and "filter" in path):
        checks.add("category", "fail", f"DigiKey lists this MPN under {' / '.join(category_path(product))}, but the reference is a {cls}")
    elif stated or (cls == "inductor" and "filter" in path):
        checks.add("category", "pass", f"DigiKey category matches a {cls}")


# Leadless packages: terminals under the body, land pattern from the manufacturer. DigiKey often gives them
# a chip size code too ("0402 (1006 Metric)" for SLP1006P2T), which made a chip footprint look right.
LEADLESS = re.compile(r"(?<![A-Z])(?:SLP\w*|[A-Z0-9]*SON\w*|[A-Z0-9]*DFN\w*|[A-Z0-9]*QFN\w*|[A-Z0-9]*BGA|WLCSP|CSP|LGA)"
                      r"(?![A-Z])|NO LEAD", re.IGNORECASE)
CHIP_FOOTPRINT = re.compile(r"^(?:[^:]*:)?(?:R|C|L|D|LED|CP|Fuse|F)_\d{4,5}_\d{4,5}Metric", re.IGNORECASE)
# Package name groups: names in one group are the same outline.
PACKAGE_GROUPS = [
    ("SOT-23-3", ["SOT-23-3", "SOT-23", "TO-236", "TO-236AB", "SC-59"]),
    ("SOT-23-5", ["SOT-23-5", "SOT-25", "SC-74A", "SOT-753"]),
    ("SOT-23-6", ["SOT-23-6", "SOT-26", "SC-74", "SOT-457"]),
    ("SOT-323", ["SOT-323", "SC-70-3", "SC-70"]),
    ("SOT-353", ["SOT-353", "SC-70-5", "SC-88A", "5-TSSOP", "TSSOP5", "TSSOP-5"]),
    ("SOT-363", ["SOT-363", "SC-70-6", "SC-88", "6-TSSOP", "TSSOP6", "TSSOP-6"]),
    ("SOT-523", ["SOT-523", "SC-89", "SC-75", "SOT-416"]),
    ("SOT-883", ["SOT-883", "XDFN3", "DFN1006-3", "SC-101"]),
    ("SOD-123", ["SOD-123"]), ("SOD-123F", ["SOD-123F", "SOD-123FL"]),
    ("SOD-323", ["SOD-323", "SC-76", "SC-90"]), ("SOD-523", ["SOD-523", "SC-79"]), ("SOD-923", ["SOD-923"]),
    ("SOT-223", ["SOT-223", "TO-261"]), ("SOT-89", ["SOT-89", "TO-243"]), ("DPAK", ["DPAK", "TO-252"]),
    ("D2PAK", ["D2PAK", "TO-263"]),
]


def package_groups(text):
    """Outline groups named in `text`. Longest names first so SOT-23-5 is not read as SOT-23."""
    text = (text or "").upper().replace("_", "-")
    found, taken = set(), []
    names = {(variant, group) for group, members in PACKAGE_GROUPS for name in members
             for variant in (name, name.replace("-", ""))}
    for name, group in sorted(names, key=lambda x: -len(x[0])):
        # SOT-23 alone means 3 pins; SOT-23-5 / -6 are other outlines. Other "-1" suffixes are variants (SOT353-1).
        guard = r"(?![A-Z0-9])" + (r"(?!-[3568](?![0-9]))" if name in ("SOT-23", "SOT23") else "")
        for m in re.finditer(r"(?<![A-Z0-9])" + re.escape(name) + guard, text):
            if not any(a <= m.start() < b for a, b in taken):
                found.add(group)
                taken.append((m.start(), m.end()))
    if "SC-70" in found and {"SOT-353", "SOT-363"} & found:
        found.discard("SOT-323")
    return found


def compare_package(checks, component, product):
    case = parameter(product, "Package / Case")
    device = parameter(product, "Supplier Device Package")
    fp = component.get("footprint") or ""
    footprint = footprint_size(fp)
    details = {"digikey_package": case, "supplier_device_package": device, "footprint": fp or None}
    if not case and not device:
        checks.add("package", "not_checked", "DigiKey lists no Package / Case", **details)
        return
    both = " / ".join(x for x in (case, device) if x)
    if CHIP_FOOTPRINT.search(fp) and LEADLESS.search(both):
        checks.add("package", "fail", f"DigiKey package is leadless ({both}), but the footprint is a chip footprint "
                   f"({fp.split(':')[-1]}): use the manufacturer's land pattern", **details)
        return
    imperial, metric = size_codes(case or "")
    if footprint and (imperial or metric):
        if imperial - {footprint[0]}:
            checks.add("package", "fail", f"DigiKey package is {case}, but the footprint is {footprint[0]} ({footprint[1]} metric)", **details)
        elif metric - {footprint[1]}:
            checks.add("package", "needs_review", f"Same size code {footprint[0]}, but DigiKey gives {case} and the footprint is "
                       f"{footprint[1]} metric: check the land pattern against the datasheet", **details)
        else:
            checks.add("package", "pass", "DigiKey package matches the footprint size", **details)
        return
    want, have = package_groups(both), package_groups(fp.split(":")[-1])
    if want and have:
        if want & have:
            checks.add("package", "pass", f"DigiKey package {both} matches the footprint {fp.split(':')[-1]}", **details)
        else:
            checks.add("package", "needs_review", f"DigiKey package is {both}, the footprint name says "
                       f"{', '.join(sorted(have))}: check the footprint", **details)
        return
    checks.add("package", "not_checked", f"DigiKey package {both!r}; footprint has no size code or package name to compare. "
               "Verify the footprint against the datasheet", **details)


def pin_count_hint(checks, component, product):
    """Report-only lead: DigiKey package names like '6-WDFN Exposed Pad' give a terminal count.
    Never a verdict: names such as 'TO-39-3' can differ from the real lead count; use a
    datasheet-backed symbol_pin_count rule for a pass/fail."""
    case = parameter(product, "Package / Case") or ""
    match = re.match(r"\s*(\d+)-", case)
    inventory = component.get("symbol_pin_inventory") or {}
    if not match or inventory.get("complete") is not True:
        return
    listed, pad = int(match.group(1)), "exposed pad" in case.casefold()
    placed = inventory.get("count")
    expected = f"{listed}{' + exposed pad' if pad else ''}"
    note = (f"DigiKey package {case!r} suggests {expected} terminals; symbol has {placed}. "
            "Lead only: confirm with the datasheet pin table and a symbol_pin_count rule")
    agrees = placed == listed or (pad and placed == listed + 1)
    checks.add("pin_count_hint", "not_checked", note if not agrees else f"Symbol pin count {placed} is consistent with DigiKey package {case!r} (lead only)",
               digikey_package=case, symbol_pin_count=placed)


def compare_value(checks, cls, component, product):
    dimension, unit = DIMENSION[cls]
    name = {"capacitor": "Capacitance", "resistor": "Resistance", "inductor": "Inductance"}[cls]
    text = parameter(product, name)
    if cls == "inductor" and not text:
        text, dimension, unit = parameter(product, "Impedance @ Frequency"), "impedance", "Ohm"
    if not text:
        checks.add("value", "not_checked", f"DigiKey lists no {name}")
        return
    listed, reason = schematic_quantity(normalize_description(text), unit)
    if reason:
        checks.add("value", "needs_review", f"DigiKey {name} {text!r} could not be read ({reason})")
        return
    saved, reason = schematic_quantity(component.get("value") or "", unit)
    if reason:
        checks.add("value", "needs_review", f"Value field cannot be read as a {dimension} ({reason})")
        return
    details = {"digikey_value": format_quantity(listed, unit), "schematic_value": format_quantity(saved, unit)}
    if listed == saved:
        checks.add("value", "pass", "DigiKey value matches the Value field", **details)
    else:
        checks.add("value", "fail", f"DigiKey lists {details['digikey_value']} for this MPN, but Value is {component.get('value')!r}", **details)


RATINGS = {  # rating -> (DigiKey parameter names, parser, equality)
    "voltage": (("Voltage - Rated", "Voltage Rating"), lambda t: {schematic_quantity(normalize_description(t), "V")[0]} - {None}, None),
    "tolerance": (("Tolerance",), percent_values, None),
    "power": (("Power (Watts)", "Power - Max"), power_values, same_power),
    "dielectric": (("Temperature Coefficient",), lambda t: {dielectric(t)} - {None}, None),
}


def compare_ratings(checks, cls, component, product, description):
    for rating, (names, parse, same) in RATINGS.items():
        if rating == "dielectric" and cls != "capacitor":
            continue
        listed_text = parameter(product, *names)
        listed = parse(listed_text) if listed_text else set()
        if not listed:
            continue
        same = same or (lambda a, b: a == b)
        sources = []
        try:
            field, declared = field_by_keys(component, RATING_FIELDS[rating])
        except ValueError:
            field, declared = None, None
        if declared:
            sources.append((f"field {field}", declared, parse(declared) if rating != "dielectric" else {dielectric(declared)} - {None}))
        if description:
            text = description if rating != "voltage" else normalize_description(description)
            stated = ({dielectric_in_text(description)} - {None}) if rating == "dielectric" else parse(text)
            if stated:
                sources.append(("Description", description, stated))
        for label, raw, values in sources:
            if not values:
                checks.add(rating, "needs_review", f"{label} {raw!r} cannot be read")
            elif all(any(same(v, l) for l in listed) for v in values):
                checks.add(rating, "pass", f"{label} {rating} matches DigiKey ({listed_text})", digikey_value=listed_text)
            else:
                checks.add(rating, "fail", f"{label} states {rating} {raw!r}, DigiKey lists {listed_text} for this MPN", digikey_value=listed_text)


def audit_component(ref, component, cache_dir):
    item = {"reference": ref, "sheet_path": component.get("sheet_path"), "observation_class": "distributor_catalog",
            "mpn": None, "digikey": None, "checks": [], "suggestions": [], "suggested_fields": {}}
    exemption = component_exemption(ref, component)
    if exemption:
        item.update(status="not_applicable", **exemption)
        return item
    mpns = list(dict.fromkeys(identity_candidates(component, "part_number").values()))
    if len(mpns) != 1:
        item.update(status="not_checked", reason="No single declared MPN to look up (see identification)")
        return item
    mpn = item["mpn"] = mpns[0]
    entry = load(cache_dir, mpn)
    if entry is None:
        item.update(status="needs_review", reason="No cached DigiKey data; run digikey-fetch")
        return item
    item["fetched_at"] = entry.get("fetched_at")
    if entry.get("http_status") != 200:
        item.update(status="needs_review", reason=f"DigiKey lookup failed (HTTP {entry.get('http_status')}): {entry.get('error')}. "
                                                   "Run digikey-fetch again; failed lookups are retried")
        return item
    products = [p for p in entry.get("exact_matches", []) if mpn_key(p.get("ManufacturerProductNumber", "")) == mpn_key(mpn)]
    if not products:
        close = sorted({p.get("ManufacturerProductNumber") for p in entry.get("close_matches", [])} - {None})
        if close:
            makers = sorted({(p.get("Manufacturer") or {}).get("Name") for p in entry["close_matches"]} - {None})
            item.update(status="needs_review",
                        reason=f"MPN not found as written; DigiKey lists {' or '.join(close)}"
                               + (f" ({', '.join(makers)})" if makers else "")
                               + ": same characters, other punctuation. Correct the MPN field and run again")
            item["suggestions"].append(f"Set MPN = {' or '.join(repr(m) for m in close)} (from DigiKey)")
            item["suggested_fields"]["MPN"] = close
            return item
        item.update(status="needs_review", reason="MPN not found on DigiKey (not proof of an error: DigiKey does not list every part). Confirm the MPN with the manufacturer")
        return item
    checks = Checks()
    declared = list(dict.fromkeys(identity_candidates(component, "manufacturer").values()))
    names = sorted({p["Manufacturer"]["Name"] for p in products})
    if len(declared) == 1:
        chosen = manufacturer_matches(declared[0], products)
        if chosen:
            checks.add("manufacturer", "pass", f"Declared manufacturer {declared[0]!r} matches DigiKey {chosen[0]['Manufacturer']['Name']!r}")
            products = chosen
        else:
            checks.add("manufacturer", "needs_review", f"Declared manufacturer {declared[0]!r} differs from DigiKey ({', '.join(names)}). Confirm, or correct the field")
    elif not declared:
        checks.add("manufacturer", "needs_review", f"Manufacturer field is empty; DigiKey lists {' or '.join(names)}")
        item["suggestions"].append(f"Set Manufacturer = {' or '.join(repr(n) for n in names)} (from DigiKey)")
        item["suggested_fields"]["Manufacturer"] = names  # several names = owner must choose
    if len(products) > 1:
        if not same_parameters(products):
            checks.add("match", "needs_review", f"{len(products)} DigiKey listings with different data ({', '.join(names)}); set the Manufacturer field to choose one")
            item.update(checks=checks.items, status="needs_review", reason=checks.items[-1]["reason"])
            return item
        checks.add("match", "pass", f"{len(products)} DigiKey listings ({', '.join(names)}) carry identical parameters; checked once")
    product = products[0]
    status_text, flags = lifecycle(product)
    item["digikey"] = {"manufacturer": product["Manufacturer"]["Name"], "mpn": product.get("ManufacturerProductNumber"),
                       "description": (product.get("Description") or {}).get("DetailedDescription"),
                       "status": status_text, "category": " / ".join(category_path(product)),
                       "package": parameter(product, "Package / Case"),
                       "supplier_device_package": parameter(product, "Supplier Device Package"),
                       "operating_temperature": parameter(product, "Operating Temperature"),
                       "ratings": parameter(product, "Ratings"),
                       "datasheet_url": product.get("DatasheetUrl"), "product_url": product.get("ProductUrl")}
    if status_text.casefold() in ACTIVE and not flags:
        checks.add("lifecycle", "pass", "Active on DigiKey")
    else:
        checks.add("lifecycle", "needs_review", f"DigiKey status: {status_text}{' (' + ', '.join(flags) + ')' if flags else ''}. Check availability or choose an alternative")
        item["suggestions"].append(f"Part is {status_text} on DigiKey; confirm lifecycle or pick a replacement")
    cls = component_class(ref)
    if cls:
        compare_class(checks, cls, product)
        compare_value(checks, cls, component, product)
        try:
            _, description = field_by_keys(component, DESCRIPTION_KEYS)
        except ValueError:
            description = None
        compare_ratings(checks, cls, component, product, description)
    compare_package(checks, component, product)
    pin_count_hint(checks, component, product)
    item["checks"] = checks.items
    statuses = {c["status"] for c in checks.items}
    problems = [c["reason"] for c in checks.items if c["status"] in ("fail", "needs_review")]
    if "fail" in statuses:
        item.update(status="fail", reason="; ".join(problems))
    elif "needs_review" in statuses:
        item.update(status="needs_review", reason="; ".join(problems))
    else:
        item.update(status="pass", reason="DigiKey data agrees with the declared fields")
    return item


def digikey_audit(circuit, cache_dir):
    results = [audit_component(ref, component, cache_dir) for ref, component in sorted(circuit["components"].items())]
    stamps = sorted(r["fetched_at"] for r in results if r.get("fetched_at"))
    oldest_days = entry_age_days({"fetched_at": stamps[0]}) if stamps else None
    return {
        "schema_version": 1,
        "data_age": {"oldest": stamps[0] if stamps else None, "newest": stamps[-1] if stamps else None,
                     "oldest_days": round(oldest_days, 1) if oldest_days is not None else None,
                     "max_age_days": MAX_AGE_DAYS},
        "scope": ("Exact-MPN DigiKey catalog data (cached) compared with the saved schematic: identity, lifecycle, "
                  "category, package vs footprint size, and for R/C/L value and ratings vs Value, Description and "
                  "rating fields. Distributor catalog data, not manufacturer evidence; a pass does not establish suitability."),
        "cache_dir": str(cache_dir),
        "circuit_netlist_sha256": circuit.get("netlist_sha256"),
        "coverage": {s: sum(r["status"] == s for r in results) for s in ("pass", "fail", "needs_review", "not_checked", "not_applicable")},
        "results": results,
    }


def digikey_markdown(report, heading=1):
    def cell(value):
        return str(value or "—").replace("|", "\\|").replace("\n", " ")

    lines = ["#" * heading + " DigiKey cross-check", "", report["scope"], ""]
    lines.extend(f"- {status}: {count}" for status, count in report["coverage"].items())
    age = report.get("data_age") or {}
    if age.get("oldest"):
        old = age.get("oldest_days") is not None and age["oldest_days"] > age.get("max_age_days", MAX_AGE_DAYS)
        lines.extend(["", f"DigiKey answers fetched between {age['oldest']} and {age['newest']}."
                      + (f" **The oldest is {age['oldest_days']:.0f} days old: lifecycle status may have changed; "
                         "run digikey-fetch (online) to renew.**" if old else "")])
    lines.extend(["", "| Component | MPN | DigiKey | Status | Reason |", "| --- | --- | --- | --- | --- |"])
    for item in report["results"]:
        dk = item.get("digikey") or {}
        summary = f"{dk.get('manufacturer')}; {dk.get('status')}; {dk.get('package')}" if dk else None
        lines.append("| " + " | ".join(cell(v) for v in (item["reference"], item["mpn"], summary, item["status"], item.get("reason"))) + " |")
    return "\n".join(lines) + "\n"
