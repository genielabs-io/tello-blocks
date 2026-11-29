# Tello Blocks 에이전트 설치 안내

사용자가 이 컴퓨터에 Tello Blocks를 설치해 달라고 요청했을 때 아래 절차를 실행합니다. macOS와 Windows 11 모두 소스 ZIP으로 실행할 수 있습니다.

## 1. 설치 대상 확인

1. 터미널이 설치할 컴퓨터에서 동작하는지 확인합니다. macOS는 `sw_vers`, Windows는 `Get-CimInstance Win32_OperatingSystem`으로 운영체제를 확인합니다.
2. 다운로드와 Python 설치는 인터넷에 연결되어 있을 때 진행합니다. 이미 Tello에 연결되어 기체가 비행 중이라면 작업이 끝난 뒤 진행합니다.
3. 사용자가 공식 소스 ZIP을 제공했으면 그 버전을 사용합니다. 버전을 지정했으면 [Git 태그 목록][tags]에서 해당 버전의 소스 ZIP을 받고, 그 외에는 [Tello Blocks 기본 브랜치의 소스 ZIP][source]을 받습니다.

## 2. Python 설치 또는 확인

### macOS

1. `python3 --version`으로 Python 3.9 이상인지 확인합니다.
2. Python이 없거나 버전이 낮고 Homebrew가 설치되어 있다면 `brew install python@3.13`을 실행합니다. 설치 후 `"$(brew --prefix python@3.13)/bin/python3.13" --version`으로 확인합니다.
3. Homebrew가 없다면 [Python 공식 macOS 다운로드][python-mac]에서 Python 설치 패키지를 엽니다. 운영체제 확인 창이나 관리자 인증이 필요하면 사용자가 직접 처리하도록 안내합니다.
4. 터미널을 새로 열거나 확인된 Python 실행 파일의 경로를 사용해 Python 3.9 이상이 실행되는지 확인합니다.

### Windows 11

1. PowerShell에서 `py -3 --version`, 이어서 필요하면 `python --version`으로 Python 3.9 이상인지 확인합니다. Microsoft Store 연결 화면만 열리는 별칭은 설치된 Python으로 판단하지 않습니다.
2. Python이 없거나 버전이 낮고 WinGet을 사용할 수 있다면 다음 명령으로 현재 사용자에 설치합니다.

   ```powershell
   winget install --id Python.Python.3.13 --exact --source winget --scope user
   ```

3. WinGet으로 설치할 수 없다면 [Python 공식 Windows 다운로드][python-win]의 안내로 설치합니다. Python Install Manager를 사용했다면 `py install 3.13`으로 런타임을 설치합니다. 운영체제나 학교에서 설치 확인을 요구하면 사용자에게 해당 화면을 전달합니다.
4. 새 PowerShell 창에서 `py -3 --version`, `py -3.13 --version` 또는 `python --version`을 실행해 3.9 이상인 인터프리터를 확인합니다.

## 3. 소스 ZIP으로 실행

1. 압축을 풀고 `server.py`, `blocks.json`, `web/index.html`이 함께 있는 폴더를 찾습니다. macOS에서는 `~/Applications/Tello Blocks/`, Windows에서는 사용자 폴더 아래의 `Tello Blocks` 폴더에 설치할 수 있습니다. 기존 설치가 있다면 새 하위 폴더를 사용합니다.
2. 해당 폴더에서 macOS는 `python3 server.py`, Windows는 `py -3 server.py`를 실행합니다. Python 버전 확인에 다른 실행 파일이나 `py -3.13`을 사용했다면 같은 명령으로 `server.py`를 실행합니다.
3. 기본 브라우저에 `http://127.0.0.1:8765/`가 열립니다. 포트가 사용 중이면 실행한 프로그램을 확인하고 `--port 8766`처럼 비어 있는 포트를 지정합니다. 앱을 실행하는 동안 터미널을 열어 둡니다.

영상·촬영·인식 기능이 필요한 경우에만 [카메라·인식 준비](../README.md#카메라인식-준비)에 따라 FFmpeg와 OpenCV를 준비합니다.

## 4. 설치 확인

1. 브라우저에서 블록 목록과 비행 프로그램 영역이 보이는지 확인합니다. 기존 프로젝트가 있다면 별도 브라우저 프로필에서 테스트하거나 먼저 **내보내기**로 백업합니다.
2. **사각형 예제 → 모의 실행**을 눌러 사각형 경로와 완료 상태를 확인합니다. 설치 확인은 모의 실행으로 끝냅니다. 브라우저를 조작할 수 없으면 앱 페이지가 응답하는 데까지 확인하고 모의 실행은 보류했다고 알립니다.
3. 앱 버전, Python 버전, 설치 경로, 브라우저 주소와 확인 결과를 사용자에게 알려줍니다. 준비가 끝난 앱은 오프라인에서 실행할 수 있습니다.

[source]: https://github.com/genielabs-io/tello-blocks/archive/refs/heads/main.zip
[tags]: https://github.com/genielabs-io/tello-blocks/tags
[python-mac]: https://www.python.org/downloads/macos/
[python-win]: https://www.python.org/downloads/windows/
