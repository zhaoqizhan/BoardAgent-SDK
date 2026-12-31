from unittest import TestCase
from unittest.mock import Mock, patch

from boardagent import camera


class CameraTests(TestCase):
    def test_snapshot_encodes_jpeg(self):
        fake = Mock()
        fake.VideoCapture.return_value.isOpened.return_value = True
        fake.VideoCapture.return_value.read.return_value = (True, object())
        fake.imencode.return_value = (True, Mock(tobytes=Mock(return_value=b"jpeg")))
        with (
            patch("boardagent.camera.Path.exists", return_value=True),
            patch.dict("sys.modules", {"cv2": fake}),
        ):
            self.assertEqual(camera.snapshot("/dev/video74"), b"jpeg")
        fake.VideoCapture.assert_called_once_with("/dev/video74", fake.CAP_V4L2)

    def test_rejects_unapproved_node(self):
        with self.assertRaises(camera.CameraError):
            camera.snapshot("/dev/video74/../../etc/passwd")
