import json
import pytest
from run_training import LimitedStore, TargetReached
from xhs_corpus.parser import parse_comment_obj


def test_limit_counts_valid_unique_pairs_only(tmp_path):
    store = LimitedStore(tmp_path / "test.db", tmp_path / "out.jsonl", 50)
    try:
        store.insert_comments([parse_comment_obj({"id": "root", "content": "如何学习？"}, "note", None)])
        contents = ["[笑哭R]", "嗯", "有效回复 0"] + [f"有效回复 {i}" for i in range(70)]
        replies = [parse_comment_obj({"id": str(i), "content": s, "reply_to_comment_id": "root"}, "note", "root") for i, s in enumerate(contents)]
        with pytest.raises(TargetReached):
            store.insert_comments(replies)
        rows = [
            json.loads(line)
            for line in (tmp_path / "out.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        assert len(rows) == len({(r["input"], r["output"]) for r in rows}) == 50
        assert store.count_comments() == 54  # root + 50 valid + emoji + short + duplicate
    finally:
        store.close()


def test_per_note_limit_preserves_balanced_posts(tmp_path):
    store = LimitedStore(tmp_path / "balanced.db", tmp_path / "balanced.jsonl", 4, per_note=2)
    try:
        for note in ["a", "b"]:
            store.insert_comments([parse_comment_obj({"id": f"root-{note}", "content": f"问题 {note}"}, note, None)])
            replies = [parse_comment_obj({"id": f"{note}-{i}", "content": f"回复 {note} {i}", "target_comment": {"id": f"root-{note}"}}, note, f"root-{note}") for i in range(5)]
            if note == "b":
                with pytest.raises(TargetReached):
                    store.insert_comments(replies)
            else:
                store.insert_comments(replies)
        assert dict(store.note_counts) == {"a": 2, "b": 2}
        assert store.written == 4
    finally:
        store.close()
