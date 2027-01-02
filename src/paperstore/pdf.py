"""PDF text: extraction, search, the identity check, and anchoring a quote to its boxes.

A quote is matched with case, spacing, line-end hyphens, ligatures and dash
variants ignored, since those are what differ between a PDF's text layer and
a quote copied or typed from it. Boxes are fractions of the page (0..1 from the
top left), so the viewer can draw them at any zoom without knowing the
PDF's coordinate system.
"""
import hashlib
import html
import json
import re
import unicodedata

import pymupdf

DASHES = dict.fromkeys(map(ord, "‐‑‒–—−­"), "-")
QUOTES = dict.fromkeys(map(ord, "‘’‚′"), "'") | dict.fromkeys(map(ord, "“”„″"), '"')


def norm(s):
    """Text as matched: compatibility forms (ligatures, superscripts) folded, dashes and
    quotes unified, lower case, no whitespace."""
    s = unicodedata.normalize("NFKC", s).translate(DASHES).translate(QUOTES).lower()
    s = re.sub(r"-\s*\n\s*", "", s)          # a hyphen that ended a line in a copied quote
    return re.sub(r"\s+", "", s)


def sha(path):
    return hashlib.sha1(path.read_bytes()).hexdigest()


def pages_text(path, cache_dir):
    """[page text], cached by the file's hash so search stays fast."""
    cache = cache_dir / "text" / (path.stem + ".json")
    digest = sha(path)
    if cache.exists():
        data = json.loads(cache.read_text(encoding="utf-8"))
        if data.get("sha") == digest:
            return data["pages"]
    with pymupdf.open(path) as doc:
        pages = [p.get_text() for p in doc]
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"sha": digest, "pages": pages}), encoding="utf-8")
    return pages


# What follows is the check of a FETCHED file, which no person chose: the largest type on its first
# page must be the record's title, whole. Nothing else on the page counts: a comment, a contents
# list or a reference list also shows the title.

# a kind of work that is about another one
KIND = (r"(?:erratum|errata|corrigend(?:um|a)|corrections?|retract(?:ion|ed)|addend(?:um|a)|"
        r"repl(?:y|ies)|response|comments?|supporting|supplement(?:al|ary)?)\b")
# a subtitle that makes the title another work's
OTHER_SUBTITLE = re.compile(r"\W*(?:(?:a|an|the|authors?\W?s?)\s+)*(?:" + KIND + r"|part\s+(?:\d+|[ivx]+)\b)", re.I)
# a line that is only this says what the file is, whatever title it carries
KIND_LINE = re.compile(r"(?:erratum|errata|corrigend(?:um|a)|corrections?|retract(?:ion|ed)|addend(?:um|a)|comments?|reply|"
                       r"response|(?:electronic )?(?:supporting|supplementa(?:ry|l))(?: online)? "
                       r"(?:information|materials?|data))\W*", re.I)
LABEL = re.compile(r"(?:^|(?<=\s))\[(?!\s*" + KIND + r")[^\W\d_]+(?: [^\W\d_]+){0,2}\](?=\s|$)", re.I)    # [Invited]
COLON = re.compile(r":\s")
ANY_DOI = re.compile(r"\b10\.\d{4,9}/\S")
MARKUP = re.compile(r"</?(?:i|b|u|em|strong|sup|sub|scp|sc|tt|inf|span|title|math|mi|mn|mo|mrow|msub|msup|mtext|"
                    r"(?:mml|jats|ce):[\w-]+)(?:\s[^<>]*)?/?>", re.I)


def _greek(command):
    """The Greek letter a LaTeX command names; any other command sets no letter."""
    name = command[1]
    try:
        case = "CAPITAL" if name[0].isupper() else "SMALL"
        return unicodedata.lookup(f"GREEK {case} LETTER {name.upper()}")
    except KeyError:
        return ""


def _letters(text):
    """A title as its letters and digits of any script: markup, LaTeX, accents, case, spacing and
    punctuation are what differ between a record and the page."""
    text = MARKUP.sub("", html.unescape(html.unescape(str(text))))
    text = re.sub(r"\\times(?![a-zA-Z])|×", "x", text).replace("&", " and ")
    text = re.sub(r"\\.", "", re.sub(r"\\([a-zA-Z]+)", _greek, text))
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return "".join(re.findall(r"[^\W_]+", text.casefold()))


def _title_forms(text):
    """(the whole title, the part before a subtitle's colon or None), both as _letters gives them."""
    text = LABEL.sub("", unicodedata.normalize("NFKC", text).strip()).strip()
    head, *tail = COLON.split(text, maxsplit=1)
    if not tail or OTHER_SUBTITLE.match(tail[0]) or OTHER_SUBTITLE.match(head):
        return _letters(text), None
    return _letters(text), _letters(head)


def _title_block(page):
    """The page's title as set: its first run of lines in the largest type, with and without the
    footnote marks of one or two characters. Where the whole page is one size, type marks out no
    title, and it is the first text block. Turned text (a margin stamp) and single letters (a
    drop capital) are not titles."""
    lines = []                                                     # (block number, size, spans)
    for number, block in enumerate(page.get_text("dict")["blocks"]):
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            if line["dir"][0] > 0.9 and len("".join(s["text"] for s in spans).strip()) > 1:
                lines.append((number, max(s["size"] for s in spans), line["spans"]))
    if not lines:
        return "", ""
    largest = max(size for _, size, _ in lines) - 0.5
    first = next(i for i, (_, size, _) in enumerate(lines) if size >= largest)
    run = [lines[first]]
    flat = all(size >= largest for _, size, _ in lines)
    for number, size, spans in lines[first + 1:]:
        if (number != run[0][0]) if flat else (size < largest):
            break
        run.append((number, size, spans))
    whole, bare = [], []
    for _, size, spans in run:
        texts = [s["text"] for s in spans]
        whole.append("".join(texts))
        bare.append("".join(
            t for i, (s, t) in enumerate(zip(spans, texts))
            if not (i and texts[i - 1][-1:].strip() and (s["flags"] & pymupdf.TEXT_FONT_SUPERSCRIPT or s["size"] < 0.85 * size)
                    and 0 < sum(c.isalnum() for c in t) <= 2)))
    return "\n".join(whole), "\n".join(bare)


def _is_titled(page, title):
    """Whether the page's title is `title`, allowing a subtitle after a colon on one side."""
    whole, head = _title_forms(title)
    for block in _title_block(page):
        found, found_head = _title_forms(block)
        if found and (found in (whole, head) or found_head == whole):
            return True
    return False


def _states_doi(text, doi):
    """Whether text holds this DOI (possibly broken over lines) with no letter or digit after it."""
    text = unicodedata.normalize("NFKC", text).translate(DASHES)
    return bool(doi) and bool(re.search(r"\s*".join(map(re.escape, doi)) + r"(?![^\W_])", text, re.I))


def _fetched_problem(path, entry):
    """Why a fetched file may not be the entry's paper, or None."""
    title = entry.fields.get("title", "")
    if not _letters(title):
        return "could not check it: the entry has no title to compare"
    with pymupdf.open(path) as doc:
        page = doc[0]
        cover_has_doi = _states_doi(page.get_text(), entry.doi)
        if not _is_titled(page, title):
            # a repository's cover sheet states the DOI, and the paper starts on the next page
            if not (cover_has_doi and len(doc) > 1 and _is_titled(doc[1], title)):
                return "the largest type on its first page is not its title"
            page = doc[1]
        text = page.get_text()
    if entry.doi and not cover_has_doi and not _states_doi(text, entry.doi) and ANY_DOI.search(text):
        return "its title page states another DOI"
    if not re.search(KIND, title, re.I) and any(KIND_LINE.fullmatch(line.strip()) for line in text.split("\n")):
        return "its title page says it is a supplement, correction or comment"
    return None


def identity_problem(path, entry, cache_dir, fetched=False):
    """Why this PDF may not be the entry's paper, or None. A file a person gave must carry the DOI or
    the start of the title on its first two pages; a `fetched` one is held to _fetched_problem."""
    pages = pages_text(path, cache_dir)
    if not pages:
        return f"{path.name}: no pages"
    head = "\n".join(pages[:2])
    if not head.strip():
        return f"{path.name}: no text layer on its first pages (a scan?); cannot check it is {entry.key}"
    if fetched:
        why = _fetched_problem(path, entry)
        return f"{path.name}: may not be {entry.key}: {why}" if why else None
    if entry.doi and norm(entry.doi) in norm(head):
        return None
    from .bib import plain
    title, text = plain(entry.fields.get("title", ""))[:40], plain(head)
    if title and title in text:
        return None
    if title and len(title) >= 20 and _near(title, text):   # a scan's OCR misreads a letter or two
        return None
    return f"{path.name}: neither the DOI nor the title of {entry.key} is on its first two pages"


def _near(title, text, ratio=0.9):
    """Whether text holds the title with at most a tenth of its letters misread."""
    from difflib import SequenceMatcher
    n = len(title)
    return any(SequenceMatcher(None, title, text[i:i + n]).ratio() >= ratio for i in range(max(1, len(text) - n + 1)))


# ---- anchoring -------------------------------------------------------------------------------

def _stream(page):
    """The page's words as one normalised string, and for each of its characters the
    index of the word it came from."""
    words = page.get_text("words")
    chars, owner = [], []
    for i, w in enumerate(words):
        t = w[4]
        nxt = words[i + 1] if i + 1 < len(words) else None
        line_end = nxt is None or (nxt[5], nxt[6]) != (w[5], w[6])
        if line_end and t.translate(DASHES).endswith("-") and nxt and nxt[4][:1].islower():
            t = t[:-1]                          # detec- / tor reads as detector
        n = norm(t)
        chars.append(n)
        owner += [i] * len(n)
    return words, "".join(chars), owner


def _boxes(page, words, idx):
    """One box per line spanned by the words idx, as page fractions."""
    W, H = page.rect.width, page.rect.height
    lines = {}
    for i in idx:
        x0, y0, x1, y1, _, b, l, _ = words[i]
        r = lines.setdefault((b, l), [x0, y0, x1, y1])
        r[:] = [min(r[0], x0), min(r[1], y0), max(r[2], x1), max(r[3], y1)]
    return [[round(r[0] / W, 4), round(r[1] / H, 4), round(r[2] / W, 4), round(r[3] / H, 4)]
            for r in lines.values()]


def _context(words, idx, before):
    """About eight words either side of a match, for the prefix and suffix selectors."""
    if before:
        return " ".join(w[4] for w in words[max(0, idx[0] - 8):idx[0]])
    return " ".join(w[4] for w in words[idx[-1] + 1:idx[-1] + 9])


def find(path, quote, page=None, prefix="", suffix=""):
    """Every place quote occurs: [{page (1-based), rects, prefix, suffix}]. With prefix or
    suffix given, only the occurrences whose surroundings fit them."""
    q = norm(quote)
    if len(q) < 3:
        raise ValueError("quote too short to anchor")
    hits = []
    with pymupdf.open(path) as doc:
        for pno in ([page - 1] if page else range(doc.page_count)):
            if not 0 <= pno < doc.page_count:
                raise ValueError(f"{path.stem} has {doc.page_count} pages, not {page}")
            p = doc[pno]
            words, s, owner = _stream(p)
            for m in re.finditer(re.escape(q), s):
                idx = sorted(set(owner[m.start():m.end()]))
                pre, suf = _context(words, idx, True), _context(words, idx, False)
                if prefix and not norm(pre).endswith(norm(prefix)[-20:]):
                    continue
                if suffix and not norm(suf).startswith(norm(suffix)[:20]):
                    continue
                hits.append({"page": pno + 1, "rects": _boxes(p, words, idx), "prefix": pre, "suffix": suf})
    return hits


def figures(path, page):
    """The image boxes on a page, as page fractions: where the figures are, for boxing one."""
    with pymupdf.open(path) as doc:
        p = doc[page - 1]
        W, H = p.rect.width, p.rect.height
        out = []
        for img in p.get_images(full=True):
            for r in p.get_image_rects(img[0]):
                if r.width * r.height > 0.01 * W * H:
                    out.append([round(r.x0 / W, 4), round(r.y0 / H, 4), round(r.x1 / W, 4), round(r.y1 / H, 4)])
        return out


def crop(path, page, rect, out, dpi=200):
    """A box (page fractions) as a PNG: the picture a box annotation marks."""
    with pymupdf.open(path) as doc:
        p = doc[page - 1]
        W, H = p.rect.width, p.rect.height
        x0, y0, x1, y1 = rect
        pix = p.get_pixmap(clip=pymupdf.Rect(x0 * W, y0 * H, x1 * W, y1 * H), dpi=dpi)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(pix.tobytes("png"))


def thumbnail(path, out, width=240):
    """The first page as a small JPEG, for the viewer's library."""
    with pymupdf.open(path) as doc:
        p = doc[0]
        pix = p.get_pixmap(matrix=pymupdf.Matrix(width / p.rect.width, width / p.rect.width))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(pix.tobytes("jpeg", jpg_quality=70))


def page_count(path):
    with pymupdf.open(path) as doc:
        return doc.page_count
