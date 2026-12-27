"""Whether the holdout lets the model mark a line as high."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from moneta_classify.evaluate import RunMetrics, evaluate_samples
from moneta_classify.features import Sample
from moneta_classify.model_samples import SampleChoice, past_line, sample_line

_ZERO = Decimal(0)
_ONE = Decimal(1)


def test_unseparated_lines_report_zero_precision() -> None:
    """Identical text cannot clear 0.85, so precision at the floor is zero."""
    metrics = _measure(_flat())
    assert metrics.gate.precision_scope == _ZERO
    assert metrics.gate.precision_label == _ZERO
    assert metrics.gate.coverage == _ZERO
    assert metrics.gate.reached is False


def test_a_precise_holdout_reaches_the_target() -> None:
    """Separable lines keep both heads right, so the model may mark a line as high."""
    rows = [sample for month in range(1, 13) for sample in _pair(date(2024, month, 10))]
    metrics = _measure(rows)
    assert metrics.gate.precision_label == _ONE
    assert metrics.gate.reached is True


def _flat() -> list[Sample]:
    """Identical text and amount, with two labels, across the time split."""
    rows: list[Sample] = []
    choice = SampleChoice(text="COMPRA LOJA TESTE", amount=-1000)
    for month, category, scope in (
        (1, "casa", "joint"),
        (1, "comida", "personal"),
        (12, "casa", "joint"),
        (12, "comida", "personal"),
    ):
        when = date(2024, month, 15)
        rows.extend(sample_line("LOJA TESTE", scope, category, when, choice) for _ in range(4))
    return rows


def _measure(samples: Sequence[Sample]) -> RunMetrics:
    """Evaluate one-part lines, with every one of them offered as history."""
    return evaluate_samples(samples, tuple(past_line(sample) for sample in samples))


def _pair(when: date) -> list[Sample]:
    """Two purchases of each of two merchants."""
    casa = [sample_line("LOJA CASA", "joint", "casa", when) for _ in range(2)]
    return [*casa, *(sample_line("LOJA COMIDA", "personal", "comida", when) for _ in range(2))]
