#!/usr/bin/env python3
"""Launch the Minecraft 1.20.1 Forge CLIENT directly (no launcher GUI).

Uses the Forge installer output (libraries/ + version json) the same way
real launchers do: builds classpath from libraries/, substitutes the
${...} placeholders in the version json arguments, downloads vanilla
assets, starts BootstrapLauncher under Xvfb, waits for the main menu and
for RUCHECK probe dumps in logs/latest.log, takes screenshots with scrot,
then stops the game.

Exit 0 iff main menu reached AND a post-init RUCHECK dump was logged.
Findings are emitted as GitHub annotations (::error::/::notice::).
"""
import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.request

UA = {"User-Agent": "Project-RUfinity-CI/1.0"}


def ann(kind, title, msg):
    msg = str(msg).replace('%', '%25').replace('\r', ' ').replace('\n', ' ')[:900]
    title = str(title).replace('%', '%25').replace('\r', ' ').replace('\n', ' ')[:200]
    print(f"::{kind} title={title}::{msg}", flush=True)


def fetch(url, dest=None, timeout=120):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    if dest is not None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return data


def download_assets(game_dir: pathlib.Path):
    assets = game_dir / "assets"
    index_path = assets / "indexes" / "1.20.1.json"
    if not index_path.exists():
        print("downloading vanilla asset index...", flush=True)
        manifest = json.loads(fetch(
            "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"))
        ver = next(v for v in manifest["versions"] if v["id"] == "1.20.1")
        vdata = json.loads(fetch(ver["url"]))
        fetch(vdata["assetIndex"]["url"], index_path)
    index = json.loads(index_path.read_text(encoding="utf-8"))
    objects = index["objects"]
    todo = []
    for name, o in objects.items():
        h = o["hash"]
        p = assets / "objects" / h[:2] / h
        if not p.exists() or p.stat().st_size != o.get("size"):
            todo.append((f"https://resources.download.minecraft.net/{h[:2]}/{h}", p))
    print(f"assets: {len(objects)} objects, {len(todo)} to download", flush=True)
    ann("notice", "assets", f"{len(objects)} objects, {len(todo)} to download")

    def dl(item):
        url, p = item
        try:
            fetch(url, p, timeout=60)
            return None
        except Exception as e:  # noqa: BLE001
            return f"{url}: {e}"

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as ex:
        for err in ex.map(dl, todo):
            done += 1
            if done % 500 == 0:
                print(f"  assets {done}/{len(todo)}", flush=True)
            if err:
                ann("warning", "asset download failed", err)
    print("assets done", flush=True)


def maven_path(coord):
    parts = coord.split(":")
    group, artifact, version = parts[0], parts[1], parts[2]
    classifier = parts[3] if len(parts) > 3 else None
    fname = f"{artifact}-{version}" + (f"-{classifier}" if classifier else "") + ".jar"
    return f"{group.replace('.', '/')}/{artifact}/{version}/{fname}", fname


def fallback_download_libraries(forge_dir: pathlib.Path, game_dir: pathlib.Path,
                                write_json: bool = True):
    """Populate libraries/ from Forge + Mojang version jsons (launcher-style)."""
    import zipfile as _zip
    libs_dir = forge_dir / "libraries"
    libs_dir.mkdir(parents=True, exist_ok=True)
    installer_url = ("https://maven.minecraftforge.net/net/minecraftforge/forge/"
                     "1.20.1-47.4.10/forge-1.20.1-47.4.10-installer.jar")
    print(f"fallback: downloading forge installer jar for version.json: {installer_url}", flush=True)
    data = fetch(installer_url)
    ann("notice", "fallback installer jar", f"{len(data)} bytes")
    import io
    zf = _zip.ZipFile(io.BytesIO(data))
    vname = next((n for n in zf.namelist() if n.endswith("version.json")), None)
    if not vname:
        ann("error", "fallback version.json", f"not found in installer jar; entries={zf.namelist()[:20]}")
        return
    vdata = json.loads(zf.read(vname))
    dest_dir = libs_dir / "net/minecraftforge/forge/1.20.1-47.4.10"
    dest_dir.mkdir(parents=True, exist_ok=True)
    if write_json:
        (dest_dir / "forge-1.20.1-47.4.10-client.json").write_text(
            json.dumps(vdata), encoding="utf-8")
    libraries = list(vdata.get("libraries", []))
    # vanilla libraries/args are inherited; our direct launch uses forge json
    # arguments, but vanilla lib jars (assets handled separately) may be
    # referenced only via inheritsFrom -> also fetch vanilla json libraries.
    inherits = vdata.get("inheritsFrom")
    if inherits:
        manifest = json.loads(fetch(
            "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"))
        ver = next(v for v in manifest["versions"] if v["id"] == inherits)
        vvanilla = json.loads(fetch(ver["url"]))
        libraries += list(vvanilla.get("libraries", []))
        ann("notice", "fallback vanilla inherits", f"{inherits}: +{len(vvanilla.get('libraries', []))} libs")
    natives_dir = game_dir / "natives"
    natives_dir.mkdir(parents=True, exist_ok=True)
    total = 0
    for lib in libraries:
        name = lib.get("name", "")
        if not name:
            continue
        downloads = lib.get("downloads", {}) or {}
        art = downloads.get("artifact") or {}
        url = art.get("url")
        if not url:
            rel, _ = maven_path(name)
            if name.startswith("net.minecraft:"):
                url = f"https://maven.minecraftforge.net/{rel}"
            elif name.startswith(("com.mojang:", "io.netty:", "org.lwjgl")):
                url = f"https://libraries.minecraft.net/{rel}"
            else:
                url = f"https://repo1.maven.org/maven2/{rel}"
        rel, fname = maven_path(name)
        dest = libs_dir / rel
        if not (dest.exists() and dest.stat().st_size == art.get("size", -1)):
            try:
                fetch(url, dest)
                total += 1
            except Exception as e:  # noqa: BLE001
                ann("warning", "lib download failed", f"{name} {url}: {e}")
        # natives (linux): download classifier jar and extract shared libs
        classifiers = (downloads.get("classifiers") or {})
        nat = classifiers.get("natives-linux") or classifiers.get("natives")
        if nat and name.count(":") == 2:
            nrel, _ = maven_path(name + ":natives-linux")
            ndest = libs_dir / nrel
            if not ndest.exists():
                try:
                    fetch(nat["url"], ndest)
                except Exception as e:  # noqa: BLE001
                    ann("warning", "natives download failed", f"{name}: {e}")
            if ndest.exists():
                try:
                    with _zip.ZipFile(ndest) as nz:
                        for entry in nz.namelist():
                            if entry.endswith((".so", ".dylib")):
                                out = natives_dir / pathlib.Path(entry).name
                                out.write_bytes(nz.read(entry))
                except Exception as e:  # noqa: BLE001
                    ann("warning", "natives extract failed", f"{name}: {e}")
    ann("notice", "fallback libraries", f"downloaded {total} new jars")


def extract_natives(libs_dir: pathlib.Path, natives_dir: pathlib.Path):
    import zipfile as _zip
    natives_dir.mkdir(parents=True, exist_ok=True)
    jars = sorted(libs_dir.rglob("*natives-linux*.jar"))
    extracted = []
    for jar in jars:
        try:
            with _zip.ZipFile(jar) as z:
                for entry in z.namelist():
                    if entry.endswith((".so", ".dylib")):
                        out = natives_dir / pathlib.Path(entry).name
                        out.write_bytes(z.read(entry))
                        extracted.append(out.name)
        except Exception as e:  # noqa: BLE001
            ann("warning", "natives extract failed", f"{jar.name}: {e}")
    ann("notice", "natives extracted", f"{len(extracted)} files from {len(jars)} jars: {extracted[:8]}")


def rule_allows(entry):
    """Vanilla semantics: last matching rule wins; feature-gated rules
    never match (features off); os.name must be linux."""
    rules = entry.get("rules")
    if not rules:
        return True
    allowed = None
    for r in rules:
        if "features" in r:
            continue
        osr = r.get("os") or {}
        if "name" in osr and osr["name"] != "linux":
            continue
        allowed = r.get("action") == "allow"
    return False if allowed is None else allowed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--forge-dir", required=True, help="Forge installClient output dir")
    ap.add_argument("--game-dir", required=True, help="instance minecraft dir")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--username", default="CiTester")
    ap.add_argument("--skip-assets", action="store_true")
    args = ap.parse_args()

    forge_dir = pathlib.Path(args.forge_dir).resolve()
    game_dir = pathlib.Path(args.game_dir).resolve()
    libs_dir = forge_dir / "libraries"
    libs_dir.mkdir(parents=True, exist_ok=True)

    # version json produced by the Forge installer (or our fallback)
    def find_cands():
        return [p for p in forge_dir.rglob("*.json")
                if "forge" in p.name and "1.20.1" in str(p)
                and "launcher_profiles" not in p.name]

    cands = find_cands()
    if not cands:
        print("no version json from installer - using fallback downloader", flush=True)
        ann("notice", "fallback downloader", "installer produced no version json")
        fallback_download_libraries(forge_dir, game_dir)
    else:
        # Installer output may miss some vanilla libraries; fill gaps
        # (idempotent: correct-size files are skipped).
        print("installer version json found - filling missing libraries via fallback", flush=True)
        fallback_download_libraries(forge_dir, game_dir, write_json=False)
    cands = find_cands()
    # prefer installer's versions/ json over fallback copy
    cands.sort(key=lambda p: (0 if "versions" in p.parts else 1, str(p)))
    if not cands:
        cands = sorted(forge_dir.rglob("*.json"))
    if not cands:
        ann("error", "version json missing", "no json under libraries/")
        return 1
    vjson_path = cands[0]
    vdata = json.loads(vjson_path.read_text(encoding="utf-8"))
    ann("notice", "version json", str(vjson_path.relative_to(forge_dir)))
    main_class = vdata.get("mainClass", "cpw.mods.bootstraplauncher.BootstrapLauncher")
    arguments = vdata.get("arguments", {})
    jvm_tpl = arguments.get("jvm", [])
    game_tpl = arguments.get("game", [])
    if "--launchTarget" in game_tpl:
        i = game_tpl.index("--launchTarget")
        ann("notice", "launch target",
            " ".join(str(x) for x in game_tpl[max(0, i - 1):i + 2]))
    else:
        ann("notice", "launch target", "(no --launchTarget in game args)")

    # Classpath from version-json libraries ONLY (filesystem glob would
    # include installer tooling jars like ForgeAutoRenamingTool and cause
    # JPMS split-package conflicts).
    merged = {}
    vanilla_data = None
    inherits = vdata.get("inheritsFrom")
    if inherits:
        manifest = json.loads(fetch(
            "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"))
        ver = next(v for v in manifest["versions"] if v["id"] == inherits)
        vanilla_data = json.loads(fetch(ver["url"]))
        for lib in vanilla_data.get("libraries", []):
            n = lib.get("name", "")
            merged[":".join(n.split(":")[:2])] = lib
        # Launcher inheritance: vanilla game arguments (required options
        # like --accessToken/--version) precede the forge ones.
        game_tpl = list(vanilla_data.get("arguments", {}).get("game", [])) + game_tpl
        ann("notice", "merged game args", f"vanilla+forge = {len(game_tpl)} args")
    for lib in vdata.get("libraries", []):
        n = lib.get("name", "")
        merged[":".join(n.split(":")[:2])] = lib

    def lib_allowed(lib):
        rules = lib.get("rules")
        if not rules:
            return True
        ok = False
        for r in rules:
            osr = r.get("os") or {}
            if osr.get("name") not in (None, "linux"):
                continue
            if r.get("action") == "allow":
                ok = True
            elif r.get("action") == "disallow":
                ok = False
        return ok

    jars = []
    skipped = []
    for lib in merged.values():
        if not lib_allowed(lib):
            skipped.append(str(lib.get('name')))
            continue
        art = (lib.get("downloads") or {}).get("artifact") or {}
        rel = art.get("path")
        if not rel:
            rel, _ = maven_path(lib.get("name", ""))
        p = libs_dir / rel
        if p.exists():
            jars.append(str(p))
        else:
            ann("warning", "classpath lib missing", f"{lib.get('name')} -> {rel}")
    # LWJGL main jars are required on the classpath; if version-json rules
    # filtering dropped them, append the on-disk main jars explicitly.
    lwjgl_jars = [str(p) for p in sorted(libs_dir.glob("org/lwjgl/**/*.jar"))
                  if "natives" not in p.name and "javadoc" not in p.name
                  and "sources" not in p.name]
    ann("notice", "lwjgl jars on disk", f"{len(lwjgl_jars)}")
    for j in lwjgl_jars:
        if j not in jars:
            jars.append(j)
    classpath = os.pathsep.join(jars)
    ann("notice", "classpath jars",
        f"{len(jars)} jars; skipped by rules: {'; '.join(skipped[:6])} (+{max(0, len(skipped) - 6)})")
    for probe in ("log4j", "client-1.20.1", "forge-1.20.1-47"):
        hits = [j for j in jars if probe in j][:3]
        if hits:
            ann("notice", f"jar probe {probe}", "; ".join(hits))

    natives_dir = game_dir / "natives"
    natives_dir.mkdir(parents=True, exist_ok=True)
    unknown = set()

    subs = {
        # must come before ${classpath} (prefix collision)
        "${classpath_separator}": os.pathsep,
        "${library_directory}": str(libs_dir) + "/",
        "${classpath}": classpath,
        "${natives_directory}": str(natives_dir),
        "${game_directory}": str(game_dir),
        "${assets_root}": str(game_dir / "assets"),
        "${asset_index_name}": "1.20.1",
        "${assets_index_name}": "1.20.1",
        "${auth_xuid}": "0",
        "${auth_player_name}": args.username,
        "${auth_uuid}": "123e4567-e89b-12d3-a456-426614174000",
        "${auth_access_token}": "0",
        "${clientid}": "0",
        "${xhuid}": "0",
        "${user_type}": "legacy",
        "${version_name}": "1.20.1-forge",
        "${version_type}": "release",
        "${resolution_width}": "1280",
        "${resolution_height}": "720",
        "${launcher_name}": "Project-RUfinity-CI",
        "${launcher_version}": "1",
        "${game_assets}": str(game_dir / "assets" / "virtual" / "legacy"),
    }

    def subst(s):
        if not isinstance(s, str):
            return s
        for k, v in subs.items():
            s = s.replace(k, v)
        for m in re.findall(r"\$\{[^}]+\}", s):
            unknown.add(m)
            s = s.replace(m, "")
        return s

    def expand(tpl):
        out = []
        for e in tpl:
            if isinstance(e, dict):
                if rule_allows(e):
                    out += [subst(x) for x in e.get("value", [])]
            else:
                out.append(subst(e))
        return out

    jvm_args = expand(jvm_tpl)
    game_args = expand(game_tpl)
    # Vanilla natives classifiers (text2speech libflite etc.): the forge
    # library entry overwrites the vanilla one and drops classifiers,
    # so fetch them straight from the vanilla library list.
    if vanilla_data:
        import zipfile as _zip3
        vnat = 0
        for lib in vanilla_data.get("libraries", []):
            name = lib.get("name", "")
            cl = (lib.get("downloads") or {}).get("classifiers") or {}
            nat = cl.get("natives-linux")
            if not nat or name.count(":") != 2:
                continue
            nrel, _ = maven_path(name + ":natives-linux")
            ndest = libs_dir / nrel
            if not ndest.exists():
                try:
                    fetch(nat["url"], ndest)
                except Exception as e:  # noqa: BLE001
                    ann("warning", "vanilla natives dl failed", f"{name}: {e}")
                    continue
            if ndest.exists():
                vnat += 1
                try:
                    with _zip3.ZipFile(ndest) as nz:
                        for entry in nz.namelist():
                            if entry.endswith((".so", ".dylib")):
                                (natives_dir / pathlib.Path(entry).name).write_bytes(nz.read(entry))
                except Exception as e:  # noqa: BLE001
                    ann("warning", "vanilla natives extract failed", f"{name}: {e}")
        ann("notice", "vanilla natives classifiers", f"extracted from {vnat} jars")
    extract_natives(libs_dir, natives_dir)
    # text2speech natives (libflite.so): dump the vanilla library entry
    # structure so the exact natives delivery mechanism is visible.
    flite = natives_dir / "libflite.so"
    if vanilla_data:
        hits = [l for l in vanilla_data.get("libraries", [])
                if "text2speech" in (l.get("name") or "")]
        dump = []
        for l in hits:
            d = l.get("downloads") or {}
            dump.append(f"name={l.get('name')} rules={json.dumps(l.get('rules'))[:120]} "
                        f"art={'artifact' in d} classifiers={sorted((d.get('classifiers') or {}).keys())}")
        ann("notice", "text2speech vanilla entries", " | ".join(dump)[:400] or "none")
    if not flite.exists():
        ann("error", "flite still missing", "libflite.so not in natives dir")
    names = sorted(p.name for p in natives_dir.iterdir()) if natives_dir.exists() else []
    ann("notice", "natives dir contents", f"{len(names)} files, flite={'libflite.so' in names}: {names[:10]}")
    if not any(a.startswith("-Djava.library.path=") for a in jvm_args):
        jvm_args.append(f"-Djava.library.path={natives_dir}")
        ann("notice", "java.library.path added", str(natives_dir))
    if not any(a.startswith("-Djna.library.path=") for a in jvm_args):
        jvm_args.append(f"-Djna.library.path={natives_dir}")
    has_cp_placeholder = any("${classpath}" in str(x) for x in jvm_tpl)
    if unknown:
        ann("warning", "unknown placeholders", ", ".join(sorted(unknown)))

    # vanilla assets are normally downloaded by launchers
    if not args.skip_assets:
        download_assets(game_dir)

    java_bin = os.path.join(os.environ.get("JAVA_HOME", ""), "bin", "java") \
        if os.environ.get("JAVA_HOME") else "java"
    cmd = [java_bin, "-Xmx1536M"]
    cmd += jvm_args
    if not has_cp_placeholder:
        cmd += ["-cp", classpath]
    cmd += [main_class] + game_args
    ann("notice", "client cmd head", " ".join(cmd[:12]))
    print("CMD:", " ".join(cmd[:20]), "...", flush=True)

    env = dict(os.environ)
    env.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
    proc = subprocess.Popen(cmd, cwd=game_dir, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1, start_new_session=True)
    out_lines = []

    def reader():
        for line in proc.stdout:
            out_lines.append(line)
            sys.stdout.write(line)
            sys.stdout.flush()

    t = threading.Thread(target=reader, daemon=True)
    t.start()

    log_path = game_dir / "logs" / "latest.log"
    menu = probe = False
    fatal = False
    shot1 = shot2 = False
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        time.sleep(5)
        txt = ""
        if log_path.exists():
            try:
                txt = log_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                txt = ""
        if not menu and "Sound engine started" in txt:
            menu = True
            print("MENU reached", flush=True)
            ann("notice", "client menu", "Sound engine started seen")
            if subprocess.run(["which", "scrot"], capture_output=True).returncode == 0:
                subprocess.run(["scrot", "-o", "client-menu.png"],
                               capture_output=True)
                shot1 = pathlib.Path("client-menu.png").exists()
        if not probe and "RUCHECK|t" in txt:
            probe = True
            print("RUCHECK probe seen", flush=True)
            time.sleep(20)  # let later dumps land
            txt = log_path.read_text(encoding="utf-8", errors="replace")
            if subprocess.run(["which", "scrot"], capture_output=True).returncode == 0:
                subprocess.run(["scrot", "-o", "client-menu-2.png"],
                               capture_output=True)
                shot2 = pathlib.Path("client-menu-2.png").exists()
            break
        if re.search(r"ModLoadingException|Missing or unsupported mandatory|Has crashed", txt):
            fatal = True
            print("FATAL mod error in latest.log", flush=True)
            break
        if proc.poll() is not None:
            print(f"game process exited early rc={proc.returncode}", flush=True)
            break

    # stop the game
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=20)
    except Exception:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            pass
    time.sleep(1)

    logtxt = log_path.read_text(encoding="utf-8", errors="replace") \
        if log_path.exists() else ""
    rcc = [l for l in logtxt.splitlines() if "RUCHECK|" in l]
    ann("notice", "RUCHECK lines count", f"{len(rcc)}")
    for l in rcc[:4]:
        ann("notice", "RUCHECK sample", l.strip()[:250])
    # Lean failure diagnostics (GitHub caps annotations ~50/run):
    # stack traces live in stdout; structured lines may be in latest.log.
    if not menu:
        # natives/text2speech state at failure time (always visible block)
        nat_names = sorted(p.name for p in natives_dir.iterdir()) if natives_dir.exists() else []
        ann("error", "natives dir at failure", f"{len(nat_names)} files: {nat_names[:14]}")
        nat_jars = sorted(p.name for p in libs_dir.rglob("*natives*.jar"))
        ann("error", "natives jars on disk",
            f"{len(nat_jars)}: {'; '.join(nat_jars[:10])}")
        # decisive: which jars contain any 'flite' entry at all?
        import zipfile as _zip4
        flite_hits = []
        t2s_entries = []
        for jar in sorted(libs_dir.rglob("*.jar")):
            try:
                with _zip4.ZipFile(jar) as nz:
                    names = nz.namelist()
            except Exception:  # noqa: BLE001
                continue
            for e in names:
                if "flite" in e.lower():
                    flite_hits.append(f"{jar.name}:{e}")
            if "text2speech" in jar.name:
                t2s_entries = [e for e in names if e.endswith(".so") or "linux" in e][:8]
        ann("error", "flite entries anywhere", f"{flite_hits[:5]}")
        ann("error", "text2speech jar so/linux entries", f"{t2s_entries}")
        if vanilla_data:
            hits = [l for l in vanilla_data.get("libraries", [])
                    if "text2speech" in (l.get("name") or "")]
            dump = []
            for l in hits:
                d = l.get("downloads") or {}
                dump.append(f"{l.get('name')} rules={json.dumps(l.get('rules'))[:100]} "
                            f"classifiers={sorted((d.get('classifiers') or {}).keys())} "
                            f"art={bool((d.get('artifact') or {}).get('url'))}")
            ann("error", "text2speech vanilla entries", (" | ".join(dump) or "none")[:380])
    stdout_lines = out_lines
    log_lines = logtxt.splitlines() if logtxt.strip() else stdout_lines
    caused_idx = [i for i, l in enumerate(stdout_lines) if "Caused by:" in l]
    for i in caused_idx[:8]:
        ann("error", "caused-by", stdout_lines[i].strip()[:300])
    if caused_idx:
        i = caused_idx[-1]
        for l in stdout_lines[i + 1:i + 13]:
            ann("error", "deepest cause", l.strip()[:300])
    fatal_lines = [l.strip() for l in log_lines
                   if re.search(r"\] \[(main|Render thread|ModLoader|Worker-Main-[0-9]+)/(FATAL|ERROR)\]", l)]
    for l in fatal_lines[:6]:
        ann("error", "fatal line", l[:300])
    tail_lines = [l.strip() for l in log_lines if l.strip()]
    for l in tail_lines[-5:]:
        ann("error", "log tail", l[:300])
    ann("notice", "screenshots", f"menu.png={shot1} menu-2.png={shot2}")
    print(f"menu={menu} probe={probe} fatal={fatal}", flush=True)
    if menu and probe:
        print("CLIENT RUN OK")
        return 0
    ann("error", "client run failed",
        f"menu={menu} probe={probe} fatal={fatal} rc={proc.returncode}")
    return 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        import traceback
        tb = traceback.format_exc()
        print(tb, flush=True)
        for line in tb.strip().splitlines()[-8:]:
            ann("error", "run_client traceback", line[:300])
        raise SystemExit(1)
