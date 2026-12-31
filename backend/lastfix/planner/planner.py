from __future__ import annotations

import json
import re
from collections.abc import Sequence
from itertools import combinations
from typing import Annotated

from pydantic import Field, ValidationError

from ..contracts.interfaces import Evaluator, PlanModel
from ..contracts.models import (
    Contract,
    ExecutionMode,
    ExperimentSpec,
    FailureMatch,
    Hypothesis,
    IssueRef,
    PlanRequest,
    Project,
)
from ..security.redact import redact
from .profile import ApprovedRequirement, TargetProfile
from .prompt import Envelope, Tried, planning_prompt, repair_prompt, system_prompt

MAX_REPAIRS = 2
MAX_ANSWER = 100_000
CHALLENGED_BY = "a visitor's challenge, no planning model was asked"
_WORD = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "a an and are as at be before by can each every for from if in into is it its of on one only "
    "or so that the their then this to use uses using when which will with".split()
)


class PlannerError(Exception):
    code = "plan_failed"


class NoPlanModel(PlannerError):
    code = "no_plan_model"


class PlanRejected(PlannerError):
    code = "plan_invalid"


class ModelBudgetError(PlannerError):
    code = "model_budget"


class HypothesisDraft(Contract):
    title: Annotated[str, Field(min_length=3, max_length=120)]
    approach: Annotated[str, Field(min_length=20, max_length=2_000)]
    rationale: Annotated[str, Field(min_length=10, max_length=2_000)]
    expected_strength: Annotated[str, Field(min_length=5, max_length=1_000)]
    risks: Annotated[
        list[Annotated[str, Field(min_length=3, max_length=500)]], Field(min_length=1, max_length=8)
    ]
    differs_by: Annotated[str, Field(min_length=5, max_length=1_000)]


class PlanDraft(Contract):
    """All a model may contribute to a plan."""

    hypotheses: list[HypothesisDraft]


def extract_object(text: str) -> object:
    """The first JSON object in an answer, so a code fence or a stray sentence is harmless."""
    decoder = json.JSONDecoder()
    start = text.find("{")
    if start < 0:
        raise ValueError("the answer holds no JSON object")
    value, _ = decoder.raw_decode(text, start)
    return value


Design = HypothesisDraft | Hypothesis | Tried


def _terms(draft: Design) -> frozenset[str]:
    words = _WORD.findall(f"{draft.title} {draft.approach}".lower())
    return frozenset(w.rstrip("s") for w in words if w not in _STOP)


def near_duplicates(drafts: Sequence[HypothesisDraft]) -> list[tuple[str, str]]:
    return [(a.title, b.title) for a, b in combinations(drafts, 2) if _alike(a, b)]


def _alike(left: Design, right: Design) -> bool:
    a, b = _terms(left), _terms(right)
    shared = len(a & b)
    smaller = min(len(a), len(b)) or 1
    return shared / (len(a | b) or 1) >= 0.6 or shared / smaller >= 0.85


def _slug(title: str, taken: set[str]) -> str:
    base = "-".join(_WORD.findall(title.lower()))[:40].strip("-") or "candidate"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    taken.add(slug)
    return slug


def challenger_from(text: str, taken: set[str]) -> Hypothesis:
    """A visitor's sentence as it is. Nothing is made up about what it might be good for."""
    title = text if len(text) <= 120 else f"{text[:117].rstrip()}..."
    return Hypothesis(
        candidate_id=_slug(title, taken),
        title=title,
        approach=text,
        rationale="A visitor suggested this in one sentence. Nobody has judged it yet.",
        expected_strength="Not stated.",
        differs_by="Not known before it is written.",
    )


def model_share(max_model_usd: float, candidates: int) -> float:
    """Planning and each candidate get an equal part of the approved model budget."""
    return max_model_usd / (candidates + 1)


class Planner:
    def __init__(
        self,
        model: PlanModel | None,
        profile: TargetProfile,
        evaluator: Evaluator,
        *,
        timeout_s: float = 120,
    ) -> None:
        self._model = model
        self._profile = profile
        self._evaluator = evaluator
        self._timeout_s = timeout_s

    def check_budget(self, request: PlanRequest) -> None:
        if self._model is None:
            raise NoPlanModel("No planning model is connected, so no plan can be made.")
        if not getattr(self._model, "metered", True):
            return
        budget = request.budget
        if budget.max_model_usd <= 0:
            raise ModelBudgetError("This planning model costs money. Set a model budget first.")
        per_call = getattr(self._model, "max_usd_per_call", None)
        share = model_share(budget.max_model_usd, budget.max_candidates)
        if per_call is not None and per_call * (MAX_REPAIRS + 1) > share + 1e-9:
            raise ModelBudgetError("The model budget is too small to plan within its share.")

    async def draft(
        self,
        *,
        project: Project,
        request: PlanRequest,
        mode: ExecutionMode,
        issue: IssueRef | None = None,
        requirements: Sequence[ApprovedRequirement] = (),
        memory: Sequence[FailureMatch] = (),
    ) -> ExperimentSpec:
        self.check_budget(request)
        assert self._model is not None  # noqa: S101
        hypotheses = await self._hypotheses(
            self._model, request, issue=issue, requirements=requirements, memory=memory
        )
        return self.spec(
            project=project,
            request=request,
            mode=mode,
            issue=issue,
            hypotheses=hypotheses,
            planner_model=self._model.model_id,
        )

    def spec(
        self,
        *,
        project: Project,
        request: PlanRequest,
        mode: ExecutionMode,
        issue: IssueRef | None,
        hypotheses: list[Hypothesis],
        planner_model: str | None,
    ) -> ExperimentSpec:
        profile = self._profile
        suite_version, suite_digest = self._evaluator.heldout_digest()
        return ExperimentSpec(
            project_id=project.project_id,
            goal=request.goal,
            issue=issue,
            base_commit=project.allowed_revision,
            fixture_id=profile.fixture_id,
            fixture_digest=profile.fixture_digest,
            lockfile_digest=profile.lockfile_digest,
            evaluator_version=self._evaluator.version,
            mode=mode,
            hypotheses=hypotheses,
            objective=profile.objective,
            constraints=list(profile.constraints),
            initial_cases=self._evaluator.initial_cases(),
            heldout_suite_version=suite_version,
            heldout_suite_digest=suite_digest,
            trials=profile.trials,
            allowed_paths=list(profile.allowed_paths),
            forbidden_paths=list(profile.forbidden_paths),
            budget=request.budget,
            planner_model=planner_model,
        )

    async def challenger(
        self,
        *,
        request: PlanRequest,
        champion: Hypothesis,
        tried: Sequence[Tried],
        issue: IssueRef | None = None,
        requirements: Sequence[ApprovedRequirement] = (),
        memory: Sequence[FailureMatch] = (),
    ) -> tuple[Hypothesis, str | None]:
        """One new design against the champion, preferably one that was never measured."""
        self.check_budget(request)
        assert self._model is not None  # noqa: S101
        offered = await self._hypotheses(
            self._model,
            request,
            issue=issue,
            requirements=requirements,
            memory=memory,
            tried=[Tried(champion.title, champion.approach), *tried],
            count=(1, 3),
        )
        rivals = [h for h in offered if not _alike(h, champion)]
        if not rivals:
            raise PlanRejected("The planning model only offered the champion's own design again.")
        fresh = [h for h in rivals if not any(_alike(h, t) for t in tried)]
        chosen = (fresh or rivals)[0]
        candidate_id = _slug(chosen.title, {"control", champion.candidate_id})
        return chosen.model_copy(update={"candidate_id": candidate_id}), self._model.model_id

    async def _hypotheses(
        self,
        model: PlanModel,
        request: PlanRequest,
        *,
        issue: IssueRef | None,
        requirements: Sequence[ApprovedRequirement],
        memory: Sequence[FailureMatch],
        tried: Sequence[Tried] = (),
        count: tuple[int, int] | None = None,
    ) -> list[Hypothesis]:
        most = request.budget.max_candidates
        low, high = count or (min(2, most), most)
        envelope = Envelope()
        system = system_prompt(envelope, PlanDraft.model_json_schema(), low, high)
        original = prompt = planning_prompt(
            envelope,
            goal=request.goal,
            profile=self._profile,
            issue=issue,
            requirements=requirements,
            memory=memory,
            tried=tried,
        )
        problems = ""
        for _ in range(MAX_REPAIRS + 1):
            answer = await self._ask(model, system, prompt)
            try:
                return self._accept(answer, low, high)
            except (ValueError, RecursionError, PlanRejected) as exc:
                problems = _explain(exc)
                prompt = repair_prompt(envelope, original, answer, problems)
        raise PlanRejected(
            f"The planning model gave no usable plan in {MAX_REPAIRS + 1} attempts. "
            f"Last problem: {redact(problems, 400)}"
        )

    async def _ask(self, model: PlanModel, system: str, prompt: str) -> str:
        try:
            return (await model.complete(system, prompt, self._timeout_s))[:MAX_ANSWER]
        except PlannerError:
            raise
        except TimeoutError as exc:
            raise PlannerError("The planning model did not answer in time.") from exc
        except Exception as exc:
            raise PlannerError(
                f"The planning model could not be used: {redact(str(exc), 300)}"
            ) from exc

    @staticmethod
    def _accept(answer: str, low: int, high: int) -> list[Hypothesis]:
        draft = PlanDraft.model_validate(extract_object(answer))
        if not low <= len(draft.hypotheses) <= high:
            raise PlanRejected(f"expected {low} to {high} hypotheses, got {len(draft.hypotheses)}")
        if pairs := near_duplicates(draft.hypotheses):
            names = "; ".join(f"'{a}' and '{b}'" for a, b in pairs)
            raise PlanRejected(f"these hypotheses are nearly the same: {names}")
        taken = {"control"}
        return [
            Hypothesis(
                candidate_id=_slug(h.title, taken),
                title=redact(h.title),
                approach=redact(h.approach),
                rationale=redact(h.rationale),
                expected_strength=redact(h.expected_strength),
                risks=[redact(r) for r in h.risks],
                differs_by=redact(h.differs_by),
            )
            for h in draft.hypotheses
        ]


def _explain(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "\n".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'answer'}: {e['msg']}"
            for e in exc.errors(include_input=False, include_url=False)[:12]
        )
    return str(exc)
