"""
Usage:
  pixie16-parameter-scan [--slots <slots>] <settingfile> (<parameter> <module> <channel> <start> <stop> <step>)...
  pixie16-parameter-scan --list-parameters
  pixie16-parameter-scan (-h | --help)
  pixie16-parameter-scan --version

Loads the settingfile and then scans one or two pixie16 parameters.

For time parameters (unit us in --list-parameters), start, stop and
step are given in ns and will be converted to us internally. All other
parameters are used as given. <module> is the module number (0, 1, ...),
not the slot.

Live 1D and 2D plots are being displayed and the images, settings and
statistics are saved in the current directory.

Options:
  -h --help          Show this help.
  --version          Show the version of pypixie16.
  --list-parameters  Print a list of all possible parameters.
  --slots <slots>    Comma separated slots of the pixie16 modules [default: 2]

"""

import docopt

from pixie16.cli import version_text
import sys


def main(argv: list[str] | None = None) -> None:
    commands = docopt.docopt(__doc__, argv=argv, version=version_text())

    # only import now, since some of the imports take some time
    # this way the command line feels a bit faster
    from pixie16 import scan as pxscan
    from pixie16 import control as pxcontrol
    from pixie16.config import ConfigError
    from pixie16.C_library_sdk import BootError

    from pathlib import Path
    import datetime

    if commands["--list-parameters"]:
        print("name                 unit          DPS name")
        print("-------------------------------------------")
        for n, u, dps in pxscan.PARAMETERS:
            uu = f"[{u}]"
            print(f"{n:20} {uu:13} {dps:20}")
        return

    N = len(commands["<channel>"])
    if N not in [1, 2]:
        print("Only 1d and 2d scans are implemented")
        sys.exit(1)

    try:
        slots = [int(x) for x in commands["--slots"].split(",")]
        parameters = [
            pxscan.ScanParameter(
                name=commands["<parameter>"][i],
                module=int(commands["<module>"][i]),
                channel=int(commands["<channel>"][i]),
                start=float(commands["<start>"][i]),
                stop=float(commands["<stop>"][i]),
                step=float(commands["<step>"][i]),
            )
            for i in range(N)
        ]
        for p in parameters:
            pxscan.check_parameter_name(p.name)
            p.range()
    except ValueError as e:
        print(f"[Error] {e}")
        sys.exit(1)

    settingfile = Path(commands["<settingfile>"])
    if not settingfile.is_file():
        print(f"[Error] cannot find setting file {settingfile}")
        sys.exit(1)

    today = f"{datetime.datetime.now():%Y-%m-%d}"
    datadir = Path(".")

    # Initialize System, load config file
    try:
        pxcontrol.init_and_boot(modules=slots)
    except (ConfigError, BootError) as e:
        print(f"[Error] {e}")
        sys.exit(1)
    pxcontrol.write_settings_from_file(settingfile)

    # Run info
    dwelltime = 1  # in seconds

    # Write Run Time
    for i, _ in enumerate(pxcontrol.module_list):
        tmp = pxcontrol.set_run_time(dwelltime, i)
        print(f"Run Time: {tmp}")

    run = 0
    for f in datadir.glob(f"{today}-scan-*.png"):
        parts = f.name.split("-")
        try:
            current_run = int(parts[-1][:-4])
        except ValueError:
            continue
        if current_run >= run:
            run = current_run + 1
    print(f"Run: {run}")

    plot_data = datadir / f"{today}-scan-{run:03d}.png"

    if N == 1:
        title = f"1d-Scan using {settingfile}"
        pxscan.parameter_scan_1d(parameters[0], title=title, savefile=plot_data)
    else:
        title = f"2d-Scan using {settingfile}"
        pxscan.parameter_scan_2d(
            parameters[0], parameters[1], title=title, savefile=plot_data
        )

    newfile = datadir / f"{today}-scan-{run:03d}-setting.json"
    pxcontrol.save_settings_to_json(newfile)
    newfile = datadir / f"{today}-scan-{run:03d}-stats.json"
    pxcontrol.save_stats_to_json(newfile)

    pxcontrol.end_run()
    pxcontrol.exit_system()


if __name__ == "__main__":
    main()
