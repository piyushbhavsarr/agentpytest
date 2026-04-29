"""Judge abstraction over LiteLLM.

A :class:`Judge` wraps :func:`litellm.completion` with retries, structured
output, optional fallback, and ensemble aggregation. Verdicts are cached on
``sha256(rubric + trajectory_excerpt + model)`` so re-running a test reuses
prior judgements.
"""

from __future__ import annotations

import hashlib
import json
import statistics
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel, Field

from .errors import JudgeError
from .models import JudgeAggregation, Trajectory, Verdict


class JudgeResponse(BaseModel):
    """Structured response a judge is asked to return."""

    score: float = Field(ge=0.0, le=1.0)
    reasoning: str = ""


CompletionFn = Callable[..., Any]


def _default_completion() -> CompletionFn:
    import litellm  # imported lazily to avoid heavy import-time cost

    fn: CompletionFn = litellm.completion
    return fn


def _hash_key(rubric: str, excerpt: str, model: str) -> str:
    h = hashlib.sha256()
    h.update(model.encode("utf-8"))
    h.update(b"\x00")
    h.update(rubric.encode("utf-8"))
    h.update(b"\x00")
    h.update(excerpt.encode("utf-8"))
    return h.hexdigest()


def _rubric_hash(rubric: str) -> str:
    return hashlib.sha256(rubric.encode("utf-8")).hexdigest()


def _extract_content(resp: Any) -> str:
    """Pull text content out of a LiteLLM-shaped completion response."""
    try:
        choices = resp["choices"] if isinstance(resp, dict) else resp.choices
        first = choices[0]
        msg = first["message"] if isinstance(first, dict) else first.message
        content = msg["content"] if isinstance(msg, dict) else msg.content
    except (KeyError, AttributeError, IndexError, TypeError) as exc:
        raise JudgeError(f"unparseable judge response: {exc!r}") from exc
    if not isinstance(content, str):
        raise JudgeError(f"judge response content was not a string: {type(content).__name__}")
    return content


def _parse_judge_json(content: str) -> JudgeResponse:
    """Best-effort JSON extraction from a judge's text response."""
    text = content.strip()
    if text.startswith("```"):
        # strip a fenced block
        first_nl = text.find("\n")
        if first_nl != -1:
            text = text[first_nl + 1 :]
        if text.endswith("```"):
            text = text[: -len("```")]
        text = text.strip()
    # find the first {...} block
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise JudgeError(f"judge did not return JSON: {content[:200]!r}")
    blob = text[start : end + 1]
    try:
        data = json.loads(blob)
    except json.JSONDecodeError as exc:
        raise JudgeError(f"judge JSON invalid: {exc}") from exc
    try:
        return JudgeResponse.model_validate(data)
    except Exception as exc:  # pydantic ValidationError
        raise JudgeError(f"judge JSON did not match schema: {exc}") from exc


class Judge:
    """Wraps a LiteLLM model behind a small ``score_trajectory`` API.

    Args:
        model: A LiteLLM model id (e.g. ``"anthropic/claude-sonnet-4-6"``).
        temperature: Sampling temperature.
        max_retries: Retry budget for transient completion failures.
        structured_output: Whether to demand JSON in the prompt.
        fallback: Optional :class:`Judge` to fall back to on hard failure.
        completion_fn: Override the underlying completion function (test hook).

    Example:
        >>> j = Judge("openai/gpt-5", completion_fn=lambda **kw: {
        ...     "choices": [{"message": {"content": '{"score": 1.0, "reasoning": "ok"}'}}]
        ... })
        >>> j.model
        'openai/gpt-5'
    """

    def __init__(
        self,
        model: str,
        *,
        temperature: float = 0.0,
        max_retries: int = 3,
        structured_output: bool = True,
        fallback: Judge | None = None,
        completion_fn: CompletionFn | None = None,
    ) -> None:
        if max_retries < 1:
            raise ValueError("max_retries must be >= 1")
        self.model = model
        self.temperature = temperature
        self.max_retries = max_retries
        self.structured_output = structured_output
        self.fallback = fallback
        self._completion_fn = completion_fn

    @classmethod
    def ensemble(
        cls,
        judges: Sequence[Judge],
        *,
        aggregation: JudgeAggregation = "median",
    ) -> JudgeEnsemble:
        """Wrap several judges into an ensemble with an aggregation rule."""
        if not judges:
            raise ValueError("ensemble requires at least one judge")
        return JudgeEnsemble(list(judges), aggregation=aggregation)

    def _completion(self) -> CompletionFn:
        if self._completion_fn is not None:
            return self._completion_fn
        return _default_completion()

    def _call_once(self, *, system: str, user: str) -> JudgeResponse:
        fn = self._completion()
        kwargs: dict[str, Any] = {
            "model": self.model,
            "temperature": self.temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        resp = fn(**kwargs)
        content = _extract_content(resp)
        return _parse_judge_json(content)

    def score_trajectory(
        self,
        trajectory: Trajectory,
        *,
        rubric: str,
        cache: bool = True,
    ) -> Verdict:
        """Score a trajectory against a rubric, returning a :class:`Verdict`.

        Args:
            trajectory: The trajectory to evaluate.
            rubric: Rubric text shown to the judge.
            cache: If true, reuse / write a cached verdict on the trajectory.

        Returns:
            A :class:`Verdict` whose ``score`` is in ``[0, 1]``.

        Raises:
            JudgeError: If the judge fails after retries and any fallback.

        Example:
            >>> from agentpytest.models import Trajectory
            >>> traj = Trajectory.from_otel_spans([], final_output="x", session_id="s")
            >>> j = Judge("m", completion_fn=lambda **kw: {
            ...     "choices": [{"message": {"content": '{"score": 0.5, "reasoning": "r"}'}}]
            ... })
            >>> v = j.score_trajectory(traj, rubric="be good")
            >>> v.score
            0.5
        """
        excerpt = trajectory.excerpt()
        cache_key = _hash_key(rubric, excerpt, self.model)
        if cache:
            for v in trajectory.judge_verdicts:
                if v.cache_key == cache_key:
                    return v

        system = (
            "You are a strict evaluator. Read the rubric and the trajectory, "
            "then return a JSON object with a numeric 'score' in [0, 1] and "
            "a short 'reasoning' string. Output JSON only, no prose."
        )
        user = f"# Rubric\n{rubric}\n\n# Trajectory (JSON excerpt)\n{excerpt}"

        last_err: Exception | None = None
        for _ in range(self.max_retries):
            try:
                parsed = self._call_once(system=system, user=user)
                break
            except JudgeError as exc:
                last_err = exc
                continue
            except Exception as exc:  # transient provider errors
                last_err = exc
                continue
        else:
            if self.fallback is not None:
                return self.fallback.score_trajectory(trajectory, rubric=rubric, cache=cache)
            raise JudgeError(f"judge {self.model} failed after retries: {last_err!r}")

        verdict = Verdict(
            cache_key=cache_key,
            judge_model=self.model,
            rubric_hash=_rubric_hash(rubric),
            score=parsed.score,
            reasoning=parsed.reasoning,
        )
        if cache:
            trajectory.judge_verdicts.append(verdict)
        return verdict


class JudgeEnsemble:
    """An ensemble of :class:`Judge` instances aggregated via a rule.

    Variance across judges is exposed in the verdict's ``raw["judge_variance"]``.
    """

    def __init__(self, judges: list[Judge], *, aggregation: JudgeAggregation = "median") -> None:
        self.judges = judges
        self.aggregation = aggregation

    @property
    def model(self) -> str:
        """Synthetic model id describing the ensemble."""
        return "ensemble(" + ",".join(j.model for j in self.judges) + ")"

    def _aggregate(self, scores: list[float]) -> float:
        if self.aggregation == "median":
            return float(statistics.median(scores))
        if self.aggregation == "mean":
            return float(statistics.fmean(scores))
        if self.aggregation == "worst":
            return float(min(scores))
        if self.aggregation == "majority":
            # majority vote on >= 0.5 vs < 0.5; tie -> mean
            yes = sum(1 for s in scores if s >= 0.5)
            no = len(scores) - yes
            if yes > no:
                return float(statistics.fmean([s for s in scores if s >= 0.5]))
            if no > yes:
                return float(statistics.fmean([s for s in scores if s < 0.5]))
            return float(statistics.fmean(scores))
        raise ValueError(f"unknown aggregation: {self.aggregation}")

    def score_trajectory(
        self,
        trajectory: Trajectory,
        *,
        rubric: str,
        cache: bool = True,
    ) -> Verdict:
        """Score with each member, then aggregate.

        Returns:
            A combined :class:`Verdict` with ``raw["judge_variance"]`` set.

        Example:
            >>> from agentpytest.models import Trajectory
            >>> def mk(v):
            ...     payload = '{"score": ' + str(v) + ', "reasoning": ""}'
            ...     return Judge("m", completion_fn=lambda **kw: {
            ...         "choices": [{"message": {"content": payload}}]
            ...     })
            >>> ens = Judge.ensemble([mk(0.4), mk(0.6), mk(0.8)], aggregation="median")
            >>> traj = Trajectory.from_otel_spans([], final_output="x", session_id="s")
            >>> v = ens.score_trajectory(traj, rubric="r", cache=False)
            >>> round(v.score, 2)
            0.6
        """
        verdicts = [j.score_trajectory(trajectory, rubric=rubric, cache=False) for j in self.judges]
        scores = [v.score for v in verdicts]
        agg = self._aggregate(scores)
        variance = float(statistics.pvariance(scores)) if len(scores) > 1 else 0.0
        cache_key = _hash_key(rubric, trajectory.excerpt(), self.model)
        verdict = Verdict(
            cache_key=cache_key,
            judge_model=self.model,
            rubric_hash=_rubric_hash(rubric),
            score=agg,
            reasoning=f"ensemble({self.aggregation}) over {len(self.judges)} judges",
            raw={"judge_variance": variance, "members": [v.model_dump() for v in verdicts]},
        )
        if cache:
            trajectory.judge_verdicts.append(verdict)
        return verdict


__all__ = ["Judge", "JudgeEnsemble", "JudgeResponse"]
