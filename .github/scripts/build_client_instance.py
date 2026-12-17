#!/usr/bin/env python3
"""Build a MultiMC/PrismLauncher instance zip for headless client testing.

The instance contains Minecraft 1.20.1 + Forge 47.2.0 components (resolved
by the launcher), our mod jars, the upstream FTB Quests SNBT config, and
the translated resource pack (enabled and set as the active language).
"""
import argparse
import json
import pathlib
import zipfile

MMC_PACK = {
    "components": [
        {"cachedName": "Minecraft", "uid": "net.minecraft",
         "version": "1.20.1", "essential": True},
        {"cachedName": "Forge", "uid": "net.minecraftforge",
         "version": "1.20.1-47.4.10", "essential": True},
        {"cachedName": "LWJGL 3", "uid": "org.lwjgl3",
         "version": "3.3.1", "essential": True},
    ],
    "formatVersion": 1,
}

INSTANCE_CFG = "[General]\nInstanceType=OneSix\nname=ProjectInfinityRU\n"

OPTIONS = """lang:ru_ru
fullscreen:false
overrideWidth:1280
overrideHeight:720
renderDistance:8
simulationDistance:8
tutorialStep:none
resourcePacks:["vanilla","file/ProjectInfinityRU"]
incompatibleResourcePacks:[]
"""

PACK_NAME = "ProjectInfinityRU"


def add_dir(zf: zipfile.ZipFile, src: pathlib.Path, arc_prefix: str):
    for p in sorted(src.rglob("*")):
        if p.is_file():
            zf.write(p, f"{arc_prefix}/{p.relative_to(src)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mods-dir", required=True)
    ap.add_argument("--quests-dir", required=True,
                    help="upstream config/ftbquests/quests directory")
    ap.add_argument("--pack-dir", default=".",
                    help="repo root containing pack.mcmeta and assets/")
    ap.add_argument("--out", required=True)
    ap.add_argument("--forge-version", default="1.20.1-47.4.10")
    ap.add_argument("--snbt-patch", default=None,
                    help="zip with config/ftbquests/quests/chapters/*.snbt "
                         "overrides applied on top of --quests-dir")
    ap.add_argument("--kubejs-overlay", default=None,
                    help="zip with kubejs/assets/... files (ftbquestlocalizer lang)")
    ap.add_argument("--rucheck-script", default=None,
                    help="kubejs startup script logging I18n values (RUCHECK)")
    args = ap.parse_args()

    mmc_pack = json.loads(json.dumps(MMC_PACK))
    mmc_pack["components"][1]["version"] = args.forge_version

    mods_dir = pathlib.Path(args.mods_dir)
    jars = sorted(mods_dir.glob("*.jar"))
    if not jars:
        raise SystemExit(f"no mod jars in {mods_dir}")
    quests_dir = pathlib.Path(args.quests_dir)
    if not quests_dir.exists():
        raise SystemExit(f"quests dir not found: {quests_dir}")
    pack_dir = pathlib.Path(args.pack_dir)

    # Optional SNBT patch: chapter overrides from zip replace upstream files
    patch_files = {}  # filename -> bytes
    if args.snbt_patch:
        with zipfile.ZipFile(args.snbt_patch) as z:
            for n in z.namelist():
                if n.startswith("config/ftbquests/quests/chapters/") and n.endswith(".snbt"):
                    patch_files[pathlib.Path(n).name] = z.read(n)
        print(f"SNBT patch: {len(patch_files)} chapter overrides: {sorted(patch_files)}")

    # Optional kubejs overlay: kubejs/assets/... entries -> minecraft/kubejs/assets/...
    overlay_files = {}  # arcname under minecraft/kubejs -> bytes
    if args.kubejs_overlay:
        with zipfile.ZipFile(args.kubejs_overlay) as z:
            for n in z.namelist():
                if n.startswith("kubejs/") and not n.endswith("/"):
                    overlay_files[n] = z.read(n)
        print(f"kubejs overlay: {len(overlay_files)} files: {sorted(overlay_files)}")

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mmc-pack.json", json.dumps(mmc_pack, indent=2))
        zf.writestr("instance.cfg", INSTANCE_CFG)
        zf.writestr("minecraft/options.txt", OPTIONS)
        for jar in jars:
            zf.write(jar, f"minecraft/mods/{jar.name}")
        for p in sorted(quests_dir.rglob("*")):
            if not p.is_file():
                continue
            arc = f"minecraft/config/ftbquests/quests/{p.relative_to(quests_dir)}"
            if p.parent == quests_dir / "chapters" and p.name in patch_files:
                zf.writestr(arc, patch_files[p.name])
            else:
                zf.write(p, arc)
        for arc, data in overlay_files.items():
            zf.writestr(f"minecraft/{arc}", data)
        if args.rucheck_script:
            zf.write(args.rucheck_script,
                     "minecraft/kubejs/startup_scripts/ru_check.js")
            print(f"ru_check script: {args.rucheck_script}")
        zf.write(pack_dir / "pack.mcmeta",
                 f"minecraft/resourcepacks/{PACK_NAME}/pack.mcmeta")
        add_dir(zf, pack_dir / "assets",
                f"minecraft/resourcepacks/{PACK_NAME}/assets")

    print(f"instance zip: {out} ({out.stat().st_size} bytes), "
          f"{len(jars)} mods, pack={PACK_NAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
