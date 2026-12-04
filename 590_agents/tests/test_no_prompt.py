"""Verify the no-prompt variant's model request and single-pass behavior."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock

import pytest
from test_makenomistakes import message

from agents590.contracts import RunContext
from agents590.lucasdmo_no_prompt import NoPromptAgent


def test_no_system_prompt_or_verifier(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    monkeypatch.delenv("AGENTS590_ATIF_PATH", raising=False)
    create = AsyncMock(return_value=message("Done"))
    monkeypatch.setattr(
        "agents590.provider.UNCOpenAISettings.create_async_client",
        lambda _: cast(Any, SimpleNamespace(responses=SimpleNamespace(create=create))),
    )
    result = asyncio.run(NoPromptAgent().run("Implement the task", RunContext(cwd=tmp_path)))
    assert result == "Done"
    assert create.call_count == 1
    assert create.call_args.kwargs["input"] == "Implement the task"
    assert "instructions" not in create.call_args.kwargs
