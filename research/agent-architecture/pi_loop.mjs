// Offline Pi agent loop. The synthetic model never contacts a provider.
import { runAgentLoop } from "@earendil-works/pi-agent-core";
import assert from "node:assert/strict";

for (const scenario of ["discuss", "observe", "deny"]) {
  let turns = 0, calls = 0;
  const model = { id: "test", provider: "fake", api: "openai-responses" };
  const observe = {
    name: "observe", label: "observe", description: "Synthetic result",
    parameters: { type: "object", properties: {}, required: [] },
    async execute() {
      calls++;
      return { content: [{ type: "text", text: "fixture42" }], details: {} };
    }
  };
  const stream = (_, ctx) => {
    assert.ok(++turns <= 2);
    const request = scenario !== "discuss" && turns === 1;
    if (turns === 2) {
      const last = ctx.messages.at(-1);
      assert.equal(last.role, "toolResult");
      assert.equal(last.isError, scenario === "deny");
      assert.ok(JSON.stringify(last).includes(scenario === "deny" ? "denied42" : "fixture42"));
    }
    const message = {
      role: "assistant", api: model.api, provider: model.provider, model: model.id,
      timestamp: Date.now(), stopReason: request ? "toolUse" : "stop",
      content: request ? [{ type: "toolCall", id: "fake01", name: "observe", arguments: {} }]
                       : [{ type: "text", text: "reply" }]
    };
    return { async *[Symbol.asyncIterator]() { yield { type: "done", message }; },
             async result() { return message; } };
  };
  const messages = await runAgentLoop(
    [{ role: "user", content: "synthetic goal", timestamp: Date.now() }],
    { messages: [], tools: scenario === "discuss" ? [] : [observe] },
    { model, convertToLlm: items => items, toolExecution: "sequential",
      beforeToolCall: async () => scenario === "deny" ? { block: true, reason: "denied42" } : undefined },
    async () => {}, undefined, stream);
  assert.equal(messages.at(-1).content[0].text, "reply");
  assert.equal(calls, Number(scenario === "observe"));
  assert.equal(turns, scenario === "discuss" ? 1 : 2);
  console.log(JSON.stringify({ scenario, model: turns, tools: calls, result: "ok" }));
}
