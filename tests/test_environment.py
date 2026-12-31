from unittest import TestCase
from unittest.mock import Mock, patch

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
