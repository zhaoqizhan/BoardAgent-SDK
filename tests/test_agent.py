import json
from unittest import TestCase
from unittest.mock import MagicMock, patch

from boardagent import agent


class AgentTests(TestCase):
    def setUp(self):
        self.app = MagicMock()
        self.app.status.return_value = {
            "inventory": {"mem_available_kib": 1048576, "mem_total_kib": 2097152,
                          "filesystems": {"/": {"free_mib": 4096}}},
            "samples": [{"time": 0, "temp": 33}]}

    @patch("boardagent.agent.build_opener")
    def test_structured_response(self, opener):
        data = {"choices": [{"message":{"content":'{"tools":["内存","磁盘"]}'}}]}
        opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(data).encode()
        result = agent.ask(self.app, {"question":"还剩多少内存和磁盘空间？"})
        self.assertEqual(result["tools"], ["memory","disk"])
        self.assertIn("4.00 GiB", result["answer"])

    @patch("boardagent.agent.plan", side_effect=TimeoutError())
    def test_fallback(self, plan):
        result = agent.ask(self.app, {"question":"温度怎么样"})
        self.assertEqual(result["mode"], "规则回退")
        self.assertIn("33", result["answer"])

    @patch("boardagent.agent.plan", return_value=["disk"])
    def test_misclassification(self, plan):
        result = agent.ask(self.app, {"question":"内存看看"})
        self.assertEqual(result["tools"], ["memory"])
        self.assertEqual(result["mode"], "规则校正")

    @patch("boardagent.agent.plan")
    def test_guard(self, plan):
        for q, action in [("帮我重启",None),("帮我做体检","check"),("对比一下","compare")]:
            result = agent.ask(self.app, {"question":q})
            self.assertEqual(result["action"],action)
        self.app.examine.assert_not_called()
        plan.assert_not_called()

    def test_followup(self):
        self.assertEqual(agent.ask(self.app, {"question":"现在呢","previous":["memory"]})["tools"], ["memory"])
        with self.assertRaises(ValueError):
            agent.ask(self.app, {"question":"现在呢","previous":["shell"]})

    def test_implementation_leaves_discussion_mode(self):
        self.assertTrue(agent.implementation_intent("好的，现在给我实现"))
        self.assertTrue(agent.implementation_intent("好的，根据我们的讨论，生成项目，然后自测试"))
        self.assertTrue(agent.implementation_intent("那你开始任务"))
        self.assertFalse(agent.implementation_intent("本轮只讨论实现方案"))
        result = agent.ask(self.app, {
            "question":"好的，现在给我实现",
            "discussion":True,
            "interactive":True,
        })
        self.assertIn("workspace", result)
        self.assertNotIn("discussion", result)

    def test_implementation_can_start_autonomous_development(self):
        self.app.status.return_value["regression"] = None
        self.app.develop.return_value = {"id":"a"*24, "kind":"development", "running":True}
        result = agent.ask(self.app, {
            "question":"好的，现在给我实现",
            "discussion":True,
            "interactive":True,
            "autonomous":True,
            "revision":"r1",
            "discussion_context":"先做 YOLO11-Pose 久坐监控原型",
        })
        self.app.develop.assert_called_once()
        self.assertTrue(result["autonomous"])
        self.assertIn("job", result)

    def test_start_task_after_discussion_uses_project_mode(self):
        self.app.status.return_value["regression"] = None
        self.app.develop.return_value = {"id": "b" * 24, "kind": "development", "running": True}
        result = agent.ask(self.app, {
            "question": "那你开始任务",
            "discussion": True,
            "interactive": True,
            "autonomous": True,
            "discussion_context": "设计一个 YOLO11-Pose 久坐监控项目",
        })
        self.assertTrue(result["autonomous"])
        self.assertEqual(self.app.develop.call_args.args[0]["op"], "project")

    def test_backend_can_leave_stale_discussion_mode(self):
        self.app.status.return_value["regression"] = None
        self.app.develop.return_value = {"id": "c" * 24, "kind": "development", "running": True}
        result = agent.ask(self.app, {
            "question": "那你开始任务",
            "discussion": True,
            "interactive": True,
            "discussion_context": "YOLO11-Pose 久坐监控项目",
        })
        self.assertTrue(result["autonomous"])
        self.app.develop.assert_called_once()

    def test_project_intent(self):
        self.assertTrue(agent.project_intent("根据方案生成项目，然后自测试"))
        self.assertTrue(agent.project_intent("开始开发健康监控系统"))
        self.assertFalse(agent.project_intent("检查网口是否稳定"))
        self.assertTrue(agent.environment_intent("准备 YOLO 和摄像头环境"))
        self.assertFalse(agent.environment_intent("网口回归测试"))

    @patch("boardagent.agent.build_opener")
    def test_bad_tool(self, opener):
        data = {"choices": [{"message":{"content":'{"tools":["shell"]}'}}]}
        opener.return_value.open.return_value.__enter__.return_value.read.return_value = json.dumps(data).encode()
        result = agent.ask(self.app, {"question":"hello"})
        self.assertEqual(result["tools"], ["help"])
        self.app.examine.assert_not_called()
