"""Categorization pipeline. The first decisive step wins and nothing is registered."""

from collections.abc import Mapping, Sequence

from moneta_classify.history import index_past, often_split
from moneta_classify.history_types import PastLine
from moneta_classify.model import ModelScore, score_model
from moneta_classify.pipeline_linked import as_parent_parts
from moneta_classify.pipeline_links import index_links
from moneta_classify.pipeline_rows import as_sample
from moneta_classify.pipeline_steps import Prepared, decide, history_query
from moneta_classify.pipeline_types import PipelineInput, PipelineLine, PipelineProposal

_OWN = frozenset({"rule", "history", "model", "fallback"})


def classify_batch(data: PipelineInput, *, explain: bool = False) -> tuple[PipelineProposal, ...]:
    """Label a batch. Linkers, then rules, then history, then the model, then the default.

    A fee or a refund is labelled after every other line, so that it can copy the proposal of a
    purchase in the same batch.

    Returns:
        One proposal per line, in input order. Confirming a line is a later decision.
    """
    index = index_links(data.lines, data.links)
    batch = Prepared(data, index, index_past(data.past), _scores(data), explain)
    held = data.links.parent_parts
    found = {
        line.link.line_id: decide(line, batch, held)
        for line in data.lines
        if line.link.line_id not in index.parents
    }
    parts = {key: as_parent_parts(item) for key, item in found.items()} | dict(held)
    for line in data.lines:
        if line.link.line_id in index.parents:
            found[line.link.line_id] = decide(line, batch, parts)
    return tuple(found[line.link.line_id] for line in data.lines)


def split_hints(data: PipelineInput, proposals: Sequence[PipelineProposal]) -> frozenset[str]:
    """Name the lines proposed as one part for a merchant that is often split.

    A line that copied its parts from a link is not named.

    Returns:
        Their ids.
    """
    past = index_past(data.past)
    lines = {line.link.line_id: line for line in data.lines}
    single = (item for item in proposals if item.source in _OWN and len(item.parts) == 1)
    return frozenset(item.line_id for item in single if _often(lines[item.line_id], past))


def _often(line: PipelineLine, past: Mapping[tuple[str, str], tuple[PastLine, ...]]) -> bool:
    """Return whether the history of a line's merchant is often split.

    Returns:
        True when it is.
    """
    query = history_query(line)
    return often_split(query, past.get((query.merchant_key, query.sign), ()))


def _scores(data: PipelineInput) -> dict[str, ModelScore]:
    """Score every line when a model was supplied.

    Returns:
        Scores keyed by line id. An absent model scores nothing.
    """
    if data.model is None:
        return {}
    samples = tuple(as_sample(line) for line in data.lines)
    scored = score_model(data.model, samples)
    return {line.link.line_id: score for line, score in zip(data.lines, scored, strict=True)}
