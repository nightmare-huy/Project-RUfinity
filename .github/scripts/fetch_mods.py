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
    "https://api.modrinth.com/v2/project/ftb-quests",
    "https://api.modrinth.com/v2/project/ftb-library",
    "https://api.modrinth.com/v2/project/ftb-teams",
    "https://api.modrinth.com/v2/project/architectury",
    "https://api.modrinth.com/v2/search?query=FTB%20Quests&limit=5",
    "https://maven.ftb.dev/releases/dev/ftb/mods/ftb-quests-forge-mc1.20.1/maven-metadata.xml",
    "https://maven.ftb.dev/releases/dev/ftb/mods/ftb-quests/maven-metadata.xml",
    "https://maven.ftb.dev/releases/dev/ftb/mods/ftb-library-forge-mc1.20.1/maven-metadata.xml",
]


def probe() -> int:
    """Print HTTP status + body snippet for candidate mod-source URLs."""
    for url in PROBE_URLS:
        proc = subprocess.run(
            ["curl", "-sS", "-A", UA, "-w", "\nHTTP:%{http_code}", url],
            capture_output=True, text=True, timeout=120)
        body = (proc.stdout or "")[:600].replace("\n", "\\n")
        err = (proc.stderr or "").strip()[:200]
        print(f"PROBE {url}\n  exit={proc.returncode} err={err!r}\n  body[:600]={body!r}",
              flush=True)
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
