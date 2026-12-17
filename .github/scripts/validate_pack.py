#!/usr/bin/env python3
"""Validate the RU resource pack structure and translation coverage.

Checks:
  * pack.mcmeta parses and declares pack_format 15 (Minecraft 1.20.1)
  * assets/ftbquests/lang/ru_ru.json parses as UTF-8 JSON, no BOM,
    no duplicate keys, all values are strings
  * every {ftbquests.*} language key referenced by the upstream quest
    SNBT files exists in ru_ru.json
  * (info) how many values are still byte-identical to the upstream
    English lang file (proper names / contributor names are expected)
"""
import argparse
import json
import pathlib
import re
import sys


def load_json_no_dups(path: pathlib.Path) -> dict:
    raw = path.read_bytes()
    if raw[:3] == b"\xef\xbb\xbf":
        raise SystemExit(f"FAIL: {path} starts with a UTF-8 BOM")
    text = raw.decode("utf-8")  # raises on invalid UTF-8

    dups = []

    def hook(pairs):
        obj = {}
        for k, v in pairs:
            if k in obj:
                dups.append(k)
            obj[k] = v
        return obj

    data = json.loads(text, object_pairs_hook=hook)
    if dups:
        raise SystemExit(f"FAIL: {path} has duplicate keys: {dups[:10]}")
    return data


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack-dir", default=".")
    ap.add_argument("--upstream-quests", required=True,
                    help="dir with upstream SNBT quest files")
    ap.add_argument("--en-lang", default=None,
                    help="optional upstream en_us.json for stats")
    args = ap.parse_args()

    pack_dir = pathlib.Path(args.pack_dir)
    failures = []

    meta_path = pack_dir / "pack.mcmeta"
    try:
        meta = load_json_no_dups(meta_path)
        fmt = meta.get("pack", {}).get("pack_format")
        if fmt != 15:
            failures.append(f"pack.mcmeta pack_format={fmt!r}, expected 15")
        else:
            print(f"OK: pack.mcmeta pack_format=15 ({meta['pack'].get('description', '')!r})")
    except SystemExit as e:
        failures.append(str(e).replace("FAIL: ", ""))
    except Exception as e:  # noqa: BLE001
        failures.append(f"pack.mcmeta does not parse: {e}")

    lang_path = pack_dir / "assets/ftbquests/lang/ru_ru.json"
    if not lang_path.exists():
        print(f"FAIL: {lang_path} is missing")
        return 1
    try:
        lang = load_json_no_dups(lang_path)
    except SystemExit as e:
        print(e)
        return 1
    except Exception as e:  # noqa: BLE001
        print(f"FAIL: ru_ru.json does not parse: {e}")
        return 1

    non_str = [k for k, v in lang.items() if not isinstance(v, str)]
    if non_str:
        failures.append(f"non-string values in ru_ru.json: {non_str[:10]}")
    print(f"OK: ru_ru.json parsed, {len(lang)} keys, no BOM, no duplicates")

    # Coverage: every {ftbquests.*} ref in upstream SNBT must be in ru_ru
    quests_dir = pathlib.Path(args.upstream_quests)
    ref_pat = re.compile(r"\{(ftbquests\.[^}]+)\}")
    refs = set()
    snbt_files = list(quests_dir.rglob("*.snbt"))
    for f in snbt_files:
        refs.update(ref_pat.findall(f.read_text(encoding="utf-8", errors="ignore")))
    missing = sorted(refs - set(lang))
    print(f"SNBT files: {len(snbt_files)}, language key refs: {len(refs)}")
    if missing:
        failures.append(f"{len(missing)} SNBT-referenced keys missing in ru_ru.json, first: {missing[:10]}")
    else:
        print(f"OK: all {len(refs)} SNBT-referenced keys present in ru_ru.json")

    if args.en_lang:
        en = json.loads(pathlib.Path(args.en_lang).read_text(encoding="utf-8"))
        identical = [k for k in lang if lang[k] == en.get(k)
                     and re.search(r"[A-Za-z]{3}", lang[k])
                     and not lang[k].startswith("{image")]
        print(f"INFO: {len(identical)} values byte-identical to en_us.json "
              f"(proper names, contributor names, image refs expected)")
        if len(identical) > 250:
            failures.append(f"suspiciously many untranslated values: {len(identical)}")

    if failures:
        for f in failures:
            print(f"FAIL: {f}")
        return 1
    print("VALIDATION PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
