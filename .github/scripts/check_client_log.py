#!/usr/bin/env python3
"""Assert that the headless Minecraft client actually booted with our pack:
user set (offline), resource packs reloaded including the RU pack, FTB
Quests mod loaded, and the sound engine (post-loading milestone) started.
"""
import argparse
import pathlib
import sys


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--screenshot", nargs="*", default=[])
    args = ap.parse_args()

    log_path = pathlib.Path(args.log)
    if not log_path.exists():
        print(f"FAIL: client log not found: {log_path}")
        return 1
    log = log_path.read_text(encoding="utf-8", errors="replace")

    checks = {
        "user was set (offline launch)": "Setting user:",
        "resource manager reloaded": "Reloading ResourceManager",
        "RU resource pack enabled": "file/ProjectInfinityRU",
        "FTB Quests mod present": "ftbquests",
        "reached main menu (sound engine started)": "Sound engine started",
    }
    failures = []
    for label, needle in checks.items():
        if needle in log:
            print(f"OK: {label}")
        else:
            failures.append(label)
            print(f"FAIL: {label} (missing {needle!r} in log)")

    for shot in args.screenshot:
        p = pathlib.Path(shot)
        if p.exists() and p.stat().st_size > 10000:
            print(f"OK: screenshot {shot} ({p.stat().st_size} bytes)")
        else:
            failures.append(f"screenshot {shot}")
            print(f"FAIL: screenshot {shot} missing or too small")

    if failures:
        print("CLIENT CHECK FAILED:", failures)
        return 1
    print("CLIENT CHECK PASSED: Minecraft 1.20.1 client booted headless with "
          "FTB Quests and the RU pack enabled")
    return 0


if __name__ == "__main__":
    sys.exit(main())
