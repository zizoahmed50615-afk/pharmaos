/**
 * Electron main process - the DEVICE ORCHESTRATOR (installer M4).
 *
 * Boot order: single-instance lock -> port preflight -> PostgreSQL
 * (device-init on first run) -> frozen API (/api/v1/health) -> migrate
 * (idempotent) -> bundled-Node web -> first-run wizard when
 * installation_state is incomplete -> main window. Shutdown reverses the
 * tree; the detached watchdog cleans up after a crash (decision 14).
 *
 * Security per CLAUDE.md: contextIsolation on, nodeIntegration off, external
 * navigation blocked. The setup wizard runs from a LOCAL file with a typed
 * IPC bridge (no remote content).
 */

import { app, BrowserWindow, ipcMain, dialog, shell } from 'electron';
import { pathToFileURL } from 'node:url';
import fs from 'node:fs';
import path from 'node:path';

import { log, initLogger, launcherLogWritable } from './runtime/logger';
import {
  listAvailableBackups,
  Orchestrator,
  BootStage,
  RecoveryInfo,
} from './runtime/orchestrator';
import { childEnv, devicePaths, DevicePaths } from './runtime/paths';
import { runCapture } from './runtime/procs';

const p: DevicePaths = devicePaths();
let orchestrator: Orchestrator | null = null;
let splashWindow: BrowserWindow | null = null;
let setupWindow: BrowserWindow | null = null;
let recoveryWindow: BrowserWindow | null = null;
let shuttingDown = false;
// True while the first-run wizard is on screen AND during the wizard -> main
// window handover (a moment with zero windows). While true, window-all-closed
// must NOT quit the app, or the main window never opens and the device looks
// stuck on "loading" (setup closes its last window before the main one exists).
let isSettingUp = false;

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on('second-instance', () => {
    const win = BrowserWindow.getAllWindows().find((w) => w !== splashWindow);
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });

  void app.whenReady().then(boot);
}

function createSplashWindow(): BrowserWindow {
  const win = new BrowserWindow({
    width: 480,
    height: 320,
    frame: false,
    transparent: true,
    alwaysOnTop: true,
    resizable: false,
    center: true,
    show: false,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      preload: path.join(__dirname, 'splash-preload.js'),
    },
  });

  win.once('ready-to-show', () => {
    win.show();
  });

  void win.loadFile(path.join(p.desktopResources, 'splash.html'));
  return win;
}

async function boot(): Promise<void> {
  initLogger(p.logsDir);
  log(`launcher ${app.isPackaged ? 'packaged' : 'dev'} starting; data dir ${p.dataDir}`);

  // 1. Immediately display the splash window within < 200ms
  splashWindow = createSplashWindow();

  orchestrator = new Orchestrator({
    ...p,
    watchdogScript: path.join(p.desktopResources, 'watchdog.ps1'),
  });

  const updateProgress = (stage: string, message: string) => {
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.webContents.send('splash:status', { stage, message });
    }
  };

  const result = await orchestrator.boot(updateProgress);

  if (!result.ok) {
    isSettingUp = true; // Hold the process while the startup/recovery controls are available.
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.close();
      splashWindow = null;
    }
    if (result.stage === 'recovery' && result.recovery) {
      log(`boot entered recovery mode (${result.recovery.reason})`);
      isSettingUp = true;
      const recoveryOutcome = await runRecoveryWindow(result.recovery);
      if (recoveryOutcome === 'relaunched') {
        await boot();
        return;
      }
      isSettingUp = false;
      app.quit();
      return;
    }
    log(`boot failed at ${result.stage}: ${result.error}`);
    await offerStartupDiagnostics(result.stage, result.error ?? 'تعذر تشغيل النظام');
    app.quit();
    return;
  }

  if (result.setup && !result.setup.setup_complete) {
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.close();
      splashWindow = null;
    }
    log(`first run incomplete (step ${result.setup.last_completed_step}) - opening the wizard`);
    isSettingUp = true;
    const wizardOutcome = await runSetupWizard();
    if (wizardOutcome === 'recovery') {
      await orchestrator.shutdown();
      const recoveryOutcome = await runRecoveryWindow({
        reason: 'manual_restore',
        missingKeys: [],
        backups: listAvailableBackups(p.backupsDir),
        detail: 'Manual restore initiated from first-run setup wizard.',
      });
      if (recoveryOutcome === 'relaunched') {
        await boot();
        return;
      }
      isSettingUp = false;
      app.quit();
      return;
    }
  }

  createMainWindow();
  isSettingUp = false;

  // Task reconciliation is maintenance work and must not hold the UI hostage
  // after the services already reported that they are ready. schtasks can also
  // block while the Task Scheduler service is unavailable. Neither case should
  // leave the user staring at the splash screen - but a task that is still
  // missing after this is logged by name, because that is the only trace of a
  // device whose e-receipts will never be submitted.
  void reconcileScheduledTasks().catch((error) => {
    log(
      `scheduled task reconciliation failed (non-fatal): ${error instanceof Error ? error.message : String(error)}`,
    );
  });
}

/**
 * The main window is FRAMED, deliberately: the OS draws the caption buttons and provides the drag
 * region, and the app draws neither. `-webkit-app-region` appears nowhere in apps/web, and there is
 * no window-control component. If `frame: false` is ever set here to modernise the shell, two
 * things must be built in the same change or the window cannot be moved or closed except from the
 * taskbar: a drag region on the top bar, and minimise/maximise/close controls. This comment exists
 * because nothing else in the code would say so.
 */
function createMainWindow(): void {
  // FRAMELESS IS OPT-IN AND INERT UNTIL PROVEN. PHARMAOS_FRAMELESS=1 asks for the custom-chrome
  // window; anything else - unset, or PHARMAOS_FRAMED=1 - gives exactly today's framed window.
  // The default is framed on purpose: a frameless window that has never been dragged, minimised
  // and closed on a real window manager is a window that can leave a pharmacist unable to move or
  // close the app, and no amount of unit testing substitutes for those observations.
  const frameless = process.env.PHARMAOS_FRAMELESS === '1' && process.env.PHARMAOS_FRAMED !== '1';
  const window = new BrowserWindow({
    width: 1280,
    height: 800,
    minWidth: 1024,
    minHeight: 700,
    ...(frameless ? { frame: false } : {}),
    show: false,
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      preload: path.join(__dirname, 'preload.js'),
    },
  });

  const uiUrl = process.env.PHARMAOS_UI_URL ?? 'http://127.0.0.1:3000';
  // The device UI is local-only; block any external navigation.
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  const uiOrigin = new URL(uiUrl).origin;
  window.webContents.on('will-navigate', (event, url) => {
    if (new URL(url).origin !== uiOrigin) event.preventDefault();
  });
  registerOwnerDiagnostics(window, uiOrigin);

  // Caption-button IPC, for the frameless path only. Each handler acts on the window that sent
  // the message (BrowserWindow.fromWebContents) rather than on a captured reference, so a second
  // window can never be minimised or closed by the first one's buttons.
  if (frameless) {
    ipcMain.handle('window:minimise', (event) => {
      BrowserWindow.fromWebContents(event.sender)?.minimize();
    });
    ipcMain.handle('window:maximise-toggle', (event) => {
      const target = BrowserWindow.fromWebContents(event.sender);
      if (!target) return false;
      if (target.isMaximized()) target.unmaximize();
      else target.maximize();
      return target.isMaximized();
    });
    ipcMain.handle('window:close', (event) => {
      BrowserWindow.fromWebContents(event.sender)?.close();
    });
  }

  window.once('ready-to-show', () => {
    window.show();
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.close();
      splashWindow = null;
    }
  });

  void window.loadURL(uiUrl).catch(async (error) => {
    const message = error instanceof Error ? error.message : String(error);
    log(`main window failed to load ${uiUrl}: ${message}`);
    if (splashWindow && !splashWindow.isDestroyed()) {
      splashWindow.close();
      splashWindow = null;
    }
    isSettingUp = true; // Keep the launcher alive while the native failure dialog is open.
    if (!window.isDestroyed()) window.close();
    await offerStartupDiagnostics('web', message);
    isSettingUp = false;
    app.quit();
  });
}

type DiagnosticsResult = 'saved' | 'owner_session_required' | 'failed';
let diagnosticsBusy = false;

async function saveLocalDiagnostics(
  stage: Exclude<BootStage, 'ready'> | null,
  cookies?: string,
): Promise<DiagnosticsResult> {
  if (diagnosticsBusy) return 'failed';
  diagnosticsBusy = true;
  try {
    const args = ['support-diagnostics'];
    if (stage) args.push('--startup-stage', stage);
    if (!launcherLogWritable()) args.push('--launcher-log-unwritable');
    // The data dir itself may be missing or unreadable, so it must not be cwd.
    // The owner session cookie travels only through the child's stdin, never argv or logs.
    const result = await runCapture(
      p.apiExe,
      args,
      path.dirname(p.apiExe),
      30000,
      childEnv(p),
      cookies,
    );
    if (result.code === 4) return 'owner_session_required';
    if (result.code !== 0) return 'failed';
    const { path: file } = JSON.parse(result.stdout) as { path?: string };
    if (
      !file ||
      !path.isAbsolute(file) ||
      !/^pharmaos-diagnostics-[a-f0-9]{24}\.json$/.test(path.basename(file))
    ) {
      return 'failed';
    }
    shell.showItemInFolder(file);
    return 'saved';
  } catch {
    return 'failed';
  } finally {
    diagnosticsBusy = false;
  }
}

function registerOwnerDiagnostics(window: BrowserWindow, uiOrigin: string): void {
  ipcMain.handle('diagnostics:export', async (event) => {
    const frame = event.senderFrame;
    if (event.sender !== window.webContents || !frame || frame.parent) return 'failed';
    try {
      const expected = new URL(uiOrigin);
      const caller = new URL(frame.url);
      if (
        caller.origin !== uiOrigin ||
        expected.protocol !== 'http:' ||
        !['127.0.0.1', 'localhost', '[::1]'].includes(expected.hostname) ||
        caller.pathname.replace(/\/$/, '') !== '/settings'
      )
        return 'failed';
      const cookies = await event.sender.session.cookies.get({ url: `${uiOrigin}/api/v1/auth/me` });
      return saveLocalDiagnostics(
        null,
        JSON.stringify(
          Object.fromEntries(cookies.filter((c) => c.httpOnly).map((c) => [c.name, c.value])),
        ) + '\n',
      );
    } catch {
      return 'failed';
    }
  });
  window.once('closed', () => ipcMain.removeHandler('diagnostics:export'));
}

async function offerStartupDiagnostics(stage: BootStage, error: string): Promise<void> {
  const result = await dialog.showMessageBox({
    type: 'error',
    title: 'PharmaOS - تعذر التشغيل',
    message: 'تعذر تشغيل PharmaOS',
    detail: `${error}\n\nيمكنك حفظ ملف تشخيص محدود على هذا الجهاز. لن يُرسل تلقائياً.`,
    buttons: ['إغلاق', 'حفظ ملف تشخيص للدعم'],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  });
  if (result.response !== 1 || stage === 'ready') return;
  if ((await saveLocalDiagnostics(stage)) !== 'saved') {
    dialog.showErrorBox('PharmaOS', 'تعذر حفظ ملف التشخيص في مجلد حساب ويندوز الحالي.');
  }
}

// ---------------------------------------------------------------------------
// First-run wizard (decisions 2/5/7): admin + branch via the CLI (no new API
// endpoints - P3-M8 posture), backup key shown once, tasks registered under
// the DAILY USER with the collected Windows password (never stored).
// ---------------------------------------------------------------------------

async function runSetupWizard(): Promise<'done' | 'recovery'> {
  let wizardOutcome: 'done' | 'recovery' = 'done';
  setupWindow = new BrowserWindow({
    width: 620,
    height: 760,
    resizable: false,
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      // SANDBOX ON, LIKE THE MAIN WINDOW. The setup window loads a local file and its preload
      // imports nothing but contextBridge and ipcRenderer from electron, which is exactly the
      // subset a sandboxed preload may use - so the flag was off for no reason the code shows.
      // A setup wizard is the window that handles the recovery key and the daily password, which
      // makes it the last window that should run without the renderer sandbox.
      sandbox: true,
      preload: path.join(__dirname, 'setup-preload.js'),
    },
  });
  await setupWindow.loadFile(path.join(p.desktopResources, 'setup.html'));

  const window = setupWindow;
  const closed = new Promise<void>((resolve) => {
    window.on('closed', () => resolve());
  });

  ipcMain.handle(
    'setup:complete',
    async (
      _event,
      input: {
        username: string;
        fullName: string;
        password: string;
        branchName: string;
        winPassword: string;
      },
    ) => {
      try {
        // 1. the owner account (CLI; password via env - never argv).
        //    Idempotent resume: an earlier attempt may have created the owner
        //    and then failed later (scheduled tasks / backup key). Treating
        //    "already exists" as success lets the wizard CONTINUE to the key
        //    and setup-complete instead of trapping the user in step 1 forever
        //    (every relaunch would reopen the wizard - the reported bug).
        const admin = await runCapture(
          p.apiExe,
          ['bootstrap-admin', '--username', input.username, '--full-name', input.fullName],
          p.dataDir,
          undefined,
          { ...childEnv(p), PHARMAOS_ADMIN_PASSWORD: input.password },
        );
        if (admin.code !== 0 && !/already exists/i.test(admin.stderr || '')) {
          throw new Error(
            admin.stderr || 'فشل إنشاء المالك (تحقق من قوة كلمة المرور وعدم تكرار الاسم).',
          );
        }
        if (admin.code !== 0) {
          log('setup: owner already exists - resuming first-run (keeping the existing account)');
        }
        // 2. the branch (already idempotent - "already exists" continues)
        const branch = await runCapture(
          p.apiExe,
          ['bootstrap-branch', '--name', input.branchName],
          p.dataDir,
          120000,
          childEnv(p),
        );
        if (branch.code !== 0 && !branch.stderr.includes('already exists')) {
          throw new Error(branch.stderr || 'فشل إنشاء الفرع.');
        }
        // 3. scheduled tasks under THE DAILY USER (decision 2) - "run whether
        //    logged on or not" so the 02:00 backup survives logout.
        //    NON-FATAL: a wrong Windows password must not block the backup key
        //    and setup-complete (the device would otherwise never finish
        //    first-run). The warning surfaces in the wizard; tasks can be
        //    re-registered later with the correct password.
        let tasksWarning: string | null = null;
        try {
          await registerScheduledTasks(input.winPassword);
        } catch (e) {
          tasksWarning = e instanceof Error ? e.message : String(e);
          log(`setup: scheduled tasks failed (non-fatal, retry later): ${tasksWarning}`);
        }
        // 4. the recovery key - shown ONCE (decision 5)
        const key = await runCapture(
          p.apiExe,
          ['backup', 'export-key'],
          p.dataDir,
          120000,
          childEnv(p),
        );
        if (key.code !== 0) {
          throw new Error(key.stderr || 'فشل توليد مفتاح الاستعادة.');
        }
        const backupKey = key.stdout.split('\n')[0]?.trim() ?? '';
        if (!backupKey) {
          throw new Error('فشل توليد مفتاح الاستعادة (مفتاح فارغ).');
        }
        // `tasksOk` is what lets the wizard refuse to say "done" over a machine whose scheduled
        // tasks are missing: without the compliance drain nothing ever reaches the Tax Authority,
        // and a completion screen that hides that is the worst state the product can be in. The
        // renderer decides what to show; the main process stops pretending it is fine.
        return { ok: true, backupKey, tasksWarning, tasksOk: tasksWarning === null };
      } catch (e) {
        log(`setup failed: ${e instanceof Error ? e.message : String(e)}`);
        return { ok: false, error: e instanceof Error ? e.message : String(e) };
      }
    },
  );

  ipcMain.handle('setup:finish', async () => {
    try {
      const res = await fetch('http://127.0.0.1:8000/api/v1/system/setup-complete', {
        method: 'POST',
      });
      if (!res.ok) {
        const done = await runCapture(p.apiExe, ['setup-complete'], p.dataDir, 120000, childEnv(p));
        if (done.code !== 0) throw new Error(done.stderr || 'فشل حفظ حالة الإعداد.');
      }
      log('first-run setup complete');
      return { ok: true };
    } catch (e) {
      return { ok: false, error: e instanceof Error ? e.message : String(e) };
    }
  });

  // Escape hatch for devices whose owner/branch already exist (e.g. an
  // interrupted first attempt): jump straight to login instead of forcing the
  // user through account creation again. Refuses when no account exists yet.
  ipcMain.handle('setup:skip', async () => {
    try {
      let users = 0;
      let branches = 0;
      try {
        const res = await fetch('http://127.0.0.1:8000/api/v1/system/setup-status');
        if (res.ok) {
          const json = (await res.json()) as { data?: { users?: number; branches?: number } };
          users = json.data?.users ?? 0;
          branches = json.data?.branches ?? 0;
        } else {
          throw new Error(`HTTP ${res.status}`);
        }
      } catch {
        const st = await runCapture(p.apiExe, ['setup-status'], p.dataDir, 120000, childEnv(p));
        if (st.code !== 0) throw new Error(st.stderr || 'تعذر قراءة حالة الإعداد.');
        const parsed = JSON.parse(st.stdout) as { users?: number; branches?: number };
        users = parsed.users ?? 0;
        branches = parsed.branches ?? 0;
      }

      if (users <= 0) {
        return { ok: false, error: 'لا يوجد حساب على هذا الجهاز بعد — أكمل الإعداد أولاً.' };
      }

      if (branches <= 0) {
        log('setup:skip - bootstrapping default branch');
        await runCapture(
          p.apiExe,
          ['bootstrap-branch', '--name', 'الفرع الرئيسي'],
          p.dataDir,
          120000,
          childEnv(p),
        );
      }

      const resDone = await fetch('http://127.0.0.1:8000/api/v1/system/setup-complete', {
        method: 'POST',
      });
      if (!resDone.ok) {
        const done = await runCapture(p.apiExe, ['setup-complete'], p.dataDir, 120000, childEnv(p));
        if (done.code !== 0) throw new Error(done.stderr || 'فشل حفظ حالة الإعداد.');
      }
      log('first-run skipped (owner exists) - marked complete, opening login');
      setImmediate(() => setupWindow?.close());
      return { ok: true };
    } catch (e) {
      return { ok: false, error: e instanceof Error ? e.message : String(e) };
    }
  });

  ipcMain.handle('setup:open-recovery', () => {
    wizardOutcome = 'recovery';
    setImmediate(() => setupWindow?.close());
    return { ok: true };
  });

  await closed;
  ipcMain.removeHandler('setup:complete');
  ipcMain.removeHandler('setup:finish');
  ipcMain.removeHandler('setup:skip');
  ipcMain.removeHandler('setup:open-recovery');
  setupWindow = null;
  return wizardOutcome;
}

function translateRecoveryError(raw: string): string {
  const msg = raw.trim();
  if (/does not match|decryption failed|InvalidTag/i.test(msg)) {
    return 'مفتاح النسخ الاحتياطي غير صحيح أو لا يطابق ملف النسخة المختار.';
  }
  if (/PostgreSQL \d+.*not|incompatible|missing db\.dump/i.test(msg)) {
    return 'ملف النسخة الاحتياطية غير متوافق مع إصدار قاعدة البيانات الحالي أو غير مكتمل.';
  }
  if (/32 bytes|64 hex/i.test(msg)) {
    return 'صيغة مفتاح النسخ الاحتياطي غير صحيحة — يجب أن يتكون من 64 حرفاً سداسي عشري (Hex).';
  }
  if (/busy:|MaintenanceBusyError/i.test(msg)) {
    return 'توجد عملية صيانة أخرى قيد التنفيذ حالياً. انتظر لحظات ثم أعد المحاولة.';
  }
  return msg || 'تعذر إتمام عملية الاستعادة. راجع السجلات للتفاصيل.';
}

async function stopPgIfRunning(): Promise<void> {
  try {
    await runCapture(
      path.join(p.pgBin, 'pg_ctl.exe'),
      ['-D', p.pgData, 'stop', '-m', 'fast'],
      p.dataDir,
      30000,
    );
  } catch {
    // PostgreSQL may already be stopped; safe to ignore.
  }
}

function quarantinePgDataContents(): void {
  if (!fs.existsSync(p.pgData)) return;
  const entries = fs.readdirSync(p.pgData);
  if (entries.length === 0) return;
  fs.mkdirSync(p.backupsDir, { recursive: true });
  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  const quarantineDir = path.join(p.backupsDir, `pgdata.reset-${stamp}`);
  fs.mkdirSync(quarantineDir, { recursive: true });
  for (const entry of entries) {
    const src = path.join(p.pgData, entry);
    const dst = path.join(quarantineDir, entry);
    try {
      fs.renameSync(src, dst);
    } catch {
      fs.cpSync(src, dst, { recursive: true });
      fs.rmSync(src, { recursive: true, force: true });
    }
  }
}

async function runRecoveryWindow(info: RecoveryInfo): Promise<'relaunched' | 'closed'> {
  let outcome: 'relaunched' | 'closed' = 'closed';
  recoveryWindow = new BrowserWindow({
    width: 650,
    height: 760,
    resizable: false,
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      // SANDBOX ON, for the same reason as setup: recovery-preload.ts imports only
      // contextBridge and ipcRenderer, and this window handles the recovery key itself.
      sandbox: true,
      preload: path.join(__dirname, 'recovery-preload.js'),
    },
  });
  await recoveryWindow.loadFile(path.join(p.desktopResources, 'recovery.html'));

  const window = recoveryWindow;
  const closed = new Promise<void>((resolve) => {
    window.on('closed', () => resolve());
  });

  ipcMain.handle('recovery:info', () => ({
    ...info,
    backups: listAvailableBackups(p.backupsDir),
    logsDir: p.logsDir,
  }));

  ipcMain.handle('recovery:export-diagnostics', (event) => {
    const frame = event.senderFrame;
    const expected = pathToFileURL(path.join(p.desktopResources, 'recovery.html')).href;
    if (event.sender !== window.webContents || !frame || frame.parent || frame.url !== expected) {
      return 'failed';
    }
    return saveLocalDiagnostics('recovery');
  });

  ipcMain.handle('recovery:open-logs', async () => {
    await shell.openPath(p.logsDir);
  });

  ipcMain.handle('recovery:pick-file', async () => {
    const picked = await dialog.showOpenDialog(window, {
      title: 'اختر ملف النسخة الاحتياطية',
      defaultPath: fs.existsSync(p.backupsDir) ? p.backupsDir : p.dataDir,
      properties: ['openFile'],
      filters: [{ name: 'PharmaOS Backup', extensions: ['pharmaos-backup'] }],
    });
    if (picked.canceled || picked.filePaths.length === 0) {
      return { canceled: true };
    }
    return { canceled: false, path: picked.filePaths[0] };
  });

  ipcMain.handle(
    'recovery:restore',
    async (_event, input: { backupPath: string; backupKey: string }) => {
      try {
        const cleanPath = (input.backupPath || '').trim();
        const cleanKey = (input.backupKey || '').replace(/[\s-]+/g, '').toLowerCase();
        if (!cleanPath || !fs.existsSync(cleanPath)) {
          return { ok: false, error: 'ملف النسخة الاحتياطية المحدد غير موجود.' };
        }
        if (!/^[0-9a-f]{64}$/.test(cleanKey)) {
          return {
            ok: false,
            error: 'مفتاح النسخ الاحتياطي غير صحيح — يجب أن يكون 64 حرفاً سداسي عشري.',
          };
        }

        const env = childEnv(p);
        await stopPgIfRunning();

        // Pass the key ONLY via stdin (never argv).
        const imported = await runCapture(
          p.apiExe,
          ['backup', 'import-key', '--stdin'],
          p.dataDir,
          60000,
          env,
          `${cleanKey}\n`,
        );
        if (imported.code !== 0) {
          return {
            ok: false,
            error: translateRecoveryError(imported.stderr || imported.stdout),
          };
        }

        const restored = await runCapture(
          p.apiExe,
          [
            'backup',
            'restore',
            '--file',
            cleanPath,
            '--pgdata',
            p.pgData,
            '--live-port',
            '5433',
            '--staging-port',
            '55433',
          ],
          p.dataDir,
          300000,
          env,
        );
        if (restored.code !== 0) {
          return {
            ok: false,
            error: translateRecoveryError(restored.stderr || restored.stdout),
          };
        }

        await stopPgIfRunning();
        log(`recovery: cluster + keys restored from ${path.basename(cleanPath)}`);
        return { ok: true };
      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        log(`recovery:restore failed: ${msg}`);
        return { ok: false, error: translateRecoveryError(msg) };
      }
    },
  );

  ipcMain.handle('recovery:reset', async () => {
    try {
      const env = childEnv(p);
      await stopPgIfRunning();
      const resetRes = await runCapture(p.apiExe, ['device-reset', '--yes'], p.dataDir, 60000, env);
      if (resetRes.code !== 0) {
        return {
          ok: false,
          error: resetRes.stderr || resetRes.stdout || 'تعذر مسح مفاتيح الجهاز.',
        };
      }
      quarantinePgDataContents();
      log('recovery: fresh device reset completed (pgdata quarantined)');
      return { ok: true };
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      log(`recovery:reset failed: ${msg}`);
      return { ok: false, error: msg };
    }
  });

  ipcMain.handle('recovery:relaunch', () => {
    outcome = 'relaunched';
    setImmediate(() => recoveryWindow?.close());
  });

  await closed;
  ipcMain.removeHandler('recovery:info');
  ipcMain.removeHandler('recovery:open-logs');
  ipcMain.removeHandler('recovery:export-diagnostics');
  ipcMain.removeHandler('recovery:pick-file');
  ipcMain.removeHandler('recovery:restore');
  ipcMain.removeHandler('recovery:reset');
  ipcMain.removeHandler('recovery:relaunch');
  recoveryWindow = null;
  return outcome;
}

/**
 * The scheduled tasks this device needs.
 *
 * ONE list, used by first-run registration and by the boot-time reconciliation, so a task
 * that is missing is created with exactly the action and the schedule it would have had.
 *
 * PharmaOS-Compliance-Drain is the one that decides whether a sale is legal: it is the only
 * thing that submits queued e-receipts to the Tax Authority. If it is absent the app looks
 * healthy, receipts print, and nothing ever reaches the authority. That is why its absence
 * is reconciled at every boot and not only at first run.
 */
const SCHEDULED_TASKS: Array<{ name: string; args: string; schedule: string[] }> = [
  {
    name: 'PharmaOS-Backup',
    args: 'backup create --no-cloud',
    schedule: ['/SC', 'DAILY', '/ST', '02:00'],
  },
  {
    name: 'PharmaOS-Compliance-Drain',
    args: 'compliance-drain',
    schedule: ['/SC', 'MINUTE', '/MO', '15'],
  },
  {
    name: 'PharmaOS-Expiry-Sweep',
    args: 'inventory expiry-sweep',
    schedule: ['/SC', 'DAILY', '/ST', '03:30'],
  },
  {
    name: 'PharmaOS-Alerts-Evaluate',
    args: 'alerts-evaluate',
    schedule: ['/SC', 'DAILY', '/ST', '03:45'],
  },
];

/**
 * Apply the settings schtasks.exe cannot express on /Create.
 *
 * "Start the task as soon as possible after a missed start" is the one that decides whether a
 * pharmacy has a backup at all: the daily run is due at 02:00, when the machine is off, and a
 * trigger without this setting skips that day silently. The device then carries no backup for every
 * day it was closed at that hour, and the only symptom is the stale-backup alert on the health
 * screen - a red that says "no recent backup" without ever saying "the schedule was never going to
 * fire". The two battery switches are the same argument one step further: a till PC behind a UPS
 * reports a battery, and the Task Scheduler default is to refuse to start on one and to stop a
 * running task when the mains drops, which is exactly the moment the backup matters.
 *
 * Returns the outcome instead of throwing: first-run registration treats a failure as fatal (the
 * wizard is still open and can say so), while the boot-time reconciliation logs it and keeps the
 * window opening - a device with a missing setting is worse off with no UI at all.
 */
async function applyTaskSettings(taskName: string): Promise<{ ok: boolean; detail: string }> {
  const command =
    `$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable ` +
    `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries; ` +
    `Set-ScheduledTask -TaskName '${taskName}' -Settings $settings | Out-Null`;
  const result = await runCapture(
    'powershell.exe',
    ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', command],
    p.dataDir,
    30000,
  );
  return { ok: result.code === 0, detail: (result.stderr || result.stdout || '').trim() };
}

async function registerScheduledTasks(winPassword: string): Promise<void> {
  const user = process.env.USERNAME ?? '';
  if (!user) {
    throw new Error('تعذر تحديد حساب ويندوز لتسجيل المهام المجدولة.');
  }
  // A single-purpose till PC very often has NO Windows password, and this used to throw
  // here, which excluded the target customer from having any scheduled task at all: no
  // backup and, worse, no e-receipt drain. A password is only needed for "run whether the
  // user is logged on". Without one the task runs on the interactive token while the user
  // is logged on, which covers a pharmacy's working day and is enough for a 15-minute
  // drain and a 02:00 backup on a machine that is switched on when the shop opens.
  if (!winPassword) {
    log(
      'setup: no Windows password supplied - registering tasks on the interactive token ' +
        '(they run while the user is logged on)',
    );
  }
  const tasks = SCHEDULED_TASKS;
  const taskRunner = path.join(p.desktopResources, 'task-runner.ps1');
  if (!path.isAbsolute(taskRunner)) {
    throw new Error('تعذر تحديد مشغّل المهام المجدولة.');
  }
  // The API bundle is intentionally a console executable because Electron
  // captures CLI output during first-run. Task Scheduler's interactive-token
  // fallback would otherwise attach a visible console every time a task runs.
  // PowerShell hosts the same command with a hidden window.
  // -LogDir is what stops a task's output being thrown away: task-runner.ps1 writes the
  // command's stdout/stderr next to the app's own logs, so a drain that failed says why in the
  // folder the recovery screen already opens.
  const taskAction = (taskArgs: string) =>
    `powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "${taskRunner}" -ApiExe "${p.apiExe}" -LogDir "${p.logsDir}" ${taskArgs}`;
  for (const task of tasks) {
    const baseArgs = [
      '/Create',
      '/F',
      '/TN',
      task.name,
      '/TR',
      taskAction(task.args),
      ...task.schedule,
    ];
    const finalArgs = winPassword
      ? [...baseArgs, '/RU', user, '/RP', winPassword]
      : [...baseArgs, '/RL', 'LIMITED'];
    const result = await runCapture('schtasks.exe', finalArgs, p.dataDir);
    if (result.code !== 0) {
      // The password-verified task ("run whether user is logged on") failed —
      // typically a mistyped or rotated Windows password ("The user name or
      // password is incorrect"). Fall back to an interactive-token task for
      // the current user (no password needed): it runs while the user is
      // logged on, which still covers a pharmacy's working day. Losing the
      // run-when-logged-off capability is strictly better than having NO
      // scheduled backup at all (observed live in the 2026-10-30 VM round:
      // the wrong password left the device with zero tasks and a permanent
      // 36-hour backup alert).
      const fallbackArgs = [
        '/Create',
        '/F',
        '/TN',
        task.name,
        '/TR',
        taskAction(task.args),
        ...task.schedule,
      ];
      const fallback = await runCapture('schtasks.exe', fallbackArgs, p.dataDir);
      if (fallback.code !== 0) {
        throw new Error(
          `task ${task.name}: ${result.stderr || result.stdout} | fallback: ${fallback.stderr || fallback.stdout}`,
        );
      }
      log(
        `scheduled task registered with interactive-token fallback: ${task.name} ` +
          `(password verification failed: ${result.stderr || result.stdout})`,
      );
    }
    // schtasks.exe creates the trigger but has no switch for Task Scheduler's
    // "Start the task as soon as possible after a scheduled start is missed".
    const settings = await applyTaskSettings(task.name);
    if (!settings.ok) {
      throw new Error(`task ${task.name} settings: ${settings.detail}`);
    }
    log(
      `scheduled task registered: ${task.name} (user ${user}, run-whether-logged-on, start-when-available)`,
    );
  }
}

/**
 * Reconcile the scheduled tasks at every boot: keep an existing task's action current, and
 * CREATE one that is missing.
 *
 * Why creation is here and not only in first-run setup: registration can fail or never run
 * (no Windows password before this change, a mistyped one, an interrupted wizard, an
 * upgrade from a build that threw), and `schtasks /Change` cannot create a task that is not
 * there. The old comment said missing tasks are ignored "because first-run registration may
 * not have happened yet", which is the bug written down as a rationale: the one state where
 * the drain does not exist was also the state where nothing created it, and the only symptom
 * was e-receipts sitting pending forever.
 *
 * A task created here runs on the interactive token (/RL LIMITED), because boot has no
 * Windows password to store. That is the same trade the first-run path makes without one.
 */
async function reconcileScheduledTasks(): Promise<void> {
  const taskRunner = path.join(p.desktopResources, 'task-runner.ps1');
  const taskAction = (taskArgs: string) =>
    `powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "${taskRunner}" -ApiExe "${p.apiExe}" -LogDir "${p.logsDir}" ${taskArgs}`;

  for (const task of SCHEDULED_TASKS) {
    const changed = await runCapture(
      'schtasks.exe',
      ['/Change', '/TN', task.name, '/TR', taskAction(task.args)],
      p.dataDir,
      15000,
    );
    if (changed.code === 0) {
      log(`scheduled task action current: ${task.name}`);
      // The action can be current while the settings are not. A device installed by a build that
      // never set "start when available" keeps its old settings through /Change, and the backup it
      // is missing is invisible until the health screen calls the backup stale. Applying the
      // settings on every boot is what makes the repair reach a device that is already installed.
      const kept = await applyTaskSettings(task.name);
      if (!kept.ok) log(`scheduled task settings NOT APPLIED: ${task.name} (${kept.detail})`);
      continue;
    }
    const created = await runCapture(
      'schtasks.exe',
      [
        '/Create',
        '/F',
        '/TN',
        task.name,
        '/TR',
        taskAction(task.args),
        ...task.schedule,
        '/RL',
        'LIMITED',
      ],
      p.dataDir,
      15000,
    );
    if (created.code === 0) {
      log(`scheduled task created at boot (was missing): ${task.name}`);
      // A task created here is created with /SC alone, and /SC has no switch for the missed-start
      // setting: without this line the task that replaces a missing one would be the one task on
      // the device that never catches up after a closed day.
      const applied = await applyTaskSettings(task.name);
      if (!applied.ok) log(`scheduled task settings NOT APPLIED: ${task.name} (${applied.detail})`);
    } else {
      // An access or service failure must not keep the UI from opening, but it must be
      // findable: this is the line that explains a device whose e-receipts never move.
      log(`scheduled task STILL MISSING: ${task.name} (${created.stderr || created.stdout})`);
    }
  }
}

// ---------------------------------------------------------------------------
// Shutdown: stop the tree; the watchdog covers the crash path.
// ---------------------------------------------------------------------------

app.on('before-quit', (event) => {
  if (shuttingDown) return;
  shuttingDown = true;
  log('before-quit: orchestrator shutdown');
  event.preventDefault();
  void orchestrator?.shutdown().finally(() => {
    app.exit(0);
  });
});

app.on('window-all-closed', () => {
  // During first-run the wizard window closes BEFORE the main window exists
  // (a zero-window moment) - quitting here would kill the app before login
  // ever opens. The boot sequence owns the handover while isSettingUp.
  if (isSettingUp) return;
  if (process.platform !== 'darwin') app.quit();
});
