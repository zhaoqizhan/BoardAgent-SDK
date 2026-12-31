import json
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from boardagent import workbench as w
from boardagent.agent import ask
from boardagent.reports import save


class WorkbenchTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = w.Workspace(Path(tmp.name)/"workspace")
        self.providers = Mock()
        self.providers.selection.return_value = ("cloud", {"model": "demo"})
        self.task = dict(name="example.py", code="prin(42)", goal="", revision="rev", repair=True)
        self.bad = dict(exit=1, output="NameError: prin", error="", seconds=.1)
        self.ok = dict(exit=0, output="42", error="", seconds=.1)

    def test_files(self):
        for name in ("../secret.py", ".env", "board.json", "sub/file.c", "C:\\secret.py"):
            with self.assertRaises(w.WorkspaceError):
                self.ws.save(name, "x")
        initial = self.ws.save("x.py", "print(1)")
        self.assertEqual(self.ws.listing(), ["x.py"])
        self.ws.save("x.py", "print(2)", initial["version"])
        with self.assertRaises(w.WorkspaceError):
            self.ws.save("x.py", "print(3)", initial["version"])
        self.assertEqual(self.ws.read("x.py")["code"], "print(2)")
        with self.assertRaises(w.WorkspaceError):
            self.ws.save("big.c", "x"*33000)

    def test_local_generation(self):
        code = w.offline("test.py", "检查网口和温度", "", "")
        self.assertIn("eth0", code)
        self.assertIn("temp", code)
        self.assertEqual(w.offline("x.py", "", "prin(42)", "NameError: name 'prin' is not defined"), "print(42)")
        with self.assertRaises(w.WorkspaceError):
            w.offline("x.py", "温度不得超过50度", "", "")

    def test_terminal(self):
        for command in ("ls; echo hello", "cat /etc/hosts", "sh", "run ../x.py", "python3 -c pass"):
            with self.assertRaises(w.WorkspaceError):
                w.terminal(command)
        self.assertEqual(w.terminal("cat board.json"), ["cat","board.json"])
        self.assertEqual(w.command("x.py")[-1], "x.py")

    def test_generation_intent(self):
        app = Mock()
        app.status.return_value = dict(samples=[dict(time=0)])
        app.develop.return_value = {"id":"012345678"}
        result = ask(app, dict(question="生成并运行 Python 测试脚本，自动修正",interactive=True))
        self.assertEqual(result["job"]["id"],"012345678")
        self.assertTrue(app.develop.call_args.args[0]["repair"])
        ask(app, dict(question="生成 Python 脚本",interactive=True))
        self.assertEqual(app.develop.call_count, 1)
        ask(app,dict(question="运行 example.c",interactive=True))
        app.develop.assert_called_with(dict(op="terminal",line="run example.c"))
        app.develop.return_value = self.ok
        reply=ask(app,dict(question="查看文件 x.py",interactive=True))
        self.assertIn("42",reply["answer"])
        app.develop.assert_called_with(dict(op="terminal",line="cat x.py"))

    def test_autonomous_application_uses_application_generator(self):
        task = dict(name="health_monitor.py", code="", goal="实现久坐监控原型",
                    revision="rev", repair=True, application=True)
        with patch("boardagent.workbench.generate_application", return_value="print(42)\n") as generate, \
             patch("boardagent.workbench.execute", return_value=self.ok):
            result = w.run("dut", self.ws, task, {}, self.providers, Event(), Mock())
        generate.assert_called_once()
        self.assertEqual(result["verdict"], "PASS")

    def test_project_manifest_and_self_test(self):
        project = w.project_payload(json.dumps({
            "entry":"main.py",
            "files":{"main.py":"print('ok')\n","state.py":"VALUE=1\n"},
        }))
        self.assertEqual(project["entry"], "main.py")
        with self.assertRaises(w.WorkspaceError):
            w.project_payload('{"entry":"main.py","files":{"board.json":"bad"}}')
        task = dict(project_task=True, goal="工程", revision="rev")
        with patch("boardagent.workbench.generate_project", return_value=project), \
             patch("boardagent.workbench.execute_project", return_value=self.ok):
            result = w.run_project("dut", self.ws, task, {}, self.providers, Event(), Mock())
        self.assertEqual(result["verdict"], "PASS")
        self.assertEqual(self.ws.read("main.py")["code"], "print('ok')\n")
        report = save(result, self.ws.root.parent/"runs")
        self.assertIn("main.py", (report/"report.md").read_text())

    def test_project_self_test_resolves_local_modules_in_isolated_runner(self):
        self.ws.prepare()
        project = w.project_payload(json.dumps({
            "entry": "main.py",
            "files": {
                "main.py": "from state import VALUE\nprint(VALUE)\n",
                "state.py": "VALUE = 7\n",
            },
        }))
        with patch("boardagent.workbench.sandbox", return_value=self.ok) as sandbox:
            result = w.execute_project(self.ws, {}, project, Event())
        self.assertEqual(result["exit"], 0)
        argv = sandbox.call_args.args[1]
        self.assertEqual(argv[:3], ["python3", "-I", "-u"])
        self.assertIn("sys.path.insert(0,'.')", argv[-1])

    @patch("boardagent.workbench.complete", return_value="print(42)")
    @patch("boardagent.workbench.execute")
    def test_generate(self, execute, complete):
        self.task.update(code="",goal="print 42")
        execute.return_value = self.ok
        result = self.execute()
        self.assertEqual(result["verdict"],"PASS")
        self.assertEqual(result["metrics"]["engine"],"demo")
        self.assertIn("print 42", str(complete.call_args.args))
        self.assertEqual(self.ws.read(result["metrics"]["saved"])["code"],"print(42)\n")

    def execute(self):
        return w.run("dut", self.ws, self.task, {}, self.providers, Event(), Mock())

    @patch("boardagent.workbench.complete", return_value="print(42)")
    @patch("boardagent.workbench.execute")
    def test_correct_and_retry(self, execute, complete):
        execute.side_effect = [self.bad, self.ok]
        outcome = self.execute()
        self.assertEqual(outcome["verdict"], "PASS")
        self.assertEqual(len(outcome["metrics"]["attempts"]), 2)
        self.assertIn("NameError", str(complete.call_args.args[2]))
        self.assertEqual(self.ws.read(outcome["metrics"]["saved"])["code"],"print(42)\n")
        save(outcome, self.ws.root.parent/"runs")

    @patch("boardagent.workbench.complete")
    @patch("boardagent.workbench.execute")
    def test_no_repair_hardware_failure(self, execute, complete):
        execute.return_value = dict(self.bad, output="AssertionError: link down")
        self.assertEqual(self.execute()["verdict"],"FAIL")
        complete.assert_not_called()

    @patch("boardagent.workbench.complete", return_value="prin(42)")
    @patch("boardagent.workbench.execute")
    def test_limit(self, execute, complete):
        execute.return_value = self.bad
        self.assertEqual(self.execute()["verdict"],"FAIL")
        self.assertEqual(complete.call_count,2)
        self.assertEqual(execute.call_count,3)

    @patch("boardagent.workbench.sandbox")
    def test_minimal_inputs(self, sandbox):
        self.ws.save("other.txt", "not part of test")
        def check(folder, argv, stop):
            self.assertEqual(sorted(f.name for f in folder.iterdir()),["board.json","x.py"])
            self.assertEqual(json.loads((folder/"board.json").read_text()), {"cpu":2})
        sandbox.side_effect = check
        w.execute(self.ws, {"cpu":2}, Event(), "x.py", "print(1)")
        self.assertEqual(self.ws.listing(), ["other.txt"])
