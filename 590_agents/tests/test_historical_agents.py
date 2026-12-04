"""Verify the historical baseline and reviewer configurations without model calls."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from openai.types.responses import Response, ResponseInputItemParam
from test_makenomistakes import message

from agents590.contracts import RunContext
from agents590.lucasdmo_baseline import MyAgent as BaselineAgent
from agents590.lucasdmo_reviewer import MyAgent as ReviewerAgent


def test_baseline_sends_only_original_user_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = BaselineAgent()
    agent.orig_prompt = "Implement the task"
    agent.settings = cast(Any, SimpleNamespace(model="test-model"))
    create = AsyncMock(return_value=message("Done"))
    agent.client = cast(Any, SimpleNamespace(responses=SimpleNamespace(create=create)))
    agent.recorder = cast(Any, None)
    monkeypatch.setattr("agents590.lucasdmo_baseline.record_agent_step", lambda *_: None)
    asyncio.run(agent.call_model("Implement the task"))
    assert create.call_args.kwargs["instructions"] == "ORIGINAL USER PROMPT: Implement the task"


@pytest.mark.parametrize(
    ("verdict", "expected", "count"),
    [("PASS", "Initial", 2), ("Fix validation", "Repaired", 3)],
)
def test_historical_reviewer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: str, expected: str, count: int
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    monkeypatch.delenv("AGENTS590_ATIF_PATH", raising=False)
    calls: list[tuple[bool, str | list[ResponseInputItemParam]]] = []

    async def fake_call(
        self: ReviewerAgent, prompt: str | list[ResponseInputItemParam]
    ) -> Response:
        calls.append((self.reviewing, prompt))
        return message(verdict if self.reviewing else "Initial" if len(calls) == 1 else "Repaired")

    monkeypatch.setattr(ReviewerAgent, "call_model", fake_call)
    assert asyncio.run(ReviewerAgent().run("Implement", RunContext(cwd=tmp_path))) == expected
    assert len(calls) == count
    assert calls[1][0] is True
    if count == 3:
        assert calls[2][0] is False
        assert "Fix validation" in str(calls[2][1])


def test_reviewer_switches_system_instructions(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = ReviewerAgent()
    agent.orig_prompt = "Implement the task"
    agent.settings = cast(Any, SimpleNamespace(model="test-model"))
    create = AsyncMock(return_value=message("Done"))
    agent.client = cast(Any, SimpleNamespace(responses=SimpleNamespace(create=create)))
    agent.recorder = cast(Any, None)
    monkeypatch.setattr("agents590.lucasdmo_reviewer.record_agent_step", lambda *_: None)
    agent.reviewing = False
    asyncio.run(agent.call_model("Implement the task"))
    assert create.call_args.kwargs["instructions"] == "ORIGINAL USER PROMPT: Implement the task"
    agent.reviewing = True
    asyncio.run(agent.call_model("Review"))
    assert create.call_args.kwargs["instructions"] == (
        "You are an independent verifier. Inspect the work without changing it."
    )
