"""pixie16-coincidence  helps setting up coincidence modes

Usage:
  pixie16-coincidence [<setting_filename>]
  pixie16-coincidence --version

Options:
  --version  Show the version of pypixie16.

"""

from docopt import docopt

from pixie16.cli import version_text


def main():
    commands = docopt(__doc__, version=version_text())

    from pathlib import Path
    import sys

    from pixie16.ui import CoincidenceApp, QApplication

    filename = commands["<setting_filename>"]
    filename = Path(filename) if filename else None
    if filename and not filename.exists():
        print(f"[Error] Cannot find file {filename}")
        sys.exit(1)

    app = QApplication([])
    ex = CoincidenceApp(app)
    if filename:
        ex.open_file(filename)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
