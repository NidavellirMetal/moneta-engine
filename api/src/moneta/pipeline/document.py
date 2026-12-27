"""The one proposal document of an inbox row, with its hash and its explanation."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from moneta.pipeline.build import UNSET_SCOPE, Built
from moneta.pipeline.subjects import Subject
from moneta.rules.facts import sign_of
from moneta.staging.provenance import explanation_of
from moneta_classify.pipeline import classify_batch, split_hints
from moneta_classify.pipeline_finish import cap_at_medium
from moneta_classify.pipeline_types import PipelineProposal
from moneta_contracts.enums import LinkType
from moneta_contracts.money import confidence_band

_GUESSED = frozenset({"history", "model"})
_CERTAIN = Decimal(1)


# A person has to choose the scope, so the proposal is never shown as likely.
_UNRESOLVED: dict[str, object] = {
    "unresolved": "scope_required",
    "confidence": "0.000",
    "band": "low",
    "default_scope": False,
}


@dataclass(frozen=True)
class Drafted:
    """What one inbox row stores about its proposal."""

    proposal: dict[str, object]
    digest: bytes
    explanation: dict[str, object]


@dataclass(frozen=True)
class Asked:
    """The lines to propose for, and what is already known about some of them.

    Attributes:
        subjects: The lines.
        targets: How a link names the line with that id, when not by its own row.
        carried: Allocations from the old workbook. They replace the proposal.
    """

    subjects: Sequence[Subject]
    targets: Mapping[str, Mapping[str, str]]
    carried: Mapping[str, list[dict[str, object]]]


def draft(built: Built, asked: Asked) -> tuple[dict[str, Drafted], dict[str, str]]:
    """Run the pipeline and describe each proposal.

    Returns:
        The document of each line, and the purchase of each fee that has one in the batch.
    """
    proposals = classify_batch(built.data, explain=True)
    capped = _capped(built, asked.subjects, proposals)
    subjects = {item.link.line_id: item for item in asked.subjects}
    hinted = split_hints(built.data, proposals)
    found: dict[str, Drafted] = {}
    for proposal in proposals:
        line_id = proposal.line_id
        if line_id in capped:
            proposal = cap_at_medium(proposal, built.data.threshold)
        found[line_id] = _drafted(built, proposal, asked)
        hint = line_id in hinted and line_id not in asked.carried
        found[line_id].proposal["needs_split_hint"] = hint
        if _was_capped(built, subjects[line_id], proposal):
            found[line_id].explanation["history_capped"] = True
    return found, _fees(proposals, subjects)


def proposal_digest(allocations: list[dict[str, object]]) -> bytes:
    """Hash the allocations a person is asked to confirm.

    Returns:
        The SHA-256 digest stored on the inbox row.
    """
    encoded = json.dumps(allocations, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).digest()


def _capped(
    built: Built,
    subjects: Sequence[Subject],
    proposals: Sequence[PipelineProposal],
) -> set[str]:
    """Find the lines that may not be shown as certain.

    A guess that puts a line in another member's personal scope is capped, and so is a child
    that copied such a guess.

    Returns:
        Their ids.
    """
    owners = {item.link.line_id: item.owner.member_id for item in subjects}
    capped = {
        item.line_id
        for item in proposals
        if item.source in _GUESSED and _foreign(built, item, owners[item.line_id])
    }
    children = {
        item.line_id
        for item in proposals
        if item.link is not None and item.link.parent_id in capped
    }
    return capped | children


def _foreign(built: Built, proposal: PipelineProposal, member: object) -> bool:
    """Return whether a part falls in the personal scope of someone else.

    Returns:
        True when it does.
    """
    scopes = built.personal_scopes
    return any(
        part.scope_code in scopes and scopes[part.scope_code] != member for part in proposal.parts
    )


def _was_capped(built: Built, subject: Subject, proposal: PipelineProposal) -> bool:
    """Return whether history read only the newest lines of this merchant.

    Returns:
        True when the proposal came from such a history.
    """
    link = subject.link
    key = (link.key.merchant_key, sign_of(link.amount_minor))
    return proposal.source == "history" and key in built.capped


def _drafted(built: Built, proposal: PipelineProposal, asked: Asked) -> Drafted:
    """Describe one proposal.

    Returns:
        The document, the hash of its allocations, and the explanation.
    """
    threshold = built.data.threshold
    carried = asked.carried.get(proposal.line_id)
    allocations = [part.model_dump(mode="json") for part in proposal.parts]
    source = proposal.source
    scope, label = proposal.scope_confidence, proposal.label_confidence
    if carried is not None:
        allocations, source, scope, label = carried, "legacy", _CERTAIN, _CERTAIN
    unset = any(part["scope_code"] == UNSET_SCOPE for part in allocations)
    if unset:
        allocations = [_placed(part) for part in allocations]
    digest = proposal_digest(allocations)
    document: dict[str, object] = {
        "allocations": allocations,
        "source": source,
        "hash": digest.hex(),
        "confidence": str(min(scope, label)),
        "band": confidence_band(scope, label, threshold).value,
        "default_scope": source == "fallback",
        "possible_duplicate_of": None,
        "needs_split_hint": False,
    }
    if unset:
        document |= _UNRESOLVED
    link = _reference(proposal, asked.targets)
    if link is not None:
        document["link"] = link
    return Drafted(document, digest, explanation_of(proposal, source, built.model_version))


def _placed(part: dict[str, object]) -> dict[str, object]:
    """Leave the scope of a part unset when only the missing account default named it.

    Returns:
        The part.
    """
    return {**part, "scope_code": None} if part["scope_code"] == UNSET_SCOPE else part


def _reference(
    proposal: PipelineProposal,
    targets: Mapping[str, Mapping[str, str]],
) -> dict[str, str] | None:
    """Name the other end of a link. It is not part of the hash.

    Returns:
        The reference, or None when the line has no link.
    """
    link = proposal.link
    if link is None:
        return None
    named = {"type": link.link_type.value}
    if link.statement_id is not None:
        return {**named, "statement_id": link.statement_id}
    parent = str(link.parent_id)
    return {**named, **targets.get(parent, {"parent_txn_id": parent})}


def _fees(
    proposals: Sequence[PipelineProposal],
    subjects: Mapping[str, Subject],
) -> dict[str, str]:
    """Pair each conversion fee with its purchase, when both are lines of the batch.

    Returns:
        The purchase id, by fee id.
    """
    return {
        item.line_id: str(item.link.parent_id)
        for item in proposals
        if item.link is not None
        and item.link.link_type is LinkType.FX_FEE
        and item.link.parent_id in subjects
    }
