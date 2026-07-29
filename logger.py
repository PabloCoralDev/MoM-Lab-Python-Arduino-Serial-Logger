#!/usr/bin/env python3
"""
strain_logger.py — live serial -> CSV logger for the 3-channel quarter-bridge sketch.

Reads lines like:   SG1:123.45 SG2:67.89 SG3:10.11
(and optionally:    raw1:5 raw2:3 raw3:2 SG1:... SG2:... SG3:...  when SHOW_RAW=true)
and appends each parsed sample to a CSV as it arrives, flushing every row so the
file is safe even if the script is killed mid-run.

Usage:
    pip3 install pyserial
    python3 strain_logger.py

Everything you'd change is in CONFIG below.
"""

import csv
import os
import sys
import time
from datetime import datetime

import serial                    # from the 'pyserial' package
from serial.tools import list_ports

# ----------------------------- CONFIG ---------------------------------------
PORT = None          # None = auto-detect a cu.usbmodem*/cu.usbserial* port.
                     # Or hard-code it, e.g. "/dev/cu.usbmodem14201"
BAUD = 9600          # MUST match Serial.begin(9600) in the sketch
CSV_PATH = None      # None = auto-name like strain_2026-07-29_14-30-05.csv
# ----------------------------------------------------------------------------


def find_port():
    """Pick a likely Arduino serial port on macOS, preferring cu.* over tty.*.

    On macOS a board appears as BOTH /dev/tty.usbmodemXXXX and /dev/cu.usbmodemXXXX.
    We want cu.* because tty.* blocks on open() waiting for the DCD line.
    """
    candidates = []
    for p in list_ports.comports():
        dev = p.device
        if "usbmodem" in dev or "usbserial" in dev or "wchusbserial" in dev:
            candidates.append(dev)

    if not candidates:
        sys.exit(
            "No usbmodem/usbserial port found.\n"
            "  - Is the Uno plugged in and not held open by the Arduino Serial Monitor?\n"
            "  - List them yourself with:  ls /dev/cu.*\n"
            "  - Then set PORT = \"/dev/cu.usbmodemXXXX\" at the top of this file."
        )

    # Prefer the cu.* node; fall back to whatever we found.
    cu = [d for d in candidates if "/cu." in d]
    chosen = cu[0] if cu else candidates[0]
    if len(candidates) > 1:
        print(f"Multiple ports found {candidates}; using {chosen}. "
              f"Set PORT explicitly if that's wrong.")
    return chosen


def parse_line(line):
    """Turn 'SG1:12.3 SG2:4.5 SG3:6.7' into {'SG1':12.3,'SG2':4.5,'SG3':6.7}.

    Splits on whitespace, then on ':', so column order/extra raw fields don't matter.
    Returns None if the line has no valid key:value float pairs (e.g. boot garbage).
    """
    out = {}
    for tok in line.split():
        if ":" not in tok:
            continue
        key, _, val = tok.partition(":")
        try:
            out[key] = float(val)
        except ValueError:
            continue          # non-numeric token -> skip it
    return out or None


def column_order(keys):
    """Deterministic CSV column order regardless of dict insertion order."""
    preferred = ["SG1", "SG2", "SG3", "raw1", "raw2", "raw3"]
    ordered = [k for k in preferred if k in keys]
    extras = sorted(k for k in keys if k not in preferred)   # anything unexpected
    return ordered + extras


def main():
    port = PORT or find_port()
    csv_path = CSV_PATH or datetime.now().strftime("strain_%Y-%m-%d_%H-%M-%S.csv")

    print(f"Opening {port} @ {BAUD} baud ...")
    # timeout=1 so readline() returns periodically and Ctrl-C stays responsive.
    # Opening the port toggles DTR, which resets the Uno -> your 3 s tare runs now.
    ser = serial.Serial(port, BAUD, timeout=1)

    f = open(csv_path, "w", newline="")
    writer = csv.writer(f)

    data_cols = None          # locked in from the first real data row
    header_written = False
    tared = False
    row_count = 0
    t0 = None                 # elapsed clock starts at the first logged row

    print(f"Logging to {csv_path}. Waiting for board... (Ctrl-C to stop)\n")
    try:
        while True:
            raw = ser.readline()
            if not raw:
                continue                       # timeout tick, no data
            line = raw.decode("utf-8", errors="ignore").strip()
            if not line:
                continue

            if line == "tare":
                tared = True
                print("[board tared — start loading the specimen]")
                continue

            sample = parse_line(line)
            if sample is None:
                continue                       # boot noise / partial line

            # Lock the schema on the first good row.
            if data_cols is None:
                data_cols = column_order(sample.keys())

            if not header_written:
                writer.writerow(["host_time_iso", "elapsed_s"] + data_cols)
                header_written = True

            now = time.time()
            if t0 is None:
                t0 = now
            elapsed = round(now - t0, 3)
            ts = datetime.now().isoformat(timespec="milliseconds")

            # Use .get so a dropped field becomes "" rather than crashing.
            row = [ts, elapsed] + [sample.get(c, "") for c in data_cols]
            writer.writerow(row)
            f.flush()
            os.fsync(f.fileno())               # force to disk every sample

            row_count += 1
            # Light console echo so you can see it's alive.
            live = "  ".join(f"{c}={sample.get(c, '')}" for c in data_cols)
            print(f"\r[{row_count:>6}] {live}      ", end="", flush=True)

    except KeyboardInterrupt:
        print("\n\nStopped.")
    finally:
        ser.close()
        f.close()
        note = "" if tared else "  (note: never saw a 'tare' line — check wiring/reset)"
        print(f"Wrote {row_count} rows to {csv_path}{note}")


if __name__ == "__main__":
    main()