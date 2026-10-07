import pytest

from rednote_agent.config import Config
from rednote_agent.schema import Note
from rednote_agent.store import Store


@pytest.fixture
def cfg():
    cfg = Config()
    cfg.discovery.min_likes = 0
    return cfg


@pytest.fixture
def notes():
    return [
        Note("a", "咖啡", "拉花", 2000),
        Note("b", "猫", "键盘", 3000),
        Note("c", "记录", "", 1000),
    ]


@pytest.fixture
def store(tmp_path):
    store = Store(str(tmp_path / "test.db"))
    yield store
    store.close()
