"""Local Tello block editor and SDK bridge. Python 3.9+, standard library only."""
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import logging
import math
from logging.handlers import RotatingFileHandler
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import secrets
import socket
import threading
import time
import webbrowser

from media import Camera, MEDIA_ROOT, Telemetry, check_dependencies
from mission import CAMERA, VISION, Halt, Mission, SPEC_PATH, sdk_command, validate_mission

WEB = Path(__file__).resolve().parent / "web"
DIAGNOSTICS = WEB.parent / "tello-diagnostics.log"
NOTICE_DIR = WEB.parent / "Notices"
NOTICE_FILES = (
    "Python-License.txt", "OpenCV-License.txt", "OpenCV-Third-Party.txt",
    "NumPy-License.txt", "FFmpeg-LGPL-2.1.txt",
)
DRONE = ("192.168.10.1", 8889)
MIN_BATTERY = 25
BATTERY_RECHECK_DELAY = 20
SDK_TIMEOUT = 4
SDK_FIRST_TIMEOUT = 1.25
CONNECTION_STATE_WAIT = 0.15
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/logo.png": ("logo.png", "image/png"),
    "/genielabs-logo.png": ("genielabs-logo.png", "image/png"),
}


STATE_FIELDS = {
    "height": "h", "tof": "tof", "time": "time", "baro": "baro",
    "temp_low": "templ", "temp_high": "temph", "pitch": "pitch", "roll": "roll", "yaw": "yaw",
    **{key: key for key in ("agx", "agy", "agz", "vgx", "vgy", "vgz")},
}
CAPTURE_FILE = re.compile(r"tello-[0-9]{8}-[0-9]{6}-[0-9]{6}\.(jpg|mp4|mjpeg)")


class TelloTimeout(RuntimeError):
    pass


class Diagnostics:
    def __init__(self, path):
        self.path = path
        self.writer = RotatingFileHandler(path, maxBytes=128 * 1024, backupCount=1,
                                          encoding="utf-8", delay=True)

    def record(self, event, **details):
        details = {"time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                   "event": event, **details}
        self.writer.handle(logging.LogRecord(
            "tello", logging.INFO, "", 0, json.dumps(details, ensure_ascii=False), (), None
        ))

    def download(self):
        with self.writer.lock:
            parts = []
            for path in (self.path.with_name(self.path.name + ".1"), self.path):
                try:
                    parts.append(path.read_bytes())
                except FileNotFoundError:
                    continue
        return b"".join(parts) or "아직 진단 기록이 없습니다. 연결 확인을 먼저 눌러 주세요.\n".encode()


class Tello:
    def __init__(self, record=None, context=""):
        self.record = record
        self.context = context
        self.sdk_ready = False
        self.flight_reply_uncertain = False
        self.tx = threading.Lock()
        self.motor_stop_sent = threading.Event()

    def diagnostic(self, event, **details):
        if self.record is not None:
            self.record(event, context=self.context, **details)

    def connect(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.connect(DRONE)
        except OSError as exc:
            self.sock.close()
            self.diagnostic("socket_error", target_ip=DRONE[0], target_port=DRONE[1],
                            error=str(exc))
            raise
        self.source_ip, self.source_port = self.sock.getsockname()
        self.diagnostic("socket_ready", source_ip=self.source_ip,
                        source_port=self.source_port,
                        target_ip=DRONE[0], target_port=DRONE[1])
        return self

    def close(self):
        self.sock.close()

    @staticmethod
    def route_ip():
        # Ask the OS which source it would use without sending a UDP packet.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(DRONE)
            return probe.getsockname()[0]

    def send(self, command, timeout=7, private=False):
        description = "wifi [설정값 숨김]" if private else command
        started = time.monotonic()
        deadline = started + timeout
        try:
            with self.tx:
                if self.motor_stop_sent.is_set():
                    raise Halt
                self.sock.settimeout(timeout)
                self.diagnostic("send", command=description, source_port=self.source_port)
                self.sock.send(command.encode("ascii"))
            while True:
                if self.motor_stop_sent.is_set():
                    raise Halt
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise socket.timeout
                self.sock.settimeout(remaining)
                reply = self.sock.recv(1024).decode("ascii", errors="replace").strip()
                # Tello uses one UDP port for both replies and carries no
                # request IDs. A delayed reply of the other type can still
                # be queued on this socket after a timed-out handshake.
                if ((command == "command" and reply.isdecimal())
                        or (command == "battery?" and reply.lower() == "ok")):
                    self.diagnostic("reply_ignored", command=description, reply=reply,
                                    source_port=self.source_port,
                                    elapsed_ms=round((time.monotonic() - started) * 1000))
                    continue
                break
        except socket.timeout as exc:
            if self.motor_stop_sent.is_set():
                raise Halt from exc
            if not private and command != "command" and not command.endswith("?"):
                self.flight_reply_uncertain = True
            self.diagnostic("timeout", command=description, elapsed_ms=round((time.monotonic() - started) * 1000))
            raise TelloTimeout(
                f"기체 응답 없음 ({description}). 이 요청의 노트북 IP는 {self.source_ip}입니다."
            ) from exc
        except OSError as exc:
            if self.motor_stop_sent.is_set():
                raise Halt from exc
            if not private and command != "command" and not command.endswith("?"):
                self.flight_reply_uncertain = True
            self.diagnostic("socket_error", command=description, error=str(exc))
            raise RuntimeError(f"Tello 통신 실패 ({description}). Wi-Fi와 로컬 네트워크 권한을 확인하세요.") from exc
        if self.motor_stop_sent.is_set():
            raise Halt
        self.diagnostic("reply", command=description, reply="[응답 수신]" if private else reply,
                        elapsed_ms=round((time.monotonic() - started) * 1000))
        return reply

    def cutoff(self):
        # Send immediately even if the worker is waiting for an earlier reply.
        # Those two replies cannot be safely associated with individual commands.
        with self.tx:
            self.sock.send(b"emergency")
            self.motor_stop_sent.set()
            self.diagnostic("send_unconfirmed", command="emergency", source_port=self.source_port)

    def expect(self, command, timeout=7):
        reply = self.send(command, timeout)
        if reply.lower() != "ok":
            raise RuntimeError(f"기체가 {command} 명령을 거부했습니다 ({reply or '빈 응답'}).")

    def enter_sdk(self, *, refresh=False):
        if self.sdk_ready and not refresh:
            return False
        self.sdk_ready = False
        retried = False
        timeout = min(SDK_FIRST_TIMEOUT, SDK_TIMEOUT) if refresh else SDK_TIMEOUT
        try:
            self.expect("command", timeout=timeout)
        except TelloTimeout:
            # This handshake is safe to resend, unlike a movement command.
            self.diagnostic("sdk_retry", source_port=self.source_port)
            self.expect("command", timeout=SDK_TIMEOUT)
            retried = True
        self.sdk_ready = True
        return retried

    def battery(self):
        self.enter_sdk()
        try:
            return self.read_battery()
        except (OSError, RuntimeError):
            self.sdk_ready = False
            raise

    def read_battery(self):
        raw = self.send("battery?", timeout=SDK_TIMEOUT)
        if not raw.isdecimal() or not 0 <= int(raw) <= 100:
            raise RuntimeError("배터리 값을 읽지 못했습니다.")
        return int(raw)


class Bridge:
    def __init__(self, transport=None, diagnostics=None):
        self.diagnostics = diagnostics
        self.transport = transport
        self.tello = None
        self.lock = threading.Lock()
        self.io = threading.Lock()
        self.stop_signal = threading.Event()
        self.status = "idle"
        self.battery = None
        self.index = -1
        self.active = []
        self.trace = []
        self.captures = []
        self.simulation = False
        self.camera = Camera(DRONE[0])
        self.motor_stop_requested = False
        self.mission = None
        self.log = []
        self.last_contact = 0
        self.may_be_airborne = False

    def record(self, message):
        with self.lock:
            self.log.append({"time": time.strftime("%H:%M:%S"), "message": message})

    @contextmanager
    def open_tello(self, context):
        # The I/O lock covers both session selection and every command exchange.
        if self.transport is not None:
            with self.transport() as tello:
                yield tello
            return
        if self.tello is not None and not self.may_be_airborne:
            if self.tello.source_ip != Tello.route_ip():
                self.tello.close()
                self.tello = None
        if self.tello is None:
            self.tello = Tello(self.diagnostics.record if self.diagnostics else None, context).connect()
        else:
            self.tello.context = context
            self.tello.diagnostic("socket_reused", source_ip=self.tello.source_ip,
                                  source_port=self.tello.source_port,
                                  target_ip=DRONE[0], target_port=DRONE[1])
        yield self.tello

    def state(self, mission):
        with self.lock:
            if mission and mission == self.mission and self.status == "running":
                self.last_contact = time.monotonic()
            return {
                "status": self.status, "battery": self.battery, "index": self.index,
                "mission": self.mission, "log": list(self.log), "active": self.active,
                "trace": list(self.trace), "simulation": self.simulation,
                "camera": self.camera.process is not None, "captures": list(self.captures),
                "can_emergency": self.may_be_airborne and not self.motor_stop_requested and not self.simulation,
            }

    def probe(self, recheck=False):
        if not self.io.acquire(blocking=False):
            raise ValueError("기체와 통신 중입니다. 잠시 뒤 다시 확인하세요.")
        try:
            with self.lock:
                self.battery = None
            with self.open_tello("connection_check") as tello:
                if not recheck:
                    first = self.connection_battery(tello)
                    with self.lock:
                        self.battery = first
                    return {"battery": first}
                first = tello.battery()
                if self.diagnostics:
                    self.diagnostics.record("battery_recheck_wait", context="connection_check",
                                            battery=first, delay_seconds=BATTERY_RECHECK_DELAY)
                time.sleep(BATTERY_RECHECK_DELAY)
                try:
                    second = tello.read_battery()
                except (OSError, RuntimeError) as exc:
                    if self.tello is tello:
                        tello.sdk_ready = False
                    if self.diagnostics:
                        self.diagnostics.record("battery_recheck_failed", context="connection_check",
                                                error=str(exc))
                    return {"first_battery": first, "battery": None, "recheck_error": str(exc)}
            with self.lock:
                self.battery = second
            return {"first_battery": first, "battery": second}
        finally:
            self.io.release()

    def connection_battery(self, tello):
        # State packets arrive independently of command acknowledgements.
        # Some networks block incoming telemetry, so keep battery? as a fallback.
        if self.transport is not None:
            return tello.battery()
        try:
            telemetry = Telemetry(DRONE[0])
        except OSError:
            tello.diagnostic("connection_battery_fallback", reason="state_port_unavailable")
            return tello.battery()
        try:
            started = time.monotonic()
            if tello.enter_sdk(refresh=True):
                # A battery reply is distinguishable from an extra command acknowledgement.
                fallback = "sdk_handshake_retried"
            else:
                try:
                    value = telemetry.value("bat", lambda: False, timeout=CONNECTION_STATE_WAIT,
                                            not_before=started)
                except RuntimeError:
                    value = None
                if value is not None and value.is_integer() and 0 <= value <= 100:
                    tello.diagnostic("connection_battery", via="sdk_state", battery=int(value),
                                     elapsed_ms=round((time.monotonic() - started) * 1000))
                    return int(value)
                fallback = "no_fresh_battery_state"
        finally:
            telemetry.close()
        tello.diagnostic("connection_battery_fallback", reason=fallback)
        return tello.battery()

    def start(self, blocks, mission, simulation=False):
        definitions, operations = validate_mission(blocks)
        if not simulation and operations & CAMERA:
            check_dependencies(bool(operations & VISION))
        if not self.io.acquire(blocking=False):
            raise ValueError("이미 기체와 통신 중입니다.")
        with self.lock:
            if self.may_be_airborne:
                self.io.release()
                raise ValueError("착륙 상태를 확인하지 못했습니다. 기체를 확인하세요.")
            self.status = "running"
            self.index = -1
            self.active = []
            self.trace = []
            self.mission = mission
            self.simulation = simulation
            self.log = []
            self.last_contact = time.monotonic()
            self.stop_signal.clear()
        thread = threading.Thread(target=self.run, args=(blocks, definitions, operations, simulation), daemon=False)
        thread.start()

    def change_wifi(self, ssid, password):
        if (not isinstance(ssid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", ssid)
                or not isinstance(password, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,63}", password)):
            raise ValueError("Wi-Fi 이름은 1~24자, 비밀번호는 8~63자의 영문·숫자·하이픈·밑줄을 사용하세요.")
        if not self.io.acquire(blocking=False):
            raise ValueError("기체와 통신 중입니다.")
        try:
            if self.may_be_airborne:
                raise ValueError("착륙을 확인한 뒤 Wi-Fi 설정을 변경하세요.")
            with self.open_tello("wifi_settings") as tello:
                tello.battery()
                response = tello.send(f"wifi {ssid} {password}", timeout=4, private=True)
                if not re.match(r"ok(?:\b|$)", response, re.I):
                    raise RuntimeError("기체가 Wi-Fi 설정을 거부했습니다.")
                tello.sdk_ready = False
                with self.lock:
                    self.battery = None
            return {"changed": True}
        finally:
            self.io.release()

    def emergency(self):
        with self.lock:
            if not self.may_be_airborne or self.simulation or self.tello is None or self.motor_stop_requested:
                raise ValueError("지금은 모터 강제 정지를 요청할 수 없습니다.")
            self.motor_stop_requested = True
            self.stop_signal.set()
        try:
            self.tello.cutoff()
        except OSError:
            with self.lock:
                self.motor_stop_requested = False
            raise
        self.record("모터 강제 정지 요청 · 기체를 직접 확인하세요.")

    def interrupted(self):
        with self.lock:
            expired = time.monotonic() - self.last_contact > 8
        return expired or self.stop_signal.is_set()

    def visit_block(self, path):
        with self.lock:
            self.active = list(path)
            self.index = path[0]

    def publish_capture(self, name):
        if name:
            with self.lock:
                self.captures.append(name)
                self.captures = self.captures[-24:]
            self.record(f"저장 · {name}")

    def run(self, blocks, definitions, operations, simulation):
        outcome = "complete"
        telemetry = None
        stream_requested = False
        tello = None
        last_response = ""
        simulated_speed = 30

        def perform(block, output):
            nonlocal last_response, simulated_speed, stream_requested
            op = block["op"]
            fields = block.get("fields", {})
            if op == "wait":
                self.record(f"대기 {block['value']}초")
                deadline = time.monotonic() + block["value"]
                while not self.interrupted() and time.monotonic() < deadline:
                    self.stop_signal.wait(min(0.15, max(0, deadline - time.monotonic())))
                return None
            if op == "log":
                self.record(f"값 · {output}")
                return None
            if op == "sensor":
                sensor = fields["sensor"]
                if sensor == "response":
                    value = last_response
                elif simulation:
                    value = {"battery": 80, "speed": simulated_speed, "height": 60,
                             "tof": 60, "baro": 0.6, "temp_low": 22, "temp_high": 28}.get(sensor, 0)
                elif sensor == "battery":
                    value = tello.read_battery()
                    with self.lock:
                        self.battery = value
                elif sensor in {"wifi", "speed"}:
                    response = tello.send(sensor + "?", timeout=4)
                    match = re.fullmatch(r"([+-]?[0-9]+(?:\.[0-9]+)?)(?:db|cm/s)?", response, re.I)
                    if not match:
                        raise RuntimeError(f"{sensor} 응답을 읽지 못했습니다 ({response}).")
                    value = float(match[1])
                else:
                    value = telemetry.value(STATE_FIELDS[sensor], self.interrupted)
                    if not math.isfinite(value):
                        raise RuntimeError(f"{sensor} 센서값이 유효하지 않습니다.")
                self.record(f"{fields['name']} = {value} · {sensor}")
                return value
            if op in CAMERA:
                if simulation:
                    self.record(f"카메라 모의 실행 · {op}")
                    return "" if op == "qr" else 0
                if op == "stream_on":
                    stream_requested = True
                    self.camera.start(tello)
                elif op == "stream_off":
                    if stream_requested:
                        tello.expect("streamoff")
                        stream_requested = False
                    self.publish_capture(self.camera.close())
                elif op == "photo":
                    self.publish_capture(self.camera.photo(self.interrupted))
                elif op == "record_start":
                    self.camera.start_recording(self.interrupted)
                    self.record("녹화 시작")
                elif op == "record_stop":
                    self.publish_capture(self.camera.end_recording())
                else:
                    value = self.camera.detect(op, fields, self.interrupted)
                    self.record(f"{fields['name']} = {value!r} · {op}")
                    return value
                return None

            command = sdk_command(block)
            self.record(f"→ {command}")
            if simulation:
                if op == "speed":
                    simulated_speed = block["value"]
                self.stop_signal.wait(0.25)
            else:
                # A lost acknowledgement does not mean that takeoff failed.
                if op == "flip" and tello.read_battery() < 50:
                    raise RuntimeError("플립에는 배터리 50% 이상이 필요합니다.")
                if self.interrupted():
                    raise Halt
                if op == "takeoff":
                    self.may_be_airborne = True
                timeout = 12 if op in {"takeoff", "land", "go", "curve"} else 7
                if op == "rc":
                    self.run_sticks(tello, command, fields["duration"])
                else:
                    tello.expect(command, timeout=timeout)
                if op == "land":
                    self.may_be_airborne = False
            last_response = "ok"
            with self.lock:
                self.trace.append(block)
            self.record("← ok")

        runner = Mission(definitions)
        try:
            if simulation:
                self.record("모의 실행 · 센서와 인식은 예제 값 사용")
                runner.execute(blocks, perform, self.visit_block, self.interrupted)
            else:
                if "sensor" in operations:
                    telemetry = Telemetry(DRONE[0])
                with self.open_tello("flight") as tello:
                    battery = tello.battery()
                    with self.lock:
                        self.battery = battery
                    self.record(f"배터리 {battery}%")
                    if battery < MIN_BATTERY:
                        raise RuntimeError(f"배터리가 {MIN_BATTERY}% 이상일 때 비행할 수 있습니다.")
                    runner.execute(blocks, perform, self.visit_block, self.interrupted)
        except Halt:
            outcome = "stopped"
        except (OSError, RuntimeError) as exc:
            outcome = "error"
            self.record(str(exc))
        except Exception as exc:
            outcome = "error"
            self.record(f"실행 중 내부 오류 · {type(exc).__name__}: {exc}")
        finally:
            if self.interrupted() and outcome == "complete":
                outcome = "stopped"
            if outcome == "stopped":
                self.record("실행 중단")
            if self.motor_stop_requested:
                outcome = "uncertain"
            elif self.may_be_airborne:
                if not self.recover_landing():
                    outcome = "uncertain"
                elif outcome == "complete":
                    outcome = "stopped"
            if telemetry is not None:
                telemetry.close()
            if stream_requested and not self.motor_stop_requested:
                try:
                    tello.expect("streamoff", timeout=4)
                except (OSError, RuntimeError, Halt) as exc:
                    self.record(str(exc))
            try:
                self.publish_capture(self.camera.close())
            except OSError as exc:
                self.record(f"카메라 파일 오류 · {exc}")
            self.finish(outcome)

    def run_sticks(self, tello, command, duration):
        deadline = time.monotonic() + duration
        try:
            while not self.interrupted() and time.monotonic() < deadline:
                tello.expect(command, timeout=0.45)
                self.stop_signal.wait(min(0.18, max(0, deadline - time.monotonic())))
        finally:
            if not self.motor_stop_requested:
                tello.expect("rc 0 0 0 0", timeout=0.45)

    def finish(self, outcome):
        with self.lock:
            self.status = outcome
            self.index = -1
            self.active = []
            self.io.release()

    def recover_landing(self):
        self.record("착륙 요청")
        try:
            with self.open_tello("landing_recovery") as tello:
                ambiguous = getattr(tello, "flight_reply_uncertain", False)
                tello.expect("land", timeout=12)
                if ambiguous:
                    self.record("착륙을 요청했습니다. 이전 명령의 응답과 구분할 수 없어 기체를 직접 확인하세요.")
                    return False
        except Halt:
            return False
        except (OSError, RuntimeError) as exc:
            self.record(f"착륙 응답 미확인 · {exc}")
            return False
        self.may_be_airborne = False
        self.record("착륙 명령 응답 · ok")
        return True

    def stop(self):
        self.stop_signal.set()
        if self.io.acquire(blocking=False):
            if self.may_be_airborne and not self.motor_stop_requested:
                with self.lock:
                    self.status = "stopping"
                threading.Thread(target=self.retry_landing, daemon=False).start()
            else:
                self.io.release()

    def retry_landing(self):
        self.finish("stopped" if self.recover_landing() else "uncertain")


class Handler(BaseHTTPRequestHandler):
    def reply(self, data, status=200, content_type="application/json; charset=utf-8",
              download=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def valid_host(self):
        if self.headers.get("Host") == self.server.host:
            return True
        self.reply({"error": "로컬 주소에서 접속하세요."}, 403)
        return False

    def do_GET(self):
        if not self.valid_host():
            return
        if self.path == "/api/session":
            self.reply({"token": self.server.token, "desktop": getattr(self.server, "desktop", False),
                        "notices": [name for name in NOTICE_FILES if (NOTICE_DIR / name).is_file()]})
        elif self.path.startswith("/notices/"):
            name = self.path.removeprefix("/notices/")
            path = NOTICE_DIR / name
            if name not in NOTICE_FILES or not path.is_file():
                self.reply({"error": "라이선스 파일을 찾을 수 없습니다."}, 404)
            else:
                self.reply(path.read_bytes(), content_type="text/plain; charset=utf-8")
        elif self.path == "/blocks.json":
            self.reply(SPEC_PATH.read_bytes())
        elif self.path.split("?")[0] == "/camera.jpg":
            frame = self.server.bridge.camera.latest()
            if frame is None:
                self.reply({"error": "아직 영상 프레임이 없습니다."}, 404)
            else:
                self.reply(frame, content_type="image/jpeg")
        elif self.path.startswith("/captures/"):
            name = self.path.removeprefix("/captures/")
            path = MEDIA_ROOT / name
            if not CAPTURE_FILE.fullmatch(name) or not path.is_file() or path.is_symlink():
                self.reply({"error": "촬영 파일을 찾을 수 없습니다."}, 404)
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
                self.send_header("Content-Length", str(path.stat().st_size))
                self.end_headers()
                with path.open("rb") as source:
                    while chunk := source.read(65536):
                        self.wfile.write(chunk)
        elif self.path == "/diagnostics.log":
            try:
                data = self.server.bridge.diagnostics.download()
            except OSError as exc:
                self.reply({"error": f"진단 기록을 읽지 못했습니다. {exc}"}, 500)
            else:
                self.reply(data, content_type="text/plain; charset=utf-8",
                           download="tello-diagnostics.log")
        elif self.path in ASSETS:
            name, content_type = ASSETS[self.path]
            self.reply((WEB / name).read_bytes(), content_type=content_type)
        else:
            self.reply({"error": "페이지를 찾을 수 없습니다."}, 404)

    def do_POST(self):
        if not self.valid_host():
            return
        if (self.headers.get("Origin") not in (None, f"http://{self.server.host}")
                or not secrets.compare_digest(self.headers.get("X-Tello-Token", ""), self.server.token)):
            self.reply({"error": "페이지를 새로고침한 뒤 다시 시도하세요."}, 403)
            return
        bridge = self.server.bridge
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 65536:
                raise ValueError("요청 크기가 올바르지 않습니다.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("요청 형식이 올바르지 않습니다.")
            if self.path == "/api/probe":
                recheck = data.get("recheck", False)
                if type(recheck) is not bool:
                    raise ValueError("상세 검사 설정을 확인하세요.")
                result = bridge.probe(recheck)
            elif self.path in {"/api/start", "/api/simulate"}:
                mission = data.get("mission")
                if not isinstance(mission, str) or not 8 <= len(mission) <= 64:
                    raise ValueError("실행 번호가 올바르지 않습니다.")
                bridge.start(data.get("blocks"), mission, simulation=self.path == "/api/simulate")
                result = bridge.state(mission)
            elif self.path == "/api/state":
                result = bridge.state(data.get("mission"))
            elif self.path == "/api/stop":
                bridge.stop()
                result = bridge.state(None)
            elif self.path == "/api/emergency":
                bridge.emergency()
                result = bridge.state(None)
            elif self.path == "/api/wifi":
                result = bridge.change_wifi(data.get("ssid"), data.get("password"))
            elif self.path == "/api/quit" and getattr(self.server, "desktop", False):
                if not bridge.io.acquire(blocking=False):
                    raise ValueError("작업이 끝난 뒤 Tello Blocks를 종료하세요.")
                if bridge.may_be_airborne:
                    bridge.io.release()
                    raise ValueError("착륙 상태를 확인한 뒤 종료하세요.")
                try:
                    self.reply({"closed": True})
                finally:
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            else:
                self.reply({"error": "요청을 찾을 수 없습니다."}, 404)
                return
        except (ValueError, OSError, RuntimeError) as exc:
            self.reply({"error": str(exc)}, 400)
            return
        self.reply(result)

    def log_message(self, *_):
        pass


def serve(port, open_browser=True, desktop=False, ready=None):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.host = f"127.0.0.1:{server.server_port}"
        server.token = secrets.token_hex(24)
        server.bridge = Bridge(diagnostics=Diagnostics(DIAGNOSTICS))
        server.desktop = desktop
        url = f"http://{server.host}"
        print(f"Tello Blocks · {url}", flush=True)
        if ready is not None:
            ready(server.server_port)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.bridge.stop()
            print("\n서버 종료", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    serve(args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    main()
