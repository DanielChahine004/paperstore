"""Pointers into the store, and the citations in a text that lack one.

`Key` names a work, `Key/id` one passage of it; in free text they are written
`cite:Key` and `cite:Key/id`. Everything a reader needs is read from the store,
so a citation fact is never typed a second time.
"""
import difflib
import re
from dataclasses import dataclass
from typing import Literal

from . import bib, records
from .store import Store


@dataclass(frozen=True)
class Pointer:
    key: str
    note_id: str | None = None

    def __str__(self):
        return f"cite:{self.key}" + (f"/{self.note_id}" if self.note_id else "")


POINTER = re.compile(r"(?<![\w-])cite:([^\W\d_][\w-]*)(?:/([\w-]+))?")


class Unresolved(Exception):
    """A pointer that names nothing in the store; the message says what is nearest."""


def parse(text: str) -> Pointer:
    """`Key`, `Key/id`, with or without `cite:`."""
    m = POINTER.fullmatch(text if text.startswith("cite:") else "cite:" + text)
    if not m:
        raise Unresolved(f"{text!r} is not a pointer: write Key or Key/id")
    return Pointer(m.group(1), m.group(2))


def _nearest(word: str, choices: list[str]) -> str:
    lower = {c.lower(): c for c in choices}
    near = difflib.get_close_matches(word.lower(), list(lower), n=3, cutoff=0.5)
    return ", ".join(lower[n] for n in near)


def resolve(s: Store, p: Pointer) -> tuple[bib.Entry, dict | None]:
    """(entry, annotation or None). Keys are case-sensitive, as in LaTeX."""
    entries = {e.key: e for e in s.entries}
    if p.key not in entries:
        near = _nearest(p.key, list(entries))
        raise Unresolved(f"{p} does not resolve: no key {p.key}; " + (f"nearest: {near}" if near else "no similar key"))
    if p.note_id is None:
        return entries[p.key], None
    notes = s.notes(p.key)
    for n in notes:
        if n.get("id") == p.note_id:
            return entries[p.key], n
    ids = ", ".join(f"{p.key}/{n['id']}" for n in notes)
    raise Unresolved(f"{p} does not resolve: {p.key} has no annotation {p.note_id}; "
                     + (f"it has: {ids}" if ids else "it has none"))


# ---- a work's facts ------------------------------------------------------------------------------

def tidy(text: str) -> str:
    return re.sub(r"[{}]", "", text)


def authors(e: bib.Entry) -> list[str]:
    return [tidy(a).strip() for a in re.split(r"\s+and\s+", e.fields.get("author", "")) if a.strip()]


def record(s: Store, p: Pointer) -> dict:
    """What `cite` prints, as one record."""
    e, n = resolve(s, p)
    out = {"pointer": str(p), "key": e.key, "authors": authors(e), "year": e.year(),
           "title": tidy(e.fields.get("title", "")), "doi": e.doi}
    if n is not None:
        out.update(page=n.get("page"), quote=(n.get("quote") or {}).get("exact"), label=n.get("label"),
                   value=n.get("value"), status=n.get("status", "unchecked"), link=s.link(e.key, n["id"]))
    return out


def passage_text(n: dict) -> str:
    quote = (n.get("quote") or {}).get("exact")
    return f'"{quote}"' if quote else "[box" + (f": {n['label']}" if n.get("label") else "") + "]"


# ---- free-text citations -------------------------------------------------------------------------

_NAME = r"(?:(?:van|von|de|der|den|del|da|di|du|le|la)\s+)*[A-ZÀ-ÖØ-Þ][\w'’-]*[^\W\d_]"
_YEAR = r"(?P<{}>(?:19|20)\d\d)[a-z]?(?![\w-])"
AUTHOR_YEAR = [re.compile(p) for p in (
    # Surname et al. (2020) / Surname et al., 2020
    rf"(?<![\w-])(?P<name>{_NAME})\s+et\s+al\b\.?,?\s*[(\[]?{_YEAR.format('year')}",
    # Surname and Other (2020)
    rf"(?<![\w-])(?P<name>{_NAME})\s+(?:and|&)\s+{_NAME}\s*\({_YEAR.format('year')}",
    # (Surname 2020), (Surname and Other, 2020; Third 2021)
    rf"[(;]\s*(?P<name>{_NAME})(?:\s+(?:and|&)\s+{_NAME})?,?\s+{_YEAR.format('year')}(?=\s*[);,])",
)]
DOI = re.compile(r"(?<![\w.])10\.\d{4,9}/[^\s\"'<>`|\[\]{}]+")
NOT_NAMES = frozenset(("January February March April May June July August September Sept October November December "
                       "Jan Feb Mar Apr Jun Jul Aug Sep Oct Nov Dec Since Until From Before After").split())
LATEX = re.compile(r"\\(?:cite[a-z]*\*?|claim)\s*(?:\[[^\]]*\])*\{")   # a pointer as a paper writes it


# a word that could be a key (letters then a digit somewhere), not part of a path, a file name or a pointer
BARE_KEY = re.compile(r"(?<![\w/:{\\.-])([^\W\d_][^\W\d_-]*\d[\w-]*)(?![\w/-]|\.[a-z])")


@dataclass(frozen=True)
class Finding:
    line: int
    kind: Literal["unresolved", "free-text", "unclosed-fence"]
    message: str
    write: str | None = None      # the pointer to write instead, where exactly one work fits


def _trim_doi(doi: str) -> str:
    """Drop the punctuation of the sentence around a DOI; keep parentheses that are its own."""
    while doi and (doi[-1] in ".,;:*_!?" or (doi[-1] == ")" and doi.count(")") > doi.count("("))):
        doi = doi[:-1]
    return doi


def _who(e: bib.Entry) -> str:
    """The first author's surname, as `plain` text."""
    first = (re.split(r"\s+and\s+", e.fields.get("author", "")) + [""])[0].strip()
    if "," in first:
        first = first.split(",")[0]
    elif not first.startswith("{"):
        first = (first.split() or [""])[-1]
    return bib.plain(first)


def _free_text(s: Store, recs: dict, line: str) -> list[tuple[str, list[str]]]:
    """(message, the store keys it could mean) for each citation written as free text on the line."""
    out, seen = [], set()
    for m in DOI.finditer(line):
        doi = _trim_doi(m.group())
        if line[m.end():m.end() + 1] in ("<", "{"):   # a template: 10.48550/arXiv.<id>
            continue
        if doi.lower() in seen:
            continue
        seen.add(doi.lower())
        keys = [e.key for e in s.entries if e.doi == doi.lower()]
        out.append((f"bare DOI {doi}: " + (f"write cite:{keys[0]}" if keys else f"not in the store: paperstore add {doi}"), keys))
    keys_here = {e.key for e in s.entries}
    for m in BARE_KEY.finditer(line):       # a work named by its key alone: nothing resolves it
        if m.group(1) in keys_here and m.group(1) not in seen:
            seen.add(m.group(1))
            out.append((f"bare key {m.group(1)}: write cite:{m.group(1)}", [m.group(1)]))
    spans = []
    for rx in AUTHOR_YEAR:
        for m in rx.finditer(line):
            if m["name"] in NOT_NAMES or m.start("year") in spans:
                continue
            spans.append(m.start("year"))
            name, year = bib.plain(m["name"]), int(m["year"])
            keys = [e.key for e in s.entries
                    if _who(e) == name and year in [e.year(), *records.years(recs.get(e.doi) or {})]]
            text = m.group().lstrip("(; ")
            text += ")" * (text.count("(") - text.count(")"))
            if len(keys) == 1:
                advice = f"write cite:{keys[0]}"
            elif keys:
                advice = "matches several keys: write " + " or ".join(f"cite:{k}" for k in keys)
            else:
                advice = "not in the store: paperstore add DOI --pdf FILE"
            out.append((f"'{text}': {advice}", keys))
    return out


def scan(s: Store, text: str) -> tuple[int, list[Finding]]:
    """(number of pointers, findings). Fenced code blocks and lines marked cite-ok are skipped.
    A free-text citation is one whose work has no pointer on its line."""
    recs, count, out, fence = s.records(), 0, [], None
    for i, line in enumerate(text.splitlines(), 1):
        mark = re.match(r"\s*(```+|~~~+)", line)
        if fence:
            if mark and mark.group(1).startswith(fence[0]):
                fence = None
            continue
        if mark:
            fence = (mark.group(1), i)
            continue
        if "cite-ok" in line:
            continue
        found = list(POINTER.finditer(line))
        count += len(found)
        for m in found:
            try:
                resolve(s, Pointer(m.group(1), m.group(2)))
            except Unresolved as err:
                out.append(Finding(i, "unresolved", str(err)))
        if not LATEX.search(line):     # a pointer excuses free text about its own work only
            pointed = {m.group(1) for m in found}
            out += [Finding(i, "free-text", msg, f"cite:{keys[0]}" if len(keys) == 1 else None)
                    for msg, keys in _free_text(s, recs, line) if not pointed & set(keys)]
    if fence:
        out.append(Finding(fence[1], "unclosed-fence", "this code block is never closed, so the rest was not read"))
    return count, out


# ---- find ----------------------------------------------------------------------------------------

STOPWORDS = {"a", "an", "and", "the", "of", "in", "on", "for", "to", "with"}


def find(s: Store, words: list[str]) -> tuple[list[str], list[tuple[int, bib.Entry]]]:
    """(the words searched for, [(how many of them match, entry)], best first). A word
    matches the start of a word of the key, authors, title or year."""
    wanted = [w for w in (bib.plain(word) for arg in words for word in arg.split()) if w and w not in STOPWORDS]
    wanted = list(dict.fromkeys(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in wanted))
    out = []
    for e in s.entries:
        text = " ".join([e.key, *authors(e), tidy(e.fields.get("title", "")), str(e.year())])
        have = [bib.plain(t) for t in re.split(r"[\s,/-]+", text)] + [bib.plain(t) for t in text.split()]
        n = sum(any(t.startswith(w) for t in have) for w in wanted)
        if n:
            out.append((n, e))
    out.sort(key=lambda hit: (-hit[0], hit[1].key.lower()))
    return wanted, out
