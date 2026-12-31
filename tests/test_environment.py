from unittest import TestCase
from unittest.mock import Mock, patch
import sys

from boardagent import environment


class EnvironmentTests(TestCase):
    def test_missing_dependencies_produces_bounded_plan(self):
        app = Mock()
        app.board = "dut"
        updates = []
        snapshot = dict(
            video_devices=["/dev/video74"],
            camera="USB Camera",
            python_modules={"cv2": False, "numpy": True, "ultralytics": False, "rknnlite": False},
            libraries={"librknnrt.so": True},
            models=[],
            tools={"v4l2-ctl": True, "apt-get": True, "sudo": True},
            python="/usr/bin/python3",
        )
        with patch("boardagent.environment.inspect", return_value=snapshot):
            result = environment.run(app, {"environment": True}, Mock(),
                                    lambda title, trace: updates.append(title))
        self.assertEqual(result["verdict"], "WARN")
        self.assertTrue(result["metrics"]["environment"]["recommended_actions"])
        self.assertIn("环境准备结论", updates)

    def test_root_actions_are_allowlisted(self):
        app = Mock()
        app.board = "dut"
        snapshot = dict(
            video_devices=["/dev/video74"], camera="USB Camera",
            python_modules={"cv2": False, "numpy": False, "ultralytics": False, "rknnlite": False},
            libraries={"librknnrt.so": True}, models=[],
            tools={"v4l2-ctl": True, "apt-get": True, "sudo": True},
            python="/usr/bin/python3")
        with (
            patch("boardagent.environment.inspect", side_effect=[snapshot, snapshot]),
            patch("boardagent.environment.HELPER") as helper,
            patch("boardagent.environment.subprocess.run") as process,
        ):
            helper.is_file.return_value = True
            process.return_value.returncode = 0
            process.return_value.stdout = process.return_value.stderr = ""
            stop = Mock()
            stop.is_set.return_value = False
            result = environment.run(app, {"apply": True, "root": True}, stop, lambda *_: None)
        commands = [call.args[0] for call in process.call_args_list]
        self.assertTrue(all(command[:3] == ["sudo", "-n", str(helper)] for command in commands))
        self.assertIn("install-python", result["metrics"]["environment"]["root_actions"][0]["action"])

    def test_npu_smoke_reports_output_shapes(self):
        fake = Mock()
        fake.load_rknn.return_value = 0
        fake.init_runtime.return_value = 0
        fake.inference.return_value = [Mock(shape=(1, 3, 4, 4))]
        frame = object()
        fake_numpy = Mock()
        fake_numpy.expand_dims.return_value = frame
        fake_cv2 = Mock()
        fake_cv2.VideoCapture.return_value.isOpened.return_value = True
        fake_cv2.VideoCapture.return_value.read.return_value = (True, frame)
        fake_cv2.resize.return_value = frame
        fake_cv2.cvtColor.return_value = frame
        with patch("boardagent.environment.Path.exists", return_value=True), patch.dict(sys.modules, {
            "cv2": fake_cv2, "numpy": fake_numpy,
            "rknnlite.api": Mock(RKNNLite=Mock(return_value=fake))
        }):
            import cv2
            cv2.VideoCapture.return_value.isOpened.return_value = True
            cv2.VideoCapture.return_value.read.return_value = (True, frame)
            cv2.resize.return_value = frame
            cv2.cvtColor.return_value = frame
            result = __import__("boardagent.environment", fromlist=["npu_smoke"]).npu_smoke("model.rknn")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["outputs"], [[1, 3, 4, 4]])
