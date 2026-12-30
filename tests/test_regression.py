from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from unittest import TestCase
from unittest.mock import Mock, patch

from boardagent.agent import ask
from boardagent.console import Console
from boardagent.probe import collect
from boardagent.regression import assess, run, validate
from boardagent.reports import render


class RegressionTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.plan = dict(targets=["usb"], count=2, interval=1)
        self.fast = Mock()
        self.fast.wait.return_value = self.fast.is_set.return_value = False

    def sample(self, connected=True, error=None):
        data = collect(self.path)
        data["usb"] = dict(buses=["1"], devices={"1-1": "1234:5678"} if connected else {}, error=error)
        return dict(utc="2026-01-01T00:00:00Z", inventory=data)

    def test_interactive_start_and_followups(self):
        app = Mock()
        state = dict(samples=[dict(time=0)], regression=None)
        app.status.return_value = state
        plan = dict(targets=["network","cpu"], count=10, interval=3)
        def send(question, pending=None):
            return ask(app, dict(question=question, interactive=True, pending=pending))
        for q in ("开始测试了吗？", "为什么没有开始呢？"):
            self.assertIn("等待确认", send(q, plan)["answer"])
        for q in ("网口和 CPU 回归 10 轮，间隔 3 秒？", "计划网口回归 10 轮，间隔 3 秒",
                  "网口回归 60 轮，间隔 30 秒", "网口回归 5 轮"):
            self.assertEqual(send(q)["action"], "regression")
        app.regression.assert_not_called()
        job = dict(id="12345678", running=True, done=2, total=10, retry=False, plan=plan)
        app.regression.return_value = job
        q = "网口和 CPU 回归 10 轮，间隔 3 秒"
        self.assertIn("已启动", send(q)["answer"])
        state["regression"] = job
        for query in ("开始测试了吗？", "为什么没有开始呢？", "现在第几轮了？", q):
            self.assertIn("2/10", send(query)["answer"])
        app.regression.assert_called_once_with(dict(plan=plan, baseline=None))
        job.update(running=False, done=10, result="abcd1234", verdict="PASS", reason="正常")
        self.assertIn("abcd1234", send("测试完成了吗")["answer"])
        self.assertIn("已启动", send("确认开始", plan)["answer"])
        self.assertEqual(app.regression.call_count, 2)

    def test_plan_is_passive(self):
        app = Mock()
        app.status.return_value = dict(samples=[dict(time=0)])
        reply = ask(app, dict(question="USB 和网口回归 10 轮，每隔 3 秒"))
        self.assertEqual(reply["plan"], dict(targets=["usb", "network"], count=10, interval=3))
        app.regression.assert_not_called()
        for patch_data in [dict(targets=[]),dict(targets=["shell"]),dict(count=True),
                           dict(interval=31),dict(count=61),dict(active=True)]:
            with self.assertRaises(ValueError):
                validate(dict(self.plan, **patch_data))

    @patch("boardagent.regression.scan")
    def test_recovery_keeps_failure(self, capture):
        capture.side_effect = [self.sample(), self.sample(False), self.sample()]
        result = run("dut", self.plan, stop=self.fast)
        self.assertEqual(result["verdict"], "FAIL")
        self.assertIn("已恢复", result["reason"])
        self.assertIn("追加复测", render(result))
        self.assertEqual(capture.call_count, 3)

    @patch("boardagent.regression.scan")
    def test_reference(self, capture):
        capture.return_value = self.sample()
        base = run("dut", self.plan, stop=self.fast)
        self.assertEqual(base["verdict"], "PASS")
        with self.assertRaises(ValueError):
            run("other", self.plan, base)
        capture.return_value = self.sample(False)
        self.assertEqual(run("dut", self.plan, base, self.fast)["verdict"], "FAIL")
        capture.return_value = self.sample(error="incomplete")
        self.assertEqual(run("dut", self.plan, stop=self.fast)["verdict"], "BLOCKED")

    def test_conditions(self):
        self.assertEqual(assess("temperature", "32000", "42000")[0], "WARN")
        self.assertEqual(assess("cpu", "0-7", "0-3")[0], "WARN")
        self.assertEqual(assess("disk", {"/": 3000}, {"/": 1000})[0], "WARN")
        self.assertEqual(assess("disk", {"/": 3000}, {})[0], "FAIL")
        eth = dict(state="up", speed="1000", errors=["0", "0"])
        self.assertEqual(assess("network", eth, dict(eth, state="down"))[0], "FAIL")
        self.assertEqual(assess("network", eth, dict(eth, errors=["1","0"]))[0], "WARN")

    @patch("boardagent.regression.scan")
    @patch("boardagent.console.read_cpu", return_value=(10, 1))
    def test_console_cancel(self, cpu, capture):
        ready = threading.Event()
        def sample(board):
            ready.set()
            return self.sample()
        capture.side_effect = sample
        app = Console("dut", self.path)
        request = dict(plan=dict(self.plan, interval=30), baseline=None)
        job = app.regression(request)
        self.assertTrue(ready.wait(2))
        with self.assertRaises(RuntimeError):
            app.regression(request)
        with self.assertRaises(RuntimeError):
            app.examine({"active": False})
        with self.assertRaises(ValueError):
            app.regression({"stop": "wrong-id"})
        app.regression({"stop": job["id"]})
        self.assertTrue(app.action_lock.acquire(timeout=3))
        app.action_lock.release()
        self.assertEqual(app.get(app.job["result"])["verdict"], "CANCELLED")
