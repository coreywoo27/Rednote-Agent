from pathlib import Path
from unittest.mock import Mock

import pytest

from rednote_agent.platform import GuardedTransport, RedNotePlatform, check_result, parse_likes
from rednote_agent.schema import (
    AuthenticationError,
    Candidate,
    Note,
    PlatformError,
    PublishUncertainError,
    RiskControlError,
)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("1.2万+", 12000),
        ("2k", 2000),
        ("1,234", 1234),
        (None, 0),
        ("未知", 0),
    ],
)
def test_parse_likes(value, expected):
    assert parse_likes(value) == expected


@pytest.mark.parametrize(
    "code,error", [(461, RiskControlError), (429, RiskControlError), (401, AuthenticationError)]
)
def test_risk_and_auth(code, error):
    with pytest.raises(error):
        check_result(False, "", {"code": code})


def test_bounded_discovery_and_duplicate_filter(cfg):
    cfg.discovery.max_pages = 2
    cfg.rate.interval_min = cfg.rate.interval_max = 0
    platform = RedNotePlatform(cfg)
    item = {
        "model_type": "note",
        "id": "a",
        "xsec_token": "secret-token",
        "note_card": {
            "display_title": "咖啡",
            "type": "normal",
            "interact_info": {"liked_count": "1.2万"},
        },
    }
    platform.apis = Mock()
    platform.apis.get_homefeed_recommend.side_effect = [
        (True, "", {"data": {"items": [item, item], "cursor_score": "next"}}),
        (True, "", {"data": {"items": [item], "cursor_score": "next2"}}),
    ]
    result = list(platform.discover())
    assert len(result) == 1 and platform.apis.get_homefeed_recommend.call_count == 2
    assert "secret-token" not in repr(result[0])


def test_detail_identity_and_image_parsing(cfg):
    platform = RedNotePlatform(cfg)
    platform.pause = Mock()
    platform.apis = Mock()
    platform.apis.get_note_info.return_value = (
        True,
        "",
        {
            "data": {
                "items": [
                    {
                        "id": "a",
                        "note_card": {
                            "title": "咖啡",
                            "desc": "拉花",
                            "image_list": [{"url_default": "https://example.com/a.jpg"}],
                            "interact_info": {"liked_count": "2000"},
                            "tag_list": [{"name": "咖啡"}],
                        },
                    }
                ]
            }
        },
    )
    note = platform.read(Candidate("a", "token"))
    assert note.images == ("https://example.com/a.jpg",) and note.tags == ("咖啡",)
    with pytest.raises(PlatformError):
        platform.read(Candidate("b", "token"))


def test_publish_contract_and_uncertain_response(cfg):
    cfg.session.dry_run = False
    platform = RedNotePlatform(cfg)
    platform.pause = Mock()
    platform.apis = Mock(base_url="https://example.com")
    platform.apis._request_params.return_value = ({"x-s": "signed"}, {"a1": "test"}, "body")
    response = platform.apis.http.post.return_value
    response.status_code = 200
    response.json.return_value = {"success": True, "data": {"comment": {"id": "123"}}}
    assert platform.publish(Note("a", "title", "text"), "评论") == "123"
    platform.apis._request_params.assert_called_with(
        "/api/sns/web/v1/comment/post", {"note_id": "a", "content": "评论", "at_users": []}, "POST"
    )
    response.json.return_value = {"success": True, "data": {}}
    with pytest.raises(PublishUncertainError):
        platform.publish(Note("a", "title", "text"), "评论")
    cfg.session.dry_run = True
    with pytest.raises(PlatformError):
        platform.publish(Note("a", "title", "text"), "评论")


def test_login_factory_failure_transport_cleanup(cfg, monkeypatch):
    from rednote_agent.platform import load_legacy

    legacy = Path(__file__).resolve().parents[2] / "read_comment"
    if not legacy.is_dir():
        pytest.skip("read_comment sibling is optional for offline tests")
    apis, auth = load_legacy(str(legacy))
    from xhs_utils.xhs_pc import http

    transport = Mock()
    monkeypatch.setattr(http, "PcHttpClient", lambda: transport)
    monkeypatch.setattr(auth, "from_cookie", Mock(side_effect=RuntimeError("bootstrap failed")))
    monkeypatch.setattr("rednote_agent.platform.load_legacy", lambda path: (apis, auth))
    platform = RedNotePlatform(cfg, "test-cookie")
    with pytest.raises(RuntimeError):
        platform.login()
    platform.close()
    transport.close.assert_called_once()
    assert platform.auth is None and platform.cookies == ""


@pytest.mark.parametrize(
    "status,error",
    [
        (461, RiskControlError),
        (429, RiskControlError),
        (401, AuthenticationError),
        (403, AuthenticationError),
    ],
)
def test_transport_stops_on_non_json_http_response(status, error):
    inner = Mock()
    inner.request.return_value = Mock(status_code=status)
    transport = GuardedTransport(inner)
    with pytest.raises(error):
        transport.get("https://example.com")
    # A swallowed exception in the legacy API cannot clear the latch or issue another request.
    with pytest.raises(error):
        transport.post("https://example.com")
    inner.request.assert_called_once()
    transport.close()
    transport.close()
    inner.close.assert_called_once()


def test_legacy_swallowed_risk_is_recovered(cfg):
    platform = RedNotePlatform(cfg)
    platform.transport = GuardedTransport(Mock())
    platform.transport.last_error = RiskControlError("HTTP 461")
    with pytest.raises(RiskControlError):
        platform._data((False, "non JSON response", None))


@pytest.mark.parametrize(
    "response_json",
    [[], {}, {"success": True, "data": [1]}, {"success": True, "data": {"comment": "invalid"}}],
)
def test_malformed_publish_responses_are_uncertain(cfg, response_json):
    cfg.session.dry_run = False
    platform = RedNotePlatform(cfg)
    platform.pause = Mock()
    platform.apis = Mock(base_url="https://example.com")
    platform.apis._request_params.return_value = ({}, {}, "body")
    response = platform.apis.http.post.return_value
    response.status_code = 200
    response.json.return_value = response_json
    with pytest.raises(PublishUncertainError):
        platform.publish(Note("a", "title", "text"), "评论")


@pytest.mark.parametrize("login", ["qrcode", "phone"])
def test_missing_interactive_login_fails_before_session_creation(cfg, monkeypatch, tmp_path, login):
    cfg.platform.login = login
    cfg.platform.read_comment_path = str(tmp_path)
    legacy = Path(__file__).resolve().parents[2] / "read_comment"
    if not legacy.is_dir():
        pytest.skip("read_comment sibling is optional for offline tests")
    from rednote_agent.platform import load_legacy

    apis, auth = load_legacy(str(legacy))
    monkeypatch.setattr("rednote_agent.platform.load_legacy", lambda path: (apis, auth))
    platform = RedNotePlatform(cfg)
    with pytest.raises(ValueError, match="xhs_pc_login_apis"):
        platform.login()
    assert platform.transport is None
