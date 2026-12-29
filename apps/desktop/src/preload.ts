/**
 * Preload — the only bridge between renderer and main (context-isolated).
 * Phase 0 exposes app metadata only; Phase 1 adds the printing/drawer IPC
 * surface (ESC/POS) behind explicit, narrow channels.
 */

import { contextBridge, ipcRenderer } from 'electron';

/**
 * Caption controls for the frameless window, on their own bridge so the web app can detect their
 * absence with one check and render nothing in a browser. The channels are registered in main only
 * when the window is actually frameless, so calling these on a framed window is a no-op rather
 * than a second set of buttons competing with the OS ones.
 */
contextBridge.exposeInMainWorld('desktopControls', {
  minimise: () => ipcRenderer.invoke('window:minimise'),
  maximiseToggle: () => ipcRenderer.invoke('window:maximise-toggle'),
  close: () => ipcRenderer.invoke('window:close'),
});

contextBridge.exposeInMainWorld('pharmaos', {
  platform: process.platform,
  exportDiagnostics: () => ipcRenderer.invoke('diagnostics:export'),
  appVersion: process.env.npm_package_version ?? '1.1.0',
});
