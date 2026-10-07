import json

import pytest

from rednote_agent.agent import Agent
from rednote_agent.platform import FixturePlatform
from rednote_agent.schema import (
    AuthenticationError,
    Decision,
    PublishUncertainError,
    RiskControlError,
)


class Model:
    def __init__(self, decisions=None, error=None):
        self.decisions = decisions or {}
        self.error = error
        self.inputs = []
        self.reset_count = 0
        self.closed = False

    def decide(self, note):
        self.inputs.append(note)
        if self.error:
            raise self.error
        return self.decisions.get(
            note.note_id,
            Decision(
                action="comment",
                reason="适合留言",
                confidence=0.9,
                comment=f"评论 {note.note_id}",
            ),
        )

    def reset(self):
        self.reset_count += 1

    def close(self):
        self.closed = True


class WritablePlatform(FixturePlatform):
    def __init__(self, notes, error=None):
        super().__init__(notes)
        self.writes = []
        self.error = error
        self.advances = 0

    def discover(self):
        for candidate in super().discover():
            self.advances += 1
            yield candidate

    def publish(self, note, comment):
        self.writes.append((note.note_id, comment))
        if self.error:
            raise self.error
        return "comment-id-" + note.note_id


def test_draft_exit_no_publish_and_isolation(cfg, notes, store):
    model = Model({"b": Decision(action="exit", reason="跳过", confidence=0.9)})
    platform = WritablePlatform(notes)
    agent = Agent(cfg, platform, model, store)
    result = agent.run()
    assert (result.visited, result.drafts, result.skipped, result.published) == (3, 2, 1, 0)
    assert not platform.writes
    assert [note.note_id for note in model.inputs] == ["a", "b", "c"]
    assert model.reset_count == 3 and model.closed and platform.closed
    assert agent.graph.checkpointer is None
    # Every invocation returns only its outcome after clearing per-note values.
    state = agent._reset({"note": notes[0]})
    assert state == {"candidate": None, "note": None, "decision": None}


@pytest.mark.parametrize("notes_cap,comments_cap,expected", [(1, 3, 1), (10, 1, 1), (10, 0, 0)])
def test_caps_do_not_advance_discovery(cfg, notes, store, notes_cap, comments_cap, expected):
    cfg.session.max_notes = notes_cap
    cfg.session.max_comments = comments_cap
    platform = WritablePlatform(notes)
    result = Agent(cfg, platform, Model(), store).run()
    assert result.visited == expected
    assert platform.advances == expected


def test_persistent_dedup_and_separate_draft_publish_scopes(cfg, notes, store):
    Agent(cfg, WritablePlatform(notes), Model(), store).run()
    rerun = Agent(cfg, WritablePlatform(notes), Model(), store).run()
    assert rerun.visited == 0 and rerun.duplicates == 3
    cfg.session.dry_run = False
    platform = WritablePlatform(notes)
    result = Agent(cfg, platform, Model(), store).run()
    assert result.published == 3 and len(platform.writes) == 3
    assert Agent(cfg, WritablePlatform(notes), Model(), store).run().published == 0


@pytest.mark.parametrize(
    "error,status",
    [
        (RiskControlError("risk"), "blocked"),
        (AuthenticationError("expired"), "blocked"),
        (PublishUncertainError("timeout"), "uncertain"),
    ],
)
def test_write_failure_stops_and_never_retries(cfg, notes, store, error, status):
    cfg.session.dry_run = False
    platform = WritablePlatform(notes, error)
    result = Agent(cfg, platform, Model(), store).run()
    assert result.status == status and result.visited == 1 and len(platform.writes) == 1
    row = store.db.execute("SELECT * FROM attempts").fetchone()
    assert row["status"] == status
    # Reserve remains after ambiguous outcome; restarting cannot retry note a.
    resumed = WritablePlatform(notes[:1])
    assert Agent(cfg, resumed, Model(), store).run().duplicates == 1
    assert not resumed.writes and platform.closed


def test_model_error_limit_and_redacted_audit(cfg, notes, store):
    cfg.session.max_errors = 2
    model = Model(error=ValueError("secret-cookie-value"))
    platform = WritablePlatform(notes)
    result = Agent(cfg, platform, model, store).run()
    assert (result.status, result.errors, result.visited) == ("error_limit", 2, 2)
    assert model.reset_count == 2 and model.closed and platform.closed
    assert "secret" not in str([dict(row) for row in store.db.execute("SELECT * FROM attempts")])


def test_discovery_risk_cleanup(cfg, notes, store):
    class RiskPlatform(WritablePlatform):
        def discover(self):
            raise RiskControlError("stop")

    platform, model = RiskPlatform(notes), Model()
    result = Agent(cfg, platform, model, store).run()
    assert result.status == "blocked" and result.visited == 0
    assert platform.closed and model.closed
    assert store.db.execute("SELECT status FROM runs").fetchone()[0] == "blocked"


def test_detail_filters_include_body_and_exclude(cfg, notes, store):
    cfg.discovery.include_keywords = ["拉花"]
    cfg.discovery.exclude_keywords = ["键盘"]
    model = Model()
    result = Agent(cfg, WritablePlatform(notes), model, store).run()
    assert result.drafts == 1 and result.skipped == 2
    assert [note.note_id for note in model.inputs] == ["a"]


def test_claim_survives_crash_and_is_atomic_between_connections(cfg, store):
    from rednote_agent.store import Store

    path = store.db.execute("PRAGMA database_list").fetchone()[2]
    run = store.start("publish")
    assert store.claim("account:publish", "a", run)
    other = Store(path)
    try:
        assert not other.claim("account:publish", "a", run)
    finally:
        other.close()


def test_export_has_decisions_without_tokens(cfg, notes, store, tmp_path):
    Agent(cfg, WritablePlatform(notes), Model(), store).run()
    path = store.export(str(tmp_path / "export.jsonl"))
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert rows[0]["decision"]["action"] == "comment"
    assert "token" not in rows[0]


def test_interrupt_cleans_up_and_preserves_publish_claim(cfg, notes, store):
    cfg.session.dry_run = False
    platform = WritablePlatform(notes, KeyboardInterrupt())
    model = Model()
    result = Agent(cfg, platform, model, store).run()
    assert result.status == "interrupted"
    assert model.closed and platform.closed and model.reset_count == 1
    assert store.db.execute("SELECT status FROM attempts").fetchone()[0] == "publishing"


def test_publishing_status_is_committed_before_network(cfg, notes, store):
    cfg.session.dry_run = False
    cfg.session.max_comments = 1

    class AuditedPlatform(WritablePlatform):
        def publish(self, note, comment):
            assert store.db.execute("SELECT status FROM attempts").fetchone()[0] == "publishing"
            return super().publish(note, comment)

    result = Agent(cfg, AuditedPlatform(notes), Model(), store).run()
    assert result.published == 1
