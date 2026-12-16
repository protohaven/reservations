"""Run a resource adapter by name."""

import sys

from .airtable import main as airtable_main

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "airtable":
        sys.argv = [sys.argv[0], *sys.argv[2:]]
        raise SystemExit(airtable_main())
    raise SystemExit(airtable_main())
