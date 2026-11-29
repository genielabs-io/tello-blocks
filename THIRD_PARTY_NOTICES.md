# 외부 소프트웨어 라이선스 고지

## Tello SDK 출처

Tello Blocks는 Ryze Tello와 호환되는 독립 개발 교육용 앱입니다. 기체 통신 코드는 Ryze Tech가 공개한 Tello SDK 1.3의 UDP 명령 규격을 참고해 구현했습니다. Tello는 Ryze Tech의 상표입니다. [Ryze Tello SDK 1.3 문서][tello-sdk]

## Windows x64 설치 파일 v0.5.4

| 구성 요소 | 라이선스 | 설치 폴더 내 고지 파일 |
| --- | --- | --- |
| [CPython 3.13.17][python] | Python Software Foundation License Version 2 및 함께 제공되는 고지 | `Notices/Python-License.txt` |
| [OpenCV-Python Headless 5.1.0.95][opencv] | Python 패키지 MIT, OpenCV 본체 Apache 2.0 및 함께 제공되는 외부 구성 요소 고지 | `Notices/OpenCV-License.txt`, `Notices/OpenCV-Third-Party.txt` |
| [NumPy 2.5.5][numpy] | BSD 3-Clause 및 함께 제공되는 외부 구성 요소 고지 | `Notices/NumPy-License.txt` |
| [FFmpeg 8.1.3][ffmpeg] | GNU LGPL 2.1 이상 | `Notices/FFmpeg-LGPL-2.1.txt` |

FFmpeg는 `bin/ffmpeg.exe`로 실행됩니다. 배포한 바이너리에 대응하는 소스 아카이브(`Notices/ffmpeg-8.1.3.tar.xz`)와 빌드 스크립트(`Notices/build_ffmpeg.sh`)를 설치 파일에 함께 포함합니다. [FFmpeg 8.1.3 소스][ffmpeg-source]

Windows 설치 프로그램은 NSIS로 제작했으며 LZMA 압축 모듈을 사용합니다. NSIS의 기본 라이선스는 zlib/libpng, LZMA 모듈의 라이선스는 Common Public License 1.0입니다. [NSIS 라이선스 안내][nsis]

## README의 AI 로고

Claude Code, Codex, Cursor, OpenCode를 표시하는 아이콘은 [Lobe Icons][lobe-icons]의 MIT 라이선스 배포본을 사용합니다. 각 로고는 해당 서비스의 상표입니다. [Lobe Icons 라이선스 전문](docs/agent-icons/LICENSE.txt)

[tello-sdk]: https://dl-cdn.ryzerobotics.com/downloads/tello/20180910/Tello%20SDK%20Documentation%20EN_1.3.pdf
[python]: https://www.python.org/downloads/release/python-31317/
[opencv]: https://pypi.org/project/opencv-python-headless/5.1.0.95/#licensing
[numpy]: https://pypi.org/project/numpy/2.5.5/
[ffmpeg]: https://ffmpeg.org/legal.html
[ffmpeg-source]: https://ffmpeg.org/releases/ffmpeg-8.1.3.tar.xz
[nsis]: https://nsis.sourceforge.io/License
[lobe-icons]: https://github.com/lobehub/lobe-icons
