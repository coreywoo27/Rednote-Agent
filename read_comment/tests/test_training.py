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
