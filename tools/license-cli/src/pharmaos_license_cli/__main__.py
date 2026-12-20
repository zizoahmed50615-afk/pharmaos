import sys

from pharmaos_license_cli.cli import main

if __name__ == "__main__":
    # `python -m` used to drop the exit code, so a refused `verify` or a
    # "DO NOT retire" answered 0 to a script. The console entry point always
    # propagated it; this makes both paths agree.
    sys.exit(main())
