from __future__ import annotations


class EvaluationError(Exception):
    pass


class InfrastructureError(EvaluationError):
    """The trial could not be run. Says nothing about the application."""


class ForeignAnswerError(InfrastructureError):
    """Something between the evaluator and the application answered in its place."""


class ApplicationStartError(EvaluationError):
    """The patched application did not build or did not become healthy."""


class StoreContractError(EvaluationError):
    """The application's database no longer has the tables or columns it promised to keep."""
