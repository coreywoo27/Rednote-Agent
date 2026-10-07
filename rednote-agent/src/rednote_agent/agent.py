"""A fresh LangGraph invocation for each note, inside a bounded session."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .config import Config
from .interfaces import Model, Platform
from .policy import accepts, enforce_decision
from .schema import (
    AuthenticationError,
    Candidate,
    Decision,
    Note,
    PublishUncertainError,
    RiskControlError,
)
from .store import Store

logger = logging.getLogger(__name__)


class NoteState(TypedDict, total=False):
    candidate: Candidate | None
    note: Note | None
    decision: Decision | None
    outcome: str


@dataclass
class Summary:
    run_id: str
    status: str = "completed"
    visited: int = 0
    duplicates: int = 0
    skipped: int = 0
    drafts: int = 0
    published: int = 0
    errors: int = 0


class Agent:
    def __init__(self, cfg: Config, platform: Platform, model: Model, store: Store):
        self.cfg, self.platform, self.model, self.store = cfg, platform, model, store
        self.scope = ""
        graph = StateGraph(NoteState)
        graph.add_node("read", self._read)
        graph.add_node("decide", self._decide)
        graph.add_node("act", self._act)
        graph.add_node("reset", self._reset)
        graph.add_edge(START, "read")
        graph.add_conditional_edges("read", lambda state: "decide" if state["note"] else "reset")
        graph.add_edge("decide", "act")
        graph.add_edge("act", "reset")
        graph.add_edge("reset", END)
        # No checkpointer/store/memory: audit SQLite is never fed back to the model.
        self.graph = graph.compile()

    def _read(self, state: NoteState):
        candidate = state["candidate"]
        note = self.platform.read(candidate)
        if not accepts(note, self.cfg.discovery, detail=True):
            self.store.update(self.scope, candidate.note_id, "filtered", note=note)
            return {"note": None, "outcome": "skipped"}
        self.store.update(self.scope, note.note_id, "read", note=note)
        return {"note": note}

    def _decide(self, state: NoteState):
        decision = self.model.decide(state["note"])
        if not isinstance(decision, Decision):
            raise TypeError("model must return a validated Decision")
        return {"decision": enforce_decision(decision, self.cfg.model)}

    def _act(self, state: NoteState):
        note, decision = state["note"], state["decision"]
        if decision.action == "exit":
            outcome = "skipped"
            self.store.update(self.scope, note.note_id, "exit", decision=decision)
        elif self.cfg.session.dry_run:
            outcome = "drafts"
            self.store.update(self.scope, note.note_id, "draft", decision=decision)
        else:
            self.store.update(self.scope, note.note_id, "publishing", decision=decision)
            comment_id = self.platform.publish(note, decision.comment)
            outcome = "published"
            self.store.update(self.scope, note.note_id, "published", comment_id=comment_id)
        logger.info("note=%s action=%s outcome=%s", note.note_id, decision.action, outcome)
        return {"outcome": outcome}

    def _reset(self, state: NoteState):
        # Clear all per-note content, not the persistent audit or signed auth session.
        return {"candidate": None, "note": None, "decision": None}

    def run(self) -> Summary:
        run_id = self.store.start("draft" if self.cfg.session.dry_run else "publish")
        summary = Summary(run_id)
        consecutive_errors = 0
        try:
            self.platform.login()
            self.scope = self.platform.scope + (
                ":draft" if self.cfg.session.dry_run else ":publish"
            )
            iterator = iter(self.platform.discover())
            while summary.visited < self.cfg.session.max_notes:
                # Check before next(): reaching a cap must not fetch another feed page.
                if summary.drafts + summary.published >= self.cfg.session.max_comments:
                    break
                try:
                    candidate = next(iterator)
                except StopIteration:
                    break
                if not accepts(candidate, self.cfg.discovery):
                    continue
                if not self.store.claim(self.scope, candidate.note_id, run_id):
                    summary.duplicates += 1
                    continue
                summary.visited += 1
                try:
                    result = self.graph.invoke(
                        {
                            "candidate": candidate,
                            "note": None,
                            "decision": None,
                            "outcome": "",
                        },
                        config={"recursion_limit": 10},
                    )
                    outcome = result["outcome"]
                    setattr(summary, outcome, getattr(summary, outcome) + 1)
                    consecutive_errors = 0
                except (RiskControlError, AuthenticationError, PublishUncertainError) as error:
                    status = "uncertain" if isinstance(error, PublishUncertainError) else "blocked"
                    self.store.update(
                        self.scope, candidate.note_id, status, error=type(error).__name__
                    )
                    summary.errors += 1
                    summary.status = status
                    break
                except Exception as error:
                    # Store class names only: API errors may contain authorization headers.
                    self.store.update(
                        self.scope, candidate.note_id, "error", error=type(error).__name__
                    )
                    summary.errors += 1
                    consecutive_errors += 1
                    logger.warning("note=%s failed: %s", candidate.note_id, type(error).__name__)
                    if consecutive_errors >= self.cfg.session.max_errors:
                        summary.status = "error_limit"
                        break
                finally:
                    self.model.reset()
            if summary.status == "completed" and summary.errors:
                summary.status = "completed_with_errors"
        except (RiskControlError, AuthenticationError) as error:
            summary.errors += 1
            summary.status = "blocked"
            logger.warning("session stopped: %s", type(error).__name__)
        except KeyboardInterrupt:
            summary.status = "interrupted"
        except Exception as error:
            summary.status = "failed"
            summary.errors += 1
            logger.error("session failed: %s", type(error).__name__)
        finally:
            # Independent finally blocks guarantee all cleanup even if one resource fails.
            try:
                self.model.close()
            finally:
                try:
                    self.platform.close()
                finally:
                    self.store.finish(run_id, summary.status, asdict(summary))
        return summary
