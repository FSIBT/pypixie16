"""Read a list-mode file and plot the energy spectrum of each channel."""

from importlib.resources import files

import matplotlib.pyplot as plt

import pixie16.read

# a short recording with two channels that comes with pypixie16
filename = files("pixie16") / "data" / "dummy-list-mode-data.bin"

data = pixie16.read.read_list_mode_data(filename)
print(data[["channel", "timestamp", "energy"]].head())

for channel, events in data.groupby("channel"):
    plt.hist(
        events["energy"],
        bins=400,
        range=(0, 32_000),
        histtype="step",
        label=f"Channel {channel}: {len(events)} events",
    )
plt.xlabel("Energy (ADC units)")
plt.ylabel("Counts")
plt.legend()
plt.show()
