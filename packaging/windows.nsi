Unicode true
!include "MUI2.nsh"
!ifndef ROOTDIR
  !error "Pass /DROOTDIR with the absolute project directory"
!endif
!ifndef VERSION
  !define VERSION "1.0.0"
!endif
Name "NEXUS Coordinate Finder"
OutFile "${ROOTDIR}\dist\NEXUS-${VERSION}-windows-x64-setup.exe"
InstallDir "$LOCALAPPDATA\Programs\NEXUS"
RequestExecutionLevel user
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
Section "NEXUS"
  SetOutPath "$INSTDIR"
  File /r "${ROOTDIR}\dist\NEXUS\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\NEXUS"
  CreateShortcut "$SMPROGRAMS\NEXUS\NEXUS.lnk" "$INSTDIR\NEXUS.exe"
  CreateShortcut "$SMPROGRAMS\NEXUS\Uninstall.lnk" "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NEXUS" "DisplayName" "NEXUS Coordinate Finder"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NEXUS" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NEXUS" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
SectionEnd
Section "Uninstall"
  Delete "$SMPROGRAMS\NEXUS\NEXUS.lnk"
  Delete "$SMPROGRAMS\NEXUS\Uninstall.lnk"
  RMDir "$SMPROGRAMS\NEXUS"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\NEXUS"
SectionEnd
