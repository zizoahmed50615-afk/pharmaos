"""Emit the exact pin set as a PowerShell block, from checked-in declarations only.

Two sources, both in the repository:
  apps/api/requirements.lock      the hash-pinned runtime set
  tools/qa-env.ps1 Get-QaDevPins  the dev and build pins priming adds on top

The block is embedded in the probe workflow so the job needs no checkout, no
token and no network: a workflow that fetches its own inputs over REST is what
failed with a 401 last time.
"""
import re, sys, pathlib

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else '.')
lock = (root / 'apps/api/requirements.lock').read_text(encoding="utf-8")
qa = (root / 'tools/qa-env.ps1').read_text(encoding="utf-8")

pins = {}
for m in re.finditer(r'^\s*([A-Za-z0-9_.\-]+)\s*==\s*([^\s;\\]+)(.*)$', lock, re.M):
    if ';' in m.group(3):
        continue
    pins.setdefault(m.group(1).lower(), m.group(2))

dev = re.search(r'function Get-QaDevPins.*?return @\((.*?)\)', qa, re.S)
if not dev:
    raise SystemExit('Get-QaDevPins not found: the dev pins have no checked-in home')
for spec in re.findall(r"'([^']+)'", dev.group(1)):
    name, _, version = spec.partition('==')
    pins[name.strip().lower()] = version.strip()

# The build tools priming installs without a pin; counted so the total matches
# what tools/qa-env.ps1 actually needs on the machine.
for tool in ('setuptools', 'wheel', 'pip'):
    pins.setdefault(tool, 'any')

print(f'# generated from apps/api/requirements.lock and tools/qa-env.ps1 Get-QaDevPins')
print(f'# {len(pins)} pins')
print('$pins = [ordered]@{')
for name in sorted(pins):
    print(f"    '{name}' = '{pins[name]}'")
print('}')
print(f'Write-Host ("pins to cover: {{0}}" -f $pins.Count)')
