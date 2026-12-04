"""Exercise prompt-based verification without model requests."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from openai.types.responses import Response, ResponseInputItemParam

from agents590.contracts import RunContext
from agents590.lucasdmo_makenomistakes import MyAgent

VERIFICATION_INSTRUCTION = (
    "Before finishing, verify that you implemented the requested change in the repository. "
    "Inspect the relevant diff and run appropriate targeted checks when feasible. "
    "Address failures you find and report any checks you could not run."
)


def message(text: str) -> Response:
    return Response.model_validate(
        {
            "id": "response",
            "created_at": 0,
            "model": "test",
            "object": "response",
            "output": [
                {
                    "id": "message",
                    "type": "message",
                    "role": "assistant",
                    "status": "completed",
                    "content": [{"type": "output_text", "text": text, "annotations": []}],
                }
            ],
            "parallel_tool_calls": False,
            "tool_choice": "auto",
            "tools": [],
        }
    )


def test_run_returns_initial_result_without_separate_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    monkeypatch.delenv("AGENTS590_ATIF_PATH", raising=False)
    calls: list[str | list[ResponseInputItemParam]] = []

    async def fake_call(self: MyAgent, prompt: str | list[ResponseInputItemParam]) -> Response:
        calls.append(prompt)
        return message("Done")

    monkeypatch.setattr(MyAgent, "call_model", fake_call)
    assert asyncio.run(MyAgent().run("Implement the task", RunContext(cwd=tmp_path))) == "Done"
    assert calls == ["Implement the task"]


def test_model_receives_verification_instruction(monkeypatch: pytest.MonkeyPatch) -> None:
    agent = MyAgent()
    agent.orig_prompt = "Implement the task"
    agent.settings = cast(Any, SimpleNamespace(model="test-model"))
    create = AsyncMock(return_value=message("Done"))
    agent.client = cast(Any, SimpleNamespace(responses=SimpleNamespace(create=create)))
    monkeypatch.setattr("agents590.lucasdmo_makenomistakes.record_agent_step", lambda *_: None)
    agent.recorder = cast(Any, None)

    asyncio.run(agent.call_model("Implement the task"))

    assert create.call_args.kwargs["instructions"] == (
        "ORIGINAL USER PROMPT: Implement the task\n\n" + VERIFICATION_INSTRUCTION
    )
