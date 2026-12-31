"""Offline control-flow check. No board, network client, credentials or real model."""
import asyncio
import json
from agents import Agent, Model, ModelResponse, Runner, Usage, function_tool, set_tracing_disabled
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText

set_tracing_disabled(True)


class Scripted(Model):
    def __init__(self, scenario):
        self.scenario = scenario
        self.turns = 0

    async def get_response(self, system_instructions, input, model_settings, tools, *args, **kwargs):
        self.turns += 1
        if self.scenario == "discuss":
            assert not tools
        elif self.turns == 1:
            assert [t.name for t in tools] == ["observe"]
            call = ResponseFunctionToolCall(type="function_call", name="observe",
                                            call_id="fake01", arguments="{}")
            return ModelResponse([call], Usage(), None)
        else:
            assert self.turns == 2 and "fixture42" in str(input)
        text = ResponseOutputText(type="output_text", text="reply", annotations=[])
        msg = ResponseOutputMessage(id="msg_fake", role="assistant", type="message",
                                    status="completed", content=[text])
        return ModelResponse([msg], Usage(), None)

    def stream_response(self, *args, **kwargs):
        raise AssertionError("unexpected streaming request")


async def check(scenario):
    calls = []

    @function_tool(needs_approval=scenario == "approval")
    async def observe() -> str:
        """Return a synthetic result."""
        calls.append("observe")
        return "fixture42"

    model = Scripted(scenario)
    bot = Agent(name="test", model=model, tools=[] if scenario == "discuss" else [observe])
    result = await Runner.run(bot, "synthetic goal", max_turns=3)
    if scenario == "approval":
        assert len(result.interruptions) == 1 and not calls
        state = result.to_state()
        state.approve(result.interruptions[0])
        result = await Runner.run(bot, state)
    assert result.final_output == "reply"
    assert len(calls) == (0 if scenario == "discuss" else 1)
    assert model.turns == 1 + len(calls)
    print(json.dumps(dict(scenario=scenario, model=model.turns, tools=len(calls), result="ok")))


async def main():
    for scenario in ("discuss", "observe", "approval"):
        await check(scenario)


if __name__ == "__main__":
    asyncio.run(main())
