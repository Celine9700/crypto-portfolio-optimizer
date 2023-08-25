from pathlib import Path
import subprocess

import numpy as np

ROOT = Path(__file__).parent
LOTS = 10 ** 6
UNITS = 10 ** 8
SMALLEST = 1e-4          # trades under 1 bp of equity are skipped
MAINTENANCE = 0.05       # assumed maintenance margin, share of the short's mark value


def executable():
    for name in ("build/ledger.exe", "build/ledger"):
        if (ROOT / name).exists():
            return ROOT / name
    raise FileNotFoundError("Build the ledger first: cmake -S . -B build && cmake --build build")


def ledger_lines(events, folder, name="events", maintenance=MAINTENANCE):
    """Run the C++ book on the events and return its printed lines."""
    path = Path(folder) / f"{name}.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(events) + "\n", encoding="ascii")
    done = subprocess.run([str(executable()), str(path), str(round(maintenance * UNITS))], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(done.stderr)
    return done.stdout.splitlines()
