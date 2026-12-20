# -*- coding: utf-8 -*-
"""Boot patched PS3 Alice: Madness Returns in isolated local RPCS3,
monitor RPCS3.log / TTY.log for any UE3 IO/font/package errors, and capture live window screenshots."""
import os
import sys
import time
import ctypes
import subprocess
from ctypes import wintypes
from PIL import Image, ImageGrab
from local_paths import get_env_path, repo_path

RPCS3_DIR = get_env_path("RPCS3_DIR")
RPCS3_EXE = os.path.join(RPCS3_DIR, "rpcs3.exe")
EBOOT = repo_path('work', 'ps3_game', 'PS3_GAME', 'USRDIR', 'EBOOT.BIN')
SHOT_DIR = repo_path('work', 'rpcs3_shots')
os.makedirs(SHOT_DIR, exist_ok=True)

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
user32.SetProcessDPIAware()


def find_rpcs3_game_hwnd(pid):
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
            w = rect.right - rect.left
            h = rect.bottom - rect.top
            if w >= 300 and h >= 200:
                found.append((hwnd, buf.value, (rect.left, rect.top, rect.right, rect.bottom)))
        return True
    user32.EnumWindows(cb, 0)
    # Prefer the window whose title contains FPS / Alice / BLUS30607
    for item in found:
        if any(k in item[1].lower() for k in ("alice", "blus30607", "fps", "vulkan")):
            return item
    return found[0] if found else None


def capture_window(hwnd, bbox, out_path):
    # Vulkan swapchains bypass GDI PrintWindow; focus window and use DWM ImageGrab!
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.1)
    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    img = ImageGrab.grab(bbox=(rect.left, rect.top, rect.right, rect.bottom))
    img.save(out_path)
    return True, img.getextrema()


def send_key_real(hwnd, vk):
    # Focus window and send real hardware scan-code keyboard event so Qt/RPCS3 registers it
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.15)
    scan = user32.MapVirtualKeyW(vk, 0)
    KEYEVENTF_KEYUP = 0x0002
    user32.keybd_event(vk, scan, 0, 0)
    time.sleep(0.12)
    user32.keybd_event(vk, scan, KEYEVENTF_KEYUP, 0)


def main():
    # Clean old logs
    for lf in ("RPCS3.log", "TTY.log"):
        lp = os.path.join(RPCS3_DIR, lf)
        if os.path.exists(lp):
            try: os.remove(lp)
            except Exception: pass

    print(f"Launching RPCS3: {RPCS3_EXE} --no-gui {EBOOT}")
    proc = subprocess.Popen([RPCS3_EXE, "--no-gui", EBOOT], cwd=RPCS3_DIR)
    t0 = time.time()
    shot_idx = 0
    max_secs = 75
    # Default RPCS3 keyboard: Cross = 'X' (0x58), Start = Return (0x0D)
    press_schedule = [
        (16, 0x58),  # Cross -> dismiss HDD save dialog
        (24, 0x0D),  # Start -> skip EA/SH intro
        (30, 0x58),  # Cross -> skip intro
        (38, 0x0D),  # Start -> Press Start on title screen
        (46, 0x58),  # Cross -> Main Menu / New Game
        (54, 0x58),  # Cross -> Difficulty / Confirm -> Loading screen!
        (62, 0x58),
    ]
    fired = set()
    try:
        while time.time() - t0 < max_secs:
            if proc.poll() is not None:
                print(f"RPCS3 exited early with rc={proc.returncode} at {time.time()-t0:.1f}s")
                break
            elapsed = time.time() - t0
            info = find_rpcs3_game_hwnd(proc.pid)
            if info:
                hwnd, title, bbox = info
                for idx_p, (pt, vk) in enumerate(press_schedule):
                    if idx_p not in fired and elapsed >= pt:
                        fired.add(idx_p)
                        send_key_real(hwnd, vk)
                        print(f"  [{elapsed:5.1f}s] Sent VK {vk:#x}")
                if elapsed >= 22 and int(elapsed) % 5 == 0:
                    shot_idx += 1
                    out_png = os.path.join(SHOT_DIR, f"live_{shot_idx:02d}_{int(elapsed):03d}s.png")
                    ok, ext = capture_window(hwnd, bbox, out_png)
                    print(f"  [{elapsed:5.1f}s] Captured {os.path.basename(out_png)} title={title!r}")
            time.sleep(1.0)
    finally:
        if proc.poll() is None:
            print("Terminating RPCS3 cleanly...")
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()

    # Summarize RPCS3.log and TTY.log
    for lf in ("TTY.log", "RPCS3.log"):
        lp = os.path.join(RPCS3_DIR, lf)
        if os.path.exists(lp):
            txt = open(lp, "r", encoding="utf-8", errors="replace").read()
            print(f"\n=== {lf} ({len(txt)} bytes) ===")
            if lf == "TTY.log":
                print(txt[:3000])
            else:
                lines = [l for l in txt.splitlines() if any(k in l for k in ("E ", "F ", "ALICEFONTS", "COALESCED", "STARTUP", "ALICEGAME", "Error", "Failed", "Broken", "PS3TOC", "BLUS30607"))]
                print("\n".join(lines[:40]))
                if len(lines) > 40:
                    print(f"... ({len(lines)-40} more lines) ...")
                    print("\n".join(lines[-20:]))


if __name__ == "__main__":
    main()
