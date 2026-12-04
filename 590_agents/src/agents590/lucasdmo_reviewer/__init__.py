"""Agent implementation for the ``lucasdmo_makenomistakes`` entry point.

The response loop and its ATIF/serialization helpers live together in this
module so the agent's behavior is easy to follow and the helpers remain part
of the package's public implementation surface.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, cast

from openai import AsyncOpenAI
from openai.types.responses import (
    Response,
    ResponseFunctionToolCall,
    ResponseInputItemParam,
    ResponseOutputItem,
    ToolParam,
)
from openai.types.responses.response_input_item_param import FunctionCallOutput

from agents590.atif import (
    ATIFFinalMetrics,
    ATIFMetrics,
    ATIFRecorder,
    ATIFToolCall,
    JSONValue,
)
from agents590.contracts import RunContext
from agents590.provider import UNCOpenAISettings


def response_text(item: ResponseOutputItem) -> str:
    """Return the visible text in a Responses message."""
    if item.type != "message":
        return ""
    return "".join(part.text for part in item.content if part.type == "output_text")


def parse_function_arguments(name: str, arguments: str) -> dict[str, Any]:
    """Decode and validate a function call's JSON arguments."""
    try:
        parsed = json.loads(arguments)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid arguments for tool {name!r}: {arguments!r}") from error
    if not isinstance(parsed, dict):
        raise ValueError(f"Arguments for tool {name!r} must be an object")
    return cast(dict[str, Any], parsed)


def record_tool_observation(recorder: ATIFRecorder, call_id: str, result: str) -> None:
    """Attach a tool result to the agent step that produced the call."""
    if not recorder.document["steps"]:
        return
    step = recorder.document["steps"][-1]
    observation = step.setdefault("observation", {"results": []})
    observation["results"].append({"source_call_id": call_id, "content": result})
    recorder.write()


def metrics_from_usage(usage: object) -> ATIFMetrics | None:
    """Translate Responses usage into ATIF token accounting fields."""
    if usage is None:
        return None

    def value(obj: object, name: str, default: object = 0) -> object:
        if isinstance(obj, dict):
            return cast(Mapping[str, object], obj).get(name, default)
        return getattr(obj, name, default)

    def integer(value_to_convert: object) -> int:
        if isinstance(value_to_convert, int):
            return value_to_convert
        if isinstance(value_to_convert, str):
            try:
                return int(value_to_convert)
            except ValueError:
                return 0
        return 0

    input_tokens = integer(value(usage, "input_tokens"))
    output_tokens = integer(value(usage, "output_tokens"))
    details = value(usage, "input_tokens_details", None)
    cached_tokens = integer(value(details, "cached_tokens")) if details else 0
    prompt_tokens = max(0, input_tokens)
    completion_tokens = max(0, output_tokens)
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cached_tokens": max(0, min(cached_tokens, prompt_tokens)),
    }


def record_agent_step(recorder: ATIFRecorder, response: Response, model: str) -> None:
    """Record a model response and refresh cumulative ATIF metrics."""
    tool_calls: list[ATIFToolCall] = []
    text_parts: list[str] = []
    for item in response.output:
        if item.type == "function_call":
            try:
                arguments: JSONValue = cast(JSONValue, json.loads(item.arguments))
            except json.JSONDecodeError:
                arguments = {"raw_arguments": item.arguments}
            tool_calls.append(
                {
                    "tool_call_id": item.call_id,
                    "function_name": item.name,
                    "arguments": arguments,
                }
            )
        elif item.type == "message":
            text_parts.append(response_text(item))

    metrics = metrics_from_usage(getattr(response, "usage", None))
    if tool_calls or text_parts or metrics is not None:
        fields: dict[str, JSONValue] = {"model_name": model}
        if tool_calls:
            fields["tool_calls"] = cast(JSONValue, tool_calls)
        if metrics is not None:
            fields["metrics"] = cast(JSONValue, metrics)
        recorder.add("agent", "\n".join(text_parts), **fields)
    if metrics is not None:
        update_final_metrics(recorder)


def update_final_metrics(recorder: ATIFRecorder) -> None:
    """Publish cumulative token totals for the trajectory."""
    totals = {
        "total_prompt_tokens": 0,
        "total_completion_tokens": 0,
        "total_cached_tokens": 0,
    }
    for step in recorder.document["steps"]:
        metrics = step.get("metrics")
        if metrics:
            totals["total_prompt_tokens"] += metrics.get("prompt_tokens", 0)
            totals["total_completion_tokens"] += metrics.get("completion_tokens", 0)
            totals["total_cached_tokens"] += metrics.get("cached_tokens", 0)
    totals["total_steps"] = len(recorder.document["steps"])
    recorder.document["final_metrics"] = cast(ATIFFinalMetrics, totals)
    recorder.write()


class MyAgent:
    """Scaffold for a model/tool loop using the shared standalone interface."""

    client: AsyncOpenAI
    settings: UNCOpenAISettings
    orig_prompt: str
    recorder: ATIFRecorder
    reviewing: bool = False
    conversation: list[ResponseInputItemParam]

    def provider_settings(self, context: RunContext) -> UNCOpenAISettings:
        """Prefer the per-run model to the environment's configured deployment."""
        return UNCOpenAISettings.from_env(model=context.model)

    tools: list[ToolParam] = cast(
        list[ToolParam],
        [
            {
                "type": "function",
                "name": "run_shell_command",
                "description": "Run arbitrary shell command",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "cmd": {
                            "type": "string",
                            "description": "Command to execute, ex. ls",
                        },
                    },
                    "required": ["cmd"],
                },
            },
        ],
    )

    async def run(self, instruction: str, context: RunContext) -> str:
        self.settings = self.provider_settings(context)
        self.client = self.settings.create_async_client()
        self.orig_prompt = instruction
        self.reviewing = False
        self.recorder = ATIFRecorder.from_environment(
            agent=type(self).__name__, model=self.settings.model
        )
        self.recorder.add("user", instruction)
        response = await self.call_model(instruction)
        initial_input: list[ResponseInputItemParam] = [{"role": "user", "content": instruction}]
        answer = await self.handle_response(initial_input, response.output, context.cwd)
        agent_conversation = self.conversation

        review_prompt = (
            f"Task:\n{instruction}\n\nAgent's final response:\n{answer}\n\n"
            "Review the work in the working directory. Inspect relevant files and changes "
            "(including git diff and untracked files when available), and run checks if useful. "
            "Do not modify files. If the task is complete, reply with exactly PASS. "
            "Otherwise, reply with a concise prompt telling the original agent what to fix."
        )
        self.reviewing = True
        self.recorder.add("user", review_prompt)
        response = await self.call_model(review_prompt)
        verdict = (await self.handle_response([], response.output, context.cwd)).strip()
        if verdict == "PASS":
            return answer
        if not verdict:
            raise RuntimeError("The verifier returned an empty verdict.")

        self.reviewing = False
        fix_prompt = f"Verifier feedback. Make one fix pass addressing it:\n{verdict}"
        self.recorder.add("user", fix_prompt)
        agent_conversation.append({"role": "user", "content": fix_prompt})
        response = await self.call_model(agent_conversation)
        return await self.handle_response(agent_conversation, response.output, context.cwd)

    async def handle_response(
        self,
        old_input: list[ResponseInputItemParam],
        output: Iterable[ResponseOutputItem],
        cwd: Path,
    ) -> str:
        """Interpret one response and continue the conversation when needed."""
        output = list(output)
        if not output:
            raise RuntimeError("The model returned an empty response.")

        next_items: list[ResponseInputItemParam] = []
        for item in output:
            if item.type == "function_call":
                next_items.append(await self.handle_function_call(item, cwd))
            elif item.type == "message" and item.status == "completed":
                self.conversation = [
                    *old_input,
                    *[
                        cast(ResponseInputItemParam, output_item.model_dump(exclude_none=True))
                        for output_item in output
                    ],
                ]
                return response_text(item)
            elif item.type not in {"message", "reasoning"}:
                raise RuntimeError(f"Unhandled response item type: {item.type}")

        prior_output = [
            cast(ResponseInputItemParam, item.model_dump(exclude_none=True)) for item in output
        ]
        conversation = [*old_input, *prior_output, *next_items]
        response = await self.call_model(conversation)
        return await self.handle_response(conversation, response.output, cwd)

    async def handle_function_call(
        self, item: ResponseFunctionToolCall, cwd: Path
    ) -> ResponseInputItemParam:
        """Run one model-requested function and turn its result into input."""
        args = parse_function_arguments(item.name, item.arguments)
        result = await self.call_function(item.name, args, cwd)
        record_tool_observation(self.recorder, item.call_id, result)
        return FunctionCallOutput(
            type="function_call_output", call_id=item.call_id, output=json.dumps(result)
        )

    @staticmethod
    def _metrics(usage: object) -> ATIFMetrics | None:
        """Compatibility wrapper for Responses-to-ATIF metric conversion."""
        return metrics_from_usage(usage)

    def _update_final_metrics(self) -> None:
        """Compatibility wrapper for cumulative ATIF metrics."""
        update_final_metrics(self.recorder)

    async def call_model(self, prompt: str | list[ResponseInputItemParam]) -> Response:
        response = await self.client.responses.create(
            model=self.settings.model,
            instructions=(
                "You are an independent verifier. Inspect the work without changing it."
                if self.reviewing
                else "ORIGINAL USER PROMPT: " + self.orig_prompt
            ),
            tools=self.tools,
            input=prompt,
            store=False,
            background=False,
        )
        self.last_response = response
        record_agent_step(self.recorder, response, self.settings.model)
        return response

    async def call_function(
        self,
        name: str,
        args: dict[str, Any],
        cwd: Path,
    ) -> str:
        if name == "run_shell_command":
            cmd = args.get("cmd")
            if not isinstance(cmd, str):
                raise ValueError("run_shell_command requires a string 'cmd' argument")
            return await self.run_shell_command(cmd, cwd)
        raise ValueError(f"Unknown function: {name}")

    async def run_shell_command(self, cmd: str, cwd: Path | None = None) -> str:
        def run() -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                cmd,
                shell=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                cwd=str(cwd) if cwd is not None else None,
            )

        result = await asyncio.to_thread(run)

        if result.returncode == 0:
            return result.stdout
        return (
            f"Command exited with status {result.returncode}.\n"
            f"stdout:\n{result.stdout}"
            f"stderr:\n{result.stderr}"
        )
