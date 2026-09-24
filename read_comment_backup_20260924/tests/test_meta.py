import pytest

from xhs_corpus.meta import (
    NoteMeta,
    parse_count_text,
    parse_feed_cards,
    parse_note_meta,
)

NOTE_ID = "a" * 24


def make_state(**note_overrides):
    """按国内版结构先验构造一份 __INITIAL_STATE__ fixture。"""
    note = {
        "title": "标题",
        "desc": "正文 #话题[话题]#",
        "time": 1700000000000,
        "tagList": [{"id": "t1", "name": "美食", "type": "topic"}],
        "imageList": [
            {"urlDefault": "http://sns-img-qc.xhscdn.com/1.jpg", "width": 1080},
            {"urlPre": "https://sns-img-qc.xhscdn.com/2.jpg"},
            {"infoList": [{"imageScene": "WB_DFT", "url": "https://cdn.example.com/3.webp"}]},
        ],
        "interactInfo": {"likedCount": "1.2万", "liked": False},
        "user": {"userId": "u1", "nickname": "作者"},
    }
    note.update(note_overrides)
    return {"note": {"noteDetailMap": {NOTE_ID: {"note": note}}}}


def test_parse_count_text():
    assert parse_count_text("1.2万") == 12000
    assert parse_count_text("3.4亿") == 340_000_000
    assert parse_count_text("1.5千万") == 15_000_000
    assert parse_count_text("1.5k") == 1500
    assert parse_count_text("2M") == 2_000_000
    assert parse_count_text("2,300") == 2300
    assert parse_count_text("88") == 88
    assert parse_count_text(88) == 88
    assert parse_count_text("") == 0
    assert parse_count_text("abc") == 0
    assert parse_count_text(None) == 0
    assert parse_count_text(True) == 0  # bool 不当数字


def test_parse_note_meta_state_path():
    meta = parse_note_meta(make_state(), NOTE_ID)
    assert meta is not None
    assert meta.note_id == NOTE_ID
    assert meta.title == "标题"
    assert meta.desc.startswith("正文")
    assert meta.tags == ["美食"]
    assert meta.like_count == 12000
    assert meta.note_time == 1700000000000
    assert meta.source == "state"
    # 图片优先 urlDefault;http 升级为 https
    assert meta.image_urls[0] == "https://sns-img-qc.xhscdn.com/1.jpg"
    assert meta.image_urls[1] == "https://sns-img-qc.xhscdn.com/2.jpg"
    assert meta.image_urls[2] == "https://cdn.example.com/3.webp"


def test_parse_note_meta_unknown_key_falls_back_to_first_entry():
    state = make_state()
    entry = state["note"]["noteDetailMap"].pop(NOTE_ID)
    state["note"]["noteDetailMap"]["b" * 24] = entry
    meta = parse_note_meta(state, NOTE_ID)
    assert meta is not None and meta.title == "标题"


def test_parse_note_meta_deep_scan_fallback():
    # 结构完全不同:详情藏在任意嵌套深处
    state = {"other": {"wrapper": [None, {"something": make_state()["note"]}]} }
    meta = parse_note_meta(state, NOTE_ID)
    assert meta is not None and meta.title == "标题"


def test_parse_note_meta_garbage_returns_none():
    assert parse_note_meta(None, NOTE_ID) is None
    assert parse_note_meta({}, NOTE_ID) is None
    assert parse_note_meta({"note": {"noteDetailMap": {NOTE_ID: {"note": {}}}}}, NOTE_ID) is None


def test_parse_note_meta_empty_note_is_none():
    meta = parse_note_meta(make_state(title="", desc="", imageList=[]), NOTE_ID)
    assert meta is None  # 没有任何可取内容 → 交 DOM 兜底


def test_parse_feed_cards_homefeed_payload():
    payload = {
        "code": 0,
        "data": {
            "items": [
                {"id": "n1", "xsec_token": "tk1", "note_card": {"display_title": "标题1"}},
                {"id": "n2", "xsec_token": "tk2", "note_card": {"display_title": "标题2"}},
                {"id": "n3", "note_card": {}},  # 缺 token → 跳过
            ]
        },
    }
    cards = parse_feed_cards(payload)
    assert [(c.note_id, c.xsec_token) for c in cards] == [("n1", "tk1"), ("n2", "tk2")]
    assert cards[0].display_title == "标题1"


def test_parse_feed_cards_state_and_dedup():
    state = {
        "feed": {
            "feeds": [
                {"id": "n1", "xsecToken": "tk1", "noteCard": {"displayTitle": "标题1"}},
                {"id": "n1", "xsecToken": "tk1", "noteCard": {}},  # 重复
                {"id": "n2", "xsecToken": "tk2", "noteCard": {}},
            ]
        }
    }
    cards = parse_feed_cards(state)
    assert [c.note_id for c in cards] == ["n1", "n2"]


def test_parse_feed_cards_like_count():
    # interactInfo 挂在 note_card 里(card 层)或卡片根上(d 层)都要能取到
    payload = {
        "data": {
            "items": [
                {
                    "id": "n1", "xsec_token": "tk1",
                    "note_card": {
                        "display_title": "爆款",
                        "interactInfo": {"likedCount": "1.2万"},
                    },
                },
                {
                    "id": "n2", "xsec_token": "tk2",
                    "note_card": {"display_title": "高赞"},
                    "interact_info": {"liked_count": 987},
                },
                {"id": "n3", "xsec_token": "tk3", "note_card": {}},  # 缺 interact → 0(未知)
            ]
        }
    }
    cards = parse_feed_cards(payload)
    assert [c.like_count for c in cards] == [12000, 987, 0]


def test_note_meta_defaults():
    m = NoteMeta(note_id="x")
    assert m.has_content is False
    assert m.tags == [] and m.image_urls == []
