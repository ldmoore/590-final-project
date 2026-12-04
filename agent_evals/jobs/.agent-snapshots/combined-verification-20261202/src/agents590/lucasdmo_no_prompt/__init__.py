"""Single-pass coding agent without system instructions or a reviewer."""

from openai.types.responses import Response, ResponseInputItemParam

from agents590.lucasdmo_makenomistakes import MyAgent, record_agent_step


class NoPromptAgent(MyAgent):
    """Run the shared tool loop with only the user's task as input."""

    async def call_model(self, prompt: str | list[ResponseInputItemParam]) -> Response:
        response = await self.client.responses.create(
            model=self.settings.model,
            tools=self.tools,
            input=prompt,
            store=False,
            background=False,
        )
        self.last_response = response
        record_agent_step(self.recorder, response, self.settings.model)
        return response
