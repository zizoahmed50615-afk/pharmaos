/**
 * Device paths (installer decision 3/4): the launcher FIXES production paths
 * (C:\ProgramData\PharmaOS) and mirrors the API's config contract. Dev mode
 * falls back to the repo layout so `pnpm --filter @pharmaos/desktop start`
 * still works on a developer machine.
 */

import { app } from 'electron';
import path from 'node:path';

export interface DevicePaths {
  /** Electron-side resources: watchdog.ps1 + setup.html (dev: apps/desktop/resources). */
  desktopResources: string;
  /** Install root for the frozen components (resources dir when packaged). */
  resourcesDir: string;
  /** API bundle: <resources>\api\pharmaos-api.exe */
  apiExe: string;
  /** Bundled PostgreSQL client/server binaries. */
  pgBin: string;
  /** Bundled web tree root (contains node.exe + apps/web/server.js). */
  webRoot: string;
  webServerJs: string;
  nodeExe: string;
  /** Bundled offline DDI dataset release. */
  ddiDir: string;
  /** Device data root (pgdata/backups/logs/.env live under it). */
  dataDir: string;
  pgData: string;
  logsDir: string;
  backupsDir: string;
}

export function devicePaths(): DevicePaths {
  const isProd = app.isPackaged;
  const resourcesDir = isProd
    ? (process.resourcesPath ?? '')
    : path.join(process.cwd(), 'installer', 'dist');
  const desktopResources = isProd ? resourcesDir : path.join(__dirname, '..', 'resources');
  const dataDir =
    process.env.PHARMAOS_DATA_DIR ??
    path.join(process.env.PROGRAMDATA ?? 'C:\\ProgramData', 'PharmaOS');
  return {
    resourcesDir,
    desktopResources,
    apiExe: path.join(resourcesDir, 'api', 'pharmaos-api.exe'),
    pgBin: path.join(resourcesDir, 'pg', 'bin'),
    webRoot: path.join(resourcesDir, 'web'),
    webServerJs: path.join(resourcesDir, 'web', 'apps', 'web', 'server.js'),
    nodeExe: path.join(resourcesDir, 'web', 'node.exe'),
    ddiDir: path.join(resourcesDir, 'ddi'),
    dataDir,
    pgData: path.join(dataDir, 'pgdata'),
    logsDir: path.join(dataDir, 'logs'),
    backupsDir: path.join(dataDir, 'backups'),
  };
}

/** Non-secret env passed to EVERY child (the API reads .env + keystore). */
export function childEnv(p: DevicePaths): NodeJS.ProcessEnv {
  return {
    ...process.env,
    PHARMAOS_ENV: 'production',
    PG_BIN_DIR: p.pgBin,
    // production ignores user DATABASE_URL/PHARMAOS_* overrides inside the
    // API (decision 3) - the launcher still pins them for the child trees.
    PHARMAOS_DATA_DIR: p.dataDir,
    // The current offline acceptance build ships the testable DDI release.
    // It is warning-only and never blocks sale; clinical production releases
    // must replace it with a reviewed release and set this to false.
    DDI_DATASET_DIR: p.ddiDir,
    DDI_TEST_MODE: process.env.DDI_TEST_MODE ?? 'false',
    // THE TILL GATEWAY IS PROVISIONED CLOSED ON EVERY DEVICE, AND OFF IS THE DEFAULT
    // THAT PROVISIONING STARTS FROM. Turning the feature on is what makes the API write
    // the closed Caddyfile at start-up (services/till_gateway_service.py, reconcile):
    // a file that says the surface is closed, no site block, nothing listening, and
    // :9443 refusing. Without this the feature is off, nothing is ever written, and the
    // gateway's acceptance gate (TG.5) can only ever see a missing config.
    //
    // LAN ACCESS ITSELF STAYS OFF: the switch has no value on a fresh device, and a
    // device nobody configured admits nobody. A pharmacy with a second till flips it on
    // in the app, which is the action that writes the allowlist and starts Caddy.
    TILL_GATEWAY_ENABLED: 'true',
    // Required by the till gateway (a till session crosses the LAN), and legitimate on
    // the device because http://127.0.0.1 is a trustworthy origin for Secure cookies.
    COOKIE_SECURE: 'true',
  };
}
