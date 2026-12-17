#!/usr/bin/env python3
"""Download FTB Quests and its dependencies for Minecraft 1.20.1 (Forge)
from Modrinth into the given output directory.

FTB Quests itself is pinned to the 2001.4.22 line (the version shipped
with Project Infinity 0.1) when such a version is available for 1.20.1;
dependencies use the newest published 1.20.1 Forge builds.
"""
import argparse
import json
import pathlib
import time
import urllib.parse
import urllib.request

API = "https://api.modrinth.com/v2"
UA = {"User-Agent": "Project-RUfinity-CI/1.0 (github.com/nightmare-huy/Project-RUfinity)"}

# (modrinth slug, preferred version_number prefix or None)
PROJECTS = [
    ("ftb-quests", "2001.4.22"),
    ("ftb-library", None),
    ("ftb-teams", None),
    ("architectury", None),
]


def get_json(url: str):
    print(f"GET {url}", flush=True)
    last_err = None
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read().decode("utf-8")
            return json.loads(body)
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:300]
            except Exception:  # noqa: BLE001
                pass
            last_err = f"HTTP {e.code} {e.reason}: {detail}"
            print(f"  attempt {attempt + 1} failed: {last_err}", flush=True)
        except Exception as e:  # noqa: BLE001
            last_err = f"{type(e).__name__}: {e}"
            print(f"  attempt {attempt + 1} failed: {last_err}", flush=True)
        time.sleep(3 * (attempt + 1))
    raise SystemExit(f"Modrinth API request failed after retries: {last_err}")


def download(url: str, dest: pathlib.Path):
    req = urllib.request.Request(url, headers=UA)
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    tmp.rename(dest)
    if dest.stat().st_size == 0:
        raise RuntimeError(f"downloaded empty file: {dest}")


def pick_version(versions, prefer_prefix):
    cands = [v for v in versions if v.get("version_type") != "alpha"] or versions
    if prefer_prefix:
        preferred = [v for v in cands
                     if (v.get("version_number") or "").startswith(prefer_prefix)]
        if preferred:
            cands = preferred
    cands.sort(key=lambda v: v.get("date_published", ""), reverse=True)
    return cands[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--mc-version", default="1.20.1")
    args = ap.parse_args()

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    for slug, prefix in PROJECTS:
        query = urllib.parse.urlencode({
            "game_versions": json.dumps([args.mc_version]),
            "loaders": json.dumps(["forge"]),
        })
        versions = get_json(f"{API}/project/{slug}/version?{query}")
        if not versions:
            raise SystemExit(f"no Forge {args.mc_version} versions found for {slug}")
        version = pick_version(versions, prefix)
        file = next((f for f in version["files"] if f.get("primary")),
                    version["files"][0])
        dest = out / file["filename"]
        print(f"{slug}: {version['version_number']} -> {file['filename']}")
        last_err = None
        for attempt in range(3):
            try:
                download(file["url"], dest)
                last_err = None
                break
            except Exception as e:  # noqa: BLE001
                last_err = e
                print(f"  retry {attempt + 1}: {e}")
                time.sleep(5)
        if last_err:
            raise SystemExit(f"failed to download {file['url']}: {last_err}")
        print(f"  saved {dest} ({dest.stat().st_size} bytes)")

    print("MODS OK:", sorted(p.name for p in out.glob("*.jar")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
