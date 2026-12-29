; installer/installer.nsh - M5. All real logic lives in install-steps.ps1 /
; uninstall-steps.ps1 / upgrade-process.ps1 (shipped as resources): makensis
; hard-crashes on some quoted constructs, so NSIS only launches the PowerShell
; helpers.
;
; IMPORTANT: run the install helper from customInstall, not preInit. preInit
; runs before NSIS has copied extraResources and before $INSTDIR is finalized,
; so the old hook silently did nothing. That left ProgramData without the
; user-writable logs/backups directories and the launcher exited before its
; splash window could be displayed.
;
; The exit code is the point. nsExec::Exec throws it away, so a first-run step
; that failed still produced a "successful" install and the pharmacy found out
; later, on a device that believed it was set up. ExecToLog plus Pop plus Abort
; makes a failed step a failed install. The helper also writes the step it
; entered to ProgramData\PharmaOS\logs\install-status.txt before running it, so
; a hang leaves the last step reached instead of an empty log.
;
; WHY THERE IS A customInit. installSection.nsh runs installApplicationFiles
; (the file extraction) BEFORE customInstall, so install-steps.ps1 and its
; stop-running-processes step come too late to replace a running
; pharmaos-api.exe. Run 49227630387 sat for ten minutes on exactly that: no
; step=start line in install-status.txt, the installer still alive when the job
; was cleaned up. customInit runs from .onInit, before a single file is written,
; and upgrade-process.ps1 stops the product there and starts it again after the
; install - on the success path and on every abort path.

!include LogicLib.nsh

; EXIT CODES. A pharmacy's upgrade script has to be able to tell a clean upgrade
; from a partial one, and NSIS's default abort code (2) says neither. SetErrorLevel
; before each Abort:
;   0  installed, and everything that was running before is running again
;   3  aborted before a single file was written: the running product would not stop
;      and was put back. Nothing changed.
;   4  files were written but the install steps failed; the product was put back.
;      Partial install, needs another run.
;   5  installed, but the product could not be restarted. Partial state, needs a
;      person.
; The reason is always in ProgramData\PharmaOS\logs\upgrade-status.txt and
; install-status.txt; the code only says which of the three shapes it is.


; Stop the running product before NSIS touches Program Files. Fails loudly: a
; component that will not stop is named with its pid by the script, what was
; already stopped is put back, and the install is aborted rather than left to
; hang on a locked file.
!macro pharmaosUpgradeStopInto Reg
  InitPluginsDir
  ; NOT ${__FILEDIR__}: electron-builder compiles its own copy of the NSIS script
  ; and ${__FILEDIR__} resolves to app-builder-lib\templates\nsis, which is what
  ; run 49248295942 failed on ("upgrade-process.ps1 -> no files found"). PROJECT_DIR
  ; is an absolute define electron-builder passes on the makensis command line
  ; (PROJECT_DIR=<repo>\apps\desktop), so the installer folder is two levels up.
  File "/oname=$PLUGINSDIR\upgrade-process.ps1" "${PROJECT_DIR}\..\..\installer\upgrade-process.ps1"
  DetailPrint "PharmaOS: stopping the running product before the files are replaced"
  nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$PLUGINSDIR\upgrade-process.ps1" -Phase stop'
  Pop ${Reg}
!macroend

; Put back what was running. Called on the success path, before every Abort this
; installer raises, and from the abort callbacks, because a failed upgrade that
; leaves the pharmacy's till down is worse than a failed upgrade. The script
; claims its own resume file, so running it twice starts the product once.
!macro pharmaosUpgradeResumeInto Reg
  nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$PLUGINSDIR\upgrade-process.ps1" -Phase resume'
  Pop ${Reg}
!macroend

!macro customInit
  SetShellVarContext all
  !insertmacro pharmaosUpgradeStopInto $R8
  ${If} $R8 != "0"
    DetailPrint "PharmaOS: a running component would not stop (code $R8)"
    StrCpy $R9 "$APPDATA\PharmaOS\logs"
    DetailPrint "PharmaOS: logs are in $R9"
    ; A modal dialog blocks forever under /S: nobody is there to click it. Silent
    ; mode reports through the log and the exit code only.
    ${IfNot} ${Silent}
      MessageBox MB_ICONSTOP|MB_OK "PharmaOS setup could not stop the copy that is already running (code $R8), so it cannot replace it.$\r$\n$\r$\nClose PharmaOS and run Setup again. If it fails the same way, send the files in the PharmaOS logs folder (under ProgramData) to your supplier: upgrade-status.txt names the process that would not stop."
    ${EndIf}
    SetErrorLevel 3
    Abort "upgrade-process.ps1 -Phase stop exited $R8"
  ${EndIf}
!macroend

!macro customInstall
  ; Per-machine install. NSIS 3.0.4.1 has no $PROGRAMDATA and no $COMMONAPPDATA:
  ; the supported way to reach the common application data folder is the shell
  ; context, which makes $APPDATA resolve to it. A path is only ever built at
  ; runtime, never baked into a message string, so the compiler never has to
  ; resolve a constant we might have got wrong.
  SetShellVarContext all
  DetailPrint "PharmaOS: running install steps"
  nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\resources\install-steps.ps1"'
  Pop $0
  ${If} $0 != "0"
    DetailPrint "PharmaOS: install steps failed with exit code $0"
    StrCpy $R9 "$APPDATA\PharmaOS\logs"
    DetailPrint "PharmaOS: logs are in $R9"
    ; The upgrade stopped the product before this ran; a failed install must not
    ; be the reason the till stays down.
    !insertmacro pharmaosUpgradeResumeInto $R8
    DetailPrint "PharmaOS: restart of the stopped product reported code $R8"
    ; A modal dialog blocks forever under /S: nobody is there to click it, and
    ; the install sits until the caller's timeout kills it. Silent mode reports
    ; through the log and the exit code only.
    ${IfNot} ${Silent}
      MessageBox MB_ICONSTOP|MB_OK "PharmaOS setup could not finish. An install step failed (code $0), so this installation is not usable yet.$\r$\n$\r$\nRun Setup again. If it fails the same way, send the files in the PharmaOS logs folder (under ProgramData) to your supplier: install-status.txt names the step that failed."
    ${EndIf}
    SetErrorLevel 4
    Abort "install-steps.ps1 exited $0"
  ${EndIf}

  ; Files are in place and the install steps ran: bring back what customInit
  ; stopped. A restart that fails is a failed install - the pharmacy is not
  ; running, and the operator has to be told rather than discover it at the till.
  !insertmacro pharmaosUpgradeResumeInto $R8
  ${If} $R8 != "0"
    DetailPrint "PharmaOS: the product was installed but did not restart (code $R8)"
    StrCpy $R9 "$APPDATA\PharmaOS\logs"
    DetailPrint "PharmaOS: logs are in $R9"
    ${IfNot} ${Silent}
      MessageBox MB_ICONSTOP|MB_OK "PharmaOS is installed, but the copy that was running before setup could not be started again (code $R8). Start PharmaOS from the desktop shortcut, and if it does not open send the files in the PharmaOS logs folder (under ProgramData) to your supplier: upgrade-status.txt says what did not come back."
    ${EndIf}
    SetErrorLevel 5
    Abort "upgrade-process.ps1 -Phase resume exited $R8"
  ${EndIf}
!macroend

!macro customUnInstall
  SetShellVarContext all
  DetailPrint "PharmaOS: running uninstall steps"
  nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\resources\uninstall-steps.ps1"'
  Pop $0
  ${If} $0 != "0"
    ; Uninstall is deliberately not blocked on a cleanup failure: a machine that
    ; cannot remove a scheduled task must still be able to remove the product.
    ; The failure is reported here and recorded in the uninstall status file.
    DetailPrint "PharmaOS: uninstall steps reported a failure (code $0)"
    StrCpy $R9 "$APPDATA\PharmaOS\logs"
    DetailPrint "PharmaOS: logs are in $R9"
    ; Same reason as install: a dialog would hang a silent uninstall.
    ${IfNot} ${Silent}
      MessageBox MB_ICONEXCLAMATION|MB_OK "PharmaOS was removed, but a cleanup step reported a problem (code $0). Check uninstall-status.txt in the PharmaOS logs folder (under ProgramData) before reinstalling."
    ${EndIf}
  ${EndIf}
!macroend

; No abort callbacks here. MUI defines .onUserAbort itself (MUI_FUNCTION_ABORTWARNING
; via MUI_INSERT/addLangs) and makensis refuses a second definition - run
; 49241723993 died with "Function named ".onUserAbort" already exists" and built
; nothing. The abort and cancel paths are covered without a callback: the stop
; phase starts a detached watchdog (upgrade-process.ps1 -Phase watch) that restarts
; the product when the installer process exits if the resume has not already run.
