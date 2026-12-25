// WHICH TREE THIS SWEEP IS ABOUT, printed at the top of every sweep.
//
// THE DEFECT THIS COMES FROM, 25 Dec 2026. A sweep printed four findings that a commit six hours
// earlier had already fixed, and nobody - not the agent that ran it, not the reader of its report -
// could say afterwards which tree it had measured. A measurement of an old tree is useful when it
// says so and dangerous when it does not, because a stale finding reads exactly like a live one.
//
// So the line is printed from the checkout the sweep is about to walk, not from a variable somebody
// set: `git rev-parse` in the working directory the process is in. When the checkout is not the
// branch's tip it says NOT THE TIP and names where the tip is, and the sweep still runs - refusing
// would only teach people to run it with the check switched off.
import { execSync } from 'node:child_process';

const git = (args, fallback = '') => {
  try {
    return execSync(`git ${args}`, {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
  } catch {
    return fallback;
  }
};

export function measuredOn(label = 'sweep') {
  const branch = git('rev-parse --abbrev-ref HEAD', 'unknown-branch');
  const sha = git('rev-parse --short HEAD', 'unknown-sha');
  const dirty = git('status --porcelain').length > 0;
  // THE LOCAL REMOTE-TRACKING REF, not a fetch: a sweep must not need the network to say what it is
  // measuring, and a ref that is stale still catches the case this exists for - a checkout that was
  // left behind while the branch moved on.
  const tip = git(`rev-parse --short refs/remotes/origin/${branch}`, '');
  const behind = tip && tip !== sha ? ` - NOT THE TIP: origin/${branch} is at ${tip}` : '';
  return `${label}: measured on ${branch} at ${sha}${dirty ? '+dirty (working tree differs from the commit)' : ''}${behind}`;
}
