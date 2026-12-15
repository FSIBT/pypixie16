"""pixie16-binary-browser for *.bin files.

Usage:
  pixie16-binary-browser [<filename>]
  pixie16-binary-browser --version

Options:
  --version  Show the version of pypixie16.

"""

from docopt import docopt

from pixie16.cli import version_text


def main(argv: list[str] | None = None):
    commands = docopt(__doc__, argv=argv, version=version_text())

    from pathlib import Path
    import sys

    from pixie16.ui import BinaryApp, QApplication

    filename = commands["<filename>"]
    filename = Path(filename) if filename else None
    if filename and not filename.exists():
        print(f"[Error] Cannot find file {filename}")
        sys.exit(1)

    app = QApplication([])
    ex = BinaryApp(app)
    if filename:
        ex.open_file(filename)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
