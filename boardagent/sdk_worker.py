"""Isolated Agents SDK runner. Only JSON messages cross the parent pipe."""
import asyncio
import json
import sys

from agents import Agent, Model, ModelResponse, Runner, Usage, function_tool, set_tracing_disabled
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText


def emit(**event):
    print(json.dumps(event), flush=True)


def exchange(**event):
    emit(**event)
    return json.loads(sys.stdin.readline())


class GatewayModel(Model):
    """The parent owns the transport, credentials and Responses wire history."""

    async def get_response(self, system_instructions, input, model_settings, tools, *args, **kwargs):
        outputs = [x for x in input if x.get("type") == "function_call_output"]
        step = exchange(event="model", outputs=outputs)
        if "answer" in step:
            text = ResponseOutputText(type="output_text", text=step["answer"], annotations=[])
            items = [ResponseOutputMessage(id="msg_result", role="assistant", type="message",
                                           status="completed", content=[text])]
        else:
            items = [ResponseFunctionToolCall(type="function_call", name=c["name"],
                                              call_id=c["call_id"], arguments="{}")
                     for c in step["calls"]]
        return ModelResponse(items, Usage(), None)

    def stream_response(self, *args, **kwargs):
        raise NotImplementedError


def build_tool(name, label):
    @function_tool(name_override=name, description_override=label, failure_error_function=None)
    async def invoke() -> str:
        return exchange(event="tool", name=name)["result"]
    return invoke


async def main():
    set_tracing_disabled(True)
    config = json.loads(sys.stdin.readline())
    tools = [build_tool(k, v) for k, v in config["labels"].items()]
    agent = Agent(name="BoardAgent", model=GatewayModel(), tools=tools)
    result = await Runner.run(agent, config["goal"], max_turns=config["turns"])
    emit(event="done", answer=result.final_output)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        emit(event="failed", error=type(exc).__name__)
