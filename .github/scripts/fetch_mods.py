#!/usr/bin/env python3
"""Download FTB Quests and dependencies for Minecraft 1.20.1 (Forge).

Sources:
  * FTB mods -> https://maven.ftb.dev/releases/dev/ftb/mods/<artifact>/
    The plain artifacts (ftb-quests etc.) ship jars WITHOUT
    META-INF/mods.toml, which Forge silently ignores. The loader-specific
    artifacts (ftb-quests-forge-mc1.20.1 etc.) contain the real mod jar.
    This script tries candidates in order and only accepts a jar that
    actually contains META-INF/mods.toml.
    FTB Quests is pinned to 2001.4.22 (Project Infinity 0.1); FTB Library
    / FTB Teams use the newest 2001.* build (the 1.20.1 line).
  * Architectury -> https://maven.architectury.dev/dev/architectury/
    architectury-forge, newest 9.x build.
  * KubeJS + Rhino -> Modrinth API (forge, 1.20.1).

HTTP is done via curl (present on GitHub runners).
"""
import argparse
import json
import pathlib
import re
import subprocess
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


def curl_ok(url: str) -> str | None:
    proc = subprocess.run(
        ["curl", "-fsSL", "--retry", "2", "-A", UA, url],
        capture_output=True, text=True, timeout=300)
    return proc.stdout if proc.returncode == 0 else None


def metadata_versions(url: str) -> list[str]:
    body = curl_ok(url)
    if body is None:
        return []
    return re.findall(r"<version>([^<]+)</version>", body)


def list_jars(dir_url: str) -> list[str]:
    body = curl_ok(dir_url)
    if body is None:
        return []
    hrefs = re.findall(r"""href=["']([^"']+\.jar)["']""", body)
    names = []
    for h in hrefs:
        name = h.split("/")[-1].split("?")[0]
        if name.endswith("-sources.jar") or name.endswith("-javadoc.jar"):
            continue
        if name and name not in names:
            names.append(name)
    return names


def jar_has_forge_marker(path: pathlib.Path) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return "META-INF/mods.toml" in z.namelist()
    except Exception:
        return False


def download_ftb_mod(name: str, pinned: str | None, out_dir: pathlib.Path) -> pathlib.Path:
    """Try loader-specific artifacts first; accept only jars with mods.toml."""
    candidates = [f"{name}-forge-mc1.20.1", f"{name}-forge", name]
    attempts = []
    for artifact in candidates:
        base = f"{FTB_MAVEN}/{artifact}"
        versions = metadata_versions(f"{base}/maven-metadata.xml")
        if not versions:
            attempts.append(f"{artifact}: no metadata")
            continue
        if pinned:
            want = [pinned] if pinned in versions else []
        else:
            want = [v for v in versions if v.startswith("2001.")]
            want = want[-1:] if want else []
        if not want:
            attempts.append(f"{artifact}: no suitable version (pinned={pinned}, "
                            f"total={len(versions)})")
            continue
        version = want[0]
        dir_url = f"{base}/{version}/"
        jars = list_jars(dir_url)
        jars.sort(key=lambda n: (0 if "-forge" in n else 1, len(n)))
        for jar_name in jars:
            dest = out_dir / jar_name
            print(f"{name}: try {artifact} {version} -> {jar_name}", flush=True)
            curl(f"{dir_url}{jar_name}", outfile=dest)
            if jar_has_forge_marker(dest):
                print(f"  OK forge jar: {dest} ({dest.stat().st_size} bytes)", flush=True)
                return dest
            attempts.append(f"{artifact} {version} {jar_name}: no mods.toml")
            print(f"  rejected (no META-INF/mods.toml): {jar_name}", flush=True)
            dest.unlink(missing_ok=True)
    raise SystemExit(f"no forge jar found for {name}; attempts:\n  " +
                     "\n  ".join(attempts))


def download_maven_jar(base: str, group_path: str, artifact: str,
                       version: str, out_dir: pathlib.Path) -> pathlib.Path:
    parts = [x for x in (base, group_path, artifact, version) if x]
    dir_url = "/".join(parts) + "/"
    jars = list_jars(dir_url)
    if not jars:
        raise SystemExit(f"no jar found in listing {dir_url}")
    jars.sort(key=lambda n: (0 if "-forge" in n else 1, len(n)))
    jar_name = jars[0]
    dest = out_dir / jar_name
    print(f"{artifact} {version} -> {jar_name}", flush=True)
    curl(f"{dir_url}{jar_name}", outfile=dest)
    if not dest.exists() or dest.stat().st_size == 0:
        raise SystemExit(f"download failed or empty: {dest}")
    print(f"  saved {dest} ({dest.stat().st_size} bytes)", flush=True)
    return dest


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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="mods")
    ap.add_argument("--ftbquests-version", default="2001.4.22")
    args = ap.parse_args()

    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    # FTB Quests pinned (Project Infinity 0.1), Library/Teams newest 2001.*
    download_ftb_mod("ftb-quests", args.ftbquests_version, out)
    download_ftb_mod("ftb-library", None, out)
    download_ftb_mod("ftb-teams", None, out)

    # Architectury (Forge): newest 9.x build for MC 1.20.1
    all_arch = metadata_versions(
        f"{ARCH_MAVEN}/architectury-forge/maven-metadata.xml")
    print(f"Architectury metadata: {len(all_arch)} versions", flush=True)

    def vkey(v):
        parts = []
        for tok in re.split(r"[.+\\-]", v):
            parts.append((0, int(tok)) if tok.isdigit() else (1, tok))
        return parts

    arch_versions = sorted(
        [v for v in all_arch if v.startswith("9.") and "SNAPSHOT" not in v],
        key=vkey)
    if not arch_versions:
        raise SystemExit("no 9.x versions in Architectury metadata")
    arch_jar = download_maven_jar(ARCH_MAVEN, "", "architectury-forge",
                                  arch_versions[-1], out)
    if not jar_has_forge_marker(arch_jar):
        raise SystemExit(f"architectury jar lacks mods.toml: {arch_jar}")

    # KubeJS + Rhino (Forge, MC 1.20.1) from Modrinth
    for slug in ("kubejs", "rhino"):
        download_modrinth(slug, out)

    jars = sorted(out.glob("*.jar"))
    for j in jars:
        print(f"  mod jar {j.name}: forge_marker={jar_has_forge_marker(j)}")
    missing = [j.name for j in jars if not jar_has_forge_marker(j)]
    if missing:
        raise SystemExit(f"jars without mods.toml would be ignored by Forge: {missing}")
    print("MODS OK:", [p.name for p in jars])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
