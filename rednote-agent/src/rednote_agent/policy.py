from .config import DiscoveryConfig, ModelConfig
from .schema import Candidate, Decision, Note


def accepts(note: Candidate | Note, cfg: DiscoveryConfig, *, detail: bool = False) -> bool:
    if note.likes < cfg.min_likes or note.note_type not in cfg.note_types:
        return False
    text = note.title
    if isinstance(note, Note):
        text += "\n" + note.text + "\n" + " ".join(note.tags)
    text = text.casefold()
    if any(term.casefold() in text for term in cfg.exclude_keywords):
        return False
    # Includes are checked on detail: a feed title may omit the desired word.
    if detail and cfg.include_keywords:
        return any(term.casefold() in text for term in cfg.include_keywords)
    return True


def enforce_decision(decision: Decision, cfg: ModelConfig) -> Decision:
    if decision.action == "comment":
        if decision.confidence < cfg.min_confidence:
            return Decision(action="exit", reason="模型置信度低于阈值", confidence=1.0)
        if len(decision.comment) > cfg.max_comment_chars:
            return Decision(action="exit", reason="评论超过长度上限", confidence=1.0)
    return decision
