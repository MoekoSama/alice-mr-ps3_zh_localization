# -*- coding: utf-8 -*-
"""Build Alice 1 HD (DLC) Chinese localization:
1. Collect all unique non-ASCII chars from outputs/dlc_alice1_en_zh.json (<= 1,564 slots).
2. Render 1024x1024 pure Alibaba PuHuiTi 3.0 Medium atlas (22x30 cells, 46x34 = 1,564 slots, 4.00 MB VRAM)
   as gfx/fonts/cjk_puhuiti.tga (type=2 32-bit BGRA bottom-left origin, identical to asrafel.tga).
3. Build pak6_chs.pk3 (fonts/asrafel.ritualfont with lead=22.0 & trail=0.0 width slots,
   fonts/cjk_puhuiti.ritualfont, scripts/cjk_font.shader, gfx/fonts/cjk_puhuiti.tga).
4. Encode and rebuild INT/*.urc (8 files) and pak4_english.pk3 (43 dialog/*.tlk files) in disjoint 2-byte encoding:
   lead b0 in 0xB8..0xD9 (row 0..33), trail b1 in 0x80..0xAD (col 0..45).
5. Assemble PPC64 BE CJK code cave in alice.ppu.elf (with Capstone round-trip disassembly verification!)
   and resign to 3.55 retail-signed HEN-compatible alice.ppu.self via scetool.exe.
"""
import os
import re
import json
import struct
import shutil
import zipfile
import subprocess
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from capstone import Cs, CS_ARCH_PPC, CS_MODE_64, CS_MODE_BIG_ENDIAN
from local_paths import REPO_ROOT, get_env_path

ROOT = REPO_ROOT
DLC_JSON = os.path.join(ROOT, "outputs", "dlc_alice1_en_zh.json")
DLC_ORIG_BASE = os.path.join(ROOT, "work", "alice1_dlc_orig", "USRDIR", "UNREALENGINE3", "Alice1", "bin", "base")
ELF_ORIG = os.path.join(ROOT, "work", "alice1_elf", "alice.ppu.elf")
SELF_ORIG = os.path.join(ROOT, "work", "ps3_game", "PS3_GAME", "USRDIR", "ALICE1", "BIN", "alice.ppu.self")
SCETOOL_DIR = get_env_path("SCETOOL_DIR")
SCETOOL_EXE = os.path.join(SCETOOL_DIR, "tool", "scetool.exe")
FONT_MEDIUM = get_env_path("ALIBABA_FONT_MED")

OUT_WORK = os.path.join(ROOT, "work", "alice1_chs_build")
OUT_BASE = os.path.join(OUT_WORK, "base")
OUT_ELF = os.path.join(OUT_WORK, "alice.ppu.patched.elf")
OUT_SELF = os.path.join(OUT_WORK, "alice.ppu.self")
PREVIEW_DIR = os.path.join(ROOT, "work", "analysis_previews")

# Grid & disjoint 2-byte encoding constants
ATLAS_W, ATLAS_H = 1024, 1024
CELL_W, CELL_H = 20, 30
GRID_COLS = ATLAS_W // CELL_W  # 51 (0..50 -> b1 = 0x80..0xB2)
GRID_ROWS = ATLAS_H // CELL_H  # 34 (0..33 -> b0 = 0xB8..0xD9)
B0_BASE = 0xB8
B1_BASE = 0x80
MAX_SLOTS = GRID_COLS * GRID_ROWS  # 1,734


# ==================== PPC64 BE ASSEMBLER ====================

def ppc_b(src, dst, lk=0):
    diff = dst - src
    assert diff % 4 == 0 and -0x2000000 <= diff < 0x2000000, f"b out of range: {src:#x} -> {dst:#x}"
    return (18 << 26) | (diff & 0x03FFFFFC) | lk

def ppc_bc(bo, bi, src, dst):
    diff = dst - src
    assert diff % 4 == 0 and -0x8000 <= diff < 0x8000, f"bc out of range: {src:#x} -> {dst:#x}"
    return (16 << 26) | (bo << 21) | (bi << 16) | (diff & 0xFFFC)

def ppc_addi(rt, ra, si): return (14 << 26) | (rt << 21) | (ra << 16) | (si & 0xFFFF)
def ppc_addis(rt, ra, si): return (15 << 26) | (rt << 21) | (ra << 16) | (si & 0xFFFF)
def ppc_ori(ra, rs, ui): return (24 << 26) | (rs << 21) | (ra << 16) | (ui & 0xFFFF)
def ppc_or(ra, rs, rb): return (31 << 26) | (rs << 21) | (ra << 16) | (rb << 11) | (444 << 1)
def ppc_lwz(rt, ra, d): return (32 << 26) | (rt << 21) | (ra << 16) | (d & 0xFFFF)
def ppc_lbz(rt, ra, d): return (34 << 26) | (rt << 21) | (ra << 16) | (d & 0xFFFF)
def ppc_stw(rs, ra, d): return (36 << 26) | (rs << 21) | (ra << 16) | (d & 0xFFFF)
def ppc_std(rs, ra, ds):
    assert ds % 4 == 0
    return (62 << 26) | (rs << 21) | (ra << 16) | (ds & 0xFFFC)
def ppc_lfs(frt, ra, d): return (48 << 26) | (frt << 21) | (ra << 16) | (d & 0xFFFF)
def ppc_lfd(frt, ra, d): return (50 << 26) | (frt << 21) | (ra << 16) | (d & 0xFFFF)
def ppc_stfs(frs, ra, d): return (52 << 26) | (frs << 21) | (ra << 16) | (d & 0xFFFF)
def ppc_cmpwi(cr, ra, si): return (11 << 26) | (cr << 23) | (ra << 16) | (si & 0xFFFF)
def ppc_cmplwi(cr, ra, ui): return (10 << 26) | (cr << 23) | (ra << 16) | (ui & 0xFFFF)
def ppc_cmpw(cr, ra, rb): return (31 << 26) | (cr << 23) | (ra << 16) | (rb << 11) | (0 << 1)
def ppc_extsw(ra, rs): return (31 << 26) | (rs << 21) | (ra << 16) | (986 << 1)
def ppc_rlwinm(ra, rs, sh, mb, me): return (21 << 26) | (rs << 21) | (ra << 16) | (sh << 11) | (mb << 6) | (me << 1)
def ppc_clrldi(ra, rs, n):
    # rldicl ra, rs, 0, n -> op=30, sh=0, mb=n (split mb[0..4] in bits 6..10, mb[5] in bit 5)
    mb_enc = ((n & 31) << 1) | ((n >> 5) & 1)
    return (30 << 26) | (rs << 21) | (ra << 16) | (0 << 11) | (mb_enc << 5) | (0 << 2)
def ppc_fcfid(frt, frb): return (63 << 26) | (frt << 21) | (frb << 11) | (846 << 1)
def ppc_frsp(frt, frb): return (63 << 26) | (frt << 21) | (frb << 11) | (12 << 1)
def ppc_fadds(frt, fra, frb): return (59 << 26) | (frt << 21) | (fra << 16) | (frb << 11) | (21 << 1)
def ppc_fmuls(frt, fra, frc): return (59 << 26) | (frt << 21) | (fra << 16) | (frc << 6) | (25 << 1)
def ppc_nop(): return 0x60000000

# CR7 bit indices: lt=28, gt=29, eq=30
CR7_LT, CR7_GT, CR7_EQ = 28, 29, 30
BO_TRUE, BO_FALSE = 12, 4


# Hardcoded in-game R_DrawString English dialogs/buttons in alice.ppu.elf (VA 0x325be8..0x328308).
# All sibling FR/DE/ES strings in this range are Latin-1 -> rendered by R_DrawString (2-byte CJK encoding).
# Note: The parchment popup renderer (0x80200) wraps only on ASCII space or '\n', so explicit '\n' is inserted
# every ~14-16 CJK chars to keep every popup neatly centered inside the parchment frame!
# Format: va: (expected_orig_ascii, max_cap_bytes, zh_text)
ELF_HARDCODED_ZH = {
    0x325BE8: ("Saving...", 15, "保存中..."),
    0x325C20: ("Loading", 7, "载入中"),
    0x325C50: ("Deleting", 15, "删除中..."),
    0x325CD8: ("An error occurred while deleting", 39, "删除时发生错误。"),
    0x325E58: (
        "Warning: \nStarting a new game will overwrite the existing autosave. \nProceed?",
        79,
        "警告：\n开始新游戏将会覆盖当前的自动存档。\n是否继续？",
    ),
    0x326088: (
        "Warning: \nStarting a new game will overwrite the existing autosave, and you will lose any unsaved progress. \nProceed?",
        119,
        "警告：\n开始新游戏将覆盖当前自动存档，\n并丢失所有未保存的进度。\n是否继续？",
    ),
    0x326250: (
        "Warning: \nStarting a new game will lose any unsaved progress. \nProceed?",
        71,
        "警告：\n开始新游戏将丢失未保存的进度。\n是否继续？",
    ),
    0x326420: (
        "Warning: \nThis game autosaves at various points. Do not power off the system when this icon appears.",
        103,
        "警告：\n本游戏会在特定节点自动保存。\n此图标出现时请勿关闭主机电源。",
    ),
    0x326580: (
        "Loading will cause you to lose any unsaved progress. \nProceed?",
        63,
        "载入存档将丢失所有未保存的进度。\n是否继续？",
    ),
    0x326680: (
        "Quiting will cause you to lose any unsaved progress. \nProceed?",
        63,
        "退出游戏将丢失所有未保存的进度。\n是否继续？",
    ),
    0x326780: (
        "This will overwrite the existing save. \nProceed?",
        55,
        "此操作将覆盖现有存档。\n是否继续？",
    ),
    0x326970: (
        "The selected device has save data on it. Selecting it will cause your saved data to be overwritten. Are you sure you want to continue?",
        135,
        "所选存储设备中已存在存档数据，\n选择该设备将覆盖现有存档。\n确定要继续吗？",
    ),
    0x326B88: (
        "This slot is restricted to the autosave. \nPlease choose a different slot to create a new save.",
        95,
        "该栏位仅供自动存档使用。\n请选择其他栏位创建新存档。",
    ),
    0x326C80: ("You must be in a game to save.", 31, "必须在进行游戏时才能保存。"),
    0x326D20: ("You can't save when dead", 31, "死亡状态下无法保存。"),
    0x326DD8: ("You must be signed in to save.", 31, "必须登录账户才能保存。"),
    0x326E18: (
        "You must be signed in to change the storage device.",
        55,
        "必须登录账户才能更换存储设备。",
    ),
    0x326F68: (
        "You must sign-in to a non-guest profile to play this game.",
        63,
        "必须登录非访客账户\n才能游玩本游戏。",
    ),
    0x3270A0: (
        "You are not signed in. \nYou will be unable to save the game while signed out.",
        79,
        "您尚未登录账户。\n未登录状态下将无法保存游戏进度。",
    ),
    0x327330: (
        "No Storage Device was chosen. Saving and Loading will not occur until a valid storage device is chosen. You can select a storage device from the Load-Save menu.",
        167,
        "尚未选择存储设备。\n选择有效存储设备前无法保存或载入。\n您可以在「载入/保存」菜单中选择设备。",
    ),
    0x327518: (
        "An error occurred while trying to enumerate save games. No save games have been loaded.",
        87,
        "读取存档列表时发生错误。\n未能载入任何存档。",
    ),
    0x3276B0: (
        "An error occurred while trying to enumerate save games. Configuration and save games have not been loaded.",
        111,
        "读取存档列表时发生错误。\n未能载入设置与存档数据。",
    ),
    0x327760: ("Please Wait", 15, "请稍候"),
    0x3278C8: (
        "The previously selected storage device is no longer accessible, please choose a valid storage device.",
        103,
        "之前选择的存储设备已不可访问，\n请选择一个有效的存储设备。",
    ),
    0x327A30: (
        "You have returned to the title screen because a sign-in change occurred.",
        79,
        "因登录状态发生变更，\n已返回标题画面。",
    ),
    0x327B10: ("Are you sure you want to delete this save?", 47, "确定要删除此存档吗？"),
    0x327BD8: ("Cancel? All changes will be lost.", 39, "确认取消？所有更改都将丢失。"),
    0x327E40: (
        "Not enough space on storage device to save game data.  You will need to select a new storage device in order to save game progress.  Do you want to select one now?",
        167,
        "存储设备空间不足，无法保存游戏数据。\n需要选择新的存储设备才能保存进度。\n是否立即选择？",
    ),
    0x327F90: ("An error prevented the file from saving.", 47, "发生错误，无法保存文件。"),
    0x328088: ("The save data is corrupt and unable to be loaded.", 55, "存档数据已损坏，无法载入。"),
    0x328158: ("An error prevented the file from loading.", 47, "发生错误，无法载入文件。"),
    0x328188: ("OK", 7, "确定"),
    0x3281B0: ("Yes", 7, "是"),
    0x3281C8: ("No", 7, "否"),
    0x328210: ("Empty Savegame", 15, "空白存档"),
    0x328258: ("Save Slot", 15, "存档栏位"),
    0x328308: (
        "Please reconnect the controller to continue",
        47,
        "请重新连接控制器以继续游戏",
    ),
}

# PS3 XMB cellSaveData PARAM.SFO metadata strings (VA 0x328370..0x3284b0).
# Sibling FR/DE/ES strings at 0x328358..0x32842e are standard UTF-8 -> encode as UTF-8!
ELF_XMB_UTF8_ZH = {
    0x328370: ("Config Data", 15, "配置数据"),
    0x328430: ("Audio Levels, Input Configuration, and other Settings", 55, "音量、按键配置及其他设置"),
    0x3284A0: ("Save Data", 15, "存档数据"),
    0x3284B0: ("American McGee's Alice", 23, "爱丽丝梦游魔境"),
}


def sanitize_zh(text, is_urc=False, keep_newlines=False):
    """Ensure clean Chinese text with no broken quotes or stray control chars."""
    s = text.replace("\r", "")
    if not keep_newlines:
        s = s.replace("\n", " ")
    # Convert ASCII double quotes inside URC titles to Chinese quotes so .urc syntax never breaks
    if is_urc and '"' in s:
        out = []
        open_q = True
        for ch in s:
            if ch == '"':
                out.append("“" if open_q else "”")
                open_q = not open_q
            else:
                out.append(ch)
        s = "".join(out)
    # Replace ASCII curly-prone or rare control chars if any
    return s


def build_charset_and_atlas():
    j = json.load(open(DLC_JSON, "r", encoding="utf-8"))
    entries = j["entries"]

    base_non_ascii = set()
    # Add useful fallback punctuation so nothing can ever miss
    for extra in "，。！？：；、“”‘’（）《》【】—…·～　":
        base_non_ascii.add(extra)

    for e in entries:
        zh = e.get("zh") or ""
        if not zh:
            continue
        zh_clean = sanitize_zh(zh, is_urc=(e["category"] == "ui_urc"))
        for ch in zh_clean:
            if ord(ch) >= 0x80:
                base_non_ascii.add(ch)

    # Preserve exact sorted slot order (0..1384) for DLC JSON chars for 100% backward compatibility,
    # and append any extra non-ASCII chars needed by ELF_HARDCODED_ZH at slots 1385+!
    base_chars = sorted(base_non_ascii, key=ord)
    extra_non_ascii = set()
    for _, _, zh in ELF_HARDCODED_ZH.values():
        for ch in zh:
            if ord(ch) >= 0x80 and ch not in base_non_ascii:
                extra_non_ascii.add(ch)
    extra_chars = sorted(extra_non_ascii, key=ord)
    chars = base_chars + extra_chars
    assert len(chars) <= MAX_SLOTS, f"Too many non-ASCII chars: {len(chars)} > {MAX_SLOTS}"
    print(
        f"Alice 1 CJK charset: {len(chars)} / {MAX_SLOTS} slots "
        f"(base={len(base_chars)} + elf_extra={len(extra_chars)}, {GRID_COLS}x{GRID_ROWS} grid on {ATLAS_W}x{ATLAS_H})"
    )

    char_to_bytes = {}
    for idx, ch in enumerate(chars):
        row = idx // GRID_COLS
        col = idx % GRID_COLS
        b0 = B0_BASE + row
        b1 = B1_BASE + col
        assert B0_BASE <= b0 < B0_BASE + GRID_ROWS and B1_BASE <= b1 < B1_BASE + GRID_COLS
        char_to_bytes[ch] = bytes([b0, b1])

    # Render 1024x1024 Alibaba PuHuiTi 3.0 Medium RGBA atlas
    # Cell is 20x30 px (matching asrafel height=30, where 'A'/'M' sit at y=3..17, vertical center=10.0!)
    # Draw 18px PuHuiTi centered at y=10.0 (y=2..18) so UI buttons & mixed ASCII/CJK align pixel-perfectly!
    font = ImageFont.truetype(FONT_MEDIUM, 18)
    atlas = Image.new("RGBA", (ATLAS_W, ATLAS_H), (255, 255, 255, 0))
    alpha_img = Image.new("L", (ATLAS_W, ATLAS_H), 0)

    ref_bb = font.getbbox("爱")
    ref_h = ref_bb[3] - ref_bb[1]
    # Exact optical vertical center y = 10.0 matching original asrafel.tga ('A' y=3..17, center=10.0)
    TARGET_CENTER_Y = 10.0
    base_y_offset = int(round(TARGET_CENTER_Y - ref_h / 2.0)) - ref_bb[1]

    for idx, ch in enumerate(chars):
        row = idx // GRID_COLS
        col = idx % GRID_COLS
        cx = col * CELL_W
        cy = row * CELL_H

        bb = font.getbbox(ch)
        if bb is None:
            continue
        gw = bb[2] - bb[0]
        gh = bb[3] - bb[1]

        # Render into isolated cell to guarantee zero bleed outside [cx+1..cx+CELL_W-1, cy+1..cy+CELL_H-1]
        cell = Image.new("L", (CELL_W, CELL_H), 0)
        cdraw = ImageDraw.Draw(cell)
        # Center horizontally; for full-width punctuation keep natural optical alignment
        draw_x = (CELL_W - gw) // 2 - bb[0]
        if ch in "，。、；：！？）》】":
            draw_x = max(1, min(3, (CELL_W - gw) // 2)) - bb[0]
        elif ch in "（《【“‘":
            draw_x = max(1, CELL_W - gw - 3) - bb[0]
        draw_y = base_y_offset
        # Clamp if unusually tall glyph (e.g., quotes/ellipsis) would touch 1px border
        top_px = draw_y + bb[1]
        bot_px = draw_y + bb[3]
        if top_px < 1:
            draw_y += (1 - top_px)
        elif bot_px > CELL_H - 1:
            draw_y -= (bot_px - (CELL_H - 1))
        if draw_x + bb[0] < 1:
            draw_x = 1 - bb[0]
        elif draw_x + bb[2] > CELL_W - 1:
            draw_x = (CELL_W - 1) - bb[2]

        cdraw.text((draw_x, draw_y), ch, fill=255, font=font)
        # Enforce 1px transparent safety border on all 4 edges so bilinear filtering NEVER bleeds!
        c_arr = np.array(cell)
        c_arr[0, :] = 0
        c_arr[-1, :] = 0
        c_arr[:, 0] = 0
        c_arr[:, -1] = 0
        alpha_img.paste(Image.fromarray(c_arr), (cx, cy))

    # Compose pure white RGB + rendered alpha (so vertex color tinting in Alice 1 menus & subtitles is exact!)
    rgba = np.empty((ATLAS_H, ATLAS_W, 4), dtype=np.uint8)
    rgba[:, :, 0:3] = 255
    rgba[:, :, 3] = np.array(alpha_img)

    # Save dark-background preview PNG
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    prev = Image.new("RGBA", (ATLAS_W, ATLAS_H), (16, 18, 24, 255))
    prev.alpha_composite(Image.fromarray(rgba))
    prev.save(os.path.join(PREVIEW_DIR, "alice1_cjk_puhuiti_atlas.png"))

    # Encode as uncompressed Type 2 32-bit BGRA TGA with bottom-left origin (desc=0x08, exact match to asrafel.tga!)
    bgra = rgba[:, :, [2, 1, 0, 3]]
    bgra_bottom_up = np.ascontiguousarray(bgra[::-1, :, :])
    tga_hdr = struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, ATLAS_W, ATLAS_H, 32, 0x08)
    tga_bytes = tga_hdr + bgra_bottom_up.tobytes()
    assert len(tga_bytes) == 18 + ATLAS_W * ATLAS_H * 4
    print(f"[OK] Rendered Alibaba PuHuiTi 3.0 atlas TGA ({len(tga_bytes)} B raw, 4.00 MB VRAM)")
    return chars, char_to_bytes, tga_bytes


def encode_string(s, char_to_bytes, is_urc=False, keep_newlines=False):
    s = sanitize_zh(s, is_urc=is_urc, keep_newlines=keep_newlines)
    out = bytearray()
    for ch in s:
        oc = ord(ch)
        if oc < 0x80:
            out.append(oc)
        else:
            out.extend(char_to_bytes[ch])
    return bytes(out)


def build_pak6_chs(tga_bytes):
    os.makedirs(OUT_BASE, exist_ok=True)
    # 1. Read original fonts/asrafel.ritualfont from pak0.pk3 and patch slots 254 (lead w=22) & 255 (trail w=0)
    with zipfile.ZipFile(os.path.join(DLC_ORIG_BASE, "pak0.pk3"), "r") as zf:
        orig_rf = zf.read("fonts/asrafel.ritualfont").decode("latin1")

    ind_s = orig_rf[orig_rf.find("indirections"):orig_rf.find("locations")]
    inds = [int(x) for x in re.findall(r"-?\d+", re.sub(r"//.*", "", ind_s))]
    loc_s = orig_rf[orig_rf.find("locations"):]
    locs = [list(map(float, m)) for m in re.findall(r"\{\s*([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s*\}", loc_s)]
    assert len(inds) == 256 and len(locs) == 256

    # Assign slot 254 (lead bytes 0xB8..0xD9 -> width 22.0) and slot 255 (trail bytes 0x80..0xAD -> width 0.0)
    locs[254] = [0.0, 0.0, float(CELL_W), float(CELL_H)]
    locs[255] = [0.0, 0.0, 0.0, float(CELL_H)]
    for b0 in range(B0_BASE, B0_BASE + GRID_ROWS):  # 0xB8..0xD9
        inds[b0] = 254
    for b1 in range(B1_BASE, B1_BASE + GRID_COLS):  # 0x80..0xAD
        inds[b1] = 255

    def format_ritualfont(height, aspect, ind_arr, loc_arr):
        lines = ["RitFont", f"height {height:.6f}", f"aspect {aspect:.8f}", "indirections { "]
        for i in range(0, 256, 10):
            lines.append(" ".join(str(x) for x in ind_arr[i:i + 10]))
        lines.append("}")
        lines.append("locations {")
        for s, t, w, h in loc_arr:
            lines.append(f"{{ {s:.8f} {t:.8f} {w:.8f} {h:.8f} }}")
        lines.append("}")
        return ("\r\n".join(lines) + "\r\n").encode("ascii")

    asrafel_rf_bytes = format_ritualfont(30.0, 1.0, inds, locs)
    cjk_rf_bytes = format_ritualfont(30.0, 1.0, [-1] * 256, [[0.0, 0.0, 0.0, 0.0]] * 256)

    cjk_shader = (
        "gfx/fonts/cjk_puhuiti\r\n"
        "   {\r\n"
        "   nopicmip\r\n"
        "   nomipmaps\r\n"
        "      {\r\n"
        "      map gfx/fonts/cjk_puhuiti.tga\r\n"
        "      blendFunc GL_SRC_ALPHA GL_ONE_MINUS_SRC_ALPHA\r\n"
        "      rgbGen identity\r\n"
        "      }\r\n"
        "   }\r\n"
    ).encode("ascii")

    pak6_path = os.path.join(OUT_BASE, "pak6_chs.pk3")
    with zipfile.ZipFile(pak6_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("fonts/asrafel.ritualfont", asrafel_rf_bytes)
        zf.writestr("fonts/cjk_puhuiti.ritualfont", cjk_rf_bytes)
        zf.writestr("scripts/cjk_font.shader", cjk_shader)
        zf.writestr("gfx/fonts/cjk_puhuiti.tga", tga_bytes)
    print(f"[OK] Built {pak6_path} ({os.path.getsize(pak6_path)/1024:.1f} KB)")
    return pak6_path


def build_urc_and_pak4(char_to_bytes):
    j = json.load(open(DLC_JSON, "r", encoding="utf-8"))
    entries = j["entries"]

    # Group ui_urc by filename
    urc_map = {}
    tlk_map = {}
    for e in entries:
        zh = e.get("zh") or ""
        if not zh:
            continue
        if e["category"] == "ui_urc":
            fn = os.path.basename(e["source_file"])
            urc_map.setdefault(fn, {})[e["line"]] = (e["en"], zh)
        elif e["category"] == "dialog_tlk":
            rel = e["source_file"].split("pak4_english.pk3/", 1)[1]
            tlk_map.setdefault(rel, {})[e["line"]] = (e["en"], zh)

    # 1. Rebuild INT/*.urc
    out_int = os.path.join(OUT_BASE, "INT")
    os.makedirs(out_int, exist_ok=True)
    orig_int = os.path.join(DLC_ORIG_BASE, "INT")
    urc_replaced = 0
    for fn in sorted(os.listdir(orig_int)):
        src_p = os.path.join(orig_int, fn)
        dst_p = os.path.join(out_int, fn)
        if not fn.endswith(".urc"):
            shutil.copy2(src_p, dst_p)
            continue
        raw = open(src_p, "rb").read()
        eol = b"\r\n" if b"\r\n" in raw else b"\n"
        lines = raw.split(eol)
        edits = urc_map.get(fn, {})
        for ln_1, (en, zh) in edits.items():
            idx = ln_1 - 1
            orig_line = lines[idx]
            target_b = b'"' + en.encode("latin1") + b'"'
            assert target_b in orig_line, f"URC mismatch in {fn}:L{ln_1}: expected {target_b!r} in {orig_line!r}"
            repl_b = b'"' + encode_string(zh, char_to_bytes, is_urc=True) + b'"'
            lines[idx] = orig_line.replace(target_b, repl_b, 1)
            urc_replaced += 1
        open(dst_p, "wb").write(eol.join(lines))
    print(f"[OK] Built INT/*.urc ({urc_replaced} UI titles localized)")

    # 2. Rebuild pak4_english.pk3 (43 dialog/*.tlk files)
    orig_pak4 = os.path.join(DLC_ORIG_BASE, "pak4_english.pk3")
    out_pak4 = os.path.join(OUT_BASE, "pak4_english.pk3")
    tlk_replaced = 0
    with zipfile.ZipFile(orig_pak4, "r") as zin, zipfile.ZipFile(out_pak4, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zout:
        for info in zin.infolist():
            data = zin.read(info.filename)
            if info.filename in tlk_map:
                eol = b"\r\n" if b"\r\n" in data else b"\n"
                lines = data.split(eol)
                for ln_1, (en, zh) in tlk_map[info.filename].items():
                    idx = ln_1 - 1
                    orig_line = lines[idx]
                    assert orig_line.strip() == en.encode("latin1").strip(), (
                        f"TLK mismatch in {info.filename}:L{ln_1}: {orig_line!r} vs {en!r}"
                    )
                    lines[idx] = encode_string(zh, char_to_bytes, is_urc=False)
                    tlk_replaced += 1
                data = eol.join(lines)
            zout.writestr(info.filename, data)
    print(f"[OK] Built {out_pak4} ({tlk_replaced}/848 dialog subtitle lines localized)")


def patch_alice1_elf_and_resign(char_to_bytes):
    elf = bytearray(open(ELF_ORIG, "rb").read())

    # Verify original bytes at the 2 hook sites
    def v2f(va):
        return va - 0x10000

    # Patch all 37 hardcoded in-game R_DrawString English popups/buttons in .rodata (0x325be8..0x328308)
    for va, (orig_ascii, max_cap, zh) in ELF_HARDCODED_ZH.items():
        fo = v2f(va)
        orig_b = orig_ascii.encode("ascii")
        actual = bytes(elf[fo:fo + len(orig_b) + 1])
        assert actual == orig_b + b"\x00", f"ELF rodata mismatch at {va:#x}: got {actual!r}"
        enc = encode_string(zh, char_to_bytes, is_urc=False, keep_newlines=True)
        assert len(enc) <= max_cap, f"ELF string overflow at {va:#x}: {len(enc)} > {max_cap} ({zh!r})"
        elf[fo:fo + max_cap + 1] = enc + b"\x00" * (max_cap + 1 - len(enc))

    # Patch the 4 PS3 XMB cellSaveData PARAM.SFO strings as standard UTF-8
    for va, (orig_ascii, max_cap, zh) in ELF_XMB_UTF8_ZH.items():
        fo = v2f(va)
        orig_b = orig_ascii.encode("ascii")
        actual = bytes(elf[fo:fo + len(orig_b) + 1])
        assert actual == orig_b + b"\x00", f"ELF XMB UTF-8 mismatch at {va:#x}: got {actual!r}"
        enc = zh.encode("utf-8")
        assert len(enc) <= max_cap, f"ELF UTF-8 overflow at {va:#x}: {len(enc)} > {max_cap} ({zh!r})"
        elf[fo:fo + max_cap + 1] = enc + b"\x00" * (max_cap + 1 - len(enc))
    print(f"[OK] Patched {len(ELF_HARDCODED_ZH)} hardcoded in-game dialogs (2-byte CJK) + {len(ELF_XMB_UTF8_ZH)} XMB UTF-8 save strings in alice.ppu.elf!")

    orig_hook1 = struct.unpack_from(">I", elf, v2f(0x1AF7CC))[0]
    orig_hook2 = struct.unpack_from(">I", elf, v2f(0x1AF7EC))[0]
    assert orig_hook1 == 0xC2C2F4B0, f"Unexpected insn at 0x1af7cc: {orig_hook1:#x}"
    assert orig_hook2 == 0x2F80000D, f"Unexpected insn at 0x1af7ec: {orig_hook2:#x}"

    # Verify PHDR[0] covers 0x0..0x32f768 (VA 0x10000..0x33f768) and 0x32f768..0x32ff00 is all zero!
    e_phoff = struct.unpack_from(">Q", elf, 32)[0]
    pt, pf, off, va, pa, fsz, msz, align = struct.unpack_from(">IIQQQQQQ", elf, e_phoff)
    assert pt == 1 and off == 0 and va == 0x10000 and fsz == 0x32F768 and msz == 0x32F768
    assert all(b == 0 for b in elf[0x32F768:0x32FF00]), "Cave area 0x32f768..0x32ff00 is not zero!"

    # Extend PHDR[0] fsz & msz to 0x32ff00 (still strictly < 0x330000 where PHDR[1] begins!)
    struct.pack_into(">QQ", elf, e_phoff + 32, 0x32FF00, 0x32FF00)

    # Place read-only constants at VA 0x33F780 (file offset 0x32F780)
    CONST_VA = 0x33F780
    STR_NAME_VA = CONST_VA          # "cjk_puhuiti\0" (12B)
    FLOATS_VA = CONST_VA + 0x0C     # du (22/1024), dv (30/1024), 1024.0f
    const_blob = b"cjk_puhuiti\x00" + struct.pack(">fff", CELL_W / ATLAS_W, CELL_H / ATLAS_H, float(ATLAS_W))
    elf[v2f(CONST_VA):v2f(CONST_VA) + len(const_blob)] = const_blob

    # Assemble PPC64 code starting at VA 0x33F7B0 with 2-pass label resolution
    CODE_VA = 0x33F7B0
    STATE_HI = 0x0097
    STATE_LO = 0x66C0  # 0x009766C0 (16B aligned inside unused font slot 254!)

    def assemble(labels):
        insns = []
        pc = CODE_VA

        def emit(w):
            nonlocal pc
            insns.append((pc, w))
            pc += 4

        def label(name):
            labels[name] = pc

        def tgt(name):
            return labels.get(name, pc)

        # ---- cave_init (called from 0x1af7cc) ----
        label("cave_init")
        emit(ppc_lfs(22, 2, -0xB50))          # f22 = 256.0f (original insn)
        emit(ppc_addis(9, 0, STATE_HI))       # lis r9, 0x97
        emit(ppc_ori(9, 9, STATE_LO))         # ori r9, r9, 0x66c0
        emit(ppc_addi(11, 0, 0))              # li r11, 0
        emit(ppc_stw(11, 9, 0x14))            # g_state.active_mode = 0
        emit(ppc_b(pc, 0x1AF7D0))             # return to R_DrawString

        # ---- cave_char_dispatch (called from 0x1af7ec) ----
        label("cave_char_dispatch")
        emit(ppc_lfs(22, 2, -0xB50))          # always restore f22 = 256.0f (safe for \t & ASCII)
        emit(ppc_cmpwi(7, 0, 0x0D))
        emit(ppc_bc(BO_FALSE, CR7_EQ, pc, pc + 8))    # bne +8
        emit(ppc_b(pc, 0x1AFB10))                     # b \r
        emit(ppc_cmpwi(7, 0, 0x09))
        emit(ppc_bc(BO_FALSE, CR7_EQ, pc, pc + 8))    # bne +8
        emit(ppc_b(pc, 0x1AFB18))                     # b \t

        # Check lead byte 0xB8 <= r0 <= 0xD9
        emit(ppc_cmplwi(7, 0, B0_BASE))
        emit(ppc_bc(BO_TRUE, CR7_LT, pc, tgt("check_stray_trail")))
        emit(ppc_cmplwi(7, 0, B0_BASE + GRID_ROWS - 1))
        emit(ppc_bc(BO_TRUE, CR7_GT, pc, tgt("ascii_path")))

        # Peek trail byte b1 = *(uint8_t*)(r11 + 1)
        emit(ppc_lbz(8, 11, 1))
        emit(ppc_cmplwi(7, 8, B1_BASE))
        emit(ppc_bc(BO_TRUE, CR7_LT, pc, tgt("skip_char")))
        emit(ppc_cmplwi(7, 8, B1_BASE + GRID_COLS - 1))
        emit(ppc_bc(BO_TRUE, CR7_GT, pc, tgt("skip_char")))

        # Valid 2-byte CJK! Consume extra byte: r30 += 1
        emit(ppc_addi(30, 30, 1))

        # Store 64-bit row = r0 - 0xB8, col = r8 - 0x80 into g_state
        # NOTE: PPC addi treats rA=0 as literal 0, so copy r0 -> r7 first!
        emit(ppc_addis(9, 0, STATE_HI))
        emit(ppc_ori(9, 9, STATE_LO))
        emit(ppc_or(7, 0, 0))                 # mr r7, r0
        emit(ppc_addi(7, 7, -B0_BASE))        # r7 = b0 - 0xB8 (0..33)
        emit(ppc_addi(8, 8, -B1_BASE))        # r8 = b1 - 0x80 (0..45)
        emit(ppc_extsw(7, 7))
        emit(ppc_extsw(8, 8))
        emit(ppc_std(7, 9, 0x18))             # scratch_row
        emit(ppc_std(8, 9, 0x20))             # scratch_col

        # If already in CJK surface mode (active_mode != 0), emit quad immediately!
        emit(ppc_lwz(6, 9, 0x14))
        emit(ppc_cmpwi(7, 6, 0))
        emit(ppc_bc(BO_FALSE, CR7_EQ, pc, tgt("cjk_emit_quad")))

        # Close current ASCII surface BEFORE calling R_LoadFont / R_ReloadFontShader!
        emit(ppc_b(pc, 0x188BB0, lk=1))       # bl RB_EndSurface
        emit(ppc_nop())

        emit(ppc_addis(9, 0, STATE_HI))
        emit(ppc_ori(9, 9, STATE_LO))
        emit(ppc_lwz(3, 9, 0x10))             # r3 = g_state.cjk_font
        emit(ppc_cmpwi(7, 3, 0))
        emit(ppc_bc(BO_FALSE, CR7_EQ, pc, tgt("cjk_check_seq")))

        # Lazy-load cjk_puhuiti via R_LoadFont("cjk_puhuiti")
        emit(ppc_addis(3, 0, (STR_NAME_VA >> 16) & 0xFFFF))
        emit(ppc_ori(3, 3, STR_NAME_VA & 0xFFFF))
        emit(ppc_b(pc, 0x1AFC1C, lk=1))       # bl R_LoadFont
        emit(ppc_nop())
        emit(ppc_addis(9, 0, STATE_HI))
        emit(ppc_ori(9, 9, STATE_LO))
        emit(ppc_stw(3, 9, 0x10))             # g_state.cjk_font = r3
        emit(ppc_cmpwi(7, 3, 0))
        emit(ppc_bc(BO_TRUE, CR7_EQ, pc, tgt("cjk_load_failed")))

        label("cjk_check_seq")
        emit(ppc_clrldi(3, 3, 32))
        emit(ppc_lwz(10, 2, -0xB4C))          # &tr.registrationSequence (0x36c664)
        emit(ppc_lwz(11, 3, 0x150C))          # cjk_font->tr_registrationSequence
        emit(ppc_lwz(0, 10, 0))
        emit(ppc_cmpw(7, 11, 0))
        emit(ppc_bc(BO_FALSE, CR7_EQ, pc, tgt("cjk_reload_shader")))
        emit(ppc_lwz(0, 3, 0x1508))           # cjk_font->shader
        emit(ppc_cmpwi(7, 0, 0))
        emit(ppc_bc(BO_FALSE, CR7_EQ, pc, tgt("cjk_begin_surface")))

        label("cjk_reload_shader")
        emit(ppc_addi(0, 0, 0))
        emit(ppc_stw(0, 3, 0x1508))
        emit(ppc_b(pc, 0x1AF530, lk=1))       # bl R_ReloadFontShader(cjk_font)
        emit(ppc_nop())
        emit(ppc_addis(9, 0, STATE_HI))
        emit(ppc_ori(9, 9, STATE_LO))
        emit(ppc_lwz(3, 9, 0x10))
        emit(ppc_clrldi(3, 3, 32))

        label("cjk_begin_surface")
        emit(ppc_lwz(3, 3, 0x1508))           # cjk_font->shader
        emit(ppc_cmpwi(7, 3, 0))
        emit(ppc_bc(BO_TRUE, CR7_EQ, pc, tgt("cjk_load_failed")))
        emit(ppc_clrldi(3, 3, 32))
        emit(ppc_addi(4, 0, 0))
        emit(ppc_b(pc, 0x188314, lk=1))       # bl RB_BeginSurface(cjk_shader, 0)
        emit(ppc_nop())
        emit(ppc_addis(9, 0, STATE_HI))
        emit(ppc_ori(9, 9, STATE_LO))
        emit(ppc_addi(0, 0, 1))
        emit(ppc_stw(0, 9, 0x14))             # active_mode = 1
        emit(ppc_cmpwi(4, 17, -1))            # restore cr4

        label("cjk_emit_quad")
        emit(ppc_addi(3, 0, 4))               # RB_CheckOverflow(4, 6)
        emit(ppc_addi(4, 0, 6))
        emit(ppc_or(31, 15, 15))              # mr r31, r15
        emit(ppc_b(pc, 0x1A1AD8, lk=1))
        emit(ppc_nop())
        emit(ppc_cmpwi(4, 17, -1))            # restore cr4

        emit(ppc_addis(9, 0, STATE_HI))
        emit(ppc_ori(9, 9, STATE_LO))         # r9 = &g_state (&g_state.loc)
        emit(ppc_addis(10, 0, (FLOATS_VA >> 16) & 0xFFFF))
        emit(ppc_ori(10, 10, FLOATS_VA & 0xFFFF))
        emit(ppc_lfs(1, 10, 0))               # f1 = du (22/1024)
        emit(ppc_lfs(2, 10, 4))               # f2 = dv (30/1024)
        emit(ppc_lfs(22, 10, 8))              # f22 = 1024.0f (du * f22 = 22.0f!)
        emit(ppc_lfd(3, 9, 0x20))             # col
        emit(ppc_fcfid(3, 3))
        emit(ppc_frsp(3, 3))
        emit(ppc_fmuls(3, 3, 1))              # u0 = col * du
        emit(ppc_lfd(4, 9, 0x18))             # row
        emit(ppc_fcfid(4, 4))
        emit(ppc_frsp(4, 4))
        emit(ppc_fmuls(4, 4, 2))              # v0 = row * dv
        emit(ppc_stfs(3, 9, 0))
        emit(ppc_stfs(4, 9, 4))
        emit(ppc_stfs(1, 9, 8))
        emit(ppc_stfs(2, 9, 12))

        # Mirror 0x1af820..0x1af848 register setup before jumping to 0x1af84c!
        emit(ppc_lwz(10, 21, 0x7054))         # tess.numVertexes
        emit(ppc_lfs(10, 19, 4))              # globalScaleX -> f10
        emit(ppc_fadds(9, 25, 29))            # f9 = f25 + f29
        emit(ppc_lwz(24, 2, -0xB5C))          # &g_fontZ
        emit(ppc_rlwinm(10, 10, 4, 0, 27))    # slwi r10, r10, 4
        emit(ppc_addis(8, 10, 0x1A))
        emit(ppc_addi(0, 8, -0x5D80))
        emit(ppc_b(pc, 0x1AF84C))             # jump into quad builder!

        label("cjk_load_failed")
        emit(ppc_lwz(3, 23, 0x1508))          # font->shader
        emit(ppc_clrldi(3, 3, 32))
        emit(ppc_addi(4, 0, 0))
        emit(ppc_b(pc, 0x188314, lk=1))       # reopen original surface
        emit(ppc_nop())
        emit(ppc_addis(9, 0, STATE_HI))
        emit(ppc_ori(9, 9, STATE_LO))
        emit(ppc_addi(0, 0, 0))
        emit(ppc_stw(0, 9, 0x14))
        emit(ppc_cmpwi(4, 17, -1))

        label("skip_char")
        emit(ppc_b(pc, 0x1AFA14))

        label("check_stray_trail")
        emit(ppc_cmplwi(7, 0, B1_BASE))
        emit(ppc_bc(BO_TRUE, CR7_LT, pc, tgt("ascii_path")))
        emit(ppc_cmplwi(7, 0, B1_BASE + GRID_COLS - 1))
        emit(ppc_bc(BO_FALSE, CR7_GT, pc, tgt("skip_char")))  # ble skip_char

        label("ascii_path")
        emit(ppc_addis(9, 0, STATE_HI))
        emit(ppc_ori(9, 9, STATE_LO))
        emit(ppc_lwz(6, 9, 0x14))
        emit(ppc_cmpwi(7, 6, 0))
        emit(ppc_bc(BO_TRUE, CR7_EQ, pc, tgt("ascii_cont")))

        # Switch back from CJK surface to font->shader
        emit(ppc_stw(0, 9, 0x28))             # save char code r0
        emit(ppc_b(pc, 0x188BB0, lk=1))       # bl RB_EndSurface
        emit(ppc_nop())
        emit(ppc_lwz(3, 23, 0x1508))          # font->shader
        emit(ppc_clrldi(3, 3, 32))
        emit(ppc_addi(4, 0, 0))
        emit(ppc_b(pc, 0x188314, lk=1))       # bl RB_BeginSurface(font->shader, 0)
        emit(ppc_nop())
        emit(ppc_addis(9, 0, STATE_HI))
        emit(ppc_ori(9, 9, STATE_LO))
        emit(ppc_addi(6, 0, 0))
        emit(ppc_stw(6, 9, 0x14))             # active_mode = 0
        emit(ppc_lwz(0, 9, 0x28))             # restore r0
        emit(ppc_cmpwi(4, 17, -1))            # restore cr4

        label("ascii_cont")
        emit(ppc_rlwinm(0, 0, 2, 0x16, 0x1D)) # original insn at 0x1af7fc
        emit(ppc_b(pc, 0x1AF800))             # continue original ASCII path!

        return insns, pc

    labels = {}
    assemble(labels)          # pass 1: resolve label addresses
    insns, end_pc = assemble(labels)  # pass 2: emit final machine code
    assert end_pc <= 0x33FF00, f"Code cave overflow: {end_pc:#x}"

    # Write cave machine code into ELF
    code_bytes = bytearray()
    for pc, w in insns:
        code_bytes += struct.pack(">I", w)
    elf[v2f(CODE_VA):v2f(CODE_VA) + len(code_bytes)] = code_bytes

    # Write the 2 single-instruction hooks in R_DrawString!
    struct.pack_into(">I", elf, v2f(0x1AF7CC), ppc_b(0x1AF7CC, labels["cave_init"]))
    struct.pack_into(">I", elf, v2f(0x1AF7EC), ppc_b(0x1AF7EC, labels["cave_char_dispatch"]))

    # Capstone round-trip verification of the entire cave + hooks!
    md = Cs(CS_ARCH_PPC, CS_MODE_64 | CS_MODE_BIG_ENDIAN)
    dis = list(md.disasm(bytes(code_bytes), CODE_VA))
    assert len(dis) == len(insns), f"Capstone decoded {len(dis)} != {len(insns)} insns!"
    dis_log = os.path.join(OUT_WORK, "cave_disasm_verify.txt")
    with open(dis_log, "w", encoding="utf-8") as f:
        f.write("=== HOOKS ===\n")
        for hva in (0x1AF7CC, 0x1AF7EC):
            hi = list(md.disasm(bytes(elf[v2f(hva):v2f(hva)+4]), hva))[0]
            f.write(f"  {hi.address:08x}: {hi.bytes.hex():8s} {hi.mnemonic:10s} {hi.op_str}\n")
        f.write(f"\n=== CODE CAVE ({CODE_VA:#x}..{end_pc:#x}, {len(insns)} insns / {len(code_bytes)} B) ===\n")
        rev_lbl = {v: k for k, v in labels.items()}
        for insn in dis:
            if insn.address in rev_lbl:
                f.write(f"\n{rev_lbl[insn.address]}:\n")
            f.write(f"  {insn.address:08x}: {insn.bytes.hex():8s} {insn.mnemonic:10s} {insn.op_str}\n")
    print(f"[OK] Assembled & Capstone-verified {len(insns)} PPC64 instructions ({CODE_VA:#x}..{end_pc:#x}) -> {dis_log}")

    os.makedirs(OUT_WORK, exist_ok=True)
    open(OUT_ELF, "wb").write(elf)

    # Resign to 3.55 retail-signed SELF (native HEN / CFW / RPCS3 compatible!) using scetool
    cmd = [
        SCETOOL_EXE,
        "-t", SELF_ORIG,
        "--sce-type=SELF",
        "--compress-data=FALSE",
        "--skip-sections=TRUE",
        "--key-revision=0A",
        "--self-fw-version=0003005500000000",
        "--self-add-shdrs=TRUE",
        "-e", OUT_ELF, OUT_SELF,
    ]
    res = subprocess.run(cmd, cwd=SCETOOL_DIR, capture_output=True, text=True)
    if res.returncode != 0 or not os.path.exists(OUT_SELF):
        raise RuntimeError(f"scetool resign failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}")
    # Verify resigned SELF with scetool -i
    chk = subprocess.run([SCETOOL_EXE, "-i", OUT_SELF], cwd=SCETOOL_DIR, capture_output=True, text=True)
    assert chk.returncode == 0 and "Magic           0x53434500 [OK]" in chk.stdout, f"scetool -i failed: {chk.stdout}"
    print(f"[OK] Resigned 3.55 HEN SELF: {OUT_SELF} ({os.path.getsize(OUT_SELF)} B, scetool -i OK!)")


def main():
    os.makedirs(OUT_WORK, exist_ok=True)
    chars, char_to_bytes, tga_bytes = build_charset_and_atlas()
    # Save encoding map for audit/debugging
    with open(os.path.join(OUT_WORK, "alice1_cjk_map.json"), "w", encoding="utf-8") as f:
        json.dump({ch: b.hex() for ch, b in char_to_bytes.items()}, f, ensure_ascii=False, indent=2)
    build_pak6_chs(tga_bytes)
    build_urc_and_pak4(char_to_bytes)
    patch_alice1_elf_and_resign(char_to_bytes)
    print("\nALICE 1 CJK ASSETS & PATCHED HEN SELF BUILD COMPLETE!")


if __name__ == "__main__":
    main()
