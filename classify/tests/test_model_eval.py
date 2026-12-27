"""A synthetic holdout run of history and the in-memory model."""

import hashlib
import json
import warnings
from collections.abc import Sequence
from datetime import date
from decimal import Decimal

import pytest

from moneta_classify.evaluate import RunMetrics, evaluate_samples, metrics_document
from moneta_classify.features import Sample
from moneta_classify.model import train_model
from moneta_classify.model_samples import SampleChoice, past_line, sample_line, year_samples

_ZERO = Decimal("0")
_ONE = Decimal("1")
_FIELDS = frozenset({
    "scope_top1",
    "scope_top3",
    "label_top1",
    "label_top3",
    "label_macro_f1",
    "precision_scope",
    "precision_label",
    "coverage",
    "threshold",
    "share_history",
    "share_model",
    "share_fallback",
})


def test_synthetic_run_reports_threshold_and_shares() -> None:
    """The holdout run validates, and history and the model each answer a line."""
    samples = year_samples()
    metrics = _measure(samples)
    document = metrics_document(metrics)
    _expect_document(document)
    _expect_shares(metrics)


def test_empty_split_is_refused() -> None:
    """A single month cannot be both the training set and the holdout."""
    sample = sample_line("LOJA CASA", "joint", "casa", date(2024, 6, 1))
    with pytest.raises(ValueError, match="time split"):
        _measure((sample,))


def test_holdout_mistakes_still_produce_metrics() -> None:
    """A wrong holdout label and an unseen category exercise both F1 arms."""
    metrics = _measure(_mistakes())
    assert metrics.accuracy.label_macro_f1 >= _ZERO
    assert metrics.gate.threshold >= Decimal("0.850")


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


def test_history_in_the_holdout_does_not_answer_the_holdout() -> None:
    """Three lines after the cut are not earlier than any of them, so the model has the line."""
    spring = [sample for month in range(1, 6) for sample in _pair(date(2024, month, 10))]
    late = [sample_line("LOJA VIAGEM", "joint", "viagem", date(2024, 12, n)) for n in range(1, 5)]
    metrics = _measure([*spring, *late])
    assert metrics.shares.history == _ZERO
    assert metrics.shares.model == _ONE


def test_a_household_ledger_trains_in_time() -> None:
    """A rare category weighs a lot. The fit still converges long before its limit."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        model = train_model(_ledger(600))
    assert model.scope.n_iter_.max() < 50
    assert model.label.n_iter_.max() < 50


def test_many_different_words_do_not_grow_the_model() -> None:
    """The weights stay bounded, because the worker trains inside a memory limit."""
    when = date(2024, 1, 1)
    rows: list[Sample] = []
    for number in range(1200):
        word = hashlib.sha256(str(number // 2).encode()).hexdigest()[:24]
        side = ("joint", "casa") if number % 4 < 2 else ("personal", "comida")
        rows.append(sample_line("LOJA TESTE", *side, when, SampleChoice(text=word, amount=-900)))
    assert train_model(rows).label.coef_.shape[1] < 6100


def _measure(samples: Sequence[Sample]) -> RunMetrics:
    """Evaluate one-part lines, with every one of them offered as history."""
    return evaluate_samples(samples, tuple(past_line(sample) for sample in samples))


def _pair(when: date) -> list[Sample]:
    """Two purchases of each of two merchants."""
    casa = [sample_line("LOJA CASA", "joint", "casa", when) for _ in range(2)]
    return [*casa, *(sample_line("LOJA COMIDA", "personal", "comida", when) for _ in range(2))]


def _ledger(count: int) -> list[Sample]:
    """Merchants with overlapping words, lines that contradict them, and two rare categories."""
    words = ("LOJA", "CASA", "MERCADO", "NORTE", "SUL", "LIVRO", "TESTE", "RUA", "PRAIA", "PAO")
    rows: list[Sample] = []
    for number in range(count):
        first, second = number * 7 % 10, number * number % 9
        name = f"{words[first]} {words[(first + second + 1) % 10]}"
        label = f"c{(first + second) % 7 if number % 5 else number % 7}"
        if number % 150 == 3:
            label = f"rara{number % 4}"
        scope = "personal" if number % 11 < 3 else "joint"
        choice = SampleChoice(text=f"COMPRA {name} {number}", amount=-(100 + number * 37 % 8900))
        rows.append(sample_line(name, scope, label, date(2024, 1, 1), choice))
    return rows


def _expect_document(document: dict[str, str]) -> None:
    """The stored document is JSON and every rate is between 0 and 1."""
    json.dumps(document)
    assert set(document) == _FIELDS
    for value in document.values():
        assert _ZERO <= Decimal(value) <= _ONE


def _expect_shares(metrics: RunMetrics) -> None:
    """History and the model each answer a holdout line. The floor holds."""
    assert metrics.gate.threshold >= Decimal("0.850")
    assert metrics.shares.history > _ZERO
    assert metrics.shares.model > _ZERO
    assert metrics.shares.fallback == _ZERO


def _mistakes() -> list[Sample]:
    """Separable training lines plus two holdout lines the model should miss."""
    rows: list[Sample] = []
    for month in range(1, 6):
        when = date(2024, month, 10)
        rows.extend(sample_line("LOJA CASA", "joint", "casa", when) for _ in range(3))
        rows.extend(sample_line("LOJA COMIDA", "personal", "comida", when) for _ in range(3))
    later = date(2024, 8, 10)
    rows.append(sample_line("LOJA CASA", "joint", "casa", later))
    rows.append(sample_line("LOJA COMIDA", "personal", "comida", later))
    rows.append(
        sample_line(
            "LOJA COMIDA",
            "personal",
            "comida",
            later,
            SampleChoice(text="COMPRA LOJA CASA TESTE"),
        )
    )
    rows.append(
        sample_line(
            "LOJA VIAGEM",
            "joint",
            "viagem",
            later,
            SampleChoice(text="COMPRA LOJA VIAGEM TESTE"),
        )
    )
    return rows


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
