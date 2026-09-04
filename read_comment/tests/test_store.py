from xhs_corpus.links import NoteRef
from xhs_corpus.parser import Comment
from xhs_corpus.store import Store


def mk(cid, content="内容", parent=None, note="n1"):
    return Comment(cid, note, parent, None, content, "u", "nick", "广东", 0, 0, {})


def test_insert_dedupe(tmp_path):
    s = Store(tmp_path / "t.db")
    assert s.insert_comments([mk("a"), mk("b")]) == 2
    assert s.insert_comments([mk("a"), mk("c")]) == 1  # a 已存在,按主键去重
    assert s.count_comments() == 3
    assert s.count_comments("n1") == 3
    s.close()


def test_note_lifecycle(tmp_path):
    s = Store(tmp_path / "t.db")
    ref = NoteRef(raw="u", note_id="n1", xsec_token="t", xsec_source="pc_search", url="u")
    s.upsert_note(ref)
    assert s.note_status("n1") == "pending"
    assert len(s.pending_notes()) == 1
    s.set_top_cursor("n1", "cur2")
    s.set_note_status("n1", "done")
    assert s.note_status("n1") == "done"
    assert s.pending_notes() == []
    # 重复登记不应把状态/游标打回
    s.upsert_note(ref)
    assert s.note_status("n1") == "done"
    row = s.pending_notes()
    assert row == []
    s.close()


def test_root_progress(tmp_path):
    s = Store(tmp_path / "t.db")
    s.upsert_root("r1", "n1", "c1", False)
    assert s.root_cursor("r1") == "c1"
    assert "r1" not in s.done_root_ids("n1")
    s.upsert_root("r1", "n1", "", True)
    assert s.root_cursor("r1") == ""
    assert "r1" in s.done_root_ids("n1")
    s.close()
