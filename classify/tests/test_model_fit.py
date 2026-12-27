"""The fit ends, and its size stays bounded, on a ledger with the skew of a real one."""

import hashlib
import warnings
from datetime import date

from moneta_classify.features import Sample
from moneta_classify.model import score_model, train_model
from moneta_classify.model_samples import SampleChoice, repeated_samples, sample_line


def test_lines_are_scored_in_memory() -> None:
    """Repeated lines train, and each scored line gets a leading class."""
    samples = repeated_samples()
    scores = score_model(train_model(samples), samples[:2])
    assert [score.label.top[0] for score in scores] == ["casa|*", "casa|*"]


def test_a_household_ledger_trains_in_time() -> None:
    """A rare category weighs a lot. The fit still converges long before its limit."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        model = train_model(_ledger(600))
    assert max(model.scope.n_iter_) < 50
    assert max(model.label.n_iter_) < 50


def test_many_different_words_do_not_grow_the_model() -> None:
    """The weights stay bounded, because the worker trains inside a memory limit."""
    when = date(2024, 1, 1)
    rows: list[Sample] = []
    for number in range(1200):
        word = hashlib.sha256(str(number // 2).encode()).hexdigest()[:24]
        side = ("joint", "casa") if number % 4 < 2 else ("personal", "comida")
        rows.append(sample_line("LOJA TESTE", *side, when, SampleChoice(text=word, amount=-900)))
    assert len(train_model(rows).label.coef_[0]) < 6100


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
