"""paperstore: a git folder of papers, checked against their DOIs, with anchored notes.

    paperstore add DOI [--pdf FILE]        fetch the record, make the key and entry, file the PDF
    paperstore add DOI --library           the same, fetching the PDF: open copies, then your library
    paperstore attach KEY|DOI (--pdf FILE | --library)   file a PDF into an entry that has none
    paperstore library-login [--check]     sign in to your library in a window; --check says whether you are
    paperstore fetch [--refresh]           cache the record of every DOI in the bibliography
    paperstore check [--fix] [--live]      everything below holds, or say what does not
    paperstore check --fetched             the PDFs nobody has looked at or that carry a download stamp
    paperstore seen KEY                    mark KEY's fetched PDF as looked at
    paperstore search REGEX [-k KEY]       which papers and pages say this
    paperstore text KEY [-p PAGE]          a paper's text, page by page
    paperstore info KEY                    its entry, PDF and annotations
    paperstore annotate KEY QUOTE [...]    anchor a quote and attach a note, tags, a value
    paperstore notes [-k KEY] [-t TAG]     list annotations, filtered
    paperstore set KEY ID [...]            change an annotation's status, note or tags
    paperstore annotate KEY --figure N -p PAGE   box the Nth figure on a page instead
    paperstore link KEY [ID]               the viewer URL that opens it
    paperstore cite KEY[/ID]...            the work (and passage) a pointer names
    paperstore pointers [--strict] FILE... resolve every cite:Key in the files; report citations without one
    paperstore find WORDS... [--passages]  the pointer to write for a work, by key, author, title or year

Run inside the store, or pass --store PATH. --json on search, info, notes and
cite prints machine-readable output.

What check holds:
  - every DOI has its record cached, and each key's surname and year match it
  - each entry's title, year, volume, issue and first page agree with the record,
    except fields the entry excuses with `nocheck = {field: reason; ...}`
  - every entry has its PDF, unless it is a book or says `nopdf = {reason}`, and
    every PDF has an entry
  - each PDF carries its entry's DOI or title on its first two pages
  - every annotation names an entry, and every quote is still found on its page
"""
import argparse
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

from . import bib, library, pdf, pointers, records, signin
from .store import Store, StoreChanged, me, new_id, now


def _store(args):
    root = Path(args.store) if args.store else Path.cwd()
    while not (root / "references.bib").exists():
        if root.parent == root:
            env = os.environ.get("PAPERSTORE")      # outside a store: the store the environment names
            if args.store or not env:
                sys.exit("not in a paper store: no references.bib here or above (use --store, or set PAPERSTORE)")
            root = Path(env)
            if not (root / "references.bib").exists():
                sys.exit(f"PAPERSTORE names {root}, which holds no references.bib")
            break
        root = root.parent
    s = Store(root)
    s.load()
    return s


def _excused(e):
    out = {}
    for part in e.fields.get("nocheck", "").split(";"):
        if ":" in part:
            f, why = part.split(":", 1)
            out[f.strip().lower()] = why.strip()
    return out


# ---- add / fetch -----------------------------------------------------------------------------

def _bare_doi(text):
    """A DOI without its doi.org or doi: prefix."""
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", text.strip(), flags=re.I)


@contextlib.contextmanager
def _staging(s):
    """A scratch folder inside the store's cache, gone on leaving."""
    s.cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=s.cache) as tmp:
        yield Path(tmp)


def _stage_pdf(e, src, tmp, force=False, fetched=False):
    """A copy of src and its thumbnail in tmp, checked to be the entry's paper: everything that takes
    time happens here, before the store is locked, and a refused file leaves nothing behind."""
    staged, thumb = tmp / "staged.pdf", tmp / "thumb.jpg"
    shutil.copyfile(src, staged)
    if not staged.read_bytes().startswith(b"%PDF"):
        sys.exit(f"{src} is not a PDF")
    try:
        problem = pdf.identity_problem(staged, e, tmp, fetched=fetched)
        pdf.thumbnail(staged, thumb)
    except (RuntimeError, ValueError, IndexError) as err:      # what a broken file raises
        sys.exit(f"{src} cannot be read as a PDF ({err}): not added")
    if problem and not force:
        sys.exit(problem.replace("staged.pdf", src.name) + "\nnot added; check the file, or pass --force if it is right")
    return staged, thumb


def _replace(place, data):
    """Give the file these bytes in one step: a write that fails leaves it as it was."""
    new = place.with_name(f".{place.name}.new")
    try:
        new.write_bytes(data)
        os.replace(new, place)
    finally:
        new.unlink(missing_ok=True)


# `pdf_from` = {<route or "by hand"> <date>[, seen <date>]}: where a PDF no person chose came from
def _today():
    return now()[:10]


def _mark_stamp(s, e, staged):
    """Warn of a download stamp in the entry's new PDF and record it (`stamp`); the address is never shown."""
    pages = pdf.download_stamp_pages(staged)
    if pages:
        where = f"page {pages[0]}" if len(pages) == 1 else "pages " + " and ".join(map(str, pages))
        print(f"WARNING: {where} of {s.pdf_path(e.key).name} carries a download stamp with an IP address: "
              "look before you share or push this store", file=sys.stderr)
        bib.set_field(e, "stamp", "ip-address")
    elif "stamp" in e.fields:
        bib.set_field(e, "stamp", "none")


def _mark_source(e, route):
    """Record on the entry where its new PDF came from; one a person gave has been looked at."""
    if route:
        bib.set_field(e, "pdf_from", f"{route.removeprefix('the ').lower()} {_today()}")
    elif "pdf_from" in e.fields:
        bib.set_field(e, "pdf_from", f"by hand {_today()}, seen {_today()}")


def _unseen(e):
    """Whether the entry's PDF was fetched and nobody has looked at it."""
    return "pdf_from" in e.fields and ", seen " not in e.fields["pdf_from"]


def _to_look_at(s):
    """One line for each PDF nobody has looked at, and for each that carries a download stamp."""
    out = []
    for e in s.entries:
        stamped = e.fields.get("stamp") == "ip-address"
        if not ((_unseen(e) or stamped) and (f := s.pdf(e)) and f.is_file()):
            continue
        why = [f"fetched from {e.fields['pdf_from']}, not looked at (then: paperstore seen {e.key})"] if _unseen(e) else []
        why += ["carries a download stamp with an IP address: look before sharing"] if stamped else []
        out.append(f"{e.key}: {e.fields['file']} " + "; ".join(why))
    return out


def cmd_seen(s, args):
    with s.lock():
        seen = s.bib_path.read_bytes()
        s.load()
        e = s.entry(args.key)
        if "pdf_from" not in e.fields:
            sys.exit(f"{e.key} has no fetched PDF to mark")
        if ", seen " not in e.fields["pdf_from"]:
            bib.set_field(e, "pdf_from", f"{e.fields['pdf_from']}, seen {_today()}")
            _commit(s, e.key, seen)
    print(f"{e.key}: {e.fields['pdf_from']}")


def _commit(s, key, seen, staged=None, src=None):
    """Move a staged PDF into place and save the bibliography, which held `seen` when it was loaded.
    Refused whole if the PDF's place is taken or the bibliography has changed since."""
    before = {}                                     # place -> what it held (None: nothing), to undo
    try:
        if staged:
            dest, thumb = s.pdf_path(key), s.thumbs / f"{key}.jpg"
            if dest.exists() and dest.resolve() != src.resolve():
                sys.exit(f"{s.pdf_field(key)} already exists: not replaced")
            moves = list(zip(staged, (dest, thumb)))
            if dest.exists():                       # the user's own file, already in its place
                moves = moves[1:]
            for new, place in moves:
                place.parent.mkdir(parents=True, exist_ok=True)
                held = place.read_bytes() if place.exists() else None
                os.replace(new, place)
                before[place] = held
        s.save(expect=seen)
    except BaseException as err:          # whatever stops the save, no file stays behind unlisted
        for place, held in before.items():
            if held is None:
                place.unlink()
            else:
                _replace(place, held)
        if isinstance(err, StoreChanged):
            sys.exit(str(err))
        raise


def _library_config(args):
    """The library's config for --library (which takes neither --pdf nor --force), else None."""
    if not args.library:
        return None
    if args.pdf or args.force:
        sys.exit("--library fetches and checks the PDF itself: it takes neither --pdf nor --force")
    return library.load_config()


def _fetch(s, e, doi, cfg, record, folder, by_hand):
    """The entry's PDF, fetched into folder, and its route; on a refusal say why on stderr and exit
    with its code."""
    try:
        return library.fetch(e, doi, cfg, record.get("publisher", "the publisher"), folder,
                             lambda line: print(line, flush=True))
    except signin.Expired as err:
        print(err.cause, file=sys.stderr)
        sys.exit(err.EXIT)
    except library.Refused as err:
        print(err, file=sys.stderr)
        if err.code == library.Refused.NOT_THE_PAPER:
            print(f"if you have the paper: paperstore {by_hand} --pdf FILE", file=sys.stderr)
        sys.exit(err.code)
    except signin.SetupError as err:
        sys.exit(str(err))


def _refuse_known(s, doi):
    """Exit if an entry already has this DOI."""
    key = next((e.key for e in s.entries if e.doi == doi.lower()), None)
    if key:
        sys.exit(f"{doi} is already in references.bib as {key} (a PDF for it: paperstore attach {key})")


def _new_key(s, c, asked):
    """The key a new entry gets in the store as it is now: the one asked for, if it can be, else one
    made from the record."""
    taken = [e.key for e in s.entries]
    if asked is None:
        return records.make_key(c, taken)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", asked):
        sys.exit(f"--key {asked!r}: a key is letters, digits, - and _ only")
    if re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d", asked):
        sys.exit(f"--key {asked}: Windows cannot name a file that")
    if asked.lower() in {k.lower() for k in taken}:
        sys.exit(f"--key {asked}: references.bib already has that key")
    return asked


def cmd_add(s, args):
    cfg = _library_config(args)
    doi = _bare_doi(args.doi)
    _refuse_known(s, doi)                           # both refusals come before anything is fetched
    if args.key:
        _new_key(s, {}, args.key)
    c = s.records().get(doi.lower()) or records.fetch(doi)
    key = _new_key(s, c, args.key)
    with_pdf = args.pdf or cfg
    if with_pdf and s.pdf_path(key).exists() and not (args.pdf and Path(args.pdf).resolve() == s.pdf_path(key).resolve()):
        sys.exit(f"{s.pdf_field(key)} already exists: not replaced")
    with _staging(s) as tmp:
        src, route = Path(args.pdf) if args.pdf else None, None
        if cfg:
            src, route = _fetch(s, records.make_entry(key, c), doi, cfg, c, tmp, f"add {doi}")
        staged = _stage_pdf(records.make_entry(key, c), src, tmp, args.force, fetched=bool(cfg)) if src else None
        with s.lock():
            seen = s.bib_path.read_bytes()
            s.load()                                # others may have written while we fetched
            _refuse_known(s, doi)
            key = _new_key(s, c, args.key)
            e = records.make_entry(key, c, pdf=s.pdf_field(key) if with_pdf else None)
            _mark_source(e, route)
            if staged:
                _mark_stamp(s, e, staged[0])
            s.entries = bib.insert(s.entries, e)
            _commit(s, key, seen, staged, src)
            s.save_records({**s.records(), doi.lower(): c})
    if cfg:
        print(f"filed {s.pdf_field(key)} via {route}")
    print(f"added {key}: {c.get('title', '')}" + ("" if with_pdf else "  (no PDF yet: save it as " + s.pdf_field(key) + ")"))
    print(e.raw)


def _entry_without_pdf(s, paper):
    """The entry that paper (a key or DOI) names, if it still lacks a PDF."""
    doi = _bare_doi(paper)
    if doi.startswith("10."):
        e = next((e for e in s.entries if e.doi == doi.lower()), None)
        if e is None:
            sys.exit(f"no entry with DOI {doi} in references.bib (a new paper: paperstore add)")
    else:
        e = s.entry(paper)
    old = s.pdf(e)
    if old and old.is_file():
        sys.exit(f"{e.key} already has a PDF")
    return e


def cmd_attach(s, args):
    cfg = _library_config(args)
    e = _entry_without_pdf(s, args.paper)
    # a file given from its own place in the store is taken as it is
    own = args.pdf and Path(args.pdf).resolve() == s.pdf_path(e.key).resolve()
    if s.pdf_path(e.key).exists() and not own:
        sys.exit(f"{e.key} already has a PDF")
    if cfg and not e.doi:
        sys.exit(f"{e.key} has no DOI to fetch by: use --pdf")
    with _staging(s) as tmp:
        src, route = Path(args.pdf) if args.pdf else None, None
        if cfg:
            src, route = _fetch(s, e, e.doi, cfg, s.records().get(e.doi, {}), tmp, f"attach {e.key}")
        staged = _stage_pdf(e, src, tmp, args.force, fetched=bool(cfg))
        with s.lock():
            seen = s.bib_path.read_bytes()
            s.load()                                # others may have written while we fetched
            e = _entry_without_pdf(s, e.key)
            field = s.pdf_field(e.key)
            try:
                bib.set_field(e, "file", field)     # raises before anything is filed
                _mark_source(e, route)
                _mark_stamp(s, e, staged[0])
            except ValueError as err:
                sys.exit(str(err))
            _commit(s, e.key, seen, staged, src)
    if cfg:
        print(f"filed {field} via {route}")
    print(f"attached {field} to {e.key}" + ("  (now remove its nopdf field)" if "nopdf" in e.fields else ""))


def cmd_library_login(args):
    try:
        library.login(library.load_config(), args.check)
    except library.Refused as err:
        print(err, file=sys.stderr)
        sys.exit(err.code)
    except signin.Expired as err:
        print(err.cause, file=sys.stderr)
        sys.exit(err.EXIT)
    except signin.SetupError as err:
        sys.exit(str(err))
    print("signed in to the library")


def cmd_fetch(s, args):
    recs, n, fetched = s.records(), 0, {}
    for e in s.entries:
        if e.doi and (args.refresh or e.doi not in recs):
            try:
                recs[e.doi] = fetched[e.doi] = records.fetch(e.doi)
                n += 1
                print("fetched", e.key, e.doi)
            except Exception as err:  # noqa: BLE001  a dead DOI is reported, not fatal
                print(f"  {e.key}: {e.doi} did not resolve ({err})")
    with s.lock():
        s.save_records({**s.records(), **fetched})      # keep what others wrote while we fetched
    print(f"{n} record(s) fetched")


# ---- check -----------------------------------------------------------------------------------

def _check_bib(s):
    out, recs = [], s.records()
    keys = [e.key.lower() for e in s.entries]
    out += [f"duplicate key {k}" for k in sorted({k for k in keys if keys.count(k) > 1})]
    for e in s.entries:
        if not e.doi:
            continue
        c = recs.get(e.doi)
        if c is None:
            out.append(f"{e.key}: record for {e.doi} not cached (run: paperstore fetch)")
            continue
        excused = _excused(e)
        if "key" not in excused:
            p = records.key_problem(e, c)
            if p:
                out.append(p)
        out += [p for p in records.field_problems(e, c) if p.split(":")[1].split()[0] not in excused]
    return out


def _check_files(s):
    out = []
    named = set()
    for e in s.entries:
        f = s.pdf(e)
        if f is None:
            if e.kind != "book" and "nopdf" not in e.fields:
                out.append(f"{e.key}: no PDF (add file = {{{s.pdf_field(e.key)}}}, or nopdf = {{reason}})")
            continue
        named.add(f.resolve())
        if not f.exists():
            out.append(f"{e.key}: {f.name} is missing")
        elif f.stem != e.key:
            out.append(f"{e.key}: its PDF is {f.name}; name it {e.key}.pdf")
        elif f.parent != s.pdf_dir:
            out.append(f"{e.key}: its PDF is not in the store's PDF folder; move it to {s.pdf_field(e.key)}")
        else:
            p = pdf.identity_problem(f, e, s.cache)
            if p and "identity" not in _excused(e):
                out.append(p)
    out += [f"{p.name}: no entry in references.bib" for p in sorted(s.pdf_dir.glob("*.pdf")) if p.resolve() not in named]
    return out


def _check_thumbs(s, fix):
    out = []
    pdfs = {p.stem: p for p in s.pdf_dir.glob("*.pdf")}
    for key, p in sorted(pdfs.items()):
        t = s.thumbs / f"{key}.jpg"
        if not t.exists():
            if fix:
                pdf.thumbnail(p, t)
                print(f"made thumbs/{key}.jpg")
            else:
                out.append(f"thumbs/{key}.jpg is missing (run: paperstore check --fix)")
    if s.thumbs.exists():
        for t in sorted(s.thumbs.glob("*.jpg")):
            if t.stem not in pdfs:
                if fix:
                    t.unlink()
                else:
                    out.append(f"thumbs/{t.name}: no {t.stem}.pdf (run: paperstore check --fix)")
    return out


def _check_figures(s, fix):
    """figures/<Key>/<id>.png for every box annotation, cut from the box it records
    (figures/index.json holds the page and box each was cut from, so a moved box
    is a stale picture); a picture with no box left is stale too."""
    out = []
    idx_path = s.figures / "index.json"
    index = json.loads(idx_path.read_text(encoding="utf-8")) if idx_path.exists() else {}
    want = {}
    for key, notes in s.all_notes().items():
        for n in notes:
            if n.get("kind") == "area" and n.get("rects") and n.get("page"):
                want[f"{key}/{n['id']}"] = {"page": n["page"], "rect": n["rects"][0]}
    entries = {e.key: e for e in s.entries}
    for ref, box in sorted(want.items()):
        png = s.figures / f"{ref}.png"
        if png.exists() and index.get(ref) == box:
            continue
        key = ref.split("/")[0]
        path = s.pdf(entries[key]) if key in entries else None
        if fix and path and path.exists():
            pdf.crop(path, box["page"], box["rect"], png)
            index[ref] = box
            print(f"made figures/{ref}.png")
        else:
            out.append(f"figures/{ref}.png is {'out of date' if png.exists() else 'missing'} (run: paperstore check --fix)")
    for png in sorted(s.figures.glob("*/*.png")) if s.figures.exists() else []:
        ref = f"{png.parent.name}/{png.stem}"
        if ref not in want:
            if fix:
                png.unlink()
                index.pop(ref, None)
                if not any(png.parent.iterdir()):
                    png.parent.rmdir()
            else:
                out.append(f"figures/{ref}.png: no such box (run: paperstore check --fix)")
    if fix and (index or idx_path.exists()):
        index = {r: b for r, b in index.items() if r in want}
        s.figures.mkdir(exist_ok=True)
        idx_path.write_text(json.dumps(dict(sorted(index.items())), indent=1) + "\n", encoding="utf-8", newline="\n")
    return out


def _anchor(s, key, n):
    """The anchor a note's quote has now: (hit, problem)."""
    path = s.pdf_path(key)
    q = n.get("quote") or {}
    hits = pdf.find(path, q["exact"], n.get("page"), q.get("prefix", ""), q.get("suffix", ""))
    if not hits and (q.get("prefix") or q.get("suffix")):
        hits = pdf.find(path, q["exact"], n.get("page"))
    if not hits:
        return None, f"{key}/{n['id']}: quote not found on page {n.get('page')}: {q['exact'][:60]!r}"
    if len(hits) > 1 and n.get("rects"):        # the occurrence nearest the stored boxes
        y = n["rects"][0][1]
        hits.sort(key=lambda h: abs(h["rects"][0][1] - y))
    return hits[0], None


def _check_notes(s, fix):
    out, keys = [], {e.key for e in s.entries}
    for key, notes in s.all_notes().items():
        if key not in keys:
            out.append(f"annotations/{key}.json: no entry {key}")
            continue
        if not s.pdf_path(key).exists():
            out.append(f"annotations/{key}.json: {key}.pdf is missing")
            continue
        ids = [n.get("id") for n in notes]
        out += [f"{key}: duplicate annotation id {i}" for i in sorted({i for i in ids if ids.count(i) > 1})]
        changed = False
        for n in notes:
            if n.get("kind", "quote") == "area":
                if not n.get("rects") or not 1 <= n.get("page", 0) <= pdf.page_count(s.pdf_path(key)):
                    out.append(f"{key}/{n['id']}: area note needs a page and rects")
                continue
            hit, problem = _anchor(s, key, n)
            if problem:
                out.append(problem)
                continue
            want = {"page": hit["page"], "rects": hit["rects"],
                    "quote": {**n["quote"], "prefix": hit["prefix"], "suffix": hit["suffix"]}}
            if any(n.get(k) != v for k, v in want.items()):
                if fix:
                    n.update(want)
                    changed = True
                elif n.get("page") != hit["page"] or not n.get("rects"):
                    out.append(f"{key}/{n['id']}: anchor out of date (run: paperstore check --fix)")
        if changed:
            s.save_notes(key, notes)
            print(f"re-anchored annotations in {key}")
    return out


def cmd_check(s, args):
    if args.fetched:
        if args.fix or args.live:
            sys.exit("check --fetched only lists: it takes neither --fix nor --live")
        print("\n".join(_to_look_at(s)) or "every fetched PDF has been looked at")
        return
    problems = _check_bib(s) + _check_files(s) + _check_thumbs(s, args.fix) + _check_notes(s, args.fix) + _check_figures(s, args.fix)
    if args.live:
        recs = s.records()
        for e in s.entries:
            if e.doi:
                try:
                    if records.fetch(e.doi) != recs.get(e.doi):
                        problems.append(f"{e.key}: the registry record changed; review it, then: paperstore fetch --refresh")
                except Exception as err:  # noqa: BLE001
                    problems.append(f"{e.key}: {e.doi} no longer resolves ({err})")
    n_notes = sum(len(v) for v in s.all_notes().values())
    for p in problems:
        print(p)
    if unseen := [e for e in s.entries if _unseen(e) and (f := s.pdf(e)) and f.is_file()]:
        print(f"{len(unseen)} fetched PDF(s) not looked at (paperstore check --fetched)")
    print(f"{len(s.entries)} entries, {len(list(s.pdf_dir.glob('*.pdf')))} PDFs, {n_notes} annotations: "
          + (f"{len(problems)} problem(s)" if problems else "all checks pass"))
    sys.exit(1 if problems else 0)


# ---- reading ---------------------------------------------------------------------------------

def cmd_search(s, args):
    rx = re.compile(args.pattern, 0 if args.case else re.I)
    hits = []
    for e in s.entries:
        if args.key and e.key.lower() != args.key.lower():
            continue
        f = s.pdf(e)
        if not f or not f.exists():
            continue
        for i, text in enumerate(pdf.pages_text(f, s.cache), 1):
            flat = re.sub(r"\s+", " ", text)
            for m in rx.finditer(flat):
                hits.append({"key": e.key, "page": i,
                             "text": flat[max(0, m.start() - args.context):m.end() + args.context]})
    if args.json:
        print(json.dumps(hits, indent=1, ensure_ascii=False))
        return
    for h in hits[:args.limit]:
        print(f"{h['key']} p.{h['page']}: …{h['text']}…")
    print(f"{len(hits)} match(es) in {len({h['key'] for h in hits})} paper(s)"
          + (f"; first {args.limit} shown" if len(hits) > args.limit else ""))


def cmd_text(s, args):
    e = s.entry(args.key)
    pages = pdf.pages_text(s.pdf(e), s.cache)
    for i, t in enumerate(pages, 1):
        if args.page and i != args.page:
            continue
        print(f"=== {e.key} p.{i} ===\n{t}")


def cmd_info(s, args):
    e = s.entry(args.key)
    f = s.pdf(e)
    info = {"key": e.key, "type": e.kind, **{k: v for k, v in e.fields.items() if k != "abstract"},
            "pdf": f.name if f and f.exists() else None,
            "pages": pdf.page_count(f) if f and f.exists() else None,
            "annotations": s.notes(e.key), "link": s.link(e.key)}
    if args.json:
        print(json.dumps(info, indent=1, ensure_ascii=False))
        return
    for k in ("key", "type", "title", "author", "date", "journaltitle", "doi", "pdf", "pages", "link"):
        if info.get(k):
            print(f"{k:>12}: {info[k]}")
    for n in info["annotations"]:
        print(_line(e.key, n))


# ---- annotations -----------------------------------------------------------------------------

def _line(key, n):
    what = (n.get("quote") or {}).get("exact") or "[box" + (": " + n["label"] if n.get("label") else "") + "]"
    tags = " ".join("#" + t for t in n.get("tags", []))
    val = n.get("value")
    val = f" = {val.get('number')} {val.get('unit', '')}".rstrip() if val else ""
    return (f"{key}/{n['id']} p.{n.get('page')} [{n.get('status', 'unchecked')}] {n.get('creator', '')}: "
            f"\"{what[:90]}\"{val} {tags}" + (f"\n      {n['note']}" if n.get("note") else ""))


def cmd_annotate(s, args):
    e = s.entry(args.key)
    path = s.pdf(e)
    if not path or not path.exists():
        sys.exit(f"{e.key} has no PDF to annotate")
    if args.area or args.figure:
        if not args.page:
            sys.exit("a box needs --page")
        if args.figure:
            figs = pdf.figures(path, args.page)
            if not 1 <= args.figure <= len(figs):
                sys.exit(f"page {args.page} has {len(figs)} figure image(s)")
            rect = figs[args.figure - 1]
        else:
            rect = [float(v) for v in args.area.split(",")]
        n = {"id": new_id(), "created": now(), "creator": args.by or me(), "kind": "area", "page": args.page,
             "rects": [rect], "note": args.note or "", "tags": args.tag or [], "status": "unchecked"}
        if args.quote:
            n["label"] = args.quote
        s.save_notes(e.key, s.notes(e.key) + [n])
        print(_line(e.key, n))
        print(s.link(e.key, n["id"]))
        return
    if not args.quote:
        sys.exit("give the quote, or --area/--figure with --page for a box")
    hits = pdf.find(path, args.quote, args.page, args.prefix or "", args.suffix or "")
    if not hits:
        sys.exit(f"not found in {e.key}" + (f" on page {args.page}" if args.page else "")
                 + "; copy the quote exactly, or try: paperstore search")
    if len(hits) > 1 and args.occurrence is None:
        sys.exit(f"{len(hits)} matches, on pages {sorted({h['page'] for h in hits})}: "
                 "lengthen the quote, give --page, or pick one with --occurrence N (1-based)")
    hit = hits[(args.occurrence or 1) - 1]
    n = {"id": new_id(), "created": now(), "creator": args.by or me(), "kind": "quote",
         "page": hit["page"], "quote": {"exact": args.quote, "prefix": hit["prefix"], "suffix": hit["suffix"]},
         "rects": hit["rects"], "note": args.note or "", "tags": args.tag or [], "status": "unchecked"}
    if args.value is not None:
        n["value"] = {"number": args.value, **({"unit": args.unit} if args.unit else {}),
                      **({"what": args.what} if args.what else {})}
    notes = s.notes(e.key) + [n]
    s.save_notes(e.key, notes)
    print(_line(e.key, n))
    print(s.link(e.key, n["id"]))


def cmd_notes(s, args):
    out = []
    for key, notes in s.all_notes().items():
        if args.key and key.lower() != args.key.lower():
            continue
        for n in notes:
            if args.tag and args.tag not in n.get("tags", []):
                continue
            if args.status and n.get("status", "unchecked") != args.status:
                continue
            if args.by and n.get("creator") != args.by:
                continue
            if args.grep and not re.search(args.grep, json.dumps(n, ensure_ascii=False), re.I):
                continue
            out.append({"key": key, **n, "link": s.link(key, n["id"])})
    if args.json:
        print(json.dumps(out, indent=1, ensure_ascii=False))
        return
    for n in out:
        print(_line(n["key"], n))
    print(f"{len(out)} annotation(s)")


def cmd_set(s, args):
    notes = s.notes(args.key)
    n = next((n for n in notes if n["id"] == args.id), None)
    if n is None:
        sys.exit(f"no annotation {args.id} on {args.key}")
    if args.delete:
        notes.remove(n)
        s.save_notes(args.key, notes)
        print(f"deleted {args.key}/{args.id}")
        return
    if args.status:
        n["status"] = args.status
    if args.note is not None:
        n["note"] = args.note
    if args.tag:
        n["tags"] = args.tag
    n["modified"] = now()
    s.save_notes(args.key, notes)
    print(_line(args.key, n))


def cmd_link(s, args):
    print(s.link(s.entry(args.key).key, args.id))


# ---- pointers --------------------------------------------------------------------------------

def cmd_cite(s, args):
    out, bad = [], []
    for text in args.pointer:
        try:
            out.append(pointers.record(s, pointers.parse(text)))
        except pointers.Unresolved as err:
            bad.append(str(err))
    if bad:
        sys.exit("\n".join(bad))
    if args.json:
        print(json.dumps(out, indent=1, ensure_ascii=False))
        return
    for i, r in enumerate(out):
        if i:
            print()
        print(r["pointer"])
        rows = [("authors", "; ".join(r["authors"])), ("year", r["year"]), ("title", r["title"]), ("doi", r["doi"] or "none")]
        if "page" in r:
            v = r["value"]
            rows += [("page", f"p.{r['page']}"),
                     ("quote", f'"{r["quote"]}"' if r["quote"] else "[box" + (f": {r['label']}" if r["label"] else "") + "]"),
                     ("value", f"{v.get('number')} {v.get('unit', '')}".rstrip() if v else None),
                     ("status", r["status"]), ("link", r["link"])]
        for name, value in rows:
            if value:
                print(f"{name:>10}: {value}")


def cmd_pointers(s, args):
    texts = []
    for name in args.file:
        try:
            texts.append((name, Path(name).read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError) as err:
            print(f"cannot read {name}: {err}", file=sys.stderr)
            sys.exit(2)                       # could not check: not a finding
    total, kinds, rows = 0, [], []
    for name, text in texts:
        count, findings = pointers.scan(s, text)
        total += count
        for f in findings:
            kinds.append(f.kind)
            rows.append({"file": name, "line": f.line, "kind": f.kind, "message": f.message, "write": f.write})
            if not args.json:
                print(f"{name}:{f.line}: {f.message}")
    free = kinds.count("free-text")
    if args.json:
        print(json.dumps({"pointers": total, "files": len(texts), "unresolved": kinds.count("unresolved"),
                          "free_text": free, "findings": rows}, ensure_ascii=False, indent=1))
    else:
        print(f"{total} pointer(s) in {len(texts)} file(s): {kinds.count('unresolved')} unresolved, "
              f"{free} free-text citation(s) without a pointer"
              + (" (not a failure without --strict)" if free and not args.strict else ""))
    sys.exit(1 if len(kinds) > free or (args.strict and free) else 0)


def cmd_find(s, args):
    wanted, hits = pointers.find(s, args.words)
    if not wanted:
        sys.exit("give at least one word to look for")
    if not hits:
        sys.exit(f"no work in the store matches {' '.join(wanted)!r} in its key, authors, title or year")
    for n, e in hits[:args.limit]:
        print(f"cite:{e.key}  [{n}/{len(wanted)} words]  {pointers.tidy(e.fields.get('title', ''))}")
        if args.passages:
            for note in s.notes(e.key):
                print(f"    cite:{e.key}/{note['id']} p.{note.get('page')} {pointers.passage_text(note)}")
    print(f"{len(hits)} work(s) match" + (f"; best {args.limit} shown" if len(hits) > args.limit else ""))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="paperstore", description=__doc__.split("\n")[0])
    ap.add_argument("--store", help="the store folder (default: here or above)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    library_help = ("fetch the PDF: open copies, then your library (exit 0 filed, 75 sign in again, 76 no copy, "
                    "77 publisher refused, 78 not the paper, 79 unreachable)")
    force_help = "file the PDF even if its first pages do not show the DOI or title"

    # allow_abbrev=False: these commands act, so a mistyped option is refused, not guessed at
    a = sub.add_parser("add", help="add a paper by DOI", allow_abbrev=False)
    a.add_argument("doi")
    a.add_argument("--pdf", help="its PDF, copied in as <Key>.pdf")
    a.add_argument("--library", action="store_true", help=library_help)
    a.add_argument("--key", help="override the generated key")
    a.add_argument("--force", action="store_true", help=force_help)

    a = sub.add_parser("attach", help="file a PDF into an entry that has none", allow_abbrev=False)
    a.add_argument("paper", help="its key or DOI")
    how = a.add_mutually_exclusive_group(required=True)
    how.add_argument("--pdf", help="its PDF, copied in as <Key>.pdf")
    how.add_argument("--library", action="store_true", help=library_help)
    a.add_argument("--force", action="store_true", help=force_help)

    a = sub.add_parser("library-login", help="sign in to your library", allow_abbrev=False)
    a.add_argument("--check", action="store_true", help="no window: exit 0 if signed in, 75 if not")

    a = sub.add_parser("fetch", help="cache DOI records")
    a.add_argument("--refresh", action="store_true")

    a = sub.add_parser("check", help="check the store", allow_abbrev=False)
    a.add_argument("--fix", action="store_true", help="re-anchor annotations whose boxes or context moved; make missing thumbnails")
    a.add_argument("--live", action="store_true", help="also refetch every record and compare")
    a.add_argument("--fetched", action="store_true", help="only list the fetched PDFs nobody has looked at and those with a download stamp (no checks)")

    a = sub.add_parser("seen", help="mark a fetched PDF as looked at", allow_abbrev=False)
    a.add_argument("key")

    a = sub.add_parser("search", help="regex search over every paper's text")
    a.add_argument("pattern")
    a.add_argument("-k", "--key")
    a.add_argument("--case", action="store_true", help="case-sensitive")
    a.add_argument("--context", type=int, default=80)
    a.add_argument("--limit", type=int, default=50)
    a.add_argument("--json", action="store_true")

    a = sub.add_parser("text", help="print a paper's text")
    a.add_argument("key")
    a.add_argument("-p", "--page", type=int)

    a = sub.add_parser("info", help="a paper's entry and annotations")
    a.add_argument("key")
    a.add_argument("--json", action="store_true")

    a = sub.add_parser("annotate", help="anchor a quote and note it")
    a.add_argument("key")
    a.add_argument("quote", nargs="?", help="text exactly as in the paper (spacing, case and line-end hyphens may differ); with a box, its label")
    a.add_argument("--area", help="a box instead of a quote: x0,y0,x1,y1 as page fractions from the top left")
    a.add_argument("--figure", type=int, help="a box around the Nth figure image on --page")
    a.add_argument("-p", "--page", type=int)
    a.add_argument("-n", "--note")
    a.add_argument("-t", "--tag", action="append")
    a.add_argument("--value", type=float, help="the number this quote reports")
    a.add_argument("--unit")
    a.add_argument("--what", help="the quantity, e.g. CTR")
    a.add_argument("--prefix", help="text just before, to pick one of several matches")
    a.add_argument("--suffix", help="text just after")
    a.add_argument("--occurrence", type=int)
    a.add_argument("--by", help="creator (default: git user.name)")

    a = sub.add_parser("notes", help="list annotations")
    a.add_argument("-k", "--key")
    a.add_argument("-t", "--tag")
    a.add_argument("--status", choices=["unchecked", "verified", "disputed"])
    a.add_argument("--by")
    a.add_argument("--grep")
    a.add_argument("--json", action="store_true")

    a = sub.add_parser("set", help="change an annotation")
    a.add_argument("key")
    a.add_argument("id")
    a.add_argument("--status", choices=["unchecked", "verified", "disputed"])
    a.add_argument("-n", "--note")
    a.add_argument("-t", "--tag", action="append")
    a.add_argument("--delete", action="store_true")

    a = sub.add_parser("link", help="viewer URL")
    a.add_argument("key")
    a.add_argument("id", nargs="?")

    a = sub.add_parser("cite", help="the work or passage a pointer names")
    a.add_argument("pointer", nargs="+", help="Key or Key/id, with or without cite:")
    a.add_argument("--json", action="store_true")

    a = sub.add_parser("pointers", help="check the cite:Key pointers in text files")
    a.add_argument("file", nargs="+")
    a.add_argument("--strict", action="store_true", help="fail on a free-text citation too")
    a.add_argument("--json", action="store_true", help="the counts and findings as one JSON object")
    a.epilog = ("exit 0: every pointer resolves; 1: a pointer does not resolve (or, with --strict, a free-text "
                "citation); 2: could not check (no store, an unreadable store or file, bad usage)")

    a = sub.add_parser("find", help="look up the pointer for a work")
    a.add_argument("words", nargs="+")
    a.add_argument("--passages", action="store_true", help="add each annotation as cite:Key/id")
    a.add_argument("--limit", type=int, default=10)

    args = ap.parse_args(argv)
    if args.cmd == "library-login":       # the user's library, not a store's
        if args.store:
            ap.error("library-login takes no --store")
        cmd_library_login(args)
        return
    if args.cmd == "pointers":            # its exit 1 means a finding, so a store that cannot be read is 2
        try:
            s = _store(args)
        except SystemExit as ex:
            print(ex.code, file=sys.stderr)
            sys.exit(2)
        except Exception as ex:
            print(f"cannot read the store: {type(ex).__name__}: {ex}", file=sys.stderr)
            sys.exit(2)
    else:
        s = _store(args)
    globals()["cmd_" + args.cmd](s, args)


if __name__ == "__main__":
    main()
