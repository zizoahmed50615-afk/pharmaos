#!/usr/bin/env node
/**
 * THE ONLY WAY THIS LANE STARTS THE WEB SERVER FOR A CAPTURE.
 *
 * WHY IT EXISTS (parent, r19b): `npx next start` pulled next@16.5.3 on one attempt even though
 * apps/web/node_modules held 16.4.5 and its .bin/next was present and executable. The server then
 * died on a missing react module and the frames were safe only because the failure was noticed and
 * the server restarted. A capture lane that can change the framework version by starting a server
 * can photograph a build nobody chose, and the pack would still carry a commit and a build id.
 *
 * So: no npx, no PATH lookup, no package resolution at start time. The version pinned in
 * package.json is read, the version on disk is read, and they must be the same string before a
 * byte is served. The binary is invoked through the same node that runs this file, so a shell
 * alias or a stray global install cannot take its place.
 *
 *   node .hillclimb/home/capture/serve.mjs [port]
 */
import { readFileSync, writeFileSync } from 'node:fs';
import { spawn } from 'node:child_process';

const APP = new URL('../../../apps/web/', import.meta.url).pathname;
const port = process.argv[2] ?? '3100';

const pinned = JSON.parse(readFileSync(`${APP}package.json`, 'utf8')).dependencies.next;
let installed;
try {
  installed = JSON.parse(readFileSync(`${APP}node_modules/next/package.json`, 'utf8')).version;
} catch {
  console.error(`refusing to serve: no next in ${APP}node_modules - run the workspace install, do not let npx fetch one`);
  process.exit(1);
}
if (pinned !== installed) {
  console.error(`refusing to serve: package.json pins next ${pinned}, node_modules has ${installed}`);
  process.exit(1);
}
const build = (() => {
  try {
    return readFileSync(`${APP}.next/BUILD_ID`, 'utf8').trim();
  } catch {
    return null;
  }
})();
if (!build) {
  console.error('refusing to serve: no .next/BUILD_ID - build before serving, so the frames name a build');
  process.exit(1);
}
// THE BUILD THIS PROCESS IS ABOUT TO SERVE, written where the rig can read it (r20). The rig used
// to take the build id from `apps/web/.next/BUILD_ID` at pack time, which is the build on disk and
// not necessarily the build answering on the port: a previous serve left holding :3100 once made a
// pack name a build its frames never came from. This file is written by the process that binds the
// port, so a stale server's id is the one that stays - which is exactly the truth about who answered.
writeFileSync('/tmp/served-build.txt', `${build}\n`);
console.log(`serving next ${installed} (pinned), build ${build}, port ${port}`);

const child = spawn(process.execPath, [`${APP}node_modules/next/dist/bin/next`, 'start', '-p', String(port)], {
  cwd: APP,
  stdio: 'inherit',
});
child.on('exit', (code, signal) => process.exit(code ?? (signal ? 1 : 0)));
