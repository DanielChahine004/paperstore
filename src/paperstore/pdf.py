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

NOT_THERE = "its title is not on the first page"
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


# a reference list's heading, or its first numbered item
REFERENCES = re.compile(r"^\s*(?:(?:\d+\.?\s*)?(?:references|bibliography)\s*$|\[1\]\s)", re.I | re.M)


ABSTRACT = re.compile(r"^\s*a\s?bstract\b", re.I | re.M)
SHORT_TITLE = 20        # a title with fewer letters and digits than this does not identify a paper by itself
# what, just before a title, says the file is another work about it (compared as letters only)
OTHER_WORK = re.compile(r"(commenton|(erratum|corrigendum|correction)(to|for|on)?|replyto|"
                        r"(support|supporting|supplementary)(information|material)(for|to)?)$")
MARKUP = re.compile(r"</?(?:i|b|u|em|strong|sup|sub|scp|sc|tt|inf|span|(?:mml|jats):\w+)(?:\s[^<>]*)?/?>", re.I)


def _words(text):
    """(text as its letters and digits of any script, the positions in it where a word starts or ends)."""
    text = MARKUP.sub("", html.unescape(str(text)))
    text = re.sub(r"\\[a-zA-Z]+|\\.", "", text)                       # LaTeX commands in a bib title
    text = re.sub(r"-\s*\n\s*", "", text.replace("\xad", ""))          # words hyphenated over a line
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    words = re.findall(r"[^\W_]+", text.casefold())
    ends, at = {0}, 0
    for w in words:
        at += len(w)
        ends.add(at)
    return "".join(words), ends


def _title_problem(title, page, has_doi):
    """Why this page does not show that the file is the work titled `title` (as _words gives it), or
    None. `has_doi`: the entry's own DOI is on the first page."""
    text, ends = _words(page)
    heading = ABSTRACT.search(page)
    abstract = len(_words(page[:heading.start()])[0]) if heading else len(text)
    why = NOT_THERE
    for m in re.finditer(f"(?={re.escape(title)})", text):
        start = m.start()
        if start not in ends or start + len(title) not in ends:        # "Part I" inside "Part II"
            continue
        other = OTHER_WORK.search(text[:start])
        if other and other.start() in ends:
            why = "the page names another work about this title (comment, erratum, supplement)"
        elif len(title) < SHORT_TITLE and not has_doi:
            why = "its title is too short to identify it, and its DOI is not on the first page"
        elif start >= abstract and not has_doi:
            why = "its title appears only in or after the abstract, and its DOI is not on the first page"
        else:
            return None
    # with the paper's own DOI there, the start of a long title (or a scan's misread one) is enough
    if has_doi and why == NOT_THERE and len(title) >= SHORT_TITLE and (title[:40] in text or _near(title[:40], text)):
        return None
    return why


def _fetched_problem(pages, entry):
    """Why a file no person chose may not be the entry's paper, or None. Citing a paper is not being
    it, so reference lists do not count, and too little to compare is a refusal."""
    title = _words(entry.fields.get("title", ""))[0]
    if not title:
        return "could not check it: the entry has no title to compare"
    first = REFERENCES.split(pages[0])[0]
    has_doi = bool(entry.doi) and norm(entry.doi) in norm(first)
    why = _title_problem(title, first, has_doi)
    # a repository's cover sheet states the DOI, and the paper starts on the next page
    if why == NOT_THERE and has_doi and len(pages) > 1:
        why = _title_problem(title, REFERENCES.split(pages[1])[0], has_doi)
    return why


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
        why = _fetched_problem(pages, entry)
        return f"{path.name}: may not be {entry.key}: {why}" if why else None
    if entry.doi and norm(entry.doi) in norm(head):
        return None
    from .bib import plain
    whole = _words(entry.fields.get("title", ""))[0]
    title, text = plain(entry.fields.get("title", ""))[:40], plain(head)
    # plain() keeps ASCII alone: what is left of a short or non-Latin title identifies nothing
    enough = len(title) >= 8 and len(title) >= min(40, len(whole)) / 2
    if enough and title in text:
        return None
    if enough and len(title) >= SHORT_TITLE and _near(title, text):   # a scan's OCR misreads a letter or two
        return None
    if len(whole) >= SHORT_TITLE and whole in _words(head)[0]:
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
