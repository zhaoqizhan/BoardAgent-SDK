from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch
import json

from boardagent import orchestrator as o
from boardagent.reports import save


class OrchestrationTests(TestCase):
    def setUp(self):
        self.stop = Event()
        self.app = Mock(board="one")
        self.app.providers.selection.return_value=("cloud",dict(model="test"))
        self.task=dict(goal="inspect",revision="v1")
        self.tool=Mock(return_value=("PASS","evidence"))
        self.catalog=dict(a=o.Tool("alpha",self.tool), b=o.Tool("beta",self.tool))
        target=patch.object(o,"discover",return_value=self.catalog)
        self.discovery=target.start()
        self.addCleanup(target.stop)

    def execute(self, **kwargs):
        return o.run(self.app,dict(self.task,**kwargs),self.stop,Mock())

    @patch.object(o,"complete")
    def test_dynamic_choice_and_portable_replay(self,model):
        model.side_effect=['{"tools":["a"]}','{"tools":["b"]}','ok']
        r=self.execute()
        self.assertEqual(r["verdict"],"PASS")
        self.assertEqual(r["metrics"]["analysis"],"ok")
        self.assertEqual(model.call_count,3)
        self.assertIn("evidence",model.call_args_list[1].args[2][0]["content"])
        with TemporaryDirectory() as tmp:
            path=save(r,Path(tmp))
            skill=json.loads((path/"skill.json").read_text())
        self.assertEqual(skill,dict(schema=2,steps=["a","b"]))
        self.app.board="two"
        replay=self.execute(skill=skill)
        self.assertEqual(replay["board"],"two")
        self.assertEqual(replay["verdict"],"PASS")
        self.assertEqual(model.call_count,3)
        self.assertEqual(self.tool.call_count,4)

    @patch.object(o.agent,"complete",return_value="设计方案")
    def test_discussion_does_not_discover(self,model):
        result=self.execute(goal="用 USB 摄像头做久坐提醒，本轮只讨论设计方案，暂时不操作开发板。",allow_code=True)
        self.discovery.assert_not_called()
        self.tool.assert_not_called()
        self.assertEqual(result["verdict"],"ANSWERED")
        self.assertNotIn("skill",result["metrics"])

    @patch.object(o,"complete",return_value='{"answer":"先确认目标"}')
    def test_can_answer_without_tools(self,model):
        self.assertEqual(self.execute()["verdict"],"ANSWERED")
        self.tool.assert_not_called()

    @patch.object(o,"complete")
    def test_timeout_preserves_checks(self,model):
        model.side_effect=['{"tools":["a"]}',o.ProviderError("响应超时")]
        result=self.execute()
        self.assertEqual(result["verdict"],"PARTIAL")
        self.assertEqual(result["metrics"]["hardware_verdict"],"PASS")
        self.assertEqual(result["checks"]["a"][1],"evidence")
        self.assertNotIn("skill",result["metrics"])

    @patch.object(o,"complete",return_value='{"tools":["a","shell"]}')
    def test_denied_before_batch(self,model):
        result=self.execute()
        self.assertEqual(result["verdict"],"BLOCKED")
        self.assertNotIn("skill",result["metrics"])
        self.tool.assert_not_called()

    def test_missing_tools_and_review(self):
        for skill in [dict(schema=2,steps=["a","missing"]),dict(schema=2,steps=["a","a"]),
                      dict(schema=2,steps=["a"],key="extra"),dict(schema=1,steps=["a"])]:
            with self.assertRaises(ValueError):
                o.validate_skill(skill,self.catalog)
        skill=dict(schema=2,steps=["program"],program=dict(language="py",source="print(42)"))
        with self.assertRaises(ValueError):
            o.validate_skill(skill,["program"])
        self.assertEqual(o.validate_skill(skill,["program"],True),["program"])

    @patch.object(o,"complete",return_value='{"tools":["a","b"]}')
    def test_keep_failure(self,model):
        self.tool.side_effect=[("FAIL","hardware issue"),("PASS","ok")]
        result=self.execute()
        self.assertEqual(result["verdict"],"FAIL")
        self.assertNotIn("skill",result["metrics"])

    @patch.object(o,"complete")
    def test_cancel_mid_planning(self,model):
        def stop(*args,**kwargs):
            self.stop.set()
            return '{"tools":["a"]}'
        model.side_effect=stop
        self.assertEqual(self.execute()["verdict"],"CANCELLED")
        self.tool.assert_not_called()

    @patch.object(o,"complete")
    def test_stale_config(self,model):
        self.app.providers.selection.side_effect=[("cloud",{"model":"demo"}),o.Changed("changed")]
        self.assertEqual(self.execute()["verdict"],"BLOCKED")
        self.tool.assert_not_called()
        model.assert_not_called()


class DiscoveryTests(TestCase):
    @patch.object(o,"local_json",return_value={"replacement":"total"})
    def test_repair_one_name(self,model):
        err='File "/work/agent.py", line 2, in <module>\nNameError: name \'totla\' is not defined'
        self.assertEqual(o.local_repair("agent.py","","total = 42\nprint(totla)",err),
                         "total = 42\nprint(total)")
        with self.assertRaises(ValueError):
            o.local_repair("agent.py","","total = 42\nassert totla",err)
        self.assertEqual(model.call_count,1)

    @patch.object(o.hardware,"inventory",return_value=dict(i2c=dict(adapters={}),gpio={},uart={},spi={},can={}))
    def test_other_board(self,hw):
        app=Mock()
        app.status.return_value=dict(inventory=dict(usb=dict(buses=[]),network_state={"end0":"up"},
                                                     thermal_millicelsius={}))
        tools=o.discover(app, Event())
        self.assertIn("end0",tools["network"].label)
        for key in ("temperature","spi","i2c","usb","program"):
            self.assertNotIn(key,tools)
