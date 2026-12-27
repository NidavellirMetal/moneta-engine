"""History and model steps of the pipeline. Nothing is registered."""

from dataclasses import replace
from decimal import Decimal

from moneta_classify.pipeline import classify_batch
from moneta_classify.pipeline_samples import batch, mixed_batch, staged
from moneta_classify.pipeline_types import PipelineProposal


def test_history_explains_a_repeated_merchant() -> None:
    """Three earlier lines are enough, and a tag rule still applies."""
    history = _found()["hist"]
    assert history.source == "history"
    assert history.parts[0].tags == ["viagem"]
    _expect_count(history)


def test_the_model_labels_an_unseen_merchant() -> None:
    """A line with no linker, rule, or history uses the trained heads."""
    modeled = _found()["nova"]
    assert modeled.source == "model"
    assert sum(part.amount_minor for part in modeled.parts) == -1000
    _expect_ranked(modeled)


def test_a_model_below_the_target_never_marks_a_line_as_high() -> None:
    """A repeated training line is certain. Only a trusted model may show that."""
    line = staged("nova", "LOJA NOVA", "COMPRA LOJA CASA TESTE")
    data = batch((line,), model=True)
    assert data.model is not None
    low = replace(data, threshold=Decimal("0.5"))
    trusted = classify_batch(low)[0]
    assert min(trusted.scope_confidence, trusted.label_confidence) >= low.threshold
    doubted = classify_batch(replace(low, model=replace(data.model, trusted=False)))[0]
    assert doubted.source == "model"
    assert doubted.parts == trusted.parts
    assert max(doubted.scope_confidence, doubted.label_confidence) < low.threshold


def _found() -> dict[str, PipelineProposal]:
    """Run the mixed batch once."""
    return {item.line_id: item for item in classify_batch(mixed_batch(), explain=True)}


def _expect_count(proposal: PipelineProposal) -> None:
    """The history explanation records the three voters."""
    assert proposal.explanation is not None
    assert proposal.explanation.history is not None
    assert proposal.explanation.history.count == 3


def _expect_ranked(proposal: PipelineProposal) -> None:
    """The model explanation lists the leading scope."""
    assert proposal.explanation is not None
    assert proposal.explanation.model is not None
    assert proposal.explanation.model.scopes
