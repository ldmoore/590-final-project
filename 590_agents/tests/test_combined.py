"""Exercise the independent reviewer and its repair decision."""

import asyncio
from pathlib import Path

import pytest
from openai.types.responses import Response, ResponseInputItemParam
from test_makenomistakes import message

from agents590.contracts import RunContext
from agents590.lucasdmo_combined import CombinedAgent


@pytest.mark.parametrize(
    ("verdict", "expected", "count"),
    [
        ('{"verdict":"PASS","feedback":"No issues found"}', "Initial", 2),
        ('{"verdict":"FIX","feedback":"Fix validation"}', "Repaired", 3),
    ],
)
def test_combined_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: str, expected: str, count: int
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    monkeypatch.delenv("AGENTS590_ATIF_PATH", raising=False)
    calls: list[tuple[bool, str | list[ResponseInputItemParam]]] = []

    async def fake_call(
        self: CombinedAgent, prompt: str | list[ResponseInputItemParam]
    ) -> Response:
        calls.append((self.reviewing, prompt))
        return message(verdict if self.reviewing else "Initial" if len(calls) == 1 else "Repaired")

    monkeypatch.setattr(CombinedAgent, "call_model", fake_call)
    assert asyncio.run(CombinedAgent().run("Implement", RunContext(cwd=tmp_path))) == expected
    assert len(calls) == count
    assert calls[1][0] is True
    if count == 3:
        assert calls[2][0] is False
        assert "Fix validation" in str(calls[2][1])


def test_invalid_verdict_does_not_trigger_repair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    monkeypatch.delenv("AGENTS590_ATIF_PATH", raising=False)

    async def fake_call(
        self: CombinedAgent, prompt: str | list[ResponseInputItemParam]
    ) -> Response:
        return message("No issues found" if self.reviewing else "Initial")

    monkeypatch.setattr(CombinedAgent, "call_model", fake_call)
    with pytest.raises(ValueError, match="valid JSON"):
        asyncio.run(CombinedAgent().run("Implement", RunContext(cwd=tmp_path)))


def test_review_instructions_survive_tool_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    monkeypatch.delenv("AGENTS590_ATIF_PATH", raising=False)
    calls: list[str | list[ResponseInputItemParam]] = []

    async def fake_call(
        self: CombinedAgent, prompt: str | list[ResponseInputItemParam]
    ) -> Response:
        calls.append(prompt)
        if len(calls) == 1:
            return message("Initial")
        if len(calls) == 2:
            data = message("unused").model_dump()
            data["output"] = [
                {
                    "type": "function_call",
                    "call_id": "call-1",
                    "name": "run_shell_command",
                    "arguments": '{"cmd":"pwd"}',
                }
            ]
            return Response.model_validate(data)
        return message('{"verdict":"PASS","feedback":"No issues"}')

    async def fake_function(
        self: CombinedAgent, name: str, args: dict[str, object], cwd: Path
    ) -> str:
        return str(cwd)

    monkeypatch.setattr(CombinedAgent, "call_model", fake_call)
    monkeypatch.setattr(CombinedAgent, "call_function", fake_function)
    assert asyncio.run(CombinedAgent().run("Implement", RunContext(cwd=tmp_path))) == "Initial"
    assert isinstance(calls[2], list)
    assert "Finish with a JSON object" in str(calls[2][0])
