"""Find a datasheet PDF for every MPN: project docs first, shared cache second, download last.

Search order per MPN (the first hit wins, nothing is downloaded twice):

1. Project documents: PDFs under docs/, Docs/, datasheets/ ... next to the root schematic
   (or folders given with --docs). A PDF matches when its file name contains the MPN,
   its file name equals the DigiKey datasheet file name, or its text lists the MPN
   (text search needs `pdftotext` from poppler-utils).
2. Shared cache (cache/datasheets in the checker folder): an earlier download for this MPN.
3. Download: the DigiKey DatasheetUrl from the DigiKey cache (run digikey-fetch first).
   Only a real PDF is accepted; HTML pages and errors are reported for manual download.

Downloads go to the shared cache, never into the design project. PDFs are treated as
untrusted data: they are hashed and passed to pdftotext only, never executed or opened.
"""

import hashlib
import json
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .core import by_ref, component_exemption, identity_candidates
from .description import component_class
from . import digikey
from .paths import CACHE_ROOT

DEFAULT_CACHE = CACHE_ROOT / "datasheets"
DOC_FOLDER_NAMES = {"docs", "doc", "documents", "documentation", "datasheets", "datasheet"}
MAX_BYTES = 60 * 1024 * 1024
READ_TIMEOUT = 20   # seconds without any data
TOTAL_SECONDS = 60  # hard limit per file
# match_local() reasons that do not tie the file to this exact part
WEAK_REASONS = ("document text lists the MPN", "file name matches the part family")
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) kicad-checker datasheet fetch"


_SHA_MEMO = {}


def sha256_file(path):
    stat = Path(path).stat()
    memo_key = (str(path), stat.st_mtime_ns, stat.st_size)
    if memo_key in _SHA_MEMO:
        return _SHA_MEMO[memo_key]
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    _SHA_MEMO[memo_key] = digest.hexdigest()
    return _SHA_MEMO[memo_key]


def compact(text):
    return re.sub(r"[\s\-#/._]", "", str(text)).upper()


def is_pdf(path):
    with open(path, "rb") as handle:
        return handle.read(5) == b"%PDF-"


# --- PDF text (cached by content hash) ----------------------------------------------

def pdftotext_available():
    return shutil.which("pdftotext") is not None


def pdf_text(path, cache_dir, sha=None):
    """Full text via pdftotext -layout, pages separated by form feeds. None if unavailable."""
    if not pdftotext_available():
        return None
    sha = sha or sha256_file(path)
    cached = Path(cache_dir) / "text" / f"{sha}.txt"
    if cached.is_file():
        return cached.read_text(encoding="utf-8", errors="replace")
    result = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, timeout=120)
    if result.returncode:
        return None
    text = result.stdout.decode("utf-8", errors="replace")
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text(text, encoding="utf-8")
    return text


# --- project documents ------------------------------------------------------------

def project_doc_folders(project_dir):
    project_dir = Path(project_dir)
    if not project_dir.is_dir():
        return []
    return sorted(p for p in project_dir.iterdir() if p.is_dir() and p.name.casefold() in DOC_FOLDER_NAMES)


def local_pdfs(folders):
    found = []
    for folder in folders:
        for path in sorted(Path(folder).rglob("*")):
            if path.is_file() and path.suffix.casefold() == ".pdf" and not any(
                    part.startswith(".") for part in path.relative_to(folder).parts):
                found.append(path.resolve())
    return list(dict.fromkeys(found))


def url_filename(url):
    name = Path(urllib.parse.urlparse(url or "").path).name
    return name.casefold() if name.casefold().endswith(".pdf") else None


MULTI_PART_THRESHOLD = 3  # a PDF naming this many of the design's MPNs is a schematic, BOM or guide, not a datasheet


def multi_part_documents(pdfs, mpns, cache_dir, threshold=MULTI_PART_THRESHOLD):
    """{path: [mpns]} for PDFs whose text names `threshold` or more different MPNs of this design
    (reference schematics, carrier-board specifications, BOMs). Their text does not identify one part."""
    keys = {compact(m): m for m in mpns if len(compact(m)) >= 6}  # short codes match by accident
    found = {}
    for path in pdfs:
        text = pdf_text(path, cache_dir)
        if not text:
            continue
        text = compact(text)
        named = sorted(m for k, m in keys.items() if k in text)
        if len(named) >= threshold:
            found[path] = named
    return found


def match_local(mpn, url, pdfs, cache_dir, skip_text=()):
    """Return (path, reason) for the best local PDF, ([paths], 'ambiguous') or (None, None).
    `skip_text`: PDFs not to match by their text (multi-part documents); their file name still counts."""
    key = compact(mpn)
    by_name = [p for p in pdfs if key in compact(p.stem)]
    if len(by_name) == 1:
        return by_name[0], "file name contains the MPN"
    wanted = url_filename(url)
    by_url = [p for p in pdfs if wanted and p.name.casefold() == wanted]
    if len(by_url) == 1 and not by_name:
        return by_url[0], f"same file name as the DigiKey datasheet ({wanted})"
    candidates = by_name or by_url or pdfs
    by_text = []
    for path in candidates:
        if path in skip_text:
            continue
        text = pdf_text(path, cache_dir)
        if text and key in compact(text):
            by_text.append(path)
    if len(by_text) == 1:
        return by_text[0], "document text lists the MPN"
    if len(by_text) > 1 or len(by_name) > 1:
        return by_text or by_name, "ambiguous"
    if len(by_url) == 1:
        return by_url[0], f"same file name as the DigiKey datasheet ({wanted})"
    # Family datasheets are often named after the part without the ordering suffix
    # (DS_stm32h743vi.pdf for STM32H743VIH6): accept a file name holding a long prefix of the MPN.
    shortest = max(8, -(-len(key) * 3 // 4))
    family = {}
    for path in pdfs:
        stem = compact(path.stem)
        n = next((n for n in range(len(key) - 1, shortest - 1, -1) if key[:n] in stem), 0)
        if n:
            family[path] = key[:n]
    best = max(family.values(), key=len, default="")
    hits = [p for p, k in family.items() if k == best]
    if len(hits) == 1:
        return hits[0], f"file name matches the part family {best} (ordering-code suffix not checked)"
    if len(hits) > 1:
        return hits, "ambiguous"
    return None, None


# --- shared cache and download --------------------------------------------------------

def manifest_path(cache_dir, mpn):
    digest = hashlib.sha256(digikey.mpn_key(mpn).encode()).hexdigest()[:16]
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", digikey.mpn_key(mpn).upper())[:60]
    return Path(cache_dir) / "by-mpn" / f"{safe}.{digest}.json"


def cached(cache_dir, mpn):
    path = manifest_path(cache_dir, mpn)
    if not path.is_file():
        return None
    entry = json.loads(path.read_text(encoding="utf-8"))
    pdf = Path(cache_dir) / entry.get("file", "")
    if entry.get("file") and pdf.is_file() and sha256_file(pdf) == entry.get("sha256"):
        return entry
    return None


def _fetch(url, partial, opener, deadline, total_seconds):
    """Stream one URL into `partial`; a stalling or slow site is cut off at the deadline."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/pdf,*/*"})
    timeout = max(1.0, min(READ_TIMEOUT, deadline - time.monotonic()))
    with opener(request, timeout=timeout) as response, open(partial, "wb") as handle:
        total = 0
        for block in iter(lambda: response.read(1 << 16), b""):
            total += len(block)
            if total > MAX_BYTES:
                raise ValueError(f"larger than {MAX_BYTES // (1024 * 1024)} MB")
            if time.monotonic() > deadline:
                raise ValueError(f"took longer than {total_seconds:g} s")
            handle.write(block)
        return getattr(response, "url", url)


def candidate_urls(url):
    """https first for an http:// link (many sites stall or block plain http), then the original.
    Anything that is not a web address (file:, ftp: ...) gives no candidates."""
    if not url.startswith(("//", "http://", "https://")):
        return []
    if url.startswith("//"):
        return ["https:" + url]
    if url.startswith("http://"):
        return ti_direct(url) + ["https://" + url[len("http://"):], url]
    return ti_direct(url) + [url]


def ti_direct(url):
    """TI's DigiKey links go through a redirect page (suppproductinfo.tsp?gotoUrl=.../lit/gpn/lm62460-q1)
    that returns HTML to scripts. The datasheet itself is at /lit/ds/symlink/<part>.pdf."""
    parsed = urllib.parse.urlsplit(url)
    if not parsed.netloc.endswith("ti.com"):
        return []
    target = url
    for _ in range(3):  # gotoUrl is sometimes encoded twice
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(target).query)
        if "gotoUrl" not in query:
            break
        target = urllib.parse.unquote(query["gotoUrl"][0])
    match = re.search(r"/lit/gpn/([A-Za-z0-9_.-]+)", target)
    return [f"https://www.ti.com/lit/ds/symlink/{match.group(1).lower()}.pdf"] if match else []


def download(url, cache_dir, mpn, opener=urllib.request.urlopen, total_seconds=TOTAL_SECONDS):
    """Download a PDF into the cache. Returns (entry, None) or (None, reason)."""
    if not url:
        return None, "DigiKey lists no datasheet URL"
    if not candidate_urls(url):
        return None, "the DigiKey datasheet link is not an http(s) address"
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    partial = cache_dir / f".download-{hashlib.sha256(url.encode()).hexdigest()[:12]}.part"
    errors, deadline = [], time.monotonic() + total_seconds  # one budget for all attempts of this file
    for attempt in candidate_urls(url):
        if errors and time.monotonic() > deadline:
            errors.append(f"{attempt.split(':', 1)[0]}: skipped, time limit reached")
            continue
        try:
            final_url = _fetch(attempt, partial, opener, deadline, total_seconds)
        except (urllib.error.URLError, OSError, ValueError) as error:
            partial.unlink(missing_ok=True)
            errors.append(f"{attempt.split(':', 1)[0]}: {error}")
            continue
        if not is_pdf(partial):
            partial.unlink(missing_ok=True)
            errors.append(f"{attempt.split(':', 1)[0]}: the URL returned a web page, not a PDF (download it manually)")
            continue
        sha = sha256_file(partial)
        target = cache_dir / f"{sha}.pdf"
        partial.replace(target)
        entry = {"mpn": mpn, "file": target.name, "sha256": sha, "url": attempt, "digikey_url": url,
                 "final_url": final_url, "bytes": target.stat().st_size,
                 "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        path = manifest_path(cache_dir, mpn)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(entry, indent=1) + "\n", encoding="utf-8")
        return entry, None
    if len(errors) == 1:
        message = errors[0].split(": ", 1)[1]
        return None, message if "web page" in message else f"download failed: {message}"
    return None, "download failed: " + "; ".join(errors)


# --- per-circuit run ----------------------------------------------------------------

def wanted_parts(circuit, include_passives=False):
    """{mpn: [refs]} for populated parts with one declared MPN; R/C/L skipped unless asked."""
    parts = {}
    for ref, component in by_ref(circuit["components"].items()):
        if component_exemption(ref, component) or (component_class(ref) and not include_passives):
            continue
        mpns = list(dict.fromkeys(identity_candidates(component, "part_number").values()))
        if len(mpns) == 1:
            parts.setdefault(mpns[0], []).append(ref)
    return parts


def unchecked_parts(circuit, include_passives=False):
    """Refs that wanted_parts() would look at but cannot: no MPN, or several different MPNs."""
    refs = []
    for ref, component in by_ref(circuit["components"].items()):
        if component_exemption(ref, component) or (component_class(ref) and not include_passives):
            continue
        if len(set(identity_candidates(component, "part_number").values())) != 1:
            refs.append(ref)
    return refs


def find_datasheets(circuit, cache_dir=DEFAULT_CACHE, digikey_cache=digikey.DEFAULT_CACHE, doc_folders=None,
                    include_passives=False, offline=False, opener=urllib.request.urlopen, log=print):
    cache_dir = Path(cache_dir)
    if doc_folders is None:
        source = Path(circuit.get("source") or "")
        doc_folders = project_doc_folders(source.parent) if source.suffix == ".kicad_sch" else []
    pdfs = local_pdfs(doc_folders)
    wanted = wanted_parts(circuit, include_passives)
    multi = multi_part_documents(pdfs, list(wanted), cache_dir) if pdftotext_available() else {}
    results = []
    for mpn, refs in wanted.items():
        entry = digikey.load(digikey_cache, mpn)
        products = [p for p in (entry or {}).get("exact_matches", [])
                    if digikey.mpn_key(p.get("ManufacturerProductNumber", "")) == digikey.mpn_key(mpn)]
        url = next((p.get("DatasheetUrl") for p in products if p.get("DatasheetUrl")), None)
        item = {"mpn": mpn, "references": refs, "url": url}
        found, reason = match_local(mpn, url, pdfs, cache_dir, skip_text=multi)
        if reason == "ambiguous":
            item.update(status="needs_review", reason="Several project PDFs match: " + ", ".join(str(p) for p in found)
                        + ". Keep one or rename the right one to contain the MPN")
        elif found:
            item.update(status="found", source="project_docs", path=str(found), sha256=sha256_file(found), reason=reason)
            if reason.startswith(WEAK_REASONS):
                item["verify"] = True  # the PDF mentions the part or its family; it may be about another part
        elif (hit := cached(cache_dir, mpn)):
            item.update(status="found", source="cache", path=str(cache_dir / hit["file"]), sha256=hit["sha256"],
                        reason=f"downloaded earlier from {hit['url']}")
        elif offline:
            item.update(status="missing", reason="Not in project docs or cache (offline run)")
        else:
            if url:
                log(f"{', '.join(refs)} {mpn}: fetching {url} ...")
            hit, error = download(url, cache_dir, mpn, opener=opener)
            if hit:
                item.update(status="found", source="downloaded", path=str(cache_dir / hit["file"]), sha256=hit["sha256"],
                            reason=f"downloaded from {hit['url']}")
            else:
                item.update(status="missing", reason=f"{error}. Put the PDF into the project docs folder"
                            + (f" (from {url})" if url else ""))
        log(f"{mpn}: {item['status']} ({item.get('source', '-')}) {item.get('reason', '')}")
        results.append(item)
    return {
        "schema_version": 1,
        "scope": "Datasheet located per MPN of populated non-passive parts (passives only with --all). "
                 "Finding a document does not verify its revision or that it covers the exact ordering code.",
        "doc_folders": [str(p) for p in doc_folders],
        "cache_dir": str(cache_dir),
        "pdftotext": pdftotext_available(),
        "coverage": {s: sum(r["status"] == s for r in results) for s in ("found", "needs_review", "missing")},
        "found_to_verify": sum(1 for r in results if r.get("verify")),
        "multi_part_documents": {str(p): m for p, m in multi.items()},
        "unchecked": unchecked_parts(circuit, include_passives),
        "results": results,
    }


PROJECT_FOLDER = "datasheets"   # next to the .kicad_pro; also a folder name the search reads
MISSED_FOLDER = "missed"         # inside it: the list of PDFs still to get, and where to drop them
MISSED_LIST = "MISSED.md"


def safe_name(mpn: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", mpn).strip("._") or "part"


def save_to_project(report: dict, project_dir) -> dict:
    """Keep project-specific datasheets in the project: copy every PDF that came from the shared cache
    or a download to <project>/datasheets/<MPN>.pdf, and list the missing ones in
    <project>/datasheets/missed/MISSED.md. A PDF dropped into missed/ is found by the next run (its
    file name contains the MPN) and moved up to datasheets/<MPN>.pdf. Project docs are never changed."""
    target = Path(project_dir) / PROJECT_FOLDER
    missed = target / MISSED_FOLDER
    copied, moved = [], []
    for item in report["results"]:
        if item.get("status") != "found" or not item.get("path"):
            continue
        source = Path(item["path"])
        dest = target / f"{safe_name(item['mpn'])}.pdf"
        if item.get("source") in ("cache", "downloaded"):
            if not (dest.is_file() and sha256_file(dest) == item.get("sha256")):
                target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, dest)
                copied.append(item["mpn"])
            item["project_copy"] = str(dest)
        elif missed in source.parents and not dest.exists():  # dropped in by the owner: file it with the others
            target.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), dest)
            item["path"], item["project_copy"] = str(dest), str(dest)
            moved.append(item["mpn"])
    still = [r for r in report["results"] if r.get("status") == "missing"]
    listing = missed / MISSED_LIST
    if still:
        missed.mkdir(parents=True, exist_ok=True)
        rows = ["# Missed datasheets", "",
                f"{len(still)} datasheets could not be found or downloaded. Save each PDF into this folder with the MPN "
                "in its file name (for example `<MPN>.pdf`) and run the checks again: it is picked up, moved to "
                f"`{PROJECT_FOLDER}/<MPN>.pdf` and dropped from this list.", "",
                "| MPN | Parts | Get it from | Why it is missing |", "| --- | --- | --- | --- |"]
        for r in still:
            reason = re.sub(r"\. Put the PDF into the project docs folder.*$", "", r.get("reason") or "")
            rows.append("| " + " | ".join(str(v).replace("|", "\\|") for v in (
                r["mpn"], ", ".join(r["references"]), r.get("url") or "manufacturer's site (DigiKey lists no link)",
                reason)) + " |")
        listing.write_text("\n".join(rows) + "\n", encoding="utf-8")
    else:
        if listing.is_file():
            listing.unlink()
        if missed.is_dir() and not any(missed.iterdir()):
            missed.rmdir()
    summary = {"folder": str(target), "copied": copied, "moved_from_missed": moved,
               "missed": [r["mpn"] for r in still], "missed_list": str(listing) if still else None}
    report["project_folder"] = summary
    return summary


def datasheets_markdown(report):
    def cell(value):
        return str(value or "—").replace("|", "\\|")

    lines = ["# Datasheets", "", report["scope"], "",
             f"Project document folders: {', '.join(report['doc_folders']) or 'none found'}",
             f"Shared cache: {report['cache_dir']}", ""]
    saved = report.get("project_folder")
    if saved:
        lines += [f"Copied into the project: {len(saved['copied'])} new in `{saved['folder']}`"
                  + (f"; {len(saved['moved_from_missed'])} filed from `missed/`" if saved["moved_from_missed"] else "")
                  + (f". Still missing: {len(saved['missed'])}, listed in `{saved['missed_list']}` (drop the PDFs there)"
                     if saved["missed"] else ". Nothing missing."), ""]
    if not report["pdftotext"]:
        lines.extend(["`pdftotext` is not installed, so PDFs were matched by file name only "
                      "(install poppler-utils for text matching).", ""])
    lines.extend(f"- {status}: {count}" for status, count in report["coverage"].items())
    if report.get("unchecked"):
        lines.extend(["", f"Not checked, no single MPN ({len(report['unchecked'])}): " + ", ".join(report["unchecked"])
                      + ". Fill the MPN field (see identification) and run again."])
    if report.get("multi_part_documents"):
        lines.extend(["", f"Not used as a datasheet by text ({len(report['multi_part_documents'])} PDFs name "
                      f"{MULTI_PART_THRESHOLD} or more MPNs of this design: reference schematics, specifications, BOMs):"])
        lines.extend(f"- {Path(p).name}: {len(m)} MPNs ({', '.join(m[:4])}{' ...' if len(m) > 4 else ''})"
                     for p, m in report["multi_part_documents"].items())
    if report.get("found_to_verify"):
        lines.extend(["", f"{report['found_to_verify']} of the found PDFs matched only by document text or family name "
                      "(`found (verify)` below): open them and confirm they are the datasheet of that part."])
    lines.extend(["", "| MPN | Parts | Status | Source | File | Why |", "| --- | --- | --- | --- | --- | --- |"])
    for item in report["results"]:
        lines.append("| " + " | ".join(cell(v) for v in (item["mpn"], ", ".join(item["references"]),
                                                         item["status"] + (" (verify)" if item.get("verify") else ""),
                                                         item.get("source"), item.get("path"), item.get("reason"))) + " |")
    return "\n".join(lines) + "\n"
