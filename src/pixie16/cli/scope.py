"""
Pixie16 Scope - Real-time visualization and parameter control for PIXIE-16 modules

Usage:
  pixie16-scope [--dummy] [--slot <N>] [--channels <list>]
  pixie16-scope (-h | --help)
  pixie16-scope --version

Options:
  -h --help          Show this help.
  --version          Show the version of pypixie16.
  --dummy            Use dummy data for testing without hardware
  --slot <N>         Physical slot of the module in the PXI crate [default: 2]
  --channels <list>  Comma separated channels to display [default: 0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15]
"""

from docopt import docopt

from pixie16.cli import version_text


def main(argv: list[str] | None = None):
    import sys
    import traceback

    commands = docopt(__doc__, argv=argv, version=version_text())

    try:
        slot = int(commands["--slot"])
    except ValueError:
        print("Error: Invalid slot number")
        sys.exit(1)

    # Parse channels
    try:
        channels = [int(ch.strip()) for ch in commands["--channels"].split(",")]
    except ValueError:
        print("Error: Invalid channel list format")
        sys.exit(1)

    from pixie16.ui import PixieScopeApp, QApplication

    # Create QApplication
    app = QApplication(sys.argv)
    app.setApplicationName("PIXIE-16 Scope")

    def exception_hook(exctype, value, traceback_obj):
        print(f"Unhandled exception: {exctype.__name__}: {value}")

        traceback.print_exception(exctype, value, traceback_obj)

    sys.excepthook = exception_hook

    # Print startup info
    if commands["--dummy"]:
        print("Starting PIXIE-16 Scope in DUMMY MODE")
        print(f"  - Will simulate PIXIE-16 in slot {slot}")
    else:
        print("Starting PIXIE-16 Scope with REAL HARDWARE")
        print(f"  - Physical slot: {slot}")
        print(f"  - Channels: {channels}")

    window = None
    try:
        window = PixieScopeApp(
            dummy_mode=commands["--dummy"], physical_slot=slot, channels=channels
        )
        window.show()

        print("\n" + "=" * 60)
        print("PIXIE-16 Scope is ready!")
        print("Usage:")
        print("  - Select mode: List Mode or MCA Mode")
        print("  - Click Start to begin acquisition")
        print("  - Use parameter controls to adjust settings")
        print("  - Click Stop to end acquisition")
        print("=" * 60 + "\n")

        # Run the application
        exit_code = app.exec()

        print("Application exited cleanly")
        sys.exit(exit_code)

    except KeyboardInterrupt:
        print("\nKeyboard interrupt received...")
        if window:
            window.manual_shutdown()
        sys.exit(0)

    except Exception as e:
        print(f"Fatal error: {e}")
        traceback.print_exc()

        if window:
            try:
                window.manual_shutdown()
            except:
                pass
        sys.exit(1)


if __name__ == "__main__":
    main()
