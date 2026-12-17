#!/usr/bin/env python3
"""Boot the Forge dedicated server (with FTB Quests + patched quest SNBTs),
wait until it reports 'Done', run a console command, then stop it cleanly.

The upstream quest book references items/tasks from many mods of the full
pack that are intentionally not installed here, so some warnings about
missing content in the log are expected and only reported. Hard failures:
server never reaches 'Done', crashes, FTB Quests mod never loads, console
command ignored, or no clean shutdown sequence in the log.

Key findings are also emitted as GitHub annotations (::error::/::warning::)
so they can be read via the check-runs API without downloading logs.
"""
import argparse
import pathlib
import re
import subprocess
import sys
import threading
import time

MARKER = "RU_PACK_SERVER_OK"


def ann(kind, title, msg):
    msg = str(msg).replace('%', '%25').replace('\r', ' ').replace('\n', ' ')[:900]
    title = str(title).replace('%', '%25').replace('\r', ' ').replace('\n', ' ')[:200]
    print(f"::{kind} title={title}::{msg}")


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
        ann("error", "server install missing", f"{run_sh} not found")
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
    killed_after_stop = False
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
            exit_code = proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            print("server did not exit within 90s after stop, killing")
            killed_after_stop = True
            proc.kill()
            exit_code = proc.wait(timeout=30)
    else:
        print(f"FAIL: server did not reach 'Done' within {args.timeout}s")
        proc.kill()
        exit_code = proc.wait(timeout=30)

    time.sleep(1)  # let reader thread drain remaining lines
    pathlib.Path(args.log).write_text("".join(lines), encoding="utf-8")
    log = "".join(lines)

    failures = []
    if not started:
        failures.append("dedicated server never reached 'Done'")
    if MARKER not in log:
        failures.append("console marker command was not executed/logged")
    if "ftbquests" not in log.lower():
        failures.append("FTB Quests mod does not appear in the server log "
                        "(wrong jar without mods.toml?)")
    clean_stop = "Stopping the server" in log
    if started and not clean_stop:
        failures.append("no clean shutdown sequence ('Stopping the server') in log")
    if exit_code not in (0, None) and not (killed_after_stop and clean_stop):
        failures.append(f"server exit code {exit_code}, expected 0")

    ftb_lines = [l.rstrip() for l in lines if "ftbquests" in l.lower()]
    warn = [l for l in ftb_lines
            if re.search(r"(?i)(fail|exception|error|warn.*(missing|not found|unknown))", l)]
    err_lines = [l.rstrip() for l in lines
                 if re.search(r"(ERROR|FATAL|Exception|Caused by:)", l)]

    print(f"INFO: ftbquests log lines={len(ftb_lines)}, "
          f"ftbquests warn/error lines={len(warn)}, total error-ish lines={len(err_lines)}")
    for l in warn[:15]:
        print("  WARN:", l[:300])
    if warn:
        ann("warning", f"ftbquests warnings ({len(warn)})",
            " | ".join(w[:180] for w in warn[:4]))

    if failures:
        for f in failures:
            print(f"FAIL: {f}")
            ann("error", "server check failed", f)
        tail = [l.strip() for l in lines[-12:] if l.strip()]
        ann("error", "server log tail",
            " ⏎ ".join(t[:160] for t in tail))
        if err_lines:
            ann("error", "server error lines",
                " | ".join(e[:180] for e in err_lines[:4]))
        print(f"full log saved to {args.log}")
        return 1

    ann("notice", "SERVER CHECK PASSED",
        f"ftbquests lines={len(ftb_lines)}, warn={len(warn)}, "
        f"killed_after_stop={killed_after_stop}")
    print("SERVER CHECK PASSED: Forge dedicated server with FTB Quests booted, "
          "executed console command and stopped cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
