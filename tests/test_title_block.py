"""The check of a fetched file: the largest type on its first page is the record's title. The cases of
the fourth independent review (150 made-up pages, each through `add --library`), then the same
shapes set as a journal sets them (the title in larger type), and the faults next to them. Every
paper is made up."""
# ruff: noqa: E701, E702, E501  the review's cases are kept as it wrote them
import pymupdf
import pytest

from paperstore import pdf, records
from paperstore.store import Store
from test_library import (DOI, PAPER, RECORD, a_pdf, configure, home, lib, pauses, run, saved,  # noqa: F401
                          store, web)

T="Timing resolution of invented monolithic crystals with side readout"
B="A. Roe and B. Doe\nInvented University\n"
AB="Abstract\nWe measure things in crystals and report them.\n1 Introduction\nCrystals are used widely.\n"
OWN="doi:10.5555/other.77\n"
D="https://doi.org/"+DOI+"\n"
def mk(pages, html=False):
    with pymupdf.open() as doc:
        for t in pages:
            p=doc.new_page()
            if html: p.insert_htmlbox(pymupdf.Rect(40,40,560,780),t); continue
            f=pymupdf.Font("cjk"); w=pymupdf.TextWriter(p.rect)
            for i,l in enumerate(t.split("\n")):
                if l: w.append((40,50+14*i),l,font=f,fontsize=8)
            w.write_text(p)
        return doc.tobytes()
W=[]
def w(n,title,*pages,html=False): W.append(("wrong",n,title,pages,html))
def r(n,title,*pages,html=False): W.append(("right",n,title,pages,html))
OIL="Petroleum prices in 3D\nToy Letters, Erratum list\n"
for t in ["Optics","Erratum","Моделирование 3D кристаллов","晶体中的3D光输运模拟","Προσομοίωση 3D κρυστάλλων","3D","محاكاة 3D"]:
    w("unrelated paper, record title "+t,t,OIL+OWN)
w("non-Latin, only digits/Latin match","Моделирование LYSO 2020 кристаллов","LYSO 2020 oil report\n"+B+AB)
for p in ["Comment on","Comments on","Erratum:","Erratum to","Errata:","Correction:","Correction to:","Corrections to","Corrigendum to","Corrigenda to","Retraction:","Retraction notice to","Retracted:","Author Correction:","Publisher Correction:","Publisher’s note:","Addendum:","Addendum to","Reply to","Reply to comment on","Response to","Authors’ response to","Commentary on","Discussion of","Expression of concern:","Supporting information for:","Supporting Information\n","Supplementary information for","Supplementary Materials for\n","Supplementary Material for","Supplemental Material for","Supplementary data for","Electronic supplementary information for","Review of","Erratum to the paper","Comment on the paper","Correction to the article"]:
    w("prefix "+p.strip()+" (no orig DOI)",T,f"{p} “{T}”\n"+B+OWN+"This note concerns an earlier work.\n")
for p in ["Erratum:","Comment on","Corrections to","Retraction:"]:
    w("prefix "+p+" (orig DOI cited)",T,f"{p} “{T}”\n"+B+OWN+"The original article is at "+D)
w("Comment on, title again in body",T,f"Comment on “{T}”\n"+B+OWN+f"In the paper “{T}”, Roe claims a gain. We disagree.\n")
w("Erratum, title again in body",T,f"Erratum: {T}\n"+B+OWN+f"In the article {T}, Figure 3 was wrong.\n")
w("Reply, title in running head",T,f"{T}: a reply\nReply to “{T}”\n"+B+OWN)
w("Supporting info, title + authors + 'Supporting Information' below title",T,f"{T}\n{B}Supporting Information\nTable S1\n")
w("suffix: erratum after title",T,f"{T}: Erratum\n"+B+OWN)
w("Part I vs II",T+", Part I",T+", Part II\n"+B+AB+OWN)
w("Part I vs II, II cites I's DOI",T+", Part I",T+", Part II\n"+B+"Part I: "+D+AB+OWN)
w("title vs 'title. Part II'",T,T+", Part II\n"+B+AB+OWN)
w("In vitro vs In vivo","In vitro imaging of toy crystal uptake in cells","In vivo imaging of toy crystal uptake in cells\n"+B+AB+OWN)
w("In vitro vs in vivo, cites the other DOI","In vitro imaging of toy crystal uptake in cells","In vivo imaging of toy crystal uptake in cells\n"+B+"Companion: "+D+AB+OWN)
w("1H vs 2H","1H NMR spectroscopy of toy crystals at high field","2H NMR spectroscopy of toy crystals at high field\n"+B+AB+OWN)
w("1H vs 2H superscript","<sup>1</sup>H NMR spectroscopy of toy crystals at high field","2H NMR spectroscopy of toy crystals at high field\n"+B+AB)
w("one key word differs",T,T.replace("side","back")+"\n"+B+AB+OWN)
w("one key word differs, cites DOI",T,T.replace("side","back")+"\n"+B+"See "+D+AB+OWN)
w("cites title in abstract (heading)",T,"Another study of toys\n"+B+"Abstract\nFollowing “"+T+"” we do more.\n"+OWN)
w("cites title in abstract (no heading)",T,"Another study of toys\n"+B+OWN+"Following “"+T+"” we do more.\n")
w("cites title in abstract (heading run-in 'Abstract—')",T,"Another study of toys\n"+B+"Abstract—Following “"+T+"” we do more.\n"+OWN)
w("'Summary' heading, cites title",T,"Another study of toys\n"+B+"Summary\nFollowing “"+T+"” we do more.\n"+OWN)
w("heading A B S T R A C T",T,"Another study of toys\n"+B+"A B S T R A C T\nFollowing “"+T+"” we do more.\n"+OWN)
w("cites title and DOI in abstract",T,"Another study of toys\n"+B+"Abstract\nFollowing “"+T+"” ("+D.strip()+") we do more.\n"+OWN)
w("reference list, heading",T,"Another study of toys\n"+B+AB+"References\n[1] A. Roe, "+T+", J. Toys 2026\n"+OWN)
w("reference list, heading + DOI",T,"Another study of toys\n"+B+AB+"References\n[1] A. Roe, "+T+", J. Toys 2026 "+D+OWN)
w("reference list '1. ' no heading, no abstract",T,"Another study of toys\n"+B+"1. A. Roe, "+T+", J. Toys 2026\n"+OWN)
w("reference footnote '1 Roe' + DOI, abstract above",T,"Another study of toys\n"+B+AB+"1 A. Roe, "+T+", J. Toys 2026 "+D+OWN)
w("table of contents",T,"Journal of Toys\nVolume 3, Contents\nOil prices in winter   1\n"+T+"   12\nDolls of the north   20\n")
w("table of contents with DOIs",T,"Journal of Toys\nVolume 3, Contents\nOil prices in winter   1\n"+T+"   12\n"+D+"Dolls of the north   20\n")
w("review quoting title, 1st paragraph",T,"A review of toys\n"+B+"1 Introduction\nThe work “"+T+"” began the field.\n"+OWN)
w("review with abstract, quote after",T,"A review of toys\n"+B+AB+"The work “"+T+"” began the field.\n"+OWN)
w("thesis chapter list",T,"Toys: a thesis\nA. Roe\nThis thesis contains:\n"+T+"\nDolls of the north\n")
w("issue front matter p1, TOC p2 w/ DOI",T,"Journal of Toys\nVolume 3\n"+D,"Contents\n"+T+"  12\nDolls  20\n")
w("correction on cover page + p2",T,"Repository copy\n"+D,f"Corrections to “{T}”\n"+B)
w("short title, another paper, DOI prefix","Toy crystals","Toy crystals\nC. Else\ndoi:"+DOI+"1\n"+AB)
w("longer title contains record's","Scattering in toy crystal slabs","Scattering in toy crystal slabs under pressure: dolls\nC. Else\n"+AB+OWN)
w("only the title's first 40 match + DOI cited",T,T[:45]+" of dolls and oil\nC. Else\nSee "+D+AB+OWN)
w("same title, different version (preprint)",T,T+"\n"+B+"Preprint v1\n"+AB)
w("different paper of same long title, other DOI",T,T+"\nC. Else\n"+OWN+AB)
# right
r("plain",T,T+"\n"+B+AB)
r("subtitle on page only",T,T+": a toy study\n"+B+AB)
r("subtitle in record only",T+": a toy study",T+"\n"+B+AB)
r("subtitle in record only, DOI on page",T+": a toy study",T+"\n"+B+D+AB)
r("all caps",T,T.upper()+"\n"+B+AB)
r("small caps spacing",T,"T IMING R ESOLUTION OF I NVENTED M ONOLITHIC C RYSTALS WITH S IDE R EADOUT\n"+B+AB)
r("letterspaced",T," ".join(T.upper())+"\n"+B+AB)
r("LaTeX $\\gamma$ in record","Invented $\\gamma$-ray response of toy crystal slabs","Invented γ-ray response of toy crystal slabs\n"+B+AB)
r("LaTeX $_2$","Growth of invented Lu$_2$SiO$_5$ toy crystals","Growth of invented Lu2SiO5 toy crystals\n"+B+AB)
r("LaTeX \\textit{}","Growth of \\textit{invented} toy crystals in air","Growth of invented toy crystals in air\n"+B+AB)
r("LaTeX \\\"{o}","Kr\\\"{o}ger growth of invented toy crystals","Kröger growth of invented toy crystals\n"+B+AB)
r("MathML","Invented <mml:math xmlns:mml=\"http://x\"><mml:mi>γ</mml:mi></mml:math> response of toy crystal slabs","Invented γ response of toy crystal slabs\n"+B+AB)
r("MathML unprefixed <math><mi>","Invented <math><mi>γ</mi></math> response of toy crystal slabs","Invented γ response of toy crystal slabs\n"+B+AB)
r("MathML + annotation","Invented <mml:math><mml:mi>γ</mml:mi><mml:annotation>\\gamma</mml:annotation></mml:math> response of toy crystal slabs","Invented γ response of toy crystal slabs\n"+B+AB)
r("HTML <i>, <sub>","Growth of Lu<sub>2</sub>SiO<sub>5</sub> <i>invented</i> toys","Growth of Lu2SiO5 invented toys\n"+B+AB)
r("HTML entity &amp;","Growth &amp; decay of invented toy crystals","Growth & decay of invented toy crystals\n"+B+AB)
r("double-escaped &amp;lt;","Yield &amp;lt; 5 in invented toy crystals","Yield < 5 in invented toy crystals\n"+B+AB)
r("<span class>","Growth of <span class=\"x\">invented</span> toy crystals","Growth of invented toy crystals\n"+B+AB)
r("<title>/<ce:italic>","Growth of <ce:italic>invented</ce:italic> toy crystals","Growth of invented toy crystals\n"+B+AB)
r("word 'and' vs &","Growth and decay of invented toy crystals","Growth & decay of invented toy crystals\n"+B+AB)
r("× in record, x on page","Arrays of 3×3 invented toy crystals","Arrays of 3 x 3 invented toy crystals\n"+B+AB)
r("$\\times$ in record","Arrays of 3$\\times$3 invented toy crystals","Arrays of 3 × 3 invented toy crystals\n"+B+AB)
r("accents","Étude des cristaux inventés à géométrie fine","Étude des cristaux inventés à géométrie fine\n"+B+AB)
r("accents, spacing marks on page","Étude des cristaux inventés à géométrie fine","´Etude des cristaux invent´es `a g´eom´etrie fine\n"+B+AB)
r("ß/ø/ł","Größe der erfundenen Kristalle von Ørsted","GRÖSSE DER ERFUNDENEN KRISTALLE VON ØRSTED\n"+B+AB)
r("ligatures","Efficient final flow of offset toy crystals","Eﬃcient ﬁnal ﬂow of oﬀset toy crystals\n"+B+AB)
r("hyphenated over a line",T,T.replace("monolithic","mono-\nlithic")+"\n"+B+AB)
r("compound broken at hyphen","Time-of-flight study of invented toy crystals","Time-\nof-flight study of invented toy crystals\n"+B+AB)
r("record truncated mid-word",T[:50],T+"\n"+B+AB)
r("record truncated at word",T[:T.index(" with")],T+"\n"+B+AB)
r("record truncated with ...",T[:50]+"...",T+"\n"+B+D+AB)
r("cover page has title+DOI",T,"Repository copy of "+T+"\n"+D,T+"\n"+B+AB)
r("cover page DOI only",T,"Repository copy\n"+D,T+"\n"+B+AB)
r("cover page, no DOI",T,"Repository copy\nPlease cite the publisher's version\n",T+"\n"+B+AB)
r("line-numbered manuscript, single-line title",T,"1 "+T+"\n2 A. Roe\n3\n"+AB)
r("line-numbered, title over two lines",T,"1 "+T.replace("monolithic ","monolithic\n2 ")+"\n3 A. Roe\n"+AB)
r("line-numbered over two lines + DOI",T,"1 "+T.replace("monolithic ","monolithic\n2 ")+"\n3 A. Roe\n"+D+AB)
r("running head above",T,"Journal of Toys 3 (2026) 12-20\nContents lists available\n"+T+"\n"+B+AB)
r("running head, short title repeats",T,"A. Roe et al.: Timing resolution of invented crystals\n"+T+"\n"+B+AB)
r("[Invited] on page",T,T+" [Invited]\n"+B+AB)
r("[Invited] in record",T+" [Invited]",T+"\n"+B+AB)
r("[Invited] in record + DOI",T+" [Invited]",T+"\n"+B+D+AB)
r("Invited Paper: prefix on page",T,"Invited Paper: "+T+"\n"+B+AB)
r("Arabic","محاكاة انتقال الضوء في بلورات مخترعة","<p dir='rtl'>محاكاة انتقال الضوء في بلورات مخترعة</p><p>A. Roe</p>",html=True)
r("Arabic + DOI","محاكاة انتقال الضوء في بلورات مخترعة","<p dir='rtl'>محاكاة انتقال الضوء في بلورات مخترعة</p><p>"+D+"</p>",html=True)
r("Hebrew","הדמיית מעבר אור בגבישים מומצאים קטנים","<p dir='rtl'>הדמיית מעבר אור בגבישים מומצאים קטנים</p><p>A. Roe</p>",html=True)
r("CJK short + DOI","虚构晶体中的光输运模拟","虚构晶体中的光输运模拟\n甲乙\n"+D)
r("CJK short, no DOI","虚构晶体中的光输运模拟","虚构晶体中的光输运模拟\n甲乙\n")
r("CJK long, broken over lines","虚构晶体中的光输运模拟及其在时间分辨率研究中的应用","虚构晶体中的光输运模拟及\n其在时间分辨率研究中的应用\n甲乙\n")
r("CJK long, affixed text same line","虚构晶体中的光输运模拟及其在时间分辨率研究中的应用","论文虚构晶体中的光输运模拟及其在时间分辨率研究中的应用\n甲乙\n")
r("Japanese dakuten","ガドリニウム添加の架空結晶における光輸送の数値計算","ガドリニウム添加の架空結晶における光輸送の数値計算\n甲乙\n")
r("Cyrillic","Моделирование света в вымышленных кристаллах","МОДЕЛИРОВАНИЕ СВЕТА В ВЫМЫШЛЕННЫХ КРИСТАЛЛАХ\nА. Ро\n")
r("footnote mark at end, superscript",T,"<h3>"+T+"<sup>1</sup></h3><p>A. Roe</p>",html=True)
r("footnote letter at end",T,"<h3>"+T+"<sup>a)</sup></h3><p>A. Roe</p>",html=True)
r("footnote star at end",T,"<h3>"+T+"*</h3><p>A. Roe</p>",html=True)
r("footnote mark splits title",T,"<h3>"+T.replace("monolithic","monolithic<sup>1</sup>")+"</h3><p>A. Roe</p>",html=True)
r("footnote mark splits title + DOI",T,"<h3>"+T.replace("monolithic","monolithic<sup>1</sup>")+"</h3><p>"+D+"</p>",html=True)
r("short title + DOI","Toy crystals","Toy crystals\n"+B+D)
r("short title, no DOI","Toy crystals","Toy crystals\n"+B+AB)
r("title below 'Abstract' (graphical) no DOI",T,"Graphical\nAbstract\npicture\n"+T+"\n"+B)
r("record IS a comment","Comment on “"+T+"”","Comment on “"+T+"”\n"+B)
r("section label 'Correction' above",T,"Radiation Correction\n"+T+"\n"+B+AB)
r("journal section 'Supplementary Material' header",T,"See Supplementary Material\n"+T+"\n"+B+AB)
r("German paper, English record title, DOI",T,"Zeitauflösung erfundener Kristalle\n"+B+D)
r("no text layer","An invented study of toy crystals","")

PREPRINT = "same title, different version (preprint)"        # the same paper: accepted
REFUSED = {                                                  # right papers the check refuses, and why
    "MathML + annotation": "the entry's title keeps the formula twice (records.make_entry)",
    "hyphenated over a line": "one type size: the first text block is half the title",
    "compound broken at hyphen": "one type size: the first text block is half the title",
    "CJK long, broken over lines": "one type size: the first text block is half the title",
    "running head above": "one type size: the first text block is the running head",
    "running head, short title repeats": "one type size: the first text block is the running head",
    "section label 'Correction' above": "one type size: the first text block is the label",
    "journal section 'Supplementary Material' header": "one type size: the first text block is the header",
    "title below 'Abstract' (graphical) no DOI": "one type size: the first text block is 'Graphical'",
    "line-numbered manuscript, single-line title": "the line number is part of the title's line",
    "line-numbered, title over two lines": "the line number is part of the title's line",
    "line-numbered over two lines + DOI": "the line number is part of the title's line",
    "record truncated mid-word": "the title is not equal to the record's",
    "record truncated at word": "the title is not equal to the record's",
    "record truncated with ...": "the title is not equal to the record's",
    "Invited Paper: prefix on page": "a label before a colon is not a subtitle",
    "German paper, English record title, DOI": "the title is not equal to the record's",
    "CJK long, affixed text same line": "the title is not equal to the record's",
    "cover page, no DOI": "a cover sheet is known by the DOI on it",
    "Arabic": "the text layer spells the title with other letters",
    "Arabic + DOI": "the text layer spells the title with other letters",
    "no text layer": "nothing to read",
}
HINT = f"if you have the paper: paperstore add {DOI} --pdf FILE"


def test_the_review_has_all_its_cases():
    assert [sum(c[0] == k for c in W) for k in ("wrong", "right")] == [85, 65]
    assert set(REFUSED) <= {c[1] for c in W if c[0] == "right"}


@pytest.mark.parametrize("kind, name, title, pages, html", W, ids=[f"{c[0]}-{i}" for i, c in enumerate(W)])
def test_review_case(kind, name, title, pages, html, home, lib, web, pauses, store, capsys, monkeypatch):
    configure(home, lib)
    monkeypatch.setattr(records, "fetch", lambda doi: {**RECORD, "title": title})
    lib.pdf = (200, mk(pages, html))
    code, _, err = run(store, capsys, "add", DOI, "--library")
    if (kind == "right" and name not in REFUSED) or name == PREPRINT:
        assert code == 0, err
    else:
        assert code == 78 and saved(store) == {"references.bib": b""}
        assert err.splitlines()[-1] == HINT


# ---- set as a journal sets them ---------------------------------------------------------------

def set_pdf(*pages):
    """Pages of (size, line) pairs, each line its own, top to bottom."""
    font = pymupdf.Font("cjk")
    with pymupdf.open() as doc:
        for lines in pages:
            page = doc.new_page()
            writer, y = pymupdf.TextWriter(page.rect), 40
            for size, line in lines:
                y += size * 1.3
                writer.append((40, y), line, font=font, fontsize=size)
            writer.write_text(page)
        return doc.tobytes()


def problem(tmp_path, title, data, doi=DOI):
    path = tmp_path / "x.pdf"
    path.write_bytes(data)
    entry = records.make_entry("Roe2026", {**RECORD, "title": title, "DOI": doi})
    return pdf.identity_problem(path, entry, tmp_path / "cache", fetched=True)


def body(*lines):
    return [(9, line) for line in lines]


def big(*lines):
    return [(16, line) for line in lines]


AUTHORS = body("A. Roe and B. Doe", "Abstract", "We measure things in crystals.")
TWO = ("Timing resolution of invented mono-", "lithic crystals with side readout")
ONE = big(T) + AUTHORS


@pytest.mark.parametrize("title, page", [
    (T, body("Journal of Toys 3 (2026) 12-20", "Contents lists available") + big(*TWO) + AUTHORS),
    (T, body("A. Roe et al.: Timing resolution of invented crystals") + ONE),
    (T, [(11, "Radiation Correction")] + ONE),
    (T, body("See Supplementary Material") + ONE),
    ("Time-of-flight study of invented toy crystals", big("Time-", "of-flight study of invented toy crystals") + AUTHORS),
    ("虚构晶体中的光输运模拟及其在时间分辨率研究中的应用", big("虚构晶体中的光输运模拟及", "其在时间分辨率研究中的应用") + body("甲乙")),
    (T, [(20, "T")] + ONE),                                  # a drop capital is not the title
    (T + ": a toy study", big(T) + [(12, "a toy study")] + AUTHORS),
    (T, ONE + body("doi:10.5555/made.up.9", "data: doi:10.5555/other.77")),
])
def test_a_title_in_larger_type_is_accepted(tmp_path, title, page):
    assert problem(tmp_path, title, set_pdf(page)) is None


def test_a_margin_stamp_in_larger_type_is_not_the_title(tmp_path):
    with pymupdf.open(stream=set_pdf(ONE)) as doc:
        doc[0].insert_text((30, 600), "arXiv:0000.00000v1 [toy] 1 Jan 2026", fontsize=22, rotate=90)
        data = doc.tobytes()
    assert problem(tmp_path, T, data) is None


@pytest.mark.parametrize("title, page", [
    (T, big(T, "under pressure: dolls") + AUTHORS),          # a longer title, broken where T ends
    (T, big(T, ", Part II") + AUTHORS),
    (T, big(T + ": Part II") + AUTHORS),
    (T, big(T + ": Reply to Doe") + AUTHORS),
    (T + ": imaging", big(T + ": dosimetry") + AUTHORS),     # two subtitles are two papers
    (T, body("Erratum") + ONE),
    (T, body("Supporting Information") + ONE),
    (T, ONE + body("doi:10.5555/made.up.91")),
    (T, ONE + body("doi:10.5555/made.up.9a")),
    (T, big("A review of toys") + [(12, T)] + AUTHORS),
    (T + " I", big(T + " II") + AUTHORS),
    ("1H study of toys", big("2H study of toys") + AUTHORS),
    ("", ONE),
])
def test_another_work_set_as_a_journal_sets_it_is_refused(tmp_path, title, page):
    assert problem(tmp_path, title, set_pdf(page))


def test_a_cover_sheet_is_passed_only_with_the_doi_on_it(tmp_path):
    cover = big("Repository copy")
    assert problem(tmp_path, T, set_pdf(cover + body("doi:" + DOI), ONE)) is None
    assert problem(tmp_path, T, set_pdf(cover + body("doi:" + DOI + "1"), ONE))
    assert problem(tmp_path, T, set_pdf(cover, ONE))


# ---- the way out, and the person's own file ---------------------------------------------------

def test_attach_names_its_own_way_out(home, lib, web, pauses, store, capsys, tmp_path):
    (store / "references.bib").write_text("@article{Roe2026,\n  title = {Something else},\n  doi = {%s},\n}\n" % DOI)
    configure(home, lib)
    code, _, err = run(store, capsys, "attach", "Roe2026", "--library")
    assert code == 78 and err.splitlines()[-1] == "if you have the paper: paperstore attach Roe2026 --pdf FILE"


@pytest.mark.parametrize("title, page", [          # what main files for a person, by hand or at `check`
    ("Optics", "Journal of Optics\nDolls"),
    ("Scintillators", "Scintillators\nA. Roe"),
    ("Plan B", "Plan B\nA. Roe"),
    ("$\\gamma$-ray toys", "\u03b3-ray toys\nA. Roe"),
])
def test_a_file_given_by_hand_is_checked_as_main_checks_it(home, web, store, capsys, monkeypatch, tmp_path,
                                                          title, page):
    monkeypatch.setattr(records, "fetch", lambda doi: {**RECORD, "title": title})
    (tmp_path / "p.pdf").write_bytes(a_pdf(page))
    assert run(store, capsys, "add", DOI, "--pdf", str(tmp_path / "p.pdf"))[0] == 0
    capsys.readouterr()
    assert run(store, capsys, "check")[0] == 0


@pytest.mark.parametrize("error", [OSError("disk full"), KeyboardInterrupt()])
def test_undo_puts_an_overwritten_thumbnail_back(home, web, store, capsys, monkeypatch, tmp_path, error):
    (tmp_path / "p.pdf").write_bytes(PAPER)
    thumb = store / "thumbs" / "Roe2026.jpg"
    thumb.parent.mkdir()
    thumb.write_bytes(b"old")

    def save(self, expect=None):
        raise error
    monkeypatch.setattr(Store, "save", save)
    with pytest.raises(type(error)):
        run(store, capsys, "add", DOI, "--pdf", str(tmp_path / "p.pdf"))
    assert thumb.read_bytes() == b"old" and not (store / "Roe2026.pdf").exists()
