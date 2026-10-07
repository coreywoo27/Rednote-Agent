import pytest
from pydantic import ValidationError

from rednote_agent.config import Config, ModelConfig, load_config
from rednote_agent.models import parse_decision
from rednote_agent.policy import enforce_decision
from rednote_agent.schema import Decision


@pytest.mark.parametrize(
    "data",
    [
        {"session": {"max_notes": 0}},
        {"session": {"max_comments": -1}},
        {"rate": {"interval_min": 9, "interval_max": 2}},
        {"discovery": {"source": "search", "query": ""}},
        {"session": {"max_note": 2}},
        {"model": {"min_confidence": 2}},
    ],
)
def test_invalid_config(data):
    with pytest.raises(ValidationError):
        Config.model_validate(data)


def test_paths_are_relative_to_config(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text('[platform]\nread_comment_path="../read_comment"\n')
    cfg = load_config(config)
    assert cfg.session.db_path == str(tmp_path / "data/agent.db")
    assert cfg.platform.read_comment_path == str(tmp_path.parent / "read_comment")


@pytest.mark.parametrize(
    "output",
    [
        '{"action":"delete","reason":"x","confidence":0.8}',
        '{"action":"comment","reason":"x","confidence":0.8,"comment":""}',
        '{"action":"exit","reason":"x","confidence":0.8,"comment":"x"}',
        '{"action":"exit","reason":"x","confidence":1.8}',
        '{"action":"exit","reason":"x","confidence":0.8,"tool":"post"}',
        '{"action":"exit","reason":"x","confidence":"0.8"}',
        'Here is the result: {"action":"exit","reason":"x","confidence":0.8}',
    ],
)
def test_bad_model_output_rejected(output):
    with pytest.raises(ValidationError):
        parse_decision(output)


def test_fenced_json_and_decision_guards():
    decision = parse_decision(
        '```json\n{"action":"comment","reason":"x","confidence":0.6,"comment":"测试"}\n```'
    )
    assert enforce_decision(decision, ModelConfig()).action == "exit"
    long = Decision(action="comment", reason="x", confidence=0.9, comment="x" * 201)
    assert enforce_decision(long, ModelConfig()).action == "exit"
