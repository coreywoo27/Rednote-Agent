"""Import comment-only Chrome HAR captures with total and per-post pair limits."""
from __future__ import annotations

import argparse
import base64
import json
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from xhs_corpus.export import export_corpus
from xhs_corpus.links import NoteRef
from xhs_corpus.parser import parse_comment_page, parse_sub_page
from xhs_corpus.store import Store

FEED = "https://www.rednote.com/?channel_id=homefeed_recommend"


class TargetReached(Exception):
    pass


class LimitedStore(Store):
    def __init__(self, db, out, limit, per_note=None):
        super().__init__(db)
        self.db, self.out, self.limit = db, out, limit
        self.per_note = per_note
        self.written = export_corpus(db, out)["written"]
        self.refresh_counts()
        if self.written > limit:
            raise ValueError("Existing database exceeds the target; select a new database.")
        if per_note and any(count > per_note for count in self.note_counts.values()):
            raise ValueError("Existing database exceeds the per-post target; select a new database.")

    def refresh_counts(self):
        self.note_counts = Counter(json.loads(line)["note_id"] for line in Path(self.out).read_text(encoding="utf-8").splitlines())

    def insert_comments(self, comments):
        added = 0
        for comment in comments:
            if self.written >= self.limit:
                raise TargetReached
            if self.per_note and self.note_counts[comment.note_id] >= self.per_note:
                continue
            added += super().insert_comments([comment])
            if comment.parent_id:
                self.written = export_corpus(self.db, self.out)["written"]
                self.refresh_counts()
                if self.written >= self.limit:
                    raise TargetReached
        return added


def import_har(files, store):
    for file in files:
        entries = json.loads(Path(file).read_text(encoding="utf-8"))["log"]["entries"]
        for entry in entries:
            if store.written >= store.limit:
                raise TargetReached
            request, response = entry["request"], entry["response"]
            parts = urlsplit(request["url"])
            if parts.hostname != "webapi.rednote.com" or request["method"] != "GET":
                continue
            if parts.path not in ("/api/sns/web/v2/comment/page", "/api/sns/web/v2/comment/sub/page"):
                continue
            if response["status"] != 200:
                raise ValueError(f"Comment request failed: HTTP {response['status']}")
            content = response.get("content", {})
            text = content.get("text", "")
            if not text:
                continue
            if content.get("encoding") == "base64":
                text = base64.b64decode(text).decode("utf-8")
            payload = json.loads(text)
            if payload.get("code") != 0 and payload.get("success") is not True:
                raise ValueError(f"Comment response failed: code={payload.get('code')}")
            params = parse_qs(parts.query)
            note_id = params["note_id"][0]
            note_url = f"https://www.rednote.com/discovery/item/{note_id}"
            store.upsert_note(NoteRef(raw=note_url, note_id=note_id, url=note_url, xsec_source="pc_feed"))
            if parts.path.endswith("/sub/page"):
                store.insert_comments(parse_sub_page(payload, note_id, params["root_comment_id"][0]))
            else:
                roots, replies = parse_comment_page(payload, note_id)
                store.insert_comments(roots)
                store.insert_comments(replies)
            print(f"Valid pairs: {store.written}/{store.limit}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--har", nargs="+", required=True, help="Chronological, sanitized, comment-only HAR captures")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--per-note", type=int, help="Maximum valid pairs per post")
    ap.add_argument("--db", default="data/training_run/xhs.db")
    ap.add_argument("--out", default="data/training_data.jsonl")
    args = ap.parse_args()
    if args.limit < 1 or (args.per_note is not None and args.per_note < 1):
        ap.error("--limit must be positive")
    store = LimitedStore(args.db, args.out, args.limit, args.per_note)
    try:
        import_har(args.har, store)
    except TargetReached:
        pass
    finally:
        stats = export_corpus(args.db, args.out)
        summary = {"source": FEED, "method": "Chrome natural requests, sanitized HAR", "target": args.limit, "per_note_limit": args.per_note, "note_counts": dict(store.note_counts), **stats}
        Path(args.out).with_suffix(".summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        store.close()
    print(f"Saved {stats['written']}/{args.limit} pairs to {args.out}")
    print("Per post:", dict(store.note_counts))
    return 0 if stats["written"] == args.limit else 2


if __name__ == "__main__":
    raise SystemExit(main())
