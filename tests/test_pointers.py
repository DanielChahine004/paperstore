"""cite, pointers and find, against a made-up store: every author and sentence here is invented."""
import json

import pytest

from paperstore.cli import main

BIB = """@article{Li2010,
  title = {An invented {{analytic}} model of light spread in a toy block},
  author = {Li, Ada and Moreau, Bo},
  date = {2010},
  doi = {10.5555/made.up.1}
}

@article{Moreau2018,
  title = {Invented timing of toy crystals},
  author = {Moreau, Bo},
  date = {2018},
  doi = {10.5555/made.up.2}
}

@article{Moreau2018a,
  title = {A second invented toy study},
  author = {Moreau, Bo},
  date = {2018}
}
"""

NOTES = {"paper": "Li2010", "annotations": [
    {"id": "abc123", "kind": "quote", "page": 3, "status": "verified",
     "quote": {"exact": "the toy resolution was seven units"}, "value": {"number": 7.0, "unit": "mm"}},
    {"id": "def456", "kind": "area", "page": 4, "label": "made-up figure"},
]}


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "store"
    (root / "annotations").mkdir(parents=True)
    (root / "references.bib").write_text(BIB, encoding="utf-8")
    (root / "paperstore.toml").write_text('viewer = "https://example.org/ps/"\n', encoding="utf-8")
    (root / "annotations" / "Li2010.json").write_text(json.dumps(NOTES), encoding="utf-8")
    return root


def run(store, capsys, *argv):
    """(exit code, stdout, the message sys.exit carried)."""
    code, message = 0, ""
    try:
        main(["--store", str(store), *argv])
    except SystemExit as ex:
        if isinstance(ex.code, str):
            code, message = 1, ex.code
        else:
            code = ex.code
    return code, capsys.readouterr().out, message


def note(tmp_path, text):
    p = tmp_path / "note.md"
    p.write_text(text, encoding="utf-8")
    return str(p)


# ---- pointers ----------------------------------------------------------------------------------

def test_an_unresolved_pointer_fails_naming_file_and_line(store, tmp_path, capsys):
    f = note(tmp_path, "first\nas shown in cite:Nokey2020.\n")
    code, out, _ = run(store, capsys, "pointers", f)
    assert code == 1
    assert f"{f}:2: cite:Nokey2020 does not resolve" in out


def test_a_free_text_citation_is_reported_until_its_pointer_is_beside_it(store, tmp_path, capsys):
    f = note(tmp_path, "Li et al. (2010) fitted an analytic model\n")
    code, out, _ = run(store, capsys, "pointers", f)
    assert code == 0 and f"{f}:1:" in out and "write cite:Li2010" in out
    assert "1 free-text citation" in out
    assert run(store, capsys, "pointers", "--strict", f)[0] == 1
    f = note(tmp_path, "Li et al. (2010) fitted an analytic model cite:Li2010\n")
    code, out, _ = run(store, capsys, "pointers", "--strict", f)
    assert code == 0 and "0 free-text citation" in out


def test_a_bare_doi_is_reported(store, tmp_path, capsys):
    f = note(tmp_path, "see https://doi.org/10.5555/made.up.2.\nand (10.5555/not.here(03)9)\n")
    code, out, _ = run(store, capsys, "pointers", "--strict", f)
    assert code == 1
    assert f"{f}:1:" in out and "write cite:Moreau2018\n" in out
    assert "paperstore add 10.5555/not.here(03)9\n" in out
    assert "2 free-text citation" in out


@pytest.mark.parametrize("line", [
    "Li et al., 2010 did it", "Li and Moreau (2010) did it", "Li & Moreau (2010)", "it was done (Li 2010).",
    "several (Smith, 2001; Li, 2010) agree", "(Li et al. 2010)", "van der Berg et al. (2011)",
])
def test_every_free_text_form_is_seen(store, tmp_path, capsys, line):
    assert run(store, capsys, "pointers", "--strict", note(tmp_path, line + "\n"))[0] == 1


def test_a_work_not_in_the_store_and_one_that_matches_two_keys(store, tmp_path, capsys):
    out = run(store, capsys, "pointers", note(tmp_path, "Zed et al. (1999)\nMoreau et al. (2018)\n"))[1]
    assert "not in the store" in out and "paperstore add DOI" in out
    assert "cite:Moreau2018 or cite:Moreau2018a" in out


def test_code_blocks_and_cite_ok_lines_are_skipped(store, tmp_path, capsys):
    f = note(tmp_path, "```\ncite:Nokey2020 Li et al. (2010)\n```\nZed et al. (1999) <!-- cite-ok -->\n")
    code, out, _ = run(store, capsys, "pointers", "--strict", f)
    assert code == 0, out


def test_an_unclosed_code_block_or_a_missing_file_is_an_error(store, tmp_path, capsys):
    code, out, _ = run(store, capsys, "pointers", note(tmp_path, "```\ncite:Nokey2020\n"))
    assert code == 1 and "never closed" in out
    code, _, _ = run(store, capsys, "pointers", str(tmp_path / "absent.md"))
    assert code == 2                               # could not check: 2, not a finding


def test_a_passage_pointer_resolves_and_a_wrong_id_does_not(store, tmp_path, capsys):
    assert run(store, capsys, "pointers", note(tmp_path, "cite:Li2010/abc123\n"))[0] == 0
    code, out, _ = run(store, capsys, "pointers", note(tmp_path, "cite:Li2010/abc999\n"))
    assert code == 1 and "cite:Li2010/abc999 does not resolve" in out and "abc123" in out


# ---- cite ----------------------------------------------------------------------------------------

def test_cite_prints_the_work_and_the_passage(store, capsys):
    code, out, _ = run(store, capsys, "cite", "Li2010", "cite:Li2010/abc123")
    assert code == 0
    for want in ("cite:Li2010\n", "Li, Ada; Moreau, Bo", "2010", "An invented analytic model", "10.5555/made.up.1",
                 "cite:Li2010/abc123", "p.3", "the toy resolution was seven units", "7.0 mm",
                 "https://example.org/ps/#/Li2010/abc123"):
        assert want in out


def test_cite_json(store, capsys):
    code, out, _ = run(store, capsys, "cite", "--json", "Li2010/abc123")
    (r,) = json.loads(out)
    assert code == 0 and r["pointer"] == "cite:Li2010/abc123" and r["year"] == 2010 and r["page"] == 3
    assert r["quote"] == "the toy resolution was seven units" and r["value"] == {"number": 7.0, "unit": "mm"}


def test_cite_names_every_bad_pointer_with_the_nearest_keys(store, capsys):
    code, out, message = run(store, capsys, "cite", "Li2010", "Morea2018", "li2010/abc123")
    assert code == 1 and out == ""
    assert "cite:Morea2018 does not resolve" in message and "Moreau2018" in message
    assert "cite:li2010/abc123 does not resolve" in message and "Li2010" in message


# ---- find ----------------------------------------------------------------------------------------

def test_find_prints_pointers_best_first(store, capsys):
    code, out, _ = run(store, capsys, "find", "analytic", "model", "toy")
    assert code == 0
    assert out.index("cite:Li2010 ") < out.index("cite:Moreau2018 ")
    assert "3/3" in out and "1/3" in out and "cite:Li2010/abc123" not in out


def test_find_by_author_and_year_with_passages(store, capsys):
    out = run(store, capsys, "find", "Li", "2010", "--passages")[1]
    assert "cite:Li2010/abc123 p.3" in out and "seven units" in out and "cite:Li2010/def456 p.4" in out


def test_find_with_no_match_says_so_and_fails(store, capsys):
    code, _, message = run(store, capsys, "find", "zebra")
    assert code == 1 and "zebra" in message


@pytest.mark.parametrize("line", [
    "seen last spring (May 2026)", "in use (since 2020).", "(v1; December 2026)", "see `10.5555/arXiv.<id>` for the form",
])
def test_dates_and_doi_templates_are_not_citations(store, tmp_path, capsys, line):
    code, out, _ = run(store, capsys, "pointers", "--strict", note(tmp_path, line + "\n"))
    assert code == 0, out


def test_find_takes_a_plural(store, capsys):
    assert "[2/2 words]" in run(store, capsys, "find", "toy", "blocks")[1]


def test_a_bare_key_of_the_store_is_reported_until_it_is_a_pointer(store, capsys, tmp_path):
    # notes named works by their key alone ("as Abraham2026 does"), which no check could resolve
    code, out, _ = run(store, capsys, "pointers", "--strict", str(note(tmp_path, "As Moreau2018 found, timing improves.\n")))
    assert code == 1 and "write cite:Moreau2018" in out, out
    for fine in ("As cite:Moreau2018 found.\n", "See pdfs/Moreau2018.pdf and \\cite{Moreau2018}.\n", "Moreau2019 is no key.\n"):
        code, out, _ = run(store, capsys, "pointers", "--strict", str(note(tmp_path, fine)))
        assert code == 0, (fine, out)


def test_the_store_is_found_through_the_environment(store, capsys, tmp_path, monkeypatch):
    # an agent in another repository had to pass --store on every call
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PAPERSTORE", str(store))
    main(["cite", "Li2010"])
    assert "cite:Li2010" in capsys.readouterr().out
    monkeypatch.setenv("PAPERSTORE", str(tmp_path / "nowhere"))
    with pytest.raises(SystemExit, match="PAPERSTORE"):
        main(["cite", "Li2010"])


def test_a_pointer_excuses_only_its_own_work(store, capsys, tmp_path):
    # one pointer on a long line hid every other free-text citation on it
    f = note(tmp_path, "As Moreau2018 and Li et al. (2010) show, see cite:Moreau2018a.\n")
    code, out, _ = run(store, capsys, "pointers", "--strict", f)
    assert code == 1 and "write cite:Moreau2018" in out and "write cite:Li2010" in out, out
    f = note(tmp_path, "As cite:Moreau2018 and Li et al. (2010) cite:Li2010 show.\n")
    assert run(store, capsys, "pointers", "--strict", f)[0] == 0


def test_pointers_json_and_its_exit_codes(store, capsys, tmp_path):
    # a caller (a notes check) must tell "refuse" (1) from "could not check" (2) without reading prose
    f = note(tmp_path, "see cite:Nokey2020 and Li et al. (2010)\n")
    code, out, _ = run(store, capsys, "pointers", "--json", f)
    got = json.loads(out)
    assert code == 1 and got["pointers"] == 1 and got["unresolved"] == 1 and got["free_text"] == 1
    assert [(x["file"], x["line"], x["kind"]) for x in got["findings"]] == [(f, 1, "unresolved"), (f, 1, "free-text")]
    assert got["findings"][1]["write"] == "cite:Li2010" and "message" in got["findings"][0]
    ok = note(tmp_path, "see cite:Li2010\n")
    assert run(store, capsys, "pointers", "--json", ok)[0] == 0
    for argv in (["--store", str(tmp_path / "nostore"), "pointers", ok], ["--store", str(store), "pointers", str(tmp_path / "missing.md")]):
        with pytest.raises(SystemExit) as ex:
            main(argv)
        assert ex.value.code == 2, argv
    (store / "references.bib").write_text("@article{Broken,\n  title = {no end", encoding="utf-8")
    with pytest.raises(SystemExit) as ex:
        main(["--store", str(store), "pointers", ok])
    assert ex.value.code == 2
