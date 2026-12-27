"""Answers of the model and job routes."""

from moneta.schemas.base import View


class ModelView(View):
    """The active classifier.

    `metrics` and `thresholds` hold decimal strings. A run that could not be measured has
    `skipped` in `metrics`.
    """

    id: str
    version: str
    trained_at: str
    n_samples: int
    metrics: dict[str, str]
    thresholds: dict[str, str]
    active: bool


class JobView(View):
    """A background job. `status` is queued, running, done, failed, or dead."""

    id: str
    kind: str
    status: str
    attempts: int
    run_after: str
    last_error_code: str | None
