Unicode true
ManifestDPIAware true
RequestExecutionLevel user
Name "Tello Blocks 0.5.4"
InstallDir "$LOCALAPPDATA\Programs\TelloBlocks"
SetCompressor /SOLID lzma
ShowInstDetails nevershow
ShowUninstDetails nevershow
VIProductVersion "0.5.4.0"

!include "MUI2.nsh"
!include "WinVer.nsh"
!include "x64.nsh"

!ifndef PACKAGE
  !error "Define PACKAGE as the root of the staged Windows files."
!endif
!ifndef OUTPUT
  !error "Define OUTPUT as the path to the setup executable."
!endif
OutFile "${OUTPUT}"

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION StartTello
!define MUI_FINISHPAGE_RUN_TEXT "Tello Blocks 열기"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Korean"
VIAddVersionKey /LANG=${LANG_KOREAN} "ProductName" "Tello Blocks"
VIAddVersionKey /LANG=${LANG_KOREAN} "FileDescription" "Tello Blocks 오프라인 설치"
VIAddVersionKey /LANG=${LANG_KOREAN} "FileVersion" "0.5.4"
VIAddVersionKey /LANG=${LANG_KOREAN} "LegalCopyright" "Tello Blocks"

!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\TelloBlocks"

!macro CheckRunning
  System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\TelloBlocks-v05") p .r0'
  StrCmp $0 0 +4
  System::Call 'kernel32::CloseHandle(p r0)'
  MessageBox MB_OK|MB_ICONINFORMATION "브라우저에서 Tello Blocks의 앱 종료 버튼을 누른 뒤 다시 시도하세요."
  Abort
!macroend

Function .onInit
  ${IfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "Windows 10 이상이 필요합니다."
    Abort
  ${EndIf}
  ${IfNot} ${IsNativeAMD64}
    MessageBox MB_OK|MB_ICONSTOP "이 설치 파일은 Windows x64 전용입니다."
    Abort
  ${EndIf}
  !insertmacro CheckRunning
FunctionEnd

Function un.onInit
  !insertmacro CheckRunning
FunctionEnd

Function StartTello
  SetOutPath "$INSTDIR\app"
  Exec '"$INSTDIR\runtime\pythonw.exe" "$INSTDIR\app\launch_windows.py"'
FunctionEnd

Section "Tello Blocks"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "${PACKAGE}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  SetOutPath "$INSTDIR\app"
  CreateDirectory "$SMPROGRAMS\Tello Blocks"
  CreateShortcut "$SMPROGRAMS\Tello Blocks\Tello Blocks.lnk" "$INSTDIR\runtime\pythonw.exe" '"$INSTDIR\app\launch_windows.py"'
  CreateShortcut "$SMPROGRAMS\Tello Blocks\제거.lnk" "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "Tello Blocks"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "0.5.4"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$SMPROGRAMS\Tello Blocks\Tello Blocks.lnk"
  Delete "$SMPROGRAMS\Tello Blocks\제거.lnk"
  RMDir "$SMPROGRAMS\Tello Blocks"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\lib"
  RMDir /r "$INSTDIR\bin"
  RMDir /r "$INSTDIR\Notices"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
SectionEnd
