"""Local Tello camera decoding, capture and recognition."""
from datetime import datetime
from pathlib import Path
import shutil
import socket
import subprocess
import threading
import time
from urllib.parse import quote

MEDIA_ROOT = Path(__file__).with_name("captures")
CAMERA_PORT = 11111
STATE_PORT = 8890
FFMPEG = "ffmpeg"
COLORS = {
    "red": ((0, 10), (170, 179)), "yellow": ((19, 37),),
    "green": ((38, 88),), "blue": ((90, 135),),
}


def check_dependencies(vision=False):
    if not shutil.which(FFMPEG):
        raise RuntimeError("카메라 블록을 실행하려면 FFmpeg를 설치하고 PATH에 추가하세요.")
    if vision:
        try:
            import cv2
            import numpy
        except (ImportError, OSError) as exc:
            raise RuntimeError("색·도형·QR 인식에는 이 Python 환경의 opencv-python이 필요합니다.") from exc


def capture_name(extension):
    MEDIA_ROOT.mkdir(exist_ok=True)
    return MEDIA_ROOT / (datetime.now().strftime("tello-%Y%m%d-%H%M%S-%f.") + extension)

HIDE_CONSOLE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Camera:
    def __init__(self, remote_ip):
        self.remote_ip = remote_ip
        self.condition = threading.Condition()
        self.frame = None
        self.received = 0
        self.process = None
        self.thread = None
        self.recording = None

    def latest(self):
        with self.condition:
            return self.frame if time.monotonic() - self.received < 3 else None

    def start(self, tello):
        if self.process is not None:
            return
        check_dependencies()
        local_ip = quote(tello.source_ip, safe=".")
        url = f"udp://0.0.0.0:{CAMERA_PORT}?localaddr={local_ip}&sources={self.remote_ip}&overrun_nonfatal=1"
        self.process = subprocess.Popen(
            [FFMPEG, "-hide_banner", "-loglevel", "error", "-probesize", "32768",
             "-analyzeduration", "500000", "-fflags", "nobuffer", "-f", "h264",
             "-i", url, "-an", "-vf", "fps=8,scale=480:-2",
             "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=HIDE_CONSOLE,
        )
        self.thread = threading.Thread(target=self.read_frames, args=(self.process,), daemon=True)
        self.thread.start()
        # Make the receiver available before requesting the first keyframe.
        time.sleep(0.2)
        tello.expect("streamon")

    def read_frames(self, process):
        buffer = bytearray()
        for chunk in iter(process.stdout.read1, b""):
            buffer.extend(chunk)
            while b"\xff\xd8" in buffer:
                start = buffer.find(b"\xff\xd8")
                end = buffer.find(b"\xff\xd9", start + 2)
                if end < 0:
                    del buffer[:start]
                    break
                frame = bytes(buffer[start:end + 2])
                del buffer[:end + 2]
                with self.condition:
                    self.frame = frame
                    self.received = time.monotonic()
                    self.condition.notify_all()
                self.write_frame(frame)
            if len(buffer) > 2_000_000:
                buffer.clear()

    def write_frame(self, frame):
        # Write complete JPEG frames to the raw MJPEG recording. This avoids a
        # second live encoder and preserves the exact frames used by the app.
        with self.condition:
            if self.recording:
                path, output = self.recording
                try:
                    output.write(frame)
                except OSError:
                    output.close()
                    self.recording = None

    def get_frame(self, should_stop):
        deadline = time.monotonic() + 6
        with self.condition:
            while not should_stop():
                if self.frame is not None and time.monotonic() - self.received < 3:
                    return self.frame
                if self.process is None or self.process.poll() is not None or time.monotonic() >= deadline:
                    break
                self.condition.wait(0.2)
        raise RuntimeError("Tello 카메라에서 사용할 수 있는 영상 프레임을 받지 못했습니다.")

    def photo(self, should_stop):
        frame = self.get_frame(should_stop)
        path = capture_name("jpg")
        path.write_bytes(frame)
        return path.name

    def start_recording(self, should_stop):
        self.get_frame(should_stop)
        with self.condition:
            if self.recording:
                raise RuntimeError("이미 녹화 중입니다.")
            path = capture_name("mjpeg")
            self.recording = (path, path.open("wb"))

    def end_recording(self):
        with self.condition:
            if not self.recording:
                return None
            path, output = self.recording
            self.recording = None
            output.close()
        if not path.stat().st_size:
            path.unlink()
            return None
        video = path.with_suffix(".mp4")
        try:
            subprocess.run(
                [FFMPEG, "-hide_banner", "-loglevel", "error", "-framerate", "8",
                 "-f", "mjpeg", "-i", str(path), "-c:v", "mpeg4", "-pix_fmt", "yuv420p",
                 "-movflags", "+faststart", str(video)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=12,
                creationflags=HIDE_CONSOLE,
            )
        except (OSError, subprocess.SubprocessError):
            video.unlink(missing_ok=True)
            return path.name
        path.unlink()
        return video.name

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait()
            self.thread.join(timeout=1)
            self.process.stdout.close()
            self.process = self.thread = None
        with self.condition:
            self.frame = None
        return self.end_recording()

    def detect(self, op, fields, should_stop):
        import cv2
        import numpy as np
        image = cv2.imdecode(np.frombuffer(self.get_frame(should_stop), np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError("카메라 프레임을 분석할 수 없습니다.")
        if op == "qr":
            result, _, _ = cv2.QRCodeDetector().detectAndDecode(image)
            return result
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
        mask = np.zeros(hsv.shape[:2], dtype=np.uint8)
        for low, high in COLORS[fields["color"]]:
            mask |= cv2.inRange(hsv, (low, 90, 75), (high, 255, 255))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < image.shape[0] * image.shape[1] * 0.003:
                continue
            perimeter = cv2.arcLength(contour, True)
            if perimeter <= 0:
                continue
            approx = cv2.approxPolyDP(contour, 0.035 * perimeter, True)
            shape = fields["shape"]
            if shape == "any":
                return 1
            if not cv2.isContourConvex(approx):
                continue
            if shape == "triangle" and len(approx) == 3:
                return 1
            if shape == "square" and len(approx) == 4:
                _, _, w, h = cv2.boundingRect(approx)
                if 0.8 <= w / h <= 1.25:
                    return 1
            if shape == "circle" and len(approx) >= 6 and 4 * 3.14159 * area / perimeter**2 > 0.7:
                return 1
        return 0


class Telemetry:
    def __init__(self, remote_ip):
        self.remote_ip = remote_ip
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.socket.bind(("", STATE_PORT))
        except OSError:
            self.socket.close()
            raise
        self.socket.settimeout(0.1)
        self.stop = threading.Event()
        self.condition = threading.Condition()
        self.values = {}
        self.received = 0
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        while not self.stop.is_set():
            try:
                data, source = self.socket.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                return
            if source[0] != self.remote_ip:
                continue
            fields = dict(item.split(":", 1) for item in data.decode("ascii", "ignore").split(";") if ":" in item)
            with self.condition:
                self.values = fields
                self.received = time.monotonic()
                self.condition.notify_all()

    def value(self, field, should_stop, timeout=2, not_before=0):
        deadline = time.monotonic() + timeout
        with self.condition:
            while not should_stop():
                if field in self.values and self.received >= not_before and time.monotonic() - self.received < 2:
                    try:
                        return float(self.values[field])
                    except ValueError:
                        break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.condition.wait(min(0.2, remaining))
        raise RuntimeError(f"상태 패킷에서 {field} 값을 받지 못했습니다.")

    def close(self):
        self.stop.set()
        self.socket.close()
        self.thread.join(timeout=0.3)
