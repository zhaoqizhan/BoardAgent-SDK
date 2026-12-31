import json
from threading import Event
from unittest import TestCase
from unittest.mock import patch
from boardagent import runtime


class RuntimeProtocolTests(TestCase):
    def profile(self):
        return dict(model="demo", protocol="responses", key="secret-value",
                    base="http://192.168.1.2:8080/v1")

    @patch("boardagent.runtime.request")
    def test_function_calls_are_allowlisted_and_bounded(self, request):
        request.return_value = dict(status="completed", output=[
            dict(type="function_call", name="cpu", call_id="c1",
                 arguments="{}"),
            dict(type="function_call", name="memory", call_id="c2",
                 arguments="{}"),
        ])
        result = runtime.decide(self.profile(), [], {"cpu":"CPU", "memory":"RAM"}, 2, 10)
        self.assertEqual([x["name"] for x in result["calls"]], ["cpu", "memory"])
        with self.assertRaises(ValueError):
            runtime.decide(self.profile(), [], {"cpu":"CPU"}, 1, 10)

    @patch("boardagent.runtime.request")
    def test_direct_answer_does_not_need_tools(self, request):
        request.return_value = dict(status="completed", output=[
            dict(type="message", content=[dict(type="output_text", text="只讨论")])
        ])
        result = runtime.decide(self.profile(), [], {}, 0, 10)
        self.assertEqual(result, {"answer":"只讨论"})

    def test_stream_text_and_completion(self):
        class Response:
            def __init__(self):
                events = [
                    {"type":"response.output_text.delta","delta":"第一"},
                    {"type":"response.output_text.delta","delta":"段"},
                    {"type":"response.completed","response":{"status":"completed","output":[]}},
                ]
                self.lines = iter([("data: "+json.dumps(e,ensure_ascii=False)+"\n").encode()
                                   for e in events])
            def readline(self, _):
                return next(self.lines, b"")
        parts = []
        result = runtime_provider_read(Response(), "secret-value", parts.append, 10)
        self.assertEqual("".join(parts), "第一段")
        self.assertEqual(result["status"], "completed")

    def test_stream_done_sentinel(self):
        class Response:
            def __init__(self):
                events = [
                    {"type":"response.output_text.delta","delta":"完成"},
                    {"type":"response.output_text.done","text":"完成"},
                ]
                self.lines = iter([("data: "+json.dumps(e,ensure_ascii=False)+"\n").encode()
                                   for e in events] + [b"data: [DONE]\n"])
            def readline(self, _):
                return next(self.lines, b"")
        parts = []
        result = runtime_provider_read(Response(), "secret-value", parts.append, 10)
        self.assertEqual("完成", "".join(parts))
        self.assertEqual(result["status"], "completed")


def runtime_provider_read(response, key, delta, timeout):
    from time import monotonic
    from boardagent.providers import read_events
    return read_events(response, key, delta, monotonic()+timeout)
