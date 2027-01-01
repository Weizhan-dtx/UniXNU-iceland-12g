#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build official UniXNU macOS Data seed and inject clean offline plists BEFORE packing.

Runs in CI on macOS with sudo. Uses official scripts/make-macos-data-seed.py in-process and wraps
packed_ramdisk.pack so the raw APFS container image is mounted once more to place clean offline
preferences (Dock, language, Stage Manager, Gatekeeper MDM EnableAssessment=false, launchd
disabled jobs, static wallpaper, timezone) and a single read-only diagnostic observer daemon.
Zero scripts on device modify any system preference or kill any process at runtime.
"""
import argparse
import contextlib
import datetime
import importlib.util
import io
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True


MOUNT_ROOT = None
OS_MOUNT_DIR = [None]


def write_real(p: Path, data: bytes, mode=0o644, uid=0, gid=0):
    # Materialize parent dirs inside seed image; never follow symlink out to OS template / runner root
    if MOUNT_ROOT is not None:
        parts = p.relative_to(MOUNT_ROOT).parts
        cur = Path(MOUNT_ROOT)
        for comp in parts[:-1]:
            cur = cur / comp
            if os.path.islink(cur):
                os.unlink(cur)
                cur.mkdir(parents=True, exist_ok=True)
            elif not cur.exists():
                cur.mkdir(parents=True, exist_ok=True)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["chflags", "nouchg,noschg", str(p.parent)], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.path.lexists(p):
        subprocess.run(["chflags", "nouchg,noschg", str(p)], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.unlink(p)
    with open(p, "wb") as f:
        f.write(data)
    os.chown(p, uid, gid)
    os.chmod(p, mode)


def write_plist(p: Path, obj, mode=0o644, uid=0, gid=0):
    write_real(p, plistlib.dumps(obj, fmt=plistlib.FMT_BINARY), mode, uid, gid)


def merge_plist(p: Path, updates: dict, mode=0o644, uid=0, gid=0):
    cur = {}
    if p.is_file() and not os.path.islink(p):
        try:
            cur = plistlib.loads(p.read_bytes())
        except Exception:
            cur = {}
    cur.update(updates)
    write_plist(p, cur, mode, uid, gid)


def wallpaper_index(now, url):
    image = {"type": "imageFile", "url": {"relative": url}}
    choice = {
        "Configuration": plistlib.dumps(image, fmt=plistlib.FMT_BINARY),
        "Files": [{"relative": url}],
        "Provider": "com.apple.wallpaper.choice.image",
    }
    return {
        "AllSpacesAndDisplays": {
            "Linked": {"Content": {"Choices": [choice], "EncodedOptionValues": "$null", "Shuffle": "$null"}},
        },
    }


# Read-only diagnostic observer: never changes preferences, never kills/restarts anything,
# never touches Dock/cfprefsd/loginwindow. Captures screenshot + state to kernel console and exits.
OBSERVER_SH = r'''#!/bin/sh
export PATH=/usr/bin:/bin:/sbin:/usr/sbin:/usr/libexec
i=0
while [ $i -lt 55 ]; do
  D=$(pgrep -x Dock | head -n 1)
  [ -n "$D" ] && break
  sleep 3
  i=$((i+1))
done
sleep 30
rm -f /tmp/obs.png /tmp/obs.jpg
( launchctl asuser 501 /usr/sbin/screencapture -x /tmp/obs.png >/tmp/obs_sc.log 2>&1 ) &
_sp=$!
( sleep 15; kill -9 $_sp 2>/dev/null || true ) >/dev/null 2>&1 &
_wd=$!
wait $_sp 2>/dev/null || true
kill -9 $_wd 2>/dev/null || true
if [ ! -s /tmp/obs.png ]; then
  ( /usr/sbin/screencapture -x /tmp/obs.png >/tmp/obs_sc2.log 2>&1 ) &
  _sp=$!
  ( sleep 12; kill -9 $_sp 2>/dev/null || true ) >/dev/null 2>&1 &
  _wd=$!
  wait $_sp 2>/dev/null || true
  kill -9 $_wd 2>/dev/null || true
fi
if [ -s /tmp/obs.png ]; then
  ( /usr/bin/sips -Z 1400 -s format jpeg -s formatOptions 70 /tmp/obs.png --out /tmp/obs.jpg >/dev/null 2>&1 ) &
  _sp=$!
  ( sleep 10; kill -9 $_sp 2>/dev/null || true ) >/dev/null 2>&1 &
  _wd=$!
  wait $_sp 2>/dev/null || true
  kill -9 $_wd 2>/dev/null || true
fi
{
  echo "OBS_DIAG_BEGIN"
  date
  sw_vers
  /usr/bin/csrutil status 2>&1
  /usr/sbin/spctl --status 2>&1
  echo "--- Dock uid 501 defaults ---"
  launchctl asuser 501 /usr/bin/defaults read com.apple.dock persistent-apps 2>&1 | grep -E "file-label|_CFURLString" | head -n 40
  echo "--- WindowManager & GlobalPrefs ---"
  launchctl asuser 501 /usr/bin/defaults read com.apple.WindowManager 2>&1 | head -n 20
  echo "--- Managed Preferences systempolicy ---"
  plutil -p "/Library/Managed Preferences/com.apple.systempolicy.control.plist" 2>&1
  echo "--- AppleARMBacklight dfps ---"
  ioreg -n AppleARMBacklight -r -w 0 2>&1 | grep -E 'dpu-dfps|brightness' | head -n 8
  echo "--- AppleSmartBattery Perf/GPU ---"
  ioreg -n AppleSmartBattery -r -w 0 2>&1 | grep -E '"GpuMHz"|"PerfMode"|"ThermalUnlock"|"CpuMMHz"|"CpuPMHz"|"GpuBw"' | head -n 15
  echo "--- TOP PROCS ---"
  ps -Ao pid,uid,state,pcpu,rss,comm -r | head -n 26
  echo "--- KEY PROCS STATES (lsd/iconservices/akd/adid/secd/coreaudiod) ---"
  ps -Ao pid,uid,state,pcpu,rss,comm | grep -E "lsd|iconservices|akd|adid|secd|coreaudiod|WindowServer|loginwindow|Dock|Finder|WallpaperAgent|syspolicyd" | grep -v grep
  echo "--- FairPlay/AKS/KeyStore registry ---"
  ioreg -c AppleKeyStore -r 2>&1 | head -n 12
  ioreg -l 2>/dev/null | grep -i -E "FairPlayIOKit|Native keystore state" | head -n 10
  echo "--- NVRAM ---"
  nvram -x -p 2>&1 | head -n 45
  echo "--- AKD / AppStore / Gatekeeper log snippets ---"
  log show --last 6m --style compact --predicate 'process == "akd" OR process == "App Store" OR process == "storeaccountd" OR process == "commerce" OR process == "syspolicyd"' 2>/dev/null | grep -i -E "error|fail|provision|anisette|-43|-45|gatekeeper|assess|enabled|disabled" | tail -n 60
  echo "OBS_DIAG_END"
} > /dev/console 2>&1
if [ -s /tmp/obs.jpg ]; then
  echo "SCR_OBS_BEGIN" > /dev/console
  base64 -i /tmp/obs.jpg > /dev/console 2>/dev/null || base64 < /tmp/obs.jpg > /dev/console
  echo "SCR_OBS_END" > /dev/console
fi
exit 0
'''



def apply_offline_config(mount: Path):
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None, microsecond=0)
    user = "unixnu"
    uh = mount / "Users" / user
    mode = 0o644

    # Gatekeeper MDM EnableAssessment=false (Apple official com.apple.systempolicy.control key)
    write_plist(mount / "Library/Managed Preferences/com.apple.systempolicy.control.plist", {
        "EnableAssessment": False,
        "AllowIdentifiedDevelopers": True,
    })

    # Skip Gatekeeper DMG verification storm + quarantine tags
    write_plist(mount / "Library/Preferences/com.apple.frameworks.diskimages.plist", {
        "skip-verify": True, "skip-verify-locked": True, "skip-verify-remote": True,
    })
    merge_plist(mount / "Library/Preferences/com.apple.LaunchServices.plist", {"LSQuarantine": False})
    merge_plist(uh / "Library/Preferences/com.apple.LaunchServices.plist", {"LSQuarantine": False}, uid=501, gid=20)

    # Liquid glass ON, native window animations ON, zh-Hans/zh_CN, clean app window behavior
    gp_updates = {
        "AppleLanguages": ["zh-Hans", "en"],
        "AppleLocale": "zh_CN",
        "reduceTransparency": False,
        "NSAutomaticWindowAnimationsEnabled": True,
        "NSQuitAlwaysKeepsWindows": False,
    }
    merge_plist(mount / "Library/Preferences/.GlobalPreferences.plist", gp_updates)
    merge_plist(uh / "Library/Preferences/.GlobalPreferences.plist", gp_updates, uid=501, gid=20)

    # Stage Manager enabled (left window-thumbnail workbench) without hiding widgets forcefully
    wm = {"GloballyEnabled": True, "StandardHideWidgets": False, "StageManagerHideWidgets": False}
    write_plist(mount / "Library/Preferences/com.apple.WindowManager.plist", wm)
    write_plist(uh / "Library/Preferences/com.apple.WindowManager.plist", wm, uid=501, gid=20)

    # Pinyin input source (Erhai seed_settings input_sources pattern) alongside ABC
    abc = {"InputSourceKind": "Keyboard Layout", "KeyboardLayout ID": 252, "KeyboardLayout Name": "ABC"}
    scim = {"Bundle ID": "com.apple.inputmethod.SCIM", "InputSourceKind": "Keyboard Input Method"}
    scim_mode = {"Bundle ID": "com.apple.inputmethod.SCIM", "Input Mode": "com.apple.inputmethod.SCIM.ITABC",
                 "InputSourceKind": "Input Mode"}
    write_plist(uh / "Library/Preferences/com.apple.HIToolbox.plist", {
        "AppleEnabledInputSources": [abc, scim, scim_mode],
        "AppleSelectedInputSources": [abc],
        "AppleCurrentKeyboardLayoutInputSourceID": "com.apple.keylayout.ABC",
    }, uid=501, gid=20)

    # Clean 12-item Dock with magnification + launch bounce, no Creator Studio placeholders
    apps = [
        ("Safari", "file:///Applications/Safari.app/"),
        ("信息", "file:///System/Applications/Messages.app/"),
        ("邮件", "file:///System/Applications/Mail.app/"),
        ("日历", "file:///System/Applications/Calendar.app/"),
        ("备忘录", "file:///System/Applications/Notes.app/"),
        ("照片", "file:///System/Applications/Photos.app/"),
        ("音乐", "file:///System/Applications/Music.app/"),
        ("App Store", "file:///System/Applications/App%20Store.app/"),
        ("系统设置", "file:///System/Applications/System%20Settings.app/"),
        ("计算器", "file:///System/Applications/Calculator.app/"),
        ("地图", "file:///System/Applications/Maps.app/"),
        ("提醒事项", "file:///System/Applications/Reminders.app/"),
    ]
    dock = {
        "persistent-apps": [
            {"tile-type": "file-tile", "tile-data": {
                "file-data": {"_CFURLString": u, "_CFURLStringType": 15},
                "file-label": lb,
            }}
            for lb, u in apps
        ],
        "persistent-others": [],
        "autohide": False, "tilesize": 52, "largesize": 78,
        "magnification": True, "launchanim": True,
        "minimize-to-application": True, "orientation": "bottom", "show-recents": False,
    }
    write_plist(uh / "Library/Preferences/com.apple.dock.plist", dock, mode=0o600, uid=501, gid=20)
    write_plist(mount / "Library/Preferences/com.apple.dock.plist", dock)

    # Clean TAL persistent-apps restore container removed (fresh empty state on first login)
    tal_dir = uh / "Library/Group Containers/group.com.apple.loginwindow.persistent-apps"
    # don't create any stale entries; ensure directory absent so loginwindow builds clean list
    write_plist(uh / "Library/Preferences/com.apple.loginwindow.plist", {"NSQuitAlwaysKeepsWindows": False}, mode=0o644, uid=501, gid=20)

    # Static wallpaper pointing at real DefaultDesktop.heic on OS volume (Erhai wallpaper_index style + Linked)
    wurl = "file:///System/Library/CoreServices/DefaultDesktop.heic"
    widx = wallpaper_index(now, wurl)
    write_plist(uh / "Library/Application Support/com.apple.wallpaper/Store/Index.plist", widx, uid=501, gid=20)

    # Timezone Asia/Shanghai
    tz_data = None
    cands = [Path("/usr/share/zoneinfo/Asia/Shanghai"), Path("/var/db/timezone/zoneinfo/Asia/Shanghai")]
    os_root = OS_MOUNT_DIR[0]
    if os_root is not None:
        cands += [Path(os_root) / "usr/share/zoneinfo/Asia/Shanghai", Path(os_root) / "var/db/timezone/zoneinfo/Asia/Shanghai"]
    for cp in cands:
        try:
            if cp.is_file() and not cp.is_symlink() and cp.stat().st_size > 50:
                tz_data = cp.read_bytes()
                break
        except Exception:
            pass
    assert tz_data and tz_data[:4] == b"TZif", "failed to locate real Asia/Shanghai TZif zoneinfo file"
    write_real(mount / "private/var/db/timezone/zoneinfo/Asia/Shanghai", tz_data, 0o644)
    # Native macOS marker preventing Spotlight from indexing Data volume (zero mdutil runtime commands)
    write_real(mount / ".metadata_never_index", b"", 0o644)
    lt = mount / "private/etc/localtime"
    if MOUNT_ROOT is not None:
        for comp in ("private", "etc"):
            pass
        for cur in (mount / "private", mount / "private/etc"):
            if os.path.islink(cur):
                os.unlink(cur)
            cur.mkdir(parents=True, exist_ok=True)
    else:
        lt.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(lt):
        os.unlink(lt)
    os.symlink("/var/db/timezone/zoneinfo/Asia/Shanghai", lt)

    # Erhai-style launchd disabled jobs (offline, loaded before first spawn -> zero hang callers)
    sys_dis = {
        "com.apple.watchdogd": True,
        "com.apple.mobileactivationd": True,
        "com.apple.prngseedd": True,
        "com.apple.modelcatalogd": True,
        "com.apple.softwareupdated": True,
        "com.apple.SoftwareUpdateNotificationManager": True,
    }
    usr_dis = {
        "com.apple.ModelCatalogAgent": True,
        "com.apple.SoftwareUpdateNotificationManager": True,
        "com.apple.DiskArbitrationAgent": True,
        "com.apple.MCXDiskSetup": True,
        "com.apple.FolderActionsDispatcher": True,
        "com.apple.appleseed.seedusaged.postinstall": True,
    }
    write_plist(mount / "private/var/db/com.apple.xpc.launchd/disabled.plist", sys_dis)
    write_plist(mount / "private/var/db/com.apple.xpc.launchd/disabled.501.plist", usr_dis)

    # Single read-only diagnostic observer daemon (pure camera/thermometer; touches nothing)
    write_real(mount / "private/var/db/unixnu-diagonly.sh", OBSERVER_SH.encode("utf-8"), 0o755, 0, 0)
    write_plist(mount / "Library/LaunchDaemons/org.unixnu.diagonly.plist", {
        "Label": "org.unixnu.diagonly",
        "ProgramArguments": ["/bin/sh", "/var/db/unixnu-diagonly.sh"],
        "RunAtLoad": True,
        "KeepAlive": False,
        "UserName": "root",
        "StandardOutPath": "/dev/null",
        "StandardErrorPath": "/dev/null",
    })
    print(f"[offline-seed] applied clean offline config into {mount}; dock_items={len(apps)}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--core", type=Path, required=True)
    ap.add_argument("--board", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--gib", type=int, default=64)
    args = ap.parse_args()

    import re
    text = (args.board / "configs/iceland_macos_defconfig").read_text()
    uuid = re.search(r'CONFIG_XNU_OWNER_DATA_VOLUME_UUID="([^"]+)"', text).group(1)

    sys.path.insert(0, str(args.core / "scripts"))
    from unixnu.cli import parser as cli_parser
    from unixnu.config import Context
    from unixnu.ipsw import Ipsw
    ctx = Context(cli_parser().parse_args(["status", "-D", str(args.board), "--target", "DEBUG", "--json"]))
    os_image = Ipsw(ctx).disk_image("OS")
    assert Path(os_image).is_file(), f"OS image not found: {os_image}"

    account = {
        "name": os.environ.get("LAB_USER") or "unixnu",
        "password": os.environ.get("LAB_PASSWORD") or "password",
    }
    with tempfile.TemporaryDirectory(prefix="acct-") as td:
        acc_path = Path(td) / "account.json"
        acc_path.write_text(json.dumps(account))

        # Load official make-macos-data-seed.py module
        ms_path = args.core / "scripts/make-macos-data-seed.py"
        spec = importlib.util.spec_from_file_location("macos_data_seed_official", ms_path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)

        orig_pack = m.packed_ramdisk.pack

        def pack_with_custom(raw, base):
            global MOUNT_ROOT
            mp = Path(str(raw) + ".mount_cfg")
            if mp.exists():
                shutil.rmtree(mp, ignore_errors=True)
            mp.mkdir(parents=True, exist_ok=True)
            attached = plistlib.loads(subprocess.check_output(
                ["hdiutil", "attach", "-nobrowse", "-owners", "on", "-noverify", "-mountpoint", str(mp), "-plist", str(raw)]
            ))
            dev = attached["system-entities"][0]["dev-entry"]
            try:
                MOUNT_ROOT = mp
                apply_offline_config(mp)
            finally:
                MOUNT_ROOT = None
                r = subprocess.run(["hdiutil", "detach", dev], capture_output=True, text=True)
                if r.returncode != 0:
                    subprocess.run(["hdiutil", "detach", dev, "-force"], check=True)
            orig_pack(raw, base)

        orig_build = m.build
        def build_wrap(parser, a_ns, os_mount):
            OS_MOUNT_DIR[0] = Path(os_mount)
            return orig_build(parser, a_ns, os_mount)
        m.build = build_wrap
        m.packed_ramdisk.pack = pack_with_custom
        old_argv = sys.argv
        old_stdin = sys.stdin
        out_tmp = Path(str(args.out) + ".official_tmp")
        if out_tmp.exists():
            out_tmp.unlink()
        try:
            sys.argv = [
                str(ms_path), str(os_image), str(out_tmp), "--gib", str(args.gib),
                "--skip-setup", "--user-stdin", "--auto-login", "--volume-uuid", str(uuid),
            ]
            sys.stdin = open(acc_path, "r", encoding="utf-8")
            try:
                m.main()
            except SystemExit as se:
                if se.code not in (0, None):
                    raise
        finally:
            sys.stdin = old_stdin
            sys.argv = old_argv

    os.chmod(out_tmp, 0o644)
    os.chown(out_tmp, 0, 0)
    os.replace(out_tmp, args.out)
    print(f"[offline-seed] wrote clean official Data seed -> {args.out} ({args.out.stat().st_size} B)", flush=True)


if __name__ == "__main__":
    main()
