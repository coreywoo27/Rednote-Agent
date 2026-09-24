import json

from xhs_corpus.export import export_corpus, export_notes
from xhs_corpus.links import NoteRef
from xhs_corpus.parser import Comment
from xhs_corpus.store import Store


def mk(cid, content, parent=None, note="n1"):
    return Comment(cid, note, parent, parent, content, "u", "nick", "广东", 5, 1000, {})


def seed(db_path):
    s = Store(db_path)
    s.insert_comments(
        [
            mk("p1", "这个怎么弄?"),
            mk("r1", "先做A再做B", parent="p1"),
            mk("r2", "😀😀", parent="p1"),  # 纯表情 → no_text
            mk("r3", "嗯", parent="p1"),  # 过短(min_len=2) → too_short
            mk("r4", "先做A再做B", parent="p1"),  # 与 r1 精确重复 → duplicate
            mk("p2", "求推荐"),
            mk("r5", "买这个", parent="p2"),
        ]
    )
    s.close()


def test_export_corpus(tmp_path):
    db = tmp_path / "t.db"
    seed(db)
    out = tmp_path / "corpus.jsonl"
    stats = export_corpus(db, out, min_len=2)
    assert stats["pairs"] == 5
    assert stats["written"] == 2
    assert stats["no_text"] == 1
    assert stats["too_short"] == 1
    assert stats["duplicate"] == 1

    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    recs = [json.loads(line) for line in lines]
    for rec in recs:
        assert rec["input"] and rec["output"]
        assert set(rec) >= {"note_id", "root_comment_id", "reply_id", "reply_like_count"}
    p2 = [r for r in recs if r["root_comment_id"] == "p2"]
    assert len(p2) == 1
    assert p2[0]["input"] == "求推荐"
    assert p2[0]["output"] == "买这个"


def test_export_notes(tmp_path):
    db = tmp_path / "t.db"
    s = Store(db)
    for nid in ("n1", "n2", "n3"):
        s.upsert_note(NoteRef(raw=nid, note_id=nid, url=nid,
                              xsec_token="t", xsec_source="pc_feed"))
    # n1:有详情有图片有评论;n2:只有评论(缺详情);n3:pending 且无评论 → 不导出
    s.upsert_note_meta("n1", "标题", "正文", ["美食"],
                       ["data/images/n1/01.jpg", "data/images/n1/02.jpg"],
                       note_like_count=100, note_time=1700000000000)
    s.insert_comments([
        mk("a", "评论A", note="n1"),
        mk("b", "评论B", note="n1"),
        mk("d", "[笑哭R]", note="n1"),  # 纯表情:赞再高也不进 top_comments
    ])
    s.conn.execute("UPDATE comments SET like_count = 8 WHERE comment_id = 'a'")
    s.conn.execute("UPDATE comments SET like_count = 3 WHERE comment_id = 'b'")
    s.conn.execute("UPDATE comments SET like_count = 99 WHERE comment_id = 'd'")
    s.conn.commit()
    s.insert_comments([mk("c", "评论C", note="n2")])
    s.set_note_status("n1", "done")
    s.set_note_status("n2", "done")
    s.close()

    out = tmp_path / "notes.jsonl"
    stats = export_notes(db, out, top_k=1)
    assert stats["written"] == 2  # n3 不导出
    assert stats["no_meta"] == 1  # n2 缺详情

    recs = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    n1 = next(r for r in recs if r["note_id"] == "n1")
    assert n1["title"] == "标题"
    assert n1["desc"] == "正文"
    assert n1["tags"] == ["美食"]
    assert n1["images"] == ["data/images/n1/01.jpg", "data/images/n1/02.jpg"]
    assert n1["note_like_count"] == 100
    assert n1["note_time"] == 1700000000000
    # top_k=1:只留赞最高的一条一级评论
    assert [c["content"] for c in n1["top_comments"]] == ["评论A"]
    n2 = next(r for r in recs if r["note_id"] == "n2")
    assert n2["title"] == "" and n2["images"] == []
    assert n2["top_comments"][0]["content"] == "评论C"


def test_export_notes_min_comment_likes(tmp_path):
    db = tmp_path / "t.db"
    s = Store(db)
    s.upsert_note(NoteRef(raw="n1", note_id="n1", url="n1",
                          xsec_token="t", xsec_source="pc_feed"))
    s.upsert_note_meta("n1", "标题", "正文", [], [])
    s.insert_comments([
        mk("a", "爆款A", note="n1"),
        mk("b", "爆款B", note="n1"),
        mk("c", "普通C", note="n1"),
    ])
    s.conn.execute("UPDATE comments SET like_count = 2000 WHERE comment_id = 'a'")
    s.conn.execute("UPDATE comments SET like_count = 1200 WHERE comment_id = 'b'")
    s.conn.execute("UPDATE comments SET like_count = 50 WHERE comment_id = 'c'")
    s.set_note_status("n1", "done")
    s.close()

    out = tmp_path / "notes.jsonl"
    stats = export_notes(db, out, top_k=5, min_comment_likes=1000)
    assert stats["written"] == 1
    assert stats["comments"] == 2
    assert stats["below_likes"] == 1

    rec = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert [c["content"] for c in rec["top_comments"]] == ["爆款A", "爆款B"]

    # 无门槛时同一批数据导出全部 3 条
    out2 = tmp_path / "notes_all.jsonl"
    stats2 = export_notes(db, out2, top_k=5, min_comment_likes=0)
    assert stats2["comments"] == 3
