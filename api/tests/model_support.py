"""A synthetic fitted model, and the runs and jobs it leaves behind."""

from decimal import Decimal

from sqlalchemy import delete

from moneta.jobs.memory import remember, reset_memory
from moneta.models import ModelRun
from moneta_classify.evaluate import Accuracy, Gate, RunMetrics, Shares
from moneta_classify.model import train_model
from moneta_classify.model_samples import repeated_samples
from pipeline_support import session
from worker_support import wipe_jobs

VERSION = "test-model"


def fit() -> None:
    """Hold a fitted model, as the worker does after a retrain."""
    remember(VERSION, train_model(repeated_samples()))


def measured(*, reached: bool = True) -> RunMetrics:
    """What an evaluation would find.

    Returns:
        The metrics. Only the gate says something.
    """
    half = Decimal("0.500")
    return RunMetrics(
        Accuracy(half, half, half, half, half),
        Gate(half, half, half, Decimal("0.900"), reached),
        Shares(half, half, Decimal("0.000")),
    )


def forget() -> None:
    """Forget every job, run, and fitted model."""
    wipe_jobs()
    reset_memory()
    with session() as db:
        db.execute(delete(ModelRun))
        db.commit()
