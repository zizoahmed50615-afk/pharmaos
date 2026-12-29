# Dependency policy

Three rules, and what happens when one is broken.

## 1. Exact pins

Every dependency is pinned to an exact version: `==` in `apps/api/pyproject.toml`,
an exact string (no `^`, no `~`) in every `package.json`. A range means two builds
of the same commit can ship different code.

## 2. The Python graph is hash-pinned

`apps/api/requirements.lock` is the whole resolved graph (transitive included)
with a sha256 for every artifact, generated with:

    uv pip compile pyproject.toml --universal --generate-hashes --python-version 3.12 -o requirements.lock

`--universal` is not optional. Without it uv resolves for the machine it runs on, so a
lock generated on Linux carries no markers and pins Linux-only packages unconditionally:
`uvloop` (from `uvicorn[standard]`) has no Windows wheel, so the Windows build could not
install the lock at all. With `--universal` the markers are part of the lock - uvloop and
jeepney/secretstorage are excluded off Linux, pywin32-ctypes is included on Windows - and the
same file installs on both. Versions do not move when you regenerate this way: uv keeps the
pins already in the output file and only adds the markers.

The installer installs it with `pip install --require-hashes -r requirements.lock`
and then `pip install --no-deps -e apps/api`, so a re-uploaded, swapped or
tampered package fails the build instead of shipping. Regenerate the lockfile
whenever a pin changes, in the same commit as the pin.

The node side is hash-pinned by `pnpm-lock.yaml` with `pnpm install --frozen-lockfile`
in CI.

## 3. Advisories are checked on every change

`tools/dependency_scan.py` asks OSV about two sets: the direct Python pins (they
all ship in the API binary) and every npm package reachable from a workspace's
runtime `dependencies` (what ships in the web bundle and the desktop app). Dev
and build tooling is reported but never fails the build: a dev-only transitive
should not block a release, and a gate that cries wolf gets ignored.

It runs as a CI step. The call is one batched request to api.osv.dev, so it costs
about a second; if the network is unavailable it exits 2 and the step is skipped
with a warning rather than reporting a pass, because an unreachable advisory
service is not evidence of safety.

## What happens when the scan finds something

1. Does it ship? Runtime dependency, or dev/build only. Dev-only: note it and
   move on.
2. Is it reachable? Read the advisory's affected ranges and the API surface it
   names. A HIGH advisory in code we never call is still worth bumping, but it is
   not an incident.
3. Can it be fixed inside the current major? Bump, regenerate the lockfile, run
   the tests that touch the area, commit together.
4. Does it need a major? Do not force it in a security commit. Record it here,
   open the upgrade as its own change, and keep the tree green in the meantime.
