# paperstore

**▶ [Open the viewer](https://danielchahine004.github.io/paperstore/)** · [demo, no sign-in](https://danielchahine004.github.io/paperstore/?demo) · [use it for your own papers](#your-own-store)

Your papers as a git repository: the PDFs, the bibliography, and notes anchored
to the exact words or box on the page they came from. A command-line tool
checks every entry against its DOI and every quote against its PDF, and a web
viewer opens it all from any device, with "Sign in with GitHub".

Built so that a person and a coding agent can work from the same library: an
annotation is a JSON file the agent can write, and its quote has to be found on
its page for the store to pass `check`, so a number cited from a paper can be
traced to the place that says it.

## The store

Any git repository (private, if the PDFs are under copyright) laid out as:

    references.bib            biblatex; each entry's `file` names its PDF
    <Key>.pdf                 one per entry, named by its key
    records.json              the doi.org record of every DOI, cached
    annotations/<Key>.json    quotes, boxes, notes, tags, values, status
    figures/<Key>/<id>.png    each box's picture, cut by check --fix (for notes and maps)
    paperstore.toml           optional: viewer = "https://you.github.io/paperstore/",
                              and pdfs = "pdfs" to keep the PDFs in pdfs/<Key>.pdf

## The tool

    uv tool install git+https://github.com/DanielChahine004/paperstore
    cd my-papers

    paperstore add 10.1088/1361-6560/ac72f2 --pdf ~/Downloads/paper.pdf
    paperstore check                    # entries, PDFs and quotes all hold
    paperstore search "CTR of [0-9]+ ps"
    paperstore annotate Carra2022 "a CTR of 214 ps" --value 214 --unit ps -t timing -n "why it matters"
    paperstore notes -t timing --json   # for scripts and agents

`add` fetches the DOI's record, makes an `AuthorYear` key and a biblatex entry,
and refuses a PDF whose first pages show neither that DOI nor that title.
`check` holds that each key's surname and year, and each entry's title, year,
volume and first page, agree with the record (an entry can excuse a field with
`nocheck = {field: reason}`); that every entry has its PDF (books and
`nopdf = {reason}` excepted); and that every quote is still on its page.
`check --fix` re-anchors notes whose boxes moved. `paperstore --help` has the rest.

## Fetching the PDF

    paperstore add DOI --library           # a new entry with its PDF
    paperstore attach KEY --library        # the PDF for an entry that has none (or --pdf FILE)
    paperstore library-login               # sign in to your library, in a window
    paperstore library-login --check       # exit 0 signed in, 75 not

Open copies are tried first (arXiv, PubMed Central, Unpaywall, OpenAlex), then your library's
proxy. Copy `library.toml.example` to `~/.config/paperstore/library.toml` and fill it in: either
`proxy` (a `login?url={url}` prefix) or `rewrite` (the suffix of a proxy that serves
`publisher-example-org.<suffix>`), and `login_hosts` if signing in happens on another host. The
browser needs Playwright (`pip install playwright && playwright install chromium`), and the
library route needs Linux or macOS. You sign in yourself; paperstore never sees a password or
cookie. The profile folder holds your session: keep it out of repositories and backups.

One DOI per call, library fetches at least 5 s apart, and a refusal or bot check ends the
attempt: follow your library's and the publisher's terms. The publisher's PDF is found from the
page's `citation_pdf_url`, else from a rule for IEEE Xplore, ScienceDirect, Springer, IOP or
Wiley (AIP only by the former). Exit codes: 0 filed; 75 sign in again; 76 no copy on any route;
77 publisher refused or no rule for it; 78 the file is not the paper; 79 something could not be
reached. A refusal saves nothing. Requests name paperstore and its version (the browser sends its own
User-Agent), and one file is capped at 150 MB and 180 s. The library's PDF is taken only from the article
page's own host, and a fetched file's title, the largest type on its first page (the second after a cover sheet that
states the DOI), must equal the record's title; only a footnote mark, a label such as [Invited] or a
subtitle after a colon may differ. A file that states another DOI, or says it is a supplement,
correction, reply or the like when the record does not, is refused. A right paper can be refused: a
truncated record title, a journal name set larger than the title. Then give the file yourself with
`--pdf`, which, like `check`, asks only for the DOI or the start of the title on the first two pages.

A fetched PDF is recorded in its entry, `pdf_from = {openalex 2027-01-02}`. Open it, then
`paperstore seen KEY`; `paperstore check --fetched` lists those nobody has looked at.

Some publishers stamp the PDF with who downloaded it. A file whose first or last page says so with an
IP address carries the reader's address: look before sharing or pushing a store. Such a file, fetched
or given by hand, is filed unchanged with a warning, marked `stamp = {ip-address}` and always listed
by `check --fetched`.

What the check of a fetched file cannot tell, so look at the file:

- another work that says nothing of its kind above the title: "Table S1" below it, or a subtitle
  naming no kind or part;
- on a page of one type size, what follows the first block;
- titles that differ only in symbols, accents or punctuation (π+ and π−, 1.5 and 15, C and C++,
  10² and 102), or in a LaTeX command it does not know;
- another paper's DOI when it is broken over lines, only in a link or only on page 2, or when the
  page states the record's DOI too (so a page that merely cites it can pass for a cover sheet);
- whether the largest type is the title: a banner, a displayed quotation or the first abstract of a
  booklet can be;
- whether the title can be seen: invisible or white text, or a very small first page.

## Pointers: citing from anywhere else

`Key` names a work and `Key/id` one passage of it. In notes, slides or any
other text write `cite:Key` or `cite:Key/id` (in a paper, `\cite{Key}` and
`\claim{Key/id}`), so that authors, DOIs and quotes live only in the store.

    paperstore find timing monolithic --passages   # the pointer to write, best match first
    paperstore cite Carra2022                      # what a pointer names (--json for scripts)
    paperstore pointers --strict notes.md          # every pointer resolves; no citation without one

`pointers` fails on a pointer that does not resolve and reports citations typed
as free text ("Surname et al. (2020)", "(Surname 2020)", a bare DOI) with no
pointer on their line; `--strict` fails on those too. Fenced code blocks and
lines marked `cite-ok` are skipped.

Quotes match with case, spacing, line-end hyphens, ligatures and dash variants
ignored. A quote found more than once is refused until it is longer, or given
`--page` or `--occurrence`. Text in an image cannot be matched: box it with
`--figure N -p PAGE` or `--area x0,y0,x1,y1`, or draw the box in the viewer.

## The viewer

[danielchahine004.github.io/paperstore](https://danielchahine004.github.io/paperstore/)
([demo, no sign-in](https://danielchahine004.github.io/paperstore/?demo)) is
`docs/`, served by GitHub Pages. It reads the store straight from GitHub in the
browser, so the site holds no papers, and it works on a phone.

- **Library:** first-page previews (from `thumbs/`, made by `check --fix`),
  search across titles, authors, keys and venues, filters by year and venue.
- **Claims:** every annotation in the store, searchable and filtered by tag,
  status or person; "Numbers only" turns them into a sortable table of the
  values papers report.
- **Reader:** select text and press **Claim**, or **Box** (key B) to mark a
  figure or table; mark claims verified or disputed; find in the paper; copy a
  link that opens the paper at a claim (`#/Key/id`). Each save is a commit by
  the person who made it. `#/Key/p<page>/<quote>` (the quote URL-encoded) opens
  the paper at that page with the quote highlighted and saves nothing, for
  linking a passage from elsewhere.
- **A study's manuscript:** `?study=owner/repo` opens the draft of a paper
  written in a repository laid out like the
  [study template](https://github.com/DanielChahine004/study-template), whose
  `\fact{name}` and `\claim{Key/id}` say where each number and each sentence
  comes from. Click a number to see the code that computes it and every file it
  read, at the commit that made it; click a claim's mark to see the passage it
  rests on, and open the paper there. Each claim is checked against the store
  as it is now: an annotation that is missing, disputed, or reports a number
  the sentence does not state shows as a problem. The Checks tab also lists the
  sentences that state a number with no source. It reads
  `report/sources-<paper>.json` (written by the study's `sources.py`) from
  `main` and `<paper>/draft.pdf` from the `drafts` branch (published by its
  CI); add the study's repository to the GitHub App so the viewer may read it.
  If the repository also has `report/edits-<paper>.json` (written by study-kit
  at each Overleaf pull), the sentences other people wrote on Overleaf are
  marked by a thin bar in the page margin, one hue per person (tap the bar to
  tint the exact sentence; name on hover), and an Edits tab lists them by
  person, with the wording since changed folded below and a switch to hide
  the bars. Claim and fact marks are low-strength tints that keep the words
  at 4.5:1 contrast or better, in both themes.
  If it has `report/review-items-<paper>.json` (written by study-kit's review
  build from the open Overleaf suggestions and comments), a Review tab shows
  them one card at a time (Before and After, or the comment and its drafted
  answer, each in full; the card scrolls) with Approve, Decline and Comment. A tap
  is a commit to `report/review-decisions-<paper>.json`; nothing is sent to
  Overleaf, and a decision a command-line tool has marked `done` is closed. The
  open item is tinted in the draft and the other undecided ones have a tick in
  the margin, placed where their words stand in this build; an item whose words
  are not on its page says so instead. `?demo&study=demo` shows it on a sample.

## Your own store

Anyone can use the same viewer for their own papers:

1. Make a private repository laid out as above (`paperstore add` builds it).
2. Install the [paperstore GitHub App](https://github.com/apps/paperstore-daniel)
   on that repository only.
3. Open the viewer with `?repo=you/your-papers` once (it is remembered), or type
   the repository on the sign-in page, and sign in with GitHub.

Access is whoever can read the repository: add collaborators on GitHub. To run
your own copy instead, fork this repository, point `docs/config.js` at your
store, and either ask to have your copy's address approved for this sign-in
(it is one setting; see [worker/README.md](worker/README.md)), set up your own,
or leave `auth` empty and paste a fine-grained token. Features useful to
everyone are welcome back as pull requests.

## Licence

MIT. The demo paper is CC BY 4.0; see `docs/demo/README.md`.

## Tests

```
uv run pytest tests/test_paperstore.py tests/test_pointers.py   # the CLI
uv run pytest tests/test_library.py tests/test_signin.py       # fetching, with a fake library; no network
uv run pytest tests/test_viewer.py   # the viewer, in headless Chromium
uv run pytest tests/test_review.py tests/test_review_card.py   # the Review tab, and its card on its own
```

The Review tab's card is one file, `docs/review-card.js` (styles included), that another page can
take a copy of: it only shows and takes input, and its header comment states what a host passes in.
`docs/review-card-demo.html` mounts it with made-up data.

The viewer tests run against `tests/fake_github.py`, a local stand-in for GitHub's contents
API. It needs no sign-in and caches the way a phone browser did. For the first run, install
Chromium with `uv run playwright install chromium`. To click around by hand,
run `uv run python tests/fake_github.py` and set `localStorage["ps.token"]` to any value.
