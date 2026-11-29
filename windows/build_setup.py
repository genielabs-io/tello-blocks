"""Stage the offline Windows payload and compile setup with makensis."""
import argparse
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tempfile
from zipfile import ZipFile

SOURCES = Path(__file__).resolve().parent
APP = SOURCES.parent
WHEELS = {
    "numpy-2.5.5-cp313-cp313-win_amd64.whl":
        "e0608d1585557b68dcb6a70a41654f7536567960afad79d91752d2863b242b68",
    "opencv_python_headless-5.1.0.95-cp37-abi3-win_amd64.whl":
        "2fd11ce2e88feb28869ad5762a31546ce0062e7c55c130c425ccd3918a19e4fa",
}
PYTHON_DIGEST = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
FFMPEG_SOURCE_DIGEST = "7138d28c96d9d3e3af4ee3d8cad72741f8ffb40da90c1112235dea3ecd3178a3"


def verify(path, expected):
    if sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"Unexpected SHA-256 for {path}")


def stage(args, root):
    for folder in ("app", "runtime", "lib", "bin", "Notices"):
        (root / folder).mkdir()
    verify(args.python_zip, PYTHON_DIGEST)
    verify(args.ffmpeg_source, FFMPEG_SOURCE_DIGEST)
    with ZipFile(args.python_zip) as runtime:
        runtime.extractall(root / "runtime")
    # pythonw.exe uses only this bundled standard library, app and wheels.
    (root / "runtime" / "python313._pth").write_text(
        "python313.zip\n.\n../app\n../lib\n", encoding="ascii"
    )
    for name, digest in WHEELS.items():
        wheel_path = args.wheels / name
        verify(wheel_path, digest)
        with ZipFile(wheel_path) as wheel:
            # Recognition works on still frames; the optional videoio FFmpeg
            # plugin is unused. Video I/O uses the bundled standalone FFmpeg.
            entries = [entry for entry in wheel.namelist()
                       if not entry.startswith("cv2/opencv_videoio_ffmpeg")]
            wheel.extractall(root / "lib", entries)

    for name in ("server.py", "mission.py", "media.py", "blocks.json", "README.md", "THIRD_PARTY_NOTICES.md"):
        shutil.copy2(APP / name, root / "app")
    shutil.copytree(APP / "web", root / "app" / "web", ignore=shutil.ignore_patterns(".DS_Store"))
    shutil.copytree(APP / "docs", root / "app" / "docs", ignore=shutil.ignore_patterns(".DS_Store"))
    (root / "app" / "windows").mkdir()
    shutil.copy2(SOURCES / "WINDOWS.txt", root / "app" / "windows")
    shutil.copy2(SOURCES / "launch_windows.py", root / "app")
    shutil.copy2(args.ffmpeg_exe, root / "bin" / "ffmpeg.exe")
    shutil.copy2(args.ffmpeg_source, root / "Notices" / "ffmpeg-8.1.3.tar.xz")
    shutil.copy2(args.ffmpeg_license, root / "Notices" / "FFmpeg-LGPL-2.1.txt")
    shutil.copy2(SOURCES / "build_ffmpeg.sh", root / "Notices")
    shutil.copy2(SOURCES / "WINDOWS.txt", root / "Notices")
    shutil.copy2(root / "runtime" / "LICENSE.txt", root / "Notices" / "Python-License.txt")
    shutil.copy2(root / "lib" / "cv2" / "LICENSE.txt", root / "Notices" / "OpenCV-License.txt")
    shutil.copy2(root / "lib" / "cv2" / "LICENSE-3RD-PARTY.txt", root / "Notices" / "OpenCV-Third-Party.txt")
    numpy_license = next((root / "lib").glob("numpy-*.dist-info/licenses/LICENSE.txt"))
    shutil.copy2(numpy_license, root / "Notices" / "NumPy-License.txt")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("python-zip", "wheels", "ffmpeg-exe", "ffmpeg-source", "ffmpeg-license", "output"):
        parser.add_argument("--" + option, type=Path, required=True)
    parser.add_argument("--makensis", default="makensis")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="tello-setup-") as temporary:
        payload = Path(temporary)
        stage(args, payload)
        subprocess.run([args.makensis, "-V2", f"-DPACKAGE={payload}",
                        f"-DOUTPUT={args.output.resolve()}", str(SOURCES / "setup.nsi")], check=True)


if __name__ == "__main__":
    main()
