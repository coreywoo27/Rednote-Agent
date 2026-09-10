import json

from xhs_corpus.export import export_corpus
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
