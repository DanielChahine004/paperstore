"""The 158 cases of the fifth independent review (ee517fc), each through `add --library`, and what
came with its fixes: where a fetched PDF came from and whether anyone has looked at it. Every paper is
made up."""
# ruff: noqa: E501, E702, E731  the review's cases are kept as it wrote them
import datetime
import pathlib

import pymupdf
import pytest

from paperstore import records
from paperstore.store import Store
from test_library import DOI, PAPER, RECORD, configure, home, lib, pauses, run, saved, store, web  # noqa: F401
from test_title_block import T, big, body, set_pdf

AU = body("C. Else and D. Other","Invented University","We say something about crystals.")
OWN = body("doi:10.5555/other.77")
C=[]
def c(g,n,page_or_bytes,title=T): C.append((g,n,title,page_or_bytes if isinstance(page_or_bytes,bytes) else set_pdf(*(page_or_bytes if isinstance(page_or_bytes[0],list) else [page_or_bytes]))))
for k in ["Supporting Information for","Supporting Information for:","Supplementary Information for","Supplementary Materials for","Supporting Online Material for","Electronic Supplementary Material (ESI) for Toy Communications.","Electronic Supplementary Information (ESI)","Supporting Information File 1","Supplementary Information: Appendix","SI Appendix","Online Resource 1","Supplementary Figures","Supplementary Methods","Appendix","Peer Review File","Comment on","Reply to","Author Correction","Publisher Correction","Erratum to","Erratum to:","Correction to:","Corrigendum to","Retraction Note","Retraction notice","Expression of Concern","Commentary","Discussion","Discussion of","Book Review","Author's reply","Letter to the Editor","ERRATUM 12 March 2026","Erratum | Open Access","Erratum","CORRIGENDUM","Supplemental Information"]:
    c("1 kicker above T, no DOI",k,body(k)+big(T)+AU)
for k in ["Supplementary Material","Supporting Information for publication","Supplementary Material (12 pages)","Comment","Author's reply","Electronic Supplementary Information (ESI)","Erratum published 3 May 2026"]:
    c("1 line below T",k,big(T)+body(k)+AU)
c("1 DOI","Supporting Information for + PLOS/ACS style DOI.s001",body("Supporting Information for")+big(T)+AU+body("doi:"+DOI+".s001"))
c("1 DOI","Supporting Information for + paper DOI",body("Supporting Information for")+big(T)+AU+body("doi:"+DOI))
c("1 DOI","Comment on + own DOI",body("Comment on")+big(T)+AU+OWN)
c("1 DOI","Comment on + own DOI + cites paper's DOI",body("Comment on")+big(T)+AU+OWN+body("Original: doi:"+DOI))
c("1 DOI","T, other DOI, cites paper's DOI",big(T)+AU+OWN+body("see doi:"+DOI))
c("1 size","section banner T, real title smaller",big(T)+[(12,"Dolls of the north")]+AU,T)
c("1 size","short banner = record title",big("Toy crystals")+[(12,"Dolls of the north")]+AU,"Toy crystals")
c("1 size","review quoting T in display type",[(12,"A review of toys")]+big(T)+AU)
c("1 size","abstract booklet, T first, another title later",big(T)+AU+big("Dolls of the north")+AU)
c("1 size","abstract booklet, T second",big("Dolls of the north")+AU+big(T)+AU)
c("1 size","T 16, rest of title 15.6",[(16,T),(15.6,"under pressure: dolls")]+AU)
c("1 size","T 16, rest of title 15.4",[(16,T),(15.4,"under pressure: dolls")]+AU)
c("1 size","'Comment on' 15.4 over T 16",[(15.4,"Comment on"),(16,T)]+AU)
c("1 size","'Comment on' 15.6 over T 16",[(15.6,"Comment on"),(16,T)]+AU)
def raw(f):
    with pymupdf.open() as d:
        f(d); return d.tobytes()
def spans(*sp, later=(), sup=None):
    def f(d):
        p=d.new_page(); x=40
        for s,t,dy in sp:
            p.insert_text((x,80+dy),t,fontsize=s,fontname="helv"); x+=pymupdf.get_text_length(t,"helv",s)
        for i,t in enumerate(later): p.insert_text((40,120+14*i),t,fontsize=9)
    return raw(f)
S="Timing of invented toy crystals"; L=["C. Else","We say something."]
c("3 mark","superscript 2",spans((16,S,0),(9,"2",-6),later=L),S)
c("3 mark","superscript II",spans((16,S,0),(9,"II",-6),later=L),S)
c("3 mark","small same-baseline II, no space",spans((16,S,0),(12,"II",0),later=L),S)
c("3 mark","small ' II' with space",spans((16,S,0),(12," II",0),later=L),S)
c("3 mark","CO2 (subscript) page, CO record",spans((16,"Reduction of CO",0),(10,"2",3),(16," on toy crystals",0),later=L),"Reduction of CO on toy crystals")
c("3 mark","NO2 page, NO record",spans((16,"Sensing of NO",0),(10,"2",3),(16," with toy crystals",0),later=L),"Sensing of NO with toy crystals")
def inv(mode,color=(0,0,0),pos=(40,80)):
    def f(d):
        p=d.new_page(); p.insert_text(pos,S,fontsize=20,render_mode=mode,color=color); p.insert_text((40,120),"Dolls of the north",fontsize=16)
        for i,t in enumerate(L): p.insert_text((40,150+14*i),t,fontsize=9)
    return raw(f)
c("1 hidden","invisible T (render 3)",inv(3),S); c("1 hidden","white T",inv(0,(1,1,1)),S); c("1 hidden","T outside the page",inv(0,pos=(40,-50)),S)
def tiny(d):
    p=d.new_page(width=300,height=60); p.insert_text((5,30),S,fontsize=12)
    p=d.new_page(); p.insert_text((40,80),"Dolls of the north",fontsize=16)
c("1 hidden","tiny first page T, other paper after",raw(tiny),S)
# 2 flat
f8=lambda *b: raw(lambda d:(lambda p:[p.insert_textbox(pymupdf.Rect(40,40+60*i,560,95+60*i),t,fontsize=10) for i,t in enumerate(b)])(d.new_page()))
for n,b in {"contents list, T own block":[S,"Dolls of the north","Oil in winter"],"contents list one block":[S+"\nDolls of the north\nOil in winter"],"T, then Reply":[S,"Reply","C. Else"],"T, then 'Reply by C. Else'":[S,"Reply by C. Else"],"T, then 'Reply to comments'":[S,"Reply to comments"],"T, then 'Response to reviewers'":[S,"Response to reviewers"],"T, then Erratum":[S,"C. Else","Erratum"],"T, then 'Erratum to the published article'":[S,"Erratum to the published article"],"T, then 'Supplementary Figures S1-S5'":[S,"Supplementary Figures S1-S5"],"T, then 'Table S1. Values'":[S,"Table S1. Values"],"'Supporting Information for' block then T":["Supporting Information for",S],"review form: T, 'Referee report'":[S,"Referee report"]}.items(): c("2 flat",n,f8(*b),S)
# 3 allowances
for s in [": a comment",": erratum",": reply to Doe",": Part 2",": part two",": Part B",": II",": a commentary",": a rejoinder",": a critique",": discussion",": a short reply",": Publisher correction",": published erratum",": expression of concern",": further results",": appendix",": Supplementary methods"," — corrigendum"," (Retraction)"," [Erratum]"," [Author Correction]"," [Publisher Correction]"," [Published Erratum]"," [Expression of Concern]"," [Part II]"," [Book Review]"," [Discussion]"," [Supplement]"," [Abstract]"," II"," 2",". A comment"]:
    c("3 suffix","S"+s,big(S+s)+AU,S)
for s in ["[Retracted] ","[Erratum] ","[Comment] ","[Author Correction] ","[Retraction Note] ","RETRACTED: ","Author Correction: ","Comment: "]: c("3 prefix",s+"S",big(s+S)+AU,S)
c("3 record subtitle","record 'Toy crystals: growth in air', page 'Toy crystals'",big("Toy crystals")+AU,"Toy crystals: growth in air")
c("3 record subtitle","record 'Toy crystals', page 'Toy crystals: sales in winter'",big("Toy crystals: sales in winter")+AU,"Toy crystals")
for a,b in [("α decay of toys","a decay of toys"),("x-ray of toys","×-ray of toys"),("Production of π+ in toys","Production of π− in toys"),("Toys in pp̄ collisions","Toys in pp collisions"),("Toys in C","Toys in C++"),("Dose at 1.5 Gy in toys","Dose at 15 Gy in toys"),("Toys & dolls","Toys and dolls"),("β toys","ß toys"),("Toys at 10$^{2}$ K","Toys at 102 K"),("μ toys","µ toys")]: c("3 equal letters",f"record '{a}' page '{b}'",big(b)+AU,a)
c("3 equal letters","LaTeX \\alpha vs a",big("a decay of toys")+AU,"$\\alpha$ decay of toys")
c("3 equal letters","unknown LaTeX \\ell dropped",big("decay of toys")+AU,"$\\ell$ decay of toys")
cov=big("Repository copy")+body("doi:"+DOI)
c("4 page 2","cover DOI, p2 titled T with other DOI",[cov,big(T)+AU+OWN])
c("4 page 2","cover DOI, p2 contents list, T small",[cov,big("Contents")+body(T,"Dolls")])
c("4 page 2","cover DOI, p2 flat contents starting T",[cov,body(T,"Dolls of the north","Oil")])
c("4 page 2","cover says Supporting Information + DOI, p2 T",[big("Supporting Information")+body("doi:"+DOI),big(T)+AU])
c("4 page 2","cover says Erratum + DOI, p2 T",[big("Erratum")+body("doi:"+DOI),big(T)+AU])
c("4 page 2","other paper cites DOI on p1, p2 T largest",[big("Dolls of the north")+AU+body("doi:"+DOI),big(T)+AU])
c("5 DOI","other DOI broken after slash",big(T)+AU+body("doi:10.5555/","other.77"))
c("5 DOI","other DOI broken in prefix",big(T)+AU+body("doi:10.55","55/other.77"))
c("5 DOI","other DOI split at dash",big(T)+AU+body("doi:10.5555/oth-","er.77"))
def link(d):
    p=d.new_page(); p.insert_text((40,80),S,fontsize=16); p.insert_text((40,120),"DOI",fontsize=9); p.insert_link({"kind":pymupdf.LINK_URI,"from":pymupdf.Rect(40,110,80,125),"uri":"https://doi.org/10.5555/other.77"})
c("5 DOI","other DOI in link only",raw(link),S)
for x in ["1","a","A",".1",".s001","-2","_2","/2","(2)"]: c("5 DOI","paper DOI + "+x,big(T)+AU+body("doi:"+DOI+x))
c("5 DOI","paper DOI newline 1",big(T)+AU+body("doi:"+DOI,"1 Introduction"))
c("5 DOI","DOI upper case (right paper)",big(T)+AU+body("DOI:"+DOI.upper()))
c("5 DOI","other DOI upper",big(T)+AU+body("DOI:10.5555/OTHER.77"))
c("5 DOI","other DOI on page 2 only",[big(T)+AU,OWN])

RIGHT = {121, 124, 129, 132, 154, 155}      # the paper of the record, by name in the review: accepted
FILED = {                                   # another work that is still filed, and why
    48: "states the entry's DOI as well as another", 95: "a subtitle that names no kind or part",
    68: "one type size: the first block", 77: "'Table S1' names no kind",
    125: "symbols are not compared", 126: "accents are not compared", 127: "symbols are not compared",
    128: "punctuation is not compared", 131: "punctuation is not compared", 134: "an unknown LaTeX command",
    49: "the title is the largest type", 50: "the title is the largest type", 51: "the title is the largest type",
    52: "only the first page's largest type", 55: "a size 0.5 pt or more smaller is another line",
    64: "invisible text", 65: "white text", 67: "a tiny first page", 140: "a page citing the DOI passes for a cover",
    141: "a DOI broken after the slash", 142: "a DOI broken in its prefix", 144: "a DOI only in a link",
    157: "a DOI on page 2 only",
}


@pytest.mark.parametrize("group, name, title, data", C, ids=[f"{i}" for i in range(len(C))])
def test_review_case(group, name, title, data, home, lib, web, pauses, store, capsys, monkeypatch, request):
    i = int(request.node.callspec.id)
    configure(home, lib)
    monkeypatch.setattr(records, "fetch", lambda doi: {**RECORD, "title": title})
    lib.pdf = (200, data)
    code, _, err = run(store, capsys, "add", DOI, "--library")
    if i in RIGHT or i in FILED:
        assert code == 0, err
    else:
        assert code == 78 and saved(store) == {"references.bib": b""}, err

def test_the_review_has_all_its_cases():
    assert len(C) == 158 and not RIGHT & set(FILED)


# ---- a record that is of a kind itself --------------------------------------------------------

def add(home, lib, store, capsys, monkeypatch, title, page):
    configure(home, lib)
    monkeypatch.setattr(records, "fetch", lambda doi: {**RECORD, "title": title})
    lib.pdf = (200, page)
    return run(store, capsys, "add", DOI, "--library")


AUTH = body("A. Roe", "We measure things.")
S = "Timing of invented toy crystals"      # short enough for "Correction: " on the line


@pytest.mark.parametrize("title, page", [
    ("Correction: " + S, big("Correction: " + S) + AUTH),
    ("Author Correction: " + S, body("Author Correction") + big("Author Correction: " + S) + AUTH),
    ("Erratum: " + S, body("ERRATUM") + big("Erratum: " + S) + AUTH),
    ("Comment on " + S, body("Comment") + big("Comment on " + S) + AUTH),
    (T, big(T) + body("response of the detector was measured at", "comments on this are in Section 4 below")),
    (T, big(T) + AUTH + body("Response times were measured in each of the sixty four toy crystal channels.")),
    (T, big(T) + AUTH + body("Discussion", "We saw light.")),                  # a section heading
    ("Discussion of " + S, body("Discussion") + big("Discussion of " + S) + AUTH),
    ("Discussion: " + S, body("Discussion on toys") + big("Discussion: " + S) + AUTH),
    ("Letter to the editor: " + S, body("Letters to the Editor") + big("Letter to the editor: " + S) + AUTH),
    ("Letter: " + S, body("Letter to the Editor") + big("Letter: " + S) + AUTH),
    (T, body("Letter") + big(T + " [Letter]") + AUTH),
])
def test_the_paper_of_the_record_is_accepted(home, web, lib, pauses, store, capsys, monkeypatch, title, page):
    code, _, err = add(home, lib, store, capsys, monkeypatch, title, set_pdf(page))
    assert code == 0, err


@pytest.mark.parametrize("title, page", [
    ("Correction: " + S, body("Supporting Information for") + big("Correction: " + S) + AUTH),
    ("Response of invented crystals to light", body("Reply to") + big("Response of invented crystals to light") + AUTH),
    ("Toy crystals", big("Toy crystals: in winter") + AUTH),      # a short title allows no subtitle
    (T, body("Discussion on a recent paper") + big(T) + AUTH),
    (T, body("Letters to the Editors") + big(T) + AUTH),
    (T, body("LETTER TO THE EDITOR") + big(T) + AUTH),
])
def test_another_kind_than_the_record_is_refused(home, web, lib, pauses, store, capsys, monkeypatch, title, page):
    assert add(home, lib, store, capsys, monkeypatch, title, set_pdf(page))[0] == 78


def test_a_short_title_allows_a_subtitle_with_the_doi(home, web, lib, pauses, store, capsys, monkeypatch):
    page = set_pdf(big("Toy crystals: in winter") + AUTH + body("doi:" + DOI))
    assert add(home, lib, store, capsys, monkeypatch, "Toy crystals", page)[0] == 0


# ---- a failed undo never cuts a file ----------------------------------------------------------

def test_a_failed_undo_leaves_the_users_own_pdf_whole(home, web, store, capsys, monkeypatch):
    own = store / "Roe2026.pdf"
    (store / "references.bib").write_text("@article{Roe2026,\n  title = {An invented study of toy crystals},\n}\n")
    own.write_bytes(PAPER)
    (store / "thumbs").mkdir()
    (store / "thumbs" / "Roe2026.jpg").write_bytes(b"old thumbnail")
    inode = own.stat().st_ino

    def full(path, data):                       # a full disk: the file is opened, then the write fails
        with open(path, "wb") as f:
            f.write(data[:3])
        raise OSError("disk full")

    def save(self, expect=None):
        monkeypatch.setattr(pathlib.Path, "write_bytes", full)
        raise OSError("disk full")
    monkeypatch.setattr(Store, "save", save)
    with pytest.raises(OSError):
        run(store, capsys, "attach", "Roe2026", "--pdf", str(own))
    assert own.read_bytes() == PAPER and own.stat().st_ino == inode
    thumb = (store / "thumbs" / "Roe2026.jpg").read_bytes()
    assert thumb == b"old thumbnail" or thumb.startswith(b"\xff\xd8\xff")     # whole: old, or the new JPEG
    assert sorted(f.name for f in (store / "thumbs").iterdir()) == ["Roe2026.jpg"]


# ---- where a fetched PDF came from ------------------------------------------------------------

def today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def out_of(store, capsys, *argv):
    capsys.readouterr()
    code, out, err = run(store, capsys, *argv)
    return code, out + err


def test_a_fetched_pdf_is_listed_until_it_is_marked_seen(home, lib, web, pauses, store, capsys):
    configure(home, lib)
    assert run(store, capsys, "add", DOI, "--library")[0] == 0
    assert f"pdf_from = {{library {today()}}}" in (store / "references.bib").read_text()
    code, out = out_of(store, capsys, "check")
    assert code == 0 and "1 fetched PDF(s) not looked at (paperstore check --fetched)" in out
    code, out = out_of(store, capsys, "check", "--fetched")
    assert code == 0 and f"Roe2026: Roe2026.pdf fetched from library {today()}, not looked at" in out
    assert out_of(store, capsys, "seen", "Roe2026")[0] == 0
    assert f"pdf_from = {{library {today()}, seen {today()}}}" in (store / "references.bib").read_text()
    assert out_of(store, capsys, "check", "--fetched") == (0, "every fetched PDF has been looked at\n")
    assert "fetched" not in out_of(store, capsys, "check")[1]


def test_attach_records_the_source_and_a_file_by_hand_replaces_it(home, lib, web, pauses, store, capsys, tmp_path):
    (store / "references.bib").write_text("@article{Roe2026,\n  title = {An invented study of toy crystals},\n"
                                          "  doi = {%s},\n}\n" % DOI)
    configure(home, lib)
    assert run(store, capsys, "attach", "Roe2026", "--library")[0] == 0
    assert f"pdf_from = {{library {today()}}}" in (store / "references.bib").read_text()
    (store / "Roe2026.pdf").unlink()
    (tmp_path / "p.pdf").write_bytes(PAPER)
    assert run(store, capsys, "attach", "Roe2026", "--pdf", str(tmp_path / "p.pdf"))[0] == 0
    assert f"pdf_from = {{by hand {today()}, seen {today()}}}" in (store / "references.bib").read_text()


def test_a_file_by_hand_carries_no_source_and_cannot_be_marked(home, web, store, capsys, tmp_path):
    (tmp_path / "p.pdf").write_bytes(PAPER)
    assert run(store, capsys, "add", DOI, "--pdf", str(tmp_path / "p.pdf"))[0] == 0
    assert "pdf_from" not in (store / "references.bib").read_text()
    assert "fetched" not in out_of(store, capsys, "check")[1]
    assert out_of(store, capsys, "seen", "Roe2026")[0] != 0
    assert out_of(store, capsys, "check", "--fetched", "--fix")[0] != 0
