"""Prompt-based verification followed by an independent review."""

import json
from collections.abc import Iterable
from pathlib import Path
from typing import cast

from openai.types.responses import Response, ResponseInputItemParam, ResponseOutputItem

from agents590.atif import ATIFRecorder
from agents590.contracts import RunContext
from agents590.lucasdmo_makenomistakes import MyAgent, record_agent_step, response_text


class CombinedAgent(MyAgent):
    """Use the prompt-only implementer and one independent review/fix cycle."""

    reviewing: bool = False
    conversation: list[ResponseInputItemParam]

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
        initial: list[ResponseInputItemParam] = [{"role": "user", "content": instruction}]
        answer = await self.handle_response(initial, response.output, context.cwd)
        implementer_conversation = self.conversation.copy()

        review = (
            f"Task:\n{instruction}\n\nAgent's final response:\n{answer}\n\n"
            "Review the work in the working directory. Inspect relevant files and changes "
            "(including git diff and untracked files when available), and run checks if useful. "
            "Do not modify files. Finish with a JSON object containing exactly two fields: "
            '"verdict" ("PASS" or "FIX") and "feedback" (a string). Use PASS if the task '
            "is complete; otherwise use FIX and describe actionable corrections in feedback."
        )
        self.reviewing = True
        self.recorder.add("user", review)
        response = await self.call_model(review)
        review_input: list[ResponseInputItemParam] = [{"role": "user", "content": review}]
        verdict = (await self.handle_response(review_input, response.output, context.cwd)).strip()
        try:
            decision: object = json.loads(verdict)
        except json.JSONDecodeError as error:
            raise ValueError("Verifier did not return a valid JSON verdict") from error
        if not isinstance(decision, dict):
            raise ValueError("Verifier verdict must contain verdict and feedback")
        fields = cast(dict[str, object], decision)
        if set(fields) != {"verdict", "feedback"}:
            raise ValueError("Verifier verdict must contain verdict and feedback")
        status, feedback = fields["verdict"], fields["feedback"]
        if status not in ("PASS", "FIX") or not isinstance(feedback, str):
            raise ValueError("Verifier returned an invalid verdict or feedback")
        if status == "PASS":
            return answer
        if not feedback.strip():
            raise ValueError("Verifier requested a fix without feedback")
        self.reviewing = False
        fix = f"Verifier feedback. Make one fix pass addressing it:\n{feedback}"
        self.recorder.add("user", fix)
        implementer_conversation.append({"role": "user", "content": fix})
        response = await self.call_model(implementer_conversation)
        return await self.handle_response(implementer_conversation, response.output, context.cwd)

    async def handle_response(
        self,
        old_input: list[ResponseInputItemParam],
        output: Iterable[ResponseOutputItem],
        cwd: Path,
    ) -> str:
        output = list(output)
        for item in output:
            if item.type == "message" and item.status == "completed":
                self.conversation = [
                    *old_input,
                    *[
                        cast(ResponseInputItemParam, part.model_dump(exclude_none=True))
                        for part in output
                    ],
                ]
                return response_text(item)
        return await super().handle_response(old_input, output, cwd)

    async def call_model(self, prompt: str | list[ResponseInputItemParam]) -> Response:
        if not self.reviewing:
            return await super().call_model(prompt)
        response = await self.client.responses.create(
            model=self.settings.model,
            instructions="You are an independent verifier. Inspect the work without changing it.",
            tools=self.tools,
            input=prompt,
            store=False,
            background=False,
        )
        record_agent_step(self.recorder, response, self.settings.model)
        return response
