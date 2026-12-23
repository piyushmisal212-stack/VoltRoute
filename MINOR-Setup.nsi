Unicode true
!include "MUI2.nsh"
!include "x64.nsh"

!define APP_REG "Software\Microsoft\Windows\CurrentVersion\Uninstall\MINOR-EV"
Name "MINOR 2.0"
OutFile "dist\MINOR-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\MINOR"
InstallDirRegKey HKCU "${APP_REG}" "InstallLocation"
RequestExecutionLevel user
SetCompressor zlib
VIProductVersion "2.0.0.0"
VIAddVersionKey "ProductName" "MINOR"
VIAddVersionKey "FileDescription" "MINOR 2.0 Windows Setup"
VIAddVersionKey "CompanyName" "MINOR Project"
VIAddVersionKey "FileVersion" "2.0.0"

!define MUI_ICON "assets\minor.ico"
!define MUI_UNICON "assets\minor.ico"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\MINOR.exe"
!define MUI_FINISHPAGE_RUN_NOTCHECKED
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  SetShellVarContext current
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "MINOR requires 64-bit Windows." /SD IDOK
    SetErrorLevel 1
    Quit
  ${EndIf}
FunctionEnd

Section "MINOR application and Start Menu shortcuts" SEC_APP
  SectionIn RO
  SetShellVarContext current
  ReadRegStr $0 HKCU "${APP_REG}" "InstallLocation"
  ${If} $0 != ""
  ${AndIf} $0 != $INSTDIR
    MessageBox MB_ICONSTOP "Uninstall the existing MINOR installation before selecting a different folder." /SD IDOK
    SetErrorLevel 1
    Quit
  ${EndIf}
  ${If} $0 == ""
    IfFileExists "$INSTDIR\*.*" 0 fresh
    MessageBox MB_ICONSTOP "Select an empty folder for MINOR." /SD IDOK
    SetErrorLevel 1
    Quit
  ${EndIf}
  fresh:
  SetOutPath "$INSTDIR"
  File /r "dist\MINOR\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\MINOR"
  CreateShortcut "$SMPROGRAMS\MINOR\MINOR.lnk" "$INSTDIR\MINOR.exe"
  CreateShortcut "$SMPROGRAMS\MINOR\Uninstall MINOR.lnk" "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "${APP_REG}" "DisplayName" "MINOR"
  WriteRegStr HKCU "${APP_REG}" "DisplayVersion" "2.0.0"
  WriteRegStr HKCU "${APP_REG}" "Publisher" "MINOR Project"
  WriteRegStr HKCU "${APP_REG}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${APP_REG}" "DisplayIcon" "$INSTDIR\MINOR.exe"
  WriteRegStr HKCU "${APP_REG}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${APP_REG}" "NoModify" 1
  WriteRegDWORD HKCU "${APP_REG}" "NoRepair" 1
SectionEnd

Section /o "Desktop shortcut" SEC_DESKTOP
  CreateShortcut "$DESKTOP\MINOR.lnk" "$INSTDIR\MINOR.exe"
  WriteRegDWORD HKCU "${APP_REG}" "DesktopShortcut" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  ReadRegStr $0 HKCU "${APP_REG}" "InstallLocation"
  ${If} $0 != $INSTDIR
    MessageBox MB_ICONSTOP "The folder does not match the registered MINOR installation." /SD IDOK
    SetErrorLevel 1
    Quit
  ${EndIf}
  ReadRegDWORD $1 HKCU "${APP_REG}" "DesktopShortcut"
  ${If} $1 == 1
    Delete "$DESKTOP\MINOR.lnk"
  ${EndIf}
  Delete "$SMPROGRAMS\MINOR\MINOR.lnk"
  Delete "$SMPROGRAMS\MINOR\Uninstall MINOR.lnk"
  RMDir "$SMPROGRAMS\MINOR"
  !include "build\installer-tools\uninstall-payload.nsh"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${APP_REG}"
SectionEnd

