"""Direct execution entrypoint for python -m datascrap."""

import sys
from datascrap.cli import main

if __name__ == "__main__":
    sys.exit(main())
