#!/usr/bin/env python3
"""Download FTB Quests and its dependencies for Minecraft 1.20.1 (Forge).

Sources (Modrinth project lookups by slug return 404, so use the official
Maven repositories instead):
  * FTB mods  -> https://maven.ftb.dev/releases/dev/ftb/mods/<artifact>/
    FTB Quests is pinned to 2001.4.22 (the version shipped with Project
    Infinity 0.1); FTB Library / FTB Teams use the newest 2001.* build
    (the 1.20.1 line), resolved from maven-metadata.xml.
  * Architectury -> https://maven.architectury.dev/dev/architectury/architectury-forge/
    newest build for MC 1.20.1, resolved from maven-metadata.xml.

HTTP is done via curl (present on GitHub runners).
"""
import argparse
import json
import pathlib
import re
import subprocess
import time
import zipfile

UA = "Project-RUfinity-CI/1.0 (nightmare-huy@users.noreply.github.com)"
FTB_MAVEN = "https://maven.ftb.dev/releases/dev/ftb/mods"
ARCH_MAVEN = "https://maven.architectury.dev/dev/architectury"


def curl(url: str, outfile: pathlib.Path | None = None) -> str:
    args = ["curl", "-fsSL", "--retry", "3", "--retry-all-errors",
            "--retry-delay", "3", "-A", UA]
    if outfile is not None:
        args += ["-o", str(outfile)]
    args.append(url)
    print(f"curl {' '.join(args)}", flush=True)
    proc = subprocess.run(args, capture_output=True, text=True, timeout=900)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[:2000]
        raise SystemExit(f"curl failed ({proc.returncode}) for {url}:\n{err}")
    return proc.stdout or ""


def metadata_versions(url: str) -> list[str]:
    body = curl(url)
    return re.findall(r"<version>([^<]+)</version>", body)


def pick_jar_from_listing(dir_url: str, artifact: str) -> str:
    """List a version directory and return the main jar file name."""
    body = curl(dir_url)
    hrefs = re.findall(r"""href=["']([^"']+\.jar)["']""", body)
    names = []
    for h in hrefs:
        name = h.split("/")[-1].split("?")[0]
        if name.endswith("-sources.jar") or name.endswith("-javadoc.jar"):
            continue
        if name and name not in names:
            names.append(name)
    if not names:
        raise SystemExit(f"no jar found in listing {dir_url}; hrefs={hrefs[:10]} body[:300]={body[:300]!r}")
    print(f"  listing {dir_url}: jars={names}", flush=True)
    def score(n):
        return (0 if "-forge" in n else 1 if artifact in n else 2, len(n))
    names.sort(key=score)
    return names[0]


def download_maven_jar(base: str, group_path: str, artifact: str,
                       version: str, out_dir: pathlib.Path) -> pathlib.Path:
    parts = [x for x in (base, group_path, artifact, version) if x]
    dir_url = "/".join(parts) + "/"
    jar_name = pick_jar_from_listing(dir_url, artifact)
    dest = out_dir / jar_name
    print(f"{artifact} {version} -> {jar_name}", flush=True)
    curl(f"{dir_url}{jar_name}", outfile=dest)
    if not dest.exists() or dest.stat().st_size == 0:
        raise SystemExit(f"download failed or empty: {dest}")
    print(f"  saved {dest} ({dest.stat().st_size} bytes)", flush=True)
    try:
        with zipfile.ZipFile(dest) as z:
            names = z.namelist()
        markers = [n for n in names if "mods.toml" in n or "fabric.mod.json" in n]
        kind = ("forge" if any(n.endswith("META-INF/mods.toml") for n in names)
                else "fabric" if "fabric.mod.json" in names
                else "unknown")
        print(f"  jar type: {kind}; markers={markers}; entries[:12]={names[:12]}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"  (zip check failed: {e})", flush=True)
    return dest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="mods")
    ap.add_argument("--ftbquests-version", default="2001.4.22")
    args = ap.parse_args()

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    for cand in ("ftb-quests-forge-mc1.20.1", "ftb-quests-forge",
                 "ftb-quests-mc1.20.1", "ftb-library-forge-mc1.20.1"):
        url = f"{FTB_MAVEN}/{cand}/maven-metadata.xml"
        proc = subprocess.run(["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}",
                               "-A", UA, url], capture_output=True, text=True, timeout=120)
        print(f"probe {url} -> HTTP:{(proc.stdout or '').strip()}", flush=True)

    # FTB Quests: pinned version from the Project Infinity modpack
    download_maven_jar(FTB_MAVEN, "", "ftb-quests",
                       args.ftbquests_version, out)

    # FTB Library + FTB Teams: newest 2001.* (Minecraft 1.20.1 line)
    for artifact in ("ftb-library", "ftb-teams"):
        versions = [v for v in metadata_versions(
            f"{FTB_MAVEN}/{artifact}/maven-metadata.xml")
            if v.startswith("2001.")]
        if not versions:
            raise SystemExit(f"no 2001.* versions in metadata for {artifact}")
        download_maven_jar(FTB_MAVEN, "", artifact, versions[-1], out)

    # Architectury (Forge): newest build for MC 1.20.1
    all_arch = metadata_versions(
        f"{ARCH_MAVEN}/architectury-forge/maven-metadata.xml")
    print(f"Architectury metadata: {len(all_arch)} versions; "
          f"containing '1.20': {[v for v in all_arch if '1.20' in v][-15:]}; "
          f"last 15: {all_arch[-15:]}", flush=True)
    def vkey(v):
        parts = []
        for tok in re.split(r"[.+\-]", v):
            parts.append((0, int(tok)) if tok.isdigit() else (1, tok))
        return parts
    arch_versions = sorted(
        [v for v in all_arch if v.startswith("9.") and "SNAPSHOT" not in v],
        key=vkey)
    print(f"Architectury 9.x candidates (top 10): {arch_versions[-10:]}", flush=True)
    if not arch_versions:
        raise SystemExit("no 9.x versions in Architectury metadata")
    download_maven_jar(ARCH_MAVEN, "", "architectury-forge",
                       arch_versions[-1], out)

    # KubeJS + Rhino (Forge, MC 1.20.1) from Modrinth - needed so the
    # client test instance loads kubejs/assets (the overlay under test)
    # and runs the RUCHECK startup script.
    for slug in ("kubejs", "rhino"):
        download_modrinth(slug, out)

    print("MODS OK:", sorted(p.name for p in out.glob("*.jar")))
    return 0


def download_modrinth(slug: str, out_dir: pathlib.Path) -> pathlib.Path:
    url = (f"https://api.modrinth.com/v2/project/{slug}/version"
           "?loaders=%5B%22forge%22%5D&game_versions=%5B%221.20.1%22%5D")
    body = curl(url)
    versions = json.loads(body)
    if not versions:
        raise SystemExit(f"Modrinth: no forge 1.20.1 versions for {slug}")
    ver = versions[0]
    files = ver.get("files") or []
    if not files:
        raise SystemExit(f"Modrinth: no files in {slug} {ver.get('version_number')}")
    f = next((x for x in files if x.get("primary")), files[0])
    dest = out_dir / f["filename"]
    print(f"modrinth {slug} {ver.get('version_number')} -> {f['filename']}", flush=True)
    curl(f["url"], outfile=dest)
    if not dest.exists() or dest.stat().st_size == 0:
        raise SystemExit(f"download failed or empty: {dest}")
    print(f"  saved {dest} ({dest.stat().st_size} bytes)", flush=True)
    return dest


if __name__ == "__main__":
    raise SystemExit(main())
