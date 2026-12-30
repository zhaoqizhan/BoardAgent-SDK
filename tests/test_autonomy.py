import json
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from boardagent import autonomy as auto
from boardagent.agent import ask
from boardagent.reports import save
from boardagent.providers import ProviderError


class AutonomousTests(TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.providers = Mock()
        self.providers.selection.return_value = ("cloud", {"model": "demo"})
        self.plan = dict(targets=["network"], count=2, interval=1)
        self.counts = dict.fromkeys(auto.EVENTS, 0)

    def execute(self, outputs, skill=None, blocked=False):
        def batch(board, plan, **kwargs):
            return dict(verdict="PASS", checks={k: ["PASS", "OK"] for k in plan["targets"]},
                        reason="OK", metrics=dict(plan=plan, samples=[]))
        with patch.object(auto, "kernel_counts", return_value=None if blocked else self.counts), \
                patch.object(auto.regression, "run", side_effect=batch), \
                patch.object(auto, "complete", side_effect=outputs) as model:
            result = auto.run("dut", "自主诊断网口", self.stop, Mock(), self.providers, "rev", skill)
            self.calls = model.call_count
            return result

    def test_model_and_replay(self):
        second = dict(self.plan, targets=["cpu"])
        result = self.execute([json.dumps(self.plan), json.dumps(second), "判定正常"])
        self.assertEqual(result["verdict"], "PASS")
        self.assertEqual(result["metrics"]["analysis"], "判定正常")
        self.assertEqual(self.calls, 3)
        with TemporaryDirectory() as tmp:
            skill = json.loads((save(result, Path(tmp))/"skill.json").read_text())
        self.assertEqual(skill["steps"], [self.plan, second])
        replay = self.execute([], skill)
        self.assertEqual(replay["verdict"], "PASS")
        self.assertEqual(self.calls, 0)

    def test_adapt_and_retain_warning(self):
        self.counts["usb"] = 3
        result = self.execute([json.dumps(self.plan), "{}", "PASS"])
        self.assertEqual(result["verdict"], "WARN")
        self.assertNotIn("skill", result["metrics"])
        self.assertEqual(result["metrics"]["rounds"][1]["plan"]["targets"], ["usb"])

    def test_fallback(self):
        for output in ['{"command":"test"}', 'null', ProviderError("timeout")]:
            result = self.execute([output])
            self.assertEqual(result["metrics"]["skill"]["steps"][0]["targets"], ["network"])
            self.assertEqual(self.calls, 1)
        self.assertEqual(self.execute(["{}","{}","ok"], blocked=True)["verdict"], "BLOCKED")

    def test_stop_and_reject(self):
        self.stop.set()
        self.assertEqual(self.execute([])["verdict"], "CANCELLED")
        self.assertEqual(self.calls, 0)
        for steps in ([dict(self.plan, count=60)], [self.plan, self.plan],
                      [dict(self.plan, targets=["shell"])], [dict(self.plan, code="whoami")]):
            with self.assertRaises(ValueError):
                auto.validate_skill(dict(schema=1, steps=steps))

    @patch("boardagent.autonomy.subprocess.run")
    def test_log_privacy(self, run):
        run.return_value.stdout = "eth0 Link is Down\nusb 1-2: USB disconnect\nunrelated secret"
        stats = auto.kernel_counts()
        self.assertEqual(stats["usb"], 1)
        self.assertEqual(stats["network"], 1)
        self.assertNotIn("secret", str(stats))

    def test_chat_job(self):
        app = Mock(providers=None)
        state = dict(samples=[dict(time=0)])
        app.status.return_value = state
        job = dict(id="012345678", kind="diagnosis", running=True, phase="采样中")
        app.diagnose.return_value = job
        result = ask(app, dict(question="帮我排查网口掉线", interactive=True))
        self.assertEqual(result["job"], job)
        state["regression"] = job
        self.assertIn("采样中", ask(app, dict(question="查看进度"))["answer"])
        self.assertFalse(auto.requested("不要自动诊断"))
