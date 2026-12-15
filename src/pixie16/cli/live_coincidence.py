"""pixie16-live-coincidence: live view of coincidence data (not available yet).

Usage:
  pixie16-live-coincidence
  pixie16-live-coincidence (-h | --help)
  pixie16-live-coincidence --version

Options:
  -h --help  Show this help.
  --version  Show the version of pypixie16.

The live coincidence viewer is not available yet. Its prototype
(pixie16.ui.coincidence.app_live) only replayed a fixed data file and
was removed. For live data use the "Coincidence Logic" tab in
pixie16-scope; to set up coincidences from a setting file use
pixie16-coincidence.

"""

import sys

from docopt import docopt

from pixie16.cli import version_text

NOT_AVAILABLE = (
    "pixie16-live-coincidence is not available yet. "
    "Use the 'Coincidence Logic' tab in pixie16-scope for live data, "
    "or pixie16-coincidence to set up coincidences from a setting file."
)


def main(argv: list[str] | None = None) -> None:
    docopt(__doc__, argv=argv, version=version_text())
    print(NOT_AVAILABLE, file=sys.stderr)
    sys.exit(1)


if __name__ == "__main__":
    main()
