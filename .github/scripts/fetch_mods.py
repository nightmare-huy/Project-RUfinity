#!/usr/bin/env python3
"""Download FTB Quests and its dependencies for Minecraft 1.20.1 (Forge)
from Modrinth into the given output directory.

FTB Quests itself is pinned to the 2001.4.22 line (the version shipped
with Project Infinity 0.1) when such a version is available for 1.20.1;
dependencies use the newest published 1.20.1 Forge builds.

 HTTP is done via curl: it is present on GitHub runners and avoids any
TLS-fingerprint based filtering that some CDNs apply to scripted clients.
"""
import argparse
import json
import pathlib
import subprocess
import time

API = "https://api.modrinth.com/v2"
# Modrinth requires a descriptive User-Agent: "<app>/<version> (<contact>)"
UA = "Project-RUfinity-CI/1.0 (nightmare-huy@users.noreply.github.com)"

# (modrinth slug, preferred version_number prefix or None)
PROJECTS = [
    ("ftb-quests", "2001.4.22"),
    ("ftb-library", None),
    ("ftb-teams", None),
    ("architectury", None),
]


def run_curl(args, what):
    print(f"curl {' '.join(args)}", flush=True)
    proc = subprocess.run(args, capture_output=True, text=True, timeout=600)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[:2000]
        raise SystemExit(f"{what} failed (curl exit {proc.returncode}):\n{err}")
    return proc.stdout


def get_json(url: str):
    out = run_curl([
        "curl", "-fsSL", "--retry", "3", "--retry-all-errors",
        "--retry-delay", "3", "-A", UA, "-H", "Accept: application/json",
        url,
    ], what=f"GET {url}")
    return json.loads(out)


def download(url: str, dest: pathlib.Path):
    tmp = dest.with_suffix(dest.suffix + ".part")
    run_curl([
        "curl", "-fL", "-sS", "--retry", "3", "--retry-all-errors",
        "--retry-delay", "3", "-A", UA, "-o", str(tmp), url,
    ], what=f"download {url}")
    tmp.rename(dest)
    if dest.stat().st_size == 0:
        raise SystemExit(f"downloaded empty file: {dest}")


def pick_version(versions, prefer_prefix):
    cands = [v for v in versions if v.get("version_type") != "alpha"] or versions
    if prefer_prefix:
        preferred = [v for v in cands
                     if (v.get("version_number") or "").startswith(prefer_prefix)]
        if preferred:
            cands = preferred
    cands.sort(key=lambda v: v.get("date_published", ""), reverse=True)
    return cands[0]


PROBE_URLS = [
    "https://maven.ftb.dev/releases/dev/ftb/mods/ftb-quests/",
    "https://maven.ftb.dev/releases/dev/ftb/mods/ftb-library/",
    "https://maven.ftb.dev/releases/dev/ftb/mods/ftb-teams/",
    "https://maven.ftb.dev/releases/dev/ftb/mods/ftb-quests/2001.4.22/",
    "https://maven.architectury.dev/dev/architectury/architectury-forge/maven-metadata.xml",
    "https://maven.architectury.dev/dev/architectury/architectury-forge/",
]


def probe() -> int:
    """Fetch candidate maven listings; print versions (2001.*) and jar hrefs."""
    import re
    for url in PROBE_URLS:
        proc = subprocess.run(
            ["curl", "-sS", "-A", UA, "-w", "\nHTTP:%{http_code}", url],
            capture_output=True, text=True, timeout=180)
        out = proc.stdout or ""
        body, _, status = out.partition("\nHTTP:")
        err = (proc.stderr or "").strip()[:200]
        print(f"PROBE {url} -> HTTP:{status.strip()} exit={proc.returncode} err={err!r} len={len(body)}",
              flush=True)
        vers = re.findall(r"<version>([^<]+)</version>", body)
        v2001 = [v for v in vers if v.startswith("2001.")]
        if v2001:
            print(f"  metadata 2001.* versions ({len(v2001)}): {v2001[:40]}", flush=True)
        jars = re.findall(r'href="([^"]+\.jar)"', body)
        if jars:
            print(f"  jar hrefs ({len(jars)}): {jars[:40]}", flush=True)
        dirs = re.findall(r'href="([0-9][^"/]*/)"', body)
        if dirs:
            interesting = [d for d in dirs if d.startswith("2001.4") or d.startswith("2001.2") or d.startswith("2001.1")]
            print(f"  dir hrefs total={len(dirs)} interesting={interesting[:40]}", flush=True)
            print(f"  dir hrefs sample(last 15): {dirs[-15:]}", flush=True)
        if not (vers or jars or dirs):
            print(f"  body[:400]={body[:400]!r}", flush=True)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="mods")
    ap.add_argument("--mc-version", default="1.20.1")
    ap.add_argument("--probe", action="store_true",
                    help="only probe candidate mod-source URLs and exit")
    args = ap.parse_args()

    if args.probe:
        return probe()

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    for slug, prefix in PROJECTS:
        query = ("game_versions=" + json.dumps([args.mc_version])
                 + "&loaders=" + json.dumps(["forge"]))
        import urllib.parse
        url = f"{API}/project/{slug}/version?{urllib.parse.quote(query, safe='=&')}"
        print(f"{slug}: GET {url}", flush=True)
        versions = get_json(url)
        if not versions:
            raise SystemExit(f"no Forge {args.mc_version} versions found for {slug}")
        version = pick_version(versions, prefix)
        file = next((f for f in version["files"] if f.get("primary")),
                    version["files"][0])
        dest = out / file["filename"]
        print(f"{slug}: {version['version_number']} -> {file['filename']} ({file['url']})",
              flush=True)
        last_err = None
        for attempt in range(3):
            try:
                download(file["url"], dest)
                last_err = None
                break
            except SystemExit as e:
                last_err = e
                print(f"  retry {attempt + 1}: {e}", flush=True)
                time.sleep(5)
        if last_err:
            raise last_err
        print(f"  saved {dest} ({dest.stat().st_size} bytes)", flush=True)

    print("MODS OK:", sorted(p.name for p in out.glob("*.jar")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
