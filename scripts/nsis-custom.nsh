; 自定义安装宏：无论静默/交互安装都创建桌面快捷方式。
; $DESKTOP 跟随安装上下文与系统桌面重定向（如 D:\Users\...\Desktop），勿写死路径。
!macro customInstall
  ; 安装追踪日志：证明宏确实被执行（实测排障用，写入用户 TEMP，无副作用）。
  Push $9
  FileOpen $9 "$TEMP\jiyu-volunteer-install.log" w
  ${If} $9 != ""
    FileWrite $9 "customInstall executed: INSTDIR=$INSTDIR DESKTOP=$DESKTOP$\r$\n"
    FileClose $9
  ${EndIf}
  Pop $9
  CreateShortCut "$DESKTOP\${SHORTCUT_NAME}.lnk" "$INSTDIR\${APP_EXECUTABLE_FILENAME}" "" "$INSTDIR\${APP_EXECUTABLE_FILENAME}" 0 "" "" "${APP_DESCRIPTION}"
  ClearErrors
  WinShell::SetLnkAUMI "$DESKTOP\${SHORTCUT_NAME}.lnk" "${APP_ID}"
  System::Call 'Shell32::SHChangeNotify(i 0x8000000, i 0, i 0, i 0)'
!macroend

!macro customUnInstall
  Delete "$DESKTOP\${SHORTCUT_NAME}.lnk"
  System::Call 'Shell32::SHChangeNotify(i 0x8000000, i 0, i 0, i 0)'
!macroend
