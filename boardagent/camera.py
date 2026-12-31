"""Authenticated single-frame capture for the web console preview."""
from pathlib import Path
import re
import threading
import time


class CameraError(RuntimeError):
    pass


LOCK = threading.Lock()


def snapshot(device):
    with LOCK:
        return _snapshot(device)


def _snapshot(device):
    if not isinstance(device, str) or not re.fullmatch(r"/dev/video[0-9]+", device):
        raise CameraError("摄像头节点无效")
    path = Path(device)
    if not path.exists() or path.is_symlink():
        raise CameraError("摄像头节点不存在")
    try:
        import cv2
    except ImportError as exc:
        raise CameraError("板端缺少 OpenCV") from exc
    for attempt in range(2):
        camera = cv2.VideoCapture(device, cv2.CAP_V4L2)
        try:
            if not camera.isOpened():
                if attempt == 0:
                    time.sleep(.08)
                    continue
                raise CameraError("无法打开 "+device)
            ok, frame = camera.read()
            if not ok:
                if attempt == 0:
                    time.sleep(.08)
                    continue
                raise CameraError("无法从 "+device+" 取帧")
            ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
            if not ok:
                raise CameraError("JPEG 编码失败")
            return encoded.tobytes()
        finally:
            camera.release()
