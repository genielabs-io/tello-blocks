"""Start the installed Windows app without a terminal or a global Python."""
import ctypes
from ctypes import wintypes
import errno
import json
import os
from pathlib import Path
import sys
import time
import traceback
from urllib.request import ProxyHandler, build_opener

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ["LOCALAPPDATA"]) / "TelloBlocks" / "Data"
PORT_FILE = DATA_DIR / "server-port.txt"
PORTS = range(8765, 8775)
MUTEX = r"Local\TelloBlocks-v05"


def notify(text):
    ctypes.windll.user32.MessageBoxW(None, text, "Tello Blocks", 0x10)


def browser_open(port):
    os.startfile(f"http://127.0.0.1:{port}/")


def reopen_existing():
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        try:
            port = int(PORT_FILE.read_text(encoding="ascii"))
            if port in PORTS:
                with opener.open(f"http://127.0.0.1:{port}/api/session", timeout=0.3) as response:
                    if json.load(response).get("desktop") is True:
                        browser_open(port)
                        return
        except (OSError, ValueError):
            pass
        time.sleep(0.15)
    notify("Tello Blocks가 시작 중입니다. 잠시 후 시작 메뉴에서 다시 열어 주세요.")


def main():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.CreateMutexW(None, False, MUTEX)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    already_running = ctypes.get_last_error() == 183
    try:
        if already_running:
            reopen_existing()
            return
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with (DATA_DIR / "launcher.log").open("w", encoding="utf-8", buffering=1) as log:
            sys.stdout = sys.stderr = log
            try:
                start_server()
            except Exception:
                traceback.print_exc()
                raise
    finally:
        kernel.CloseHandle(handle)


def start_server():
    import media
    import server

    media.FFMPEG = str(APP_DIR.parent / "bin" / "ffmpeg.exe")
    media.MEDIA_ROOT = server.MEDIA_ROOT = DATA_DIR / "captures"
    server.DIAGNOSTICS = DATA_DIR / "tello-diagnostics.log"
    server.NOTICE_DIR = APP_DIR.parent / "Notices"

    def ready(port):
        PORT_FILE.write_text(str(port), encoding="ascii")
        try:
            browser_open(port)
        except OSError:
            notify(f"기본 브라우저를 열지 못했습니다. 브라우저에서 http://127.0.0.1:{port}/ 를 여세요.")

    for port in PORTS:
        try:
            server.serve(port, open_browser=False, desktop=True, ready=ready)
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) != 10048:
                raise
        else:
            PORT_FILE.unlink(missing_ok=True)
            return
    raise RuntimeError("사용할 수 있는 로컬 포트가 없습니다 (8765–8774).")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        notify(f"시작할 수 없습니다. {error}\n진단 위치: {DATA_DIR}")
