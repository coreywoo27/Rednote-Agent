from xhs_corpus.parser import (
    clean_text,
    has_text_content,
    page_cursor,
    parse_comment_page,
    parse_sub_page,
)


def page_payload():
    return {
        "code": 0,
        "success": True,
        "data": {
            "cursor": "660f...",
            "has_more": True,
            "comments": [
                {
                    "id": "top1",
                    "content": "太好看了吧😀😀",
                    "time": 1700000000000,
                    "ip_location": "广东",
                    "like_count": 12,
                    "sub_comment_count": 2,
                    "user": {"user_id": "u1", "nickname": "小明"},
                    "sub_comments": [
                        {
                            "id": "sub1",
                            "content": "@小明 同感",
                            "time": 1700000100000,
                            "like_count": "3",  # 字符串数字也要兼容
                            "reply_to_comment_id": "top1",
                            "user": {"user_id": "u2", "nickname": "小红"},
                        },
                        {
                            "id": "sub2",
                            "content": "😀😀",
                            "user": {"user_id": "u3", "nickname": "u3"},
                        },
                    ],
                },
                {"content": "缺少 id 的脏数据", "user": {}},
            ],
        },
    }


def test_parse_comment_page():
    tops, subs = parse_comment_page(page_payload(), "note1")
    assert len(tops) == 1  # 缺 id 的脏数据被跳过
    top = tops[0]
    assert top.comment_id == "top1"
    assert top.parent_id is None
    assert top.like_count == 12
    assert top.nickname == "小明"
    assert top.ip_location == "广东"
    assert top.create_time == 1700000000000
    assert len(subs) == 2
    s1 = subs[0]
    assert s1.parent_id == "top1"
    assert s1.reply_to_comment_id == "top1"
    assert s1.like_count == 3  # 字符串数字被规整
    assert subs[1].parent_id == "top1"


def test_parse_sub_page():
    payload = {
        "data": {
            "cursor": "",
            "has_more": False,
            "comments": [
                {"id": "s9", "content": "好", "user": {"user_id": "u", "nickname": "n"}}
            ],
        }
    }
    subs = parse_sub_page(payload, "note1", "root1")
    assert subs[0].parent_id == "root1"
    assert subs[0].note_id == "note1"


def test_page_cursor():
    assert page_cursor({"data": {"cursor": "c2", "has_more": True}}) == ("c2", True)
    assert page_cursor({"data": {"cursor": "", "has_more": False}}) == ("", False)
    assert page_cursor({}) == ("", False)


def test_clean_text():
    assert clean_text("  你好   世界  ") == "你好 世界"
    assert clean_text("a\r\n\r\n\r\nb") == "a\n\nb"
    assert clean_text("  ") == ""


def test_has_text_content():
    assert has_text_content("好看")
    assert has_text_content("ok123")
    assert not has_text_content("😀😂👍")
    assert not has_text_content("😀😀")
    assert not has_text_content("!!!???")
    assert not has_text_content("   ")


def test_current_rednote_reply_fields():
    payload = {"data": {"comments": [{
        "id": "reply", "content": "这是文字回复", "create_time": 1787989136000,
        "user_info": {"user_id": "user", "nickname": "用户"},
        "target_comment": {"id": "previous-reply"},
    }]}}
    reply = parse_sub_page(payload, "note", "root")[0]
    assert reply.parent_id == "root"
    assert reply.reply_to_comment_id == "previous-reply"
    assert reply.create_time == 1787989136000
    assert (reply.user_id, reply.nickname) == ("user", "用户")


def test_rednote_encoded_emoji():
    assert not has_text_content("[笑哭R][合十R] 😂")
    assert has_text_content("有文字[笑哭R]")
