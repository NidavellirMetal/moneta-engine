"""What registered lines would become. The lines are not changed."""

from collections.abc import Mapping, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from moneta.ledger.codes import tag_ids
from moneta.ledger.keep import Kept, spread
from moneta.models import Account, Rule, Txn
from moneta.pipeline.build import UNSET_SCOPE, build_input, rule_input
from moneta.pipeline.subjects import Subject, of_txn
from moneta.rules.check import parsed_action
from moneta.runs.parts import kept_in, stored_kept, text_of
from moneta.runs.snapshots import Part
from moneta_classify.pipeline import classify_batch
from moneta_classify.pipeline_types import PipelineInput, PipelineProposal
from moneta_classify.rule_eval import CompiledRuleset, SourceRule, compile_ruleset
from moneta_contracts.api import AllocationDraft

_DECIDES = frozenset({"rule", "history"})
_SECONDS = 30


def rule_of(db: DbSession, rule_id: UUID | None) -> CompiledRuleset | str:
    """Compile the one rule that a preview tries.

    Returns:
        The ruleset, or a problem code.
    """
    if rule_id is None:
        return "invalid_body"
    row = db.get(Rule, rule_id)
    if row is None:
        return "not_found"
    action = parsed_action(row.action)
    if row.priority is None or action is None:
        return "rule_invalid"
    source = SourceRule(str(row.id), row.priority, action, row.match, row.version, True)
    return compile_ruleset((source,))


def proposed(
    db: DbSession,
    txns: Sequence[Txn],
    current: Mapping[UUID, list[Part]],
    rule: CompiledRuleset | None,
) -> dict[UUID, list[Part]]:
    """Run the pipeline for some registered lines.

    A line keeps its scope when the step that decides names none. A line with several scopes is
    then left out, because nothing says which one is meant.

    Args:
        db: The session.
        txns: The lines.
        current: Their parts. What a person added to them stays on the new parts.
        rule: The only rule to try. Without one, every active rule and the history decide.

    Returns:
        The new parts of each line that a rule or its history labels.
    """
    kinds = _kinds(db)
    subjects = [of_txn(kinds[txn.account_id], _scope(current[txn.id]), txn) for txn in txns]
    found: dict[UUID, list[Part]] = {}
    for proposal in classify_batch(_input(db, subjects, rule), explain=True):
        if proposal.source in _DECIDES and not _open(proposal):
            txn_id = UUID(proposal.line_id)
            found[txn_id] = _parts(db, proposal, current[txn_id])
    return found


def _input(
    db: DbSession, subjects: Sequence[Subject], rule: CompiledRuleset | None
) -> PipelineInput:
    """Choose what may decide.

    Returns:
        The pipeline input. It never holds a model, which only the worker has.
    """
    if rule is not None:
        return rule_input(db, subjects, rule)
    return build_input(db, subjects, seconds=_SECONDS).data


def _kinds(db: DbSession) -> dict[UUID, str]:
    """Read the kind of every account.

    Returns:
        The kinds, by account.
    """
    return dict(db.execute(select(Account.id, Account.kind)).all())


def _scope(parts: Sequence[Part]) -> str:
    """Name the scope of a line.

    Returns:
        The code, or an empty one when its parts have several.
    """
    codes = {text_of(part, "scope_code") for part in parts}
    return codes.pop() if len(codes) == 1 else ""


def _open(proposal: PipelineProposal) -> bool:
    """Return whether a part has no scope, because neither the step nor the line names one."""
    return any(part.scope_code == UNSET_SCOPE for part in proposal.parts)


def _parts(db: DbSession, proposal: PipelineProposal, before: Sequence[Part]) -> list[Part]:
    """Describe the new parts, with what a person had added to the old ones.

    Returns:
        The stored parts.
    """
    held = spread([kept_in(part) for part in before], len(proposal.parts))
    origin = _origin(proposal)
    return [
        _part(part) | origin | stored_kept(_joined(db, part, kept))
        for part, kept in zip(proposal.parts, held, strict=True)
    ]


def _part(part: AllocationDraft) -> Part:
    """Copy the labels of a draft.

    Returns:
        The stored part.
    """
    return {
        "amount_minor": part.amount_minor,
        "scope_code": part.scope_code,
        "category_code": part.category_code,
        "subcategory_code": part.subcategory_code or "",
        "source": part.source.value,
    }


def _origin(proposal: PipelineProposal) -> Part:
    """Name what decided, and how sure it is.

    Returns:
        The stored fields.
    """
    rule = None if proposal.explanation is None else proposal.explanation.rule
    decided = rule if proposal.source == "rule" else None
    return {
        "confidence": str(min(proposal.scope_confidence, proposal.label_confidence)),
        "rule_id": None if decided is None else decided.rule_id,
        "rule_version": None if decided is None else decided.version,
        "model_version": None,
    }


def _joined(db: DbSession, part: AllocationDraft, held: Kept) -> Kept:
    """Add the tags and the beneficiary of a rule to those a person set.

    A tag that does not exist is left out.

    Returns:
        What the new part carries.
    """
    tags = tuple(dict.fromkeys((*(tag_ids(db, list(part.tags)) or ()), *held.tags)))
    return Kept(tags, part.note or held.note, part.beneficiary_id or held.beneficiary_id)
