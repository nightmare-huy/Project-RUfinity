#!/usr/bin/env python3
"""Boot the Forge dedicated server (with FTB Quests + upstream quest SNBTs),
wait until it reports 'Done', run a console command, then stop it cleanly.

The upstream quest book references items/tasks from many mods of the full
pack that are intentionally not installed here, so some warnings about
missing content in the log are expected and only reported. Hard failures:
server never reaches 'Done', crashes, ignores stop, or ignores console.
"""
import argparse
import pathlib
import re
import subprocess
import sys
import threading
import time

MARKER = "RU_PACK_SERVER_OK"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="server")
    ap.add_argument("--timeout", type=int, default=420)
    ap.add_argument("--log", default="server-check.log")
    args = ap.parse_args()

    server_dir = pathlib.Path(args.dir)
    run_sh = server_dir / "run.sh"
    if not run_sh.exists():
        print(f"FAIL: {run_sh} not found (Forge server install step failed?)")
        return 1

    print(f"Starting server in {server_dir} (timeout {args.timeout}s) ...")
    proc = subprocess.Popen(
        ["bash", "run.sh"],
        cwd=server_dir,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    lines = []
    done = threading.Event()

    def reader():
        for line in proc.stdout:
            lines.append(line)
            sys.stdout.write(line)
            sys.stdout.flush()
            if "Done (" in line:
                done.set()

    t = threading.Thread(target=reader, daemon=True)
    t.start()

    started = done.wait(timeout=args.timeout)
    exit_code = None
    if started:
        print("SERVER REACHED 'Done' — sending console marker + stop")
        time.sleep(2)
        try:
            proc.stdin.write(f"say {MARKER}\n")
            proc.stdin.flush()
            time.sleep(2)
            proc.stdin.write("stop\n")
            proc.stdin.flush()
        except BrokenPipeError:
            pass
        try:
            exit_code = proc.wait(timeout=120)
        except subprocess.TimeoutExpired:
            print("server did not stop in 120s, killing")
            proc.kill()
            exit_code = proc.wait(timeout=30)
    else:
        print(f"FAIL: server did not reach 'Done' within {args.timeout}s")
        proc.kill()
        exit_code = proc.wait(timeout=30)

    pathlib.Path(args.log).write_text("".join(lines), encoding="utf-8")
    log = "".join(lines)

    failures = []
    if not started:
        failures.append("dedicated server never reached 'Done'")
    if exit_code != 0:
        failures.append(f"server exit code {exit_code}, expected 0")
    if MARKER not in log:
        failures.append("console marker command was not executed/logged")
    if "ftbquests" not in log.lower():
        failures.append("FTB Quests mod does not appear in the server log")

    warn = [l.rstrip() for l in lines
            if re.search(r"(?i)ftbquests.*(fail|exception|error)", l)]
    if warn:
        print(f"INFO: {len(warn)} ftbquests-related error lines (expected: "
              f"upstream quests reference mods not installed in CI):")
        for l in warn[:20]:
            print("  ", l[:300])

    if failures:
        for f in failures:
            print(f"FAIL: {f}")
        print(f"full log saved to {args.log}")
        return 1
    print("SERVER CHECK PASSED: Forge dedicated server with FTB Quests booted, "
          "executed console command and stopped cleanly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
