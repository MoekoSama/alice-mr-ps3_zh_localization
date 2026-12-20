# -*- coding: utf-8 -*-
"""Deploy Alice 1 Chinese build (patched alice.ppu.self + DLC base + pak6_chs.pk3 + INT/*.urc + pak4_english.pk3)
to isolated local RPCS3 and capture live screenshots of menus & in-game Chinese subtitles!"""
import os
import time
import shutil
import ctypes
import subprocess
from ctypes import wintypes
from PIL import ImageGrab
from local_paths import REPO_ROOT, get_env_path

ROOT = REPO_ROOT
RPCS3_DIR = get_env_path("RPCS3_DIR")
RPCS3_EXE = os.path.join(RPCS3_DIR, "rpcs3.exe")
HDD_GAME = os.path.join(RPCS3_DIR, "dev_hdd0", "game", "BLUS30607")
HDD_EXDATA = os.path.join(RPCS3_DIR, "dev_hdd0", "home", "00000001", "exdata")
DLC_ORIG = os.path.join(ROOT, "work", "alice1_dlc_orig")
CHS_BUILD = os.path.join(ROOT, "work", "alice1_chs_build")
RAP_SRC = get_env_path("ALICE_DLC_RAP")
PS3_GAME_ALICE1_SELF = os.path.join(ROOT, "work", "ps3_game", "PS3_GAME", "USRDIR", "ALICE1", "BIN", "alice.ppu.self")
ORIG_SELF_BAK = os.path.join(ROOT, "work", "ps3_extract", "alice.ppu.self.orig")
SHOT_DIR = os.path.join(ROOT, "work", "rpcs3_shots_alice1")

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


def deploy():
    os.makedirs(HDD_EXDATA, exist_ok=True)
    shutil.copy2(RAP_SRC, os.path.join(HDD_EXDATA, os.path.basename(RAP_SRC)))

    # Backup original alice.ppu.self if not already backed up
    if not os.path.exists(ORIG_SELF_BAK):
        shutil.copy2(PS3_GAME_ALICE1_SELF, ORIG_SELF_BAK)
        print(f"Backed up original alice.ppu.self -> {ORIG_SELF_BAK}")

    # Deploy patched 3.55 HEN alice.ppu.self
    shutil.copy2(os.path.join(CHS_BUILD, "alice.ppu.self"), PS3_GAME_ALICE1_SELF)
    print(f"Deployed patched alice.ppu.self -> {PS3_GAME_ALICE1_SELF}")

    # Deploy original DLC USRDIR (skip existing identical files for speed!)
    src_usr = os.path.join(DLC_ORIG, "USRDIR")
    dst_usr = os.path.join(HDD_GAME, "USRDIR")
    copied = 0
    for r, _, fs in os.walk(src_usr):
        for fn in fs:
            sp = os.path.join(r, fn)
            rel = os.path.relpath(sp, src_usr)
            dp = os.path.join(dst_usr, rel)
            os.makedirs(os.path.dirname(dp), exist_ok=True)
            if not (os.path.exists(dp) and os.path.getsize(dp) == os.path.getsize(sp)):
                shutil.copy2(sp, dp)
                copied += 1
    print(f"Synced DLC base files to {dst_usr} (copied {copied} files)")

    # Overlay Chinese Alice 1 assets (pak6_chs.pk3, pak4_english.pk3, INT/*.urc)
    dst_base = os.path.join(dst_usr, "UNREALENGINE3", "Alice1", "bin", "base")
    shutil.copy2(os.path.join(CHS_BUILD, "base", "pak6_chs.pk3"), os.path.join(dst_base, "pak6_chs.pk3"))
    shutil.copy2(os.path.join(CHS_BUILD, "base", "pak4_english.pk3"), os.path.join(dst_base, "pak4_english.pk3"))
    src_int = os.path.join(CHS_BUILD, "base", "INT")
    dst_int = os.path.join(dst_base, "INT")
    for fn in os.listdir(src_int):
        shutil.copy2(os.path.join(src_int, fn), os.path.join(dst_int, fn))
    print(f"Overlaid Chinese pak6_chs.pk3, pak4_english.pk3, and INT/*.urc -> {dst_base}")

    # Create temporary junction for direct standalone alice.ppu.self boot in RPCS3
    junc_parent = os.path.join(RPCS3_DIR, "dev_hdd0", "game", "PS3_GAME", "USRDIR")
    junc_path = os.path.join(junc_parent, "Alice1")
    target_path = os.path.join(dst_usr, "UNREALENGINE3", "Alice1")
    os.makedirs(junc_parent, exist_ok=True)
    if not os.path.exists(junc_path):
        subprocess.run(["cmd", "/c", "mklink", "/J", junc_path, target_path], check=True)
        print(f"Created temp junction {junc_path} -> {target_path}")


def find_rpcs3_hwnd(pid):
    found = []
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        wpid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if wpid.value == pid:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            if (rect.right - rect.left) >= 300 and (rect.bottom - rect.top) >= 200:
                found.append((hwnd, buf.value))
        return True
    user32.EnumWindows(cb, 0)
    for item in found:
        if any(k in item[1].lower() for k in ("alice", "blus30607", "fps", "vulkan")):
            return item
    return found[0] if found else None


def capture(hwnd, out_p):
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.12)
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom)).save(out_p)


def send_vk(hwnd, vk):
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.12)
    scan = user32.MapVirtualKeyW(vk, 0)
    user32.keybd_event(vk, scan, 0, 0)
    time.sleep(0.12)
    user32.keybd_event(vk, scan, 0x0002, 0)


def run_test():
    os.makedirs(SHOT_DIR, exist_ok=True)
    for fn in os.listdir(SHOT_DIR):
        try: os.remove(os.path.join(SHOT_DIR, fn))
        except Exception: pass
    for lf in ("RPCS3.log", "TTY.log"):
        lp = os.path.join(RPCS3_DIR, lf)
        if os.path.exists(lp):
            try: os.remove(lp)
            except Exception: pass

    # Clear RPCS3 built-in screenshots dir so we know which ones are ours
    rp_shots = os.path.join(RPCS3_DIR, "screenshots")
    os.makedirs(rp_shots, exist_ok=True)
    before_shots = set(os.listdir(rp_shots))

    print(f"Booting Alice 1 directly: {RPCS3_EXE} --no-gui {PS3_GAME_ALICE1_SELF}")
    proc = subprocess.Popen([RPCS3_EXE, "--no-gui", PS3_GAME_ALICE1_SELF], cwd=RPCS3_DIR)
    t0 = time.time()
    max_secs = 85
    # Cross = 'X' (0x58), Start = Return (0x0D), Down = 0x28
    events = [
        (19, "key", 0x0D),   # Start -> enter Main Menu
        (22, "key", 0x58),   # Cross -> dismiss autosave warning
        (25, "key", 0x58),   # Cross -> NEW GAME
        (28, "key", 0x58),   # Cross -> EASY -> start intro FMV
        (36, "key", 0x58),   # Cross -> skip intro FMV!
        (38, "key", 0x0D),   # Start -> skip intro FMV (fallback)
        (46, "shot", "01_in_engine_1"),
        (52, "shot", "02_in_engine_2"),
        (58, "shot", "03_in_engine_3"),
        (64, "shot", "04_in_engine_4"),
        (70, "shot", "05_in_engine_5"),
        (76, "shot", "06_in_engine_6"),
        (82, "shot", "07_in_engine_7"),
    ]
    max_secs = 86
    fired = set()
    try:
        while time.time() - t0 < max_secs:
            if proc.poll() is not None:
                print(f"RPCS3 exited early with rc={proc.returncode} at {time.time()-t0:.1f}s")
                break
            el = time.time() - t0
            info = find_rpcs3_hwnd(proc.pid)
            if info:
                hwnd, title = info
                for i, (ts, kind, arg) in enumerate(events):
                    if i not in fired and el >= ts:
                        fired.add(i)
                        if kind == "key":
                            send_vk(hwnd, arg)
                            print(f"  [{el:5.1f}s] Sent VK {arg:#x}")
                        else:
                            # Send F12 for clean native Vulkan screenshot + desktop grab fallback
                            send_vk(hwnd, 0x7B)
                            time.sleep(0.25)
                            p = os.path.join(SHOT_DIR, f"{arg}.png")
                            capture(hwnd, p)
                            print(f"  [{el:5.1f}s] Captured {arg}.png + F12 ({title})")
            time.sleep(0.5)
    finally:
        if proc.poll() is None:
            print("Terminating RPCS3 cleanly...")
            proc.terminate()
            try: proc.wait(timeout=5)
            except Exception: proc.kill()

    new_shots = sorted(set(os.listdir(rp_shots)) - before_shots)
    print(f"\nNative RPCS3 F12 screenshots ({len(new_shots)}): {new_shots}")
    for idx_s, sn in enumerate(new_shots, 1):
        shutil.copy2(os.path.join(rp_shots, sn), os.path.join(SHOT_DIR, f"native_{idx_s:02d}_{sn}"))

    # Check log/TTY.log & log/RPCS3.log for any font/shader/crash errors
    for lf in ("TTY.log", "RPCS3.log"):
        lp = os.path.join(RPCS3_DIR, "log", lf)
        if os.path.exists(lp):
            txt = open(lp, encoding="utf-8", errors="replace").read()
            bad = [l for l in txt.splitlines() if any(k in l.lower() for k in ("cjk", "font", "fatal", "crash", "access violation", "asrafel", "pak6", "ritualfont"))]
            print(f"\n=== log/{lf} ({len(txt)}B) relevant lines ({len(bad)}) ===")
            for l in bad[:30]:
                print(" ", l[:200])


if __name__ == "__main__":
    deploy()
    run_test()
