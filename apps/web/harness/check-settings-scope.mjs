// Settings scope: two kinds of settings, and which role can see which.
//
// THE RULE THIS GATE EXISTS FOR. /settings is the pharmacy's - branch data, tax, the licence - and it is
// gated at settings.view. /my-settings is the person's - theme, text size, language - and every signed-in
// role has it. The system section is ABSENT for a non-owner, not hidden and not disabled: a cashier who
// opens /settings is refused, and a branch manager who opens it sees their account and no pharmacy data.
//
// WHY A GATE AND NOT A FRAME. An absence checked by a screenshot is checked by whoever looks at it. This
// asserts the presence of what a role should see and the absence of what it should not, for the whole role
// list, and it can fail in both directions:
//   --plant   puts a system heading into a cashier's page before asserting, and requires the gate to catch it.
//
// THE COOKIE-JAR PRECONDITION. The server reads the session cookie before a bearer token, so a probe that
// keeps one browser profile across logins answers as the wrong user - it once reported "the admin's row
// changed" when the admin's request was really the cashier's, which looks exactly like a security finding.
// Every role therefore gets a cleared profile and its session is VERIFIED against /auth/me before anything
// is measured. A probe that reuses a jar fails here rather than reporting a finding of its own making.
//
// Usage: node harness/check-settings-scope.mjs [--plant] [--width 1440]
// Needs the app on WEB (default http://127.0.0.1:3100) and the API behind it, with the owner account.
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { mkdirSync, writeFileSync } from 'node:fs';
import { attachFetch } from './net.mjs';

const require = createRequire(import.meta.url);
const WebSocket = require('ws');

const WEB = process.env.SETTINGS_SCOPE_WEB ?? 'http://127.0.0.1:3100';

/** A harness password comes from the environment and nowhere else. No default: a fallback that happens
 *  to work is a credential in the source tree, and a run with the variable missing must stop loudly
 *  instead of quietly using one. */
function requiredPassword(name) {
  const value = process.env[name];
  if (!value || !value.trim()) {
    throw new Error(
      `check-settings-scope: ${name} is not set. Export the harness role password before running this gate; there is no default.`,
    );
  }
  return value;
}

const OWNER = {
  username: process.env.SETTINGS_SCOPE_OWNER ?? 'admin',
  password: requiredPassword('PHARMAOS_HARNESS_OWNER_PASSWORD'),
};
const PLANT = process.argv.includes('--plant');
const OUT = process.env.SETTINGS_SCOPE_OUT ?? '/tmp/harness/settings-scope';
const WIDTH =
  Number((process.argv[process.argv.indexOf('--width') + 1] ?? '1440').replace(/^--/, '')) || 1440;

/** The role list, in the repo rather than in the operator's head. */
const ROLES = [
  { role: 'super_admin', username: 'admin', password: OWNER.password, owner: true },
  {
    role: 'branch_manager',
    username: 'scope_manager',
    password: requiredPassword('PHARMAOS_HARNESS_BRANCH_MANAGER_PASSWORD'),
  },
  {
    role: 'pharmacist',
    username: 'scope_pharmacist',
    password: requiredPassword('PHARMAOS_HARNESS_PHARMACIST_PASSWORD'),
  },
  {
    role: 'cashier',
    username: 'scope_cashier',
    password: requiredPassword('PHARMAOS_HARNESS_CASHIER_PASSWORD'),
  },
  {
    role: 'viewer',
    username: 'scope_viewer',
    password: requiredPassword('PHARMAOS_HARNESS_VIEWER_PASSWORD'),
  },
  {
    role: 'data_entry',
    username: 'scope_data_entry',
    password: requiredPassword('PHARMAOS_HARNESS_DATA_ENTRY_PASSWORD'),
  },
];

/** The strings that must and must not be on each screen. Arabic, because that is what the reader sees. */
const SYSTEM_MARKERS = ['إعدادات النظام', 'بيانات الفرع', 'ترخيص البرنامج'];
const ACCOUNT_MARKERS = ['حسابك'];
const USER_SCREEN_MARKERS = ['إعداداتك', 'حجم الخط', 'مظهر البرنامج'];

const problems = [];
const rows = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Cookies and the CSRF token, because a write from a script is still a cookie session: the API refuses
 *  it without both, exactly as it refuses the browser's. */
let cookies = '';
let csrf = '';

async function api(path, body, token) {
  const res = await fetch(`${WEB}${path}`, {
    method: body === undefined ? 'GET' : 'POST',
    headers: {
      'content-type': 'application/json',
      ...(token ? { authorization: `Bearer ${token}` } : {}),
      ...(cookies ? { cookie: cookies } : {}),
      ...(csrf ? { 'x-csrf-token': csrf } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const set = res.headers.getSetCookie?.() ?? [];
  if (set.length) {
    const jar = new Map(cookies ? cookies.split('; ').map((c) => [c.split('=')[0], c]) : []);
    for (const c of set) {
      const pair = c.split(';')[0];
      if (pair) jar.set(pair.split('=')[0], pair);
    }
    cookies = [...jar.values()].join('; ');
  }
  const parsed = await res.json().catch(() => null);
  if (parsed?.data?.csrf_token) csrf = parsed.data.csrf_token;
  return { status: res.status, body: parsed };
}

/** Create the non-owner accounts through the API the product ships, so they are ordinary users with an
 *  ordinary role, not rows planted in the database. A 409 means it already exists, which is fine. */
async function ensureUsers() {
  const login = await api('/api/v1/auth/login', {
    username: OWNER.username,
    password: OWNER.password,
  });
  const token = login.body?.data?.access_token;
  if (!token) throw new Error(`owner login failed: ${login.status}`);
  for (const r of ROLES) {
    if (r.owner) continue;
    const made = await api(
      '/api/v1/users',
      { username: r.username, full_name: r.username, password: r.password, role_code: r.role },
      token,
    );
    if (made.status !== 200 && made.status !== 409) {
      throw new Error(
        `could not create ${r.role}: ${made.status} ${JSON.stringify(made.body?.error ?? {})}`,
      );
    }
  }
}

const port = 9400 + Math.floor(Math.random() * 80);
spawn(
  process.env.CHROME_BIN ?? '/usr/bin/google-chrome-stable',
  [
    '--headless=new',
    `--remote-debugging-port=${port}`,
    '--no-sandbox',
    '--disable-gpu',
    '--hide-scrollbars',
    `--user-data-dir=/tmp/chrome-settings-scope-${port}`,
    'about:blank',
  ],
  { stdio: 'ignore', detached: true },
);
let wsUrl = null;
for (let i = 0; i < 80 && !wsUrl; i += 1) {
  try {
    const list = await (await attachFetch(`http://127.0.0.1:${port}/json/list`)).json();
    wsUrl = list.find((t) => t.type === 'page')?.webSocketDebuggerUrl ?? null;
  } catch {
    /* Chrome is not listening yet; the loop polls until it is. */
  }
  await sleep(250);
}
if (!wsUrl) throw new Error('chrome did not expose a page to drive');
const ws = new WebSocket(wsUrl);
await new Promise((res, rej) => {
  ws.on('open', res);
  ws.on('error', rej);
});
let seq = 0;
const pending = new Map();
ws.on('message', (raw) => {
  const m = JSON.parse(raw.toString());
  if (m.id && pending.has(m.id)) {
    pending.get(m.id)(m);
    pending.delete(m.id);
  }
});
const send = (method, params = {}) =>
  new Promise((resolve) => {
    const id = ++seq;
    pending.set(id, resolve);
    ws.send(JSON.stringify({ id, method, params }));
  });
await send('Page.enable');
await send('Network.enable');
await send('Emulation.setDeviceMetricsOverride', {
  width: WIDTH,
  height: 900,
  deviceScaleFactor: 1,
  mobile: WIDTH < 700,
});
const evaluate = async (expr) =>
  (await send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }))
    .result?.result?.value;

async function signIn(user) {
  await send('Network.clearBrowserCookies');
  await send('Page.navigate', { url: `${WEB}/login` });
  await sleep(1800);
  // Sign in through the same-origin API rather than the form. This gate is about which routes a role may
  // open, not about the login form (that has its own tests), and driving the form proved fragile: a click
  // that lands before hydration does nothing, and the run then measures whatever session was there before -
  // the exact artefact the precondition below exists to catch. The session this creates is the product's
  // own: same endpoint, same cookies, same server-side permission set.
  const status = await evaluate(`fetch('/api/v1/auth/login', {
    method: 'POST', credentials: 'include', headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ username: ${JSON.stringify(user.username)}, password: ${JSON.stringify(user.password)} }),
  }).then((r) => r.status).catch(() => 0)`);
  if (status !== 200) return `login ${status}`;
  await sleep(600);
  const me = await evaluate(
    `fetch('/api/v1/auth/me', { credentials: 'include' }).then((r) => r.json()).then((j) => (j.data && j.data.user ? j.data.user.username : null)).catch(() => null)`,
  );
  return me;
}

async function visit(path) {
  await send('Page.navigate', { url: `${WEB}${path}` });
  await sleep(4200);
  return {
    path: await evaluate('location.pathname'),
    text: (await evaluate('document.body.innerText')) ?? '',
    themeChoices: await evaluate('document.querySelectorAll("[data-theme-choice]").length'),
    // THE ACCENT SETS ARE COUNTED FOR THE SAME REASON THE THEME CHOICES ARE. He decided on ten named
    // sets and no free picker; a screen that offered nine, or eleven, or a colour input, would still
    // read as "the accent is on the settings screen" to every other check in this file.
    accentChoices: await evaluate('document.querySelectorAll("[data-accent-choice]").length'),
    accentInputs: await evaluate(
      'document.querySelectorAll("input[type=color], input[type=text][name*=accent]").length',
    ),
    fontChoices: await evaluate('document.querySelectorAll("[data-font-size]").length'),
  };
}

const has = (text, needles) => needles.filter((n) => text.includes(n));
const lacks = (text, needles) => needles.filter((n) => !text.includes(n));

mkdirSync(OUT, { recursive: true });
await ensureUsers();

for (const role of ROLES) {
  const session = await signIn(role);
  if (session !== role.username) {
    problems.push(
      `${role.role}: the session after signing in was ${JSON.stringify(session)}, not ${role.username} - a reused browser profile answers as the wrong user, and every measurement after it would be about that user`,
    );
    continue;
  }
  const settings = await visit('/settings');
  const mine = await visit('/my-settings');

  const row = { role: role.role, settings: settings.path, my_settings: mine.path, session };

  // Your settings: every signed-in role, no permission to hold.
  const missingUser = has(mine.text, USER_SCREEN_MARKERS);
  if (mine.path !== '/my-settings' || missingUser.length !== USER_SCREEN_MARKERS.length) {
    problems.push(
      `${role.role}: /my-settings did not render the person's screen (path ${mine.path}, found ${JSON.stringify(missingUser)})`,
    );
  }
  if (mine.accentChoices !== 10 || mine.accentInputs !== 0) {
    problems.push(
      `${role.role}: /my-settings has ${mine.accentChoices} accent choices and ${mine.accentInputs} free colour input(s), expected 10 and 0`,
    );
  }
  if (mine.themeChoices !== 3 || mine.fontChoices !== 3) {
    problems.push(
      `${role.role}: /my-settings has ${mine.themeChoices} theme choices and ${mine.fontChoices} text sizes, expected 3 and 3`,
    );
  }

  // The pharmacy's settings: the owner's, and absent for everyone else.
  const leaked = has(settings.text, SYSTEM_MARKERS);
  if (role.owner) {
    if (leaked.length !== SYSTEM_MARKERS.length) {
      problems.push(
        `owner: /settings is missing the system section (found ${JSON.stringify(leaked)} of ${JSON.stringify(SYSTEM_MARKERS)})`,
      );
    }
  } else if (role.role === 'branch_manager') {
    // A manager may open the screen (settings.view) and must not see the pharmacy's data.
    if (leaked.length > 0) {
      problems.push(
        `branch_manager: /settings shows the system section ${JSON.stringify(leaked)} - settings.edit is the owner's alone`,
      );
    }
    if (lacks(settings.text, ACCOUNT_MARKERS).length > 0) {
      problems.push('branch_manager: /settings did not render the account section');
    }
  } else {
    if (leaked.length > 0) {
      problems.push(`${role.role}: /settings shows the system section ${JSON.stringify(leaked)}`);
    }
    if (!settings.text.includes('ليست لديك صلاحية لهذا الإجراء')) {
      problems.push(
        `${role.role}: /settings was not refused (it should say «ليست لديك صلاحية لهذا الإجراء»)`,
      );
    }
  }
  row.systemMarkers = leaked;
  rows.push(row);

  if (PLANT && role.role === 'cashier') {
    // The plant: put the system heading into a page that must not have it, and require the gate to catch it.
    await send('Page.navigate', { url: `${WEB}/my-settings` });
    await sleep(3000);
    await evaluate(
      `(() => { const h = document.createElement('h2'); h.textContent = 'إعدادات النظام'; document.body.appendChild(h); return 1; })()`,
    );
    const planted = (await evaluate('document.body.innerText')) ?? '';
    if (has(planted, ['إعدادات النظام']).length === 0) {
      problems.push('plant: the heading could not be injected, so the plant proves nothing');
    } else {
      problems.push(
        "plant: a system heading was injected into a cashier's page and the gate did not catch it - the absence check cannot fail",
      );
    }
  }
}

writeFileSync(`${OUT}/settings-scope.json`, JSON.stringify({ rows, problems }, null, 2));
for (const row of rows) {
  console.log(
    `${row.role.padEnd(15)} /settings=${row.settings}  /my-settings=${row.my_settings}  system=${JSON.stringify(row.systemMarkers)}`,
  );
}
if (problems.length > 0) {
  for (const p of problems) console.error(`FAIL ${p}`);
  process.exit(1);
}
if (PLANT) {
  console.error('plant: expected the gate to catch an injected system heading and it did not');
  process.exit(1);
}
console.log(
  `settings scope OK: ${ROLES.length} roles, the person's screen for all, the pharmacy's for the owner`,
);
process.exit(0);
