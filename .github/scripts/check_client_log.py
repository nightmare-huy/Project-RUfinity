#!/usr/bin/env python3
"""Verify the headless Minecraft client test:

1) client booted (offline user, resource reload, menu reached);
2) the RUCHECK kubejs probe logged real I18n.get() values - the LAST
   post-init dump must match the pack's ru_ru.json values byte-for-byte
   for every sampled key (this is the actual in-game translation check,
   incl. kubejs-overlay priority over the pack's own lang file).

Findings are also emitted as GitHub workflow annotations (::error:: /
::notice::) so they are readable via the check-runs API without logs.
"""
import argparse
import collections
import json
import pathlib
import sys

SAMPLE_KEYS = [
    'ftbquests.chapter.welcome.quest6.title',
    'ftbquests.chapter.welcome.quest6.subtitle',
    'ftbquests.chapter.welcome.quest6.description1',
    'ftbquests.chapter.welcome.quest1.title',
    'ftbquests.chapter.functional_storage.quest1.description1',
    'ftbquests.chapter.functional_storage.quest25.subtitle',
    'ftbquests.chapter.functional_storage.quest25.description3',
    'ftbquests.chapter.flux_networks.quest1.description1',
    'ftbquests.chapter.endgame.quest5.description1',
    'ftbquests.chapter.woot.quest67.description1',
    'ftbquests.chapter.woot.quest67.task_7E84E8CA3F42D399.title',
    'ftbquests.chapter.woot.quest66.description1',
]


def ann(kind, title, msg):
    msg = str(msg).replace('%', '%25').replace('\r', ' ').replace('\n', ' ')[:900]
    title = str(title).replace('%', '%25').replace('\r', ' ').replace('\n', ' ')[:200]
    print(f"::{kind} title={title}::{msg}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    ap.add_argument("--pack-ru", default="assets/ftbquests/lang/ru_ru.json")
    ap.add_argument("--screenshot", nargs="*", default=[])
    args = ap.parse_args()

    failures = []
    log_path = pathlib.Path(args.log)
    if not args.log or not log_path.exists():
        print(f"FAIL: client log not found: {log_path}")
        ann("error", "client log missing",
            f"latest.log not found at {log_path!r}; client likely never launched "
            f"(see prism-launch.log in artifacts / launch step output)")
        return 1
    log = log_path.read_text(encoding="utf-8", errors="replace")
    expected = json.loads(pathlib.Path(args.pack_ru).read_text(encoding="utf-8"))

    checks = {
        "user was set (offline launch)": "Setting user:",
        "resource manager reloaded": "Reloading ResourceManager",
        "RU resource pack enabled": "file/ProjectInfinityRU",
        "FTB Quests mod present": "ftbquests",
        "reached main menu (sound engine started)": "Sound engine started",
        "KubeJS mod loaded": "kubejs",
    }
    for label, needle in checks.items():
        if needle in log:
            print(f"OK: {label}")
        else:
            failures.append(label)
            print(f"FAIL: {label} (missing {needle!r} in log)")

    # ---- RUCHECK dumps ----
    dumps = collections.OrderedDict()  # tag -> {key: value}
    errors = []
    for line in log.splitlines():
        i = line.find("RUCHECK|")
        if i < 0:
            continue
        parts = line[i + len("RUCHECK|"):].split("|", 3)
        if len(parts) < 3:
            continue
        tag, key, value = parts[0], parts[1], parts[2] if len(parts) > 2 else ""
        if tag == "ERR":
            errors.append(line.strip())
            continue
        dumps.setdefault(tag, {})[key] = value

    tags = list(dumps.keys())
    print(f"RUCHECK dump tags seen: {tags}")
    ann("notice", "RUCHECK tags", f"dump tags seen: {tags}")
    for e in errors[:10]:
        print(f"RUCHECK script error: {e[:300]}")
        ann("error", "RUCHECK script error", e[:300])

    probe_tags = [t for t in tags if t != "init" and
                  'ftbquests.chapter.welcome.quest6.title' in dumps[t]]
    if not probe_tags:
        failures.append("no post-init RUCHECK dump with sampled keys")
        ann("error", "RUCHECK missing",
            f"no post-init dump; tags={tags}; script errors={errors[:3]}")
    else:
        tag = probe_tags[-1]
        d = dumps[tag]
        print(f"using last probe dump: {tag}")
        ann("notice", "RUCHECK dump tag", f"last probe dump tag: {tag}")
        lang = d.get("__lang__", "")
        if lang == "ru_ru":
            print("OK: selected language is ru_ru")
        else:
            failures.append(f"selected language {lang!r} != ru_ru")
            ann("error", "RUCHECK lang", f"selected language {lang!r}")
        packs = d.get("__packs__", "")
        print(f"selected packs: {packs}")
        ann("notice", "selected resource packs", packs or "(empty)")
        if "ProjectInfinityRU" not in packs:
            failures.append("RU pack not in selected resource packs")
        for k in SAMPLE_KEYS:
            want = expected.get(k)
            got = d.get(k)
            if want is None:
                failures.append(f"{k}: no expected value in pack ru_ru.json")
                continue
            if got == want:
                print(f"OK: {k} == pack value")
                ann("notice", f"RUCHECK ok {k}", got)
            else:
                failures.append(f"{k}: in-game value differs from pack")
                print(f"FAIL: {k}\n  in-game: {got!r}\n  pack:    {want!r}")
                ann("error", f"RUCHECK mismatch {k}",
                    f"in-game={got!r} pack={want!r}")

    for shot in args.screenshot:
        p = pathlib.Path(shot)
        if p.exists() and p.stat().st_size > 10000:
            print(f"OK: screenshot {shot} ({p.stat().st_size} bytes)")
        else:
            failures.append(f"screenshot {shot}")
            print(f"FAIL: screenshot {shot} missing or too small")

    if failures:
        print("CLIENT CHECK FAILED:", failures)
        ann("error", "CLIENT CHECK FAILED", "; ".join(failures))
        return 1
    print("CLIENT CHECK PASSED: client booted and I18n.get returned pack "
          "translations in-game (incl. kubejs overlay priority)")
    ann("notice", "CLIENT CHECK PASSED",
        "I18n.get values match pack translations in-game")
    return 0


if __name__ == "__main__":
    sys.exit(main())
