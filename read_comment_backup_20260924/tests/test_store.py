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


def test_note_meta_roundtrip(tmp_path):
    s = Store(tmp_path / "t.db")
    assert s.get_note_meta("n1") is None
    s.upsert_note_meta("n1", "标题", "正文", ["美食"], ["https://cdn/1.jpg"],
                       note_like_count=12000, note_time=1700000000000)
    row = s.get_note_meta("n1")
    assert row["title"] == "标题"
    assert row["desc"] == "正文"
    assert row["note_like_count"] == 12000
    # 重复采集覆盖
    s.upsert_note_meta("n1", "标题2", "正文2", [], [])
    assert s.get_note_meta("n1")["title"] == "标题2"
    # 下载完成后回填本地路径
    s.set_image_list("n1", ["data/images/n1/01.jpg"])
    assert s.get_note_meta("n1")["image_list"] == '["data/images/n1/01.jpg"]'
    s.close()


def test_top_comments_order_and_limit(tmp_path):
    s = Store(tmp_path / "t.db")

    def top(cid, like, time_=0, note="n1"):
        return Comment(cid, note, None, None, f"评论{cid}", "u", "nick", "广东",
                       like, time_, {})

    def sub(cid, parent):
        return Comment(cid, "n1", parent, parent, "回复", "u", "nick", "广东",
                       99, 0, {})  # 子评论赞再高也不进 top_comments

    s.insert_comments([
        top("a", like=5, time_=100),
        top("b", like=5, time_=50),   # 同赞按时间先后 → b 在 a 前
        top("c", like=10, time_=200),
        top("d", like=1),
        sub("s1", "a"),
    ])
    assert s.count_top_comments("n1") == 4
    assert s.count_top_comments("n2") == 0
    rows = s.top_comments("n1", 3)
    assert [r["comment_id"] for r in rows] == ["c", "b", "a"]
    assert rows[0]["like_count"] == 10
    s.close()
