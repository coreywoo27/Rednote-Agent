import pytest

from xhs_corpus.links import BadNoteLink, load_notes_file, parse_note_line

FULL = (
    "https://www.rednote.com/explore/66500000000000000003a1b2"
    "?xsec_token=ABToken123&xsec_source=pc_user"
)
PROFILE = (
    "https://www.rednote.com/user/profile/5ff000000000000000000000"
    "/66500000000000000003a1b2?xsec_token=ABT&xsec_source=pc_feed"
)


def test_parse_full_link():
    ref = parse_note_line(FULL)
    assert ref.note_id == "66500000000000000003a1b2"
    assert ref.xsec_token == "ABToken123"
    assert ref.xsec_source == "pc_user"
    assert not ref.needs_resolve


def test_parse_profile_link():
    ref = parse_note_line(PROFILE)
    assert ref.note_id == "66500000000000000003a1b2"
    assert ref.xsec_source == "pc_feed"


def test_short_link_flagged():
    ref = parse_note_line("https://xhslink.com/aBcDeF")
    assert ref.short_url == "https://xhslink.com/aBcDeF"
    assert ref.needs_resolve


def test_bare_id_rejected():
    with pytest.raises(BadNoteLink, match="xsec_token"):
        parse_note_line("66500000000000000003a1b2")


def test_missing_token_rejected():
    with pytest.raises(BadNoteLink, match="xsec_token"):
        parse_note_line("https://www.rednote.com/explore/66500000000000000003a1b2")


def test_garbage_rejected():
    with pytest.raises(BadNoteLink):
        parse_note_line("随便一段文字")


def test_load_notes_file(tmp_path):
    f = tmp_path / "notes.txt"
    f.write_text(f"# 注释\n\n{FULL}\nhttps://xhslink.com/xyz\n", encoding="utf-8")
    refs = load_notes_file(f)
    assert len(refs) == 2
    assert refs[0].note_id == "66500000000000000003a1b2"
    assert refs[1].needs_resolve
