# -*- coding: utf-8 -*-
"""1. Fuzzy-match the 3 unmatched PS3 SoundNodeWaves against all PC Jianjia text.
2. Inventory ALL Texture2D across the entire PS3 game (inline vs TFC, UI/LOC vs world).
3. Inventory ALL text-bearing files in Alice 1 DLC PKG."""
import os
import io
import re
import struct
import zipfile
from collections import Counter
from difflib import SequenceMatcher
from Crypto.Cipher import AES
from inspect_ue3_v690 import UE3Package690
from ue3_v690_ps3 import walk_props_v690, Ps3Package690
from analyze_text_and_images import collect_pc_subtitles
from local_paths import get_env_path, get_ps3_pkg_key, repo_path

PS3_COOKED = repo_path('work', 'ps3_game', 'PS3_GAME', 'USRDIR', 'ALICEGAME', 'COOKEDPS3')
PC_INT_DIR = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame', 'Localization', 'INT')
PKG_PATH = get_env_path("ALICE_DLC_PKG")


def check_3_unmatched_fuzzy():
    print("=== 1. FUZZY CHECK ON 3 UNMATCHED PS3 SoundNodeWaves ===")
    targets = [
        ("vo_cat.3_5_e_1_cat", "The grateful most often confer benefit to the source if their gratitude."),
        ("vo_cat.3_5_e_2_cat", "Freedom is so precious to some that they pay for it with their lives."),
        ("vo_origamiants.ants_chant_group", "Oh mighty Lepidoptera, oh sleeper in the mountain,"),
    ]
    pc_full, _ = collect_pc_subtitles()
    # Also check all PC VO_*.int and Subtitles.int
    for key, eng in targets:
        # Find closest key names in pc_full
        best_k = sorted(pc_full.keys(), key=lambda k: SequenceMatcher(None, key, k).ratio(), reverse=True)[:5]
        print(f"  Target: {key} | {eng!r}")
        for bk in best_k:
            r = SequenceMatcher(None, key, bk).ratio()
            print(f"    key_sim={r:.3f} {bk:40s} -> {pc_full[bk][0][0][:50]!r}")
    # Also check if those exact keys exist in PC .int files!
    for fn in sorted(os.listdir(PC_INT_DIR)):
        if not fn.lower().endswith(".int"): continue
        raw = open(os.path.join(PC_INT_DIR, fn), "rb").read()
        txt = raw[2:].decode("utf-16-le", "replace") if raw.startswith(b"\xff\xfe") else raw.decode("utf-8", "replace")
        for kw in ("3_5_E_1_Cat", "3_5_E_2_Cat", "Ants_Chant", "Lepidoptera", "grateful"):
            if kw.lower() in txt.lower():
                for line in txt.splitlines():
                    if kw.lower() in line.lower():
                        print(f"    INT HIT [{fn}]: {line[:120]}")


def inspect_startup_shadercache():
    print("\n=== 2. STARTUP.XXX ShaderCache STRUCTURE ===")
    st = Ps3Package690(os.path.join(PS3_COOKED, "STARTUP.XXX"))
    for e in st.exports:
        cn = st.class_name(e["cls"])
        if cn == "ShaderCache":
            raw = bytes(e["data"])
            print(f"  exp#{e['idx']} {e['name']} off={e['serial_offset']:#x} sz={len(raw)} end={e['serial_offset']+len(raw):#x}")
            print(f"  head[0:64]={raw[:64].hex()}")
            # Check platform byte & ShaderTypeCRC count & VertexFactoryCRC count
            endp, _ = walk_props_v690(raw, st.names, ">", 4)
            print(f"  props_end={endp}, after_props[0:64]={raw[endp:endp+64].hex()}")
            # Scan all 4-byte aligned & unaligned u32 values falling within [serial_offset, serial_offset+len(raw)]
            lo, hi = e["serial_offset"], e["serial_offset"] + len(raw)
            print(f"  Range [{lo:#x}, {hi:#x}]")
        if cn == "Font" and "Chrom20" in e["name"]:
            o1 = st.exports[e["outer"] - 1]
            o2 = st.exports[o1["outer"] - 1] if o1["outer"] > 0 else None
            print(f"  Font exp#{e['idx']} {o2['name'] if o2 else ''}.{o1['name']}.{e['name']} off={e['serial_offset']:#x} sz={len(e['data'])}")


def inventory_dlc_text_files():
    print("\n=== 3. ALICE 1 DLC PKG TEXT ASSET INVENTORY ===")
    PS3_PKG_KEY = get_ps3_pkg_key()
    with open(PKG_PATH, "rb") as f:
        hdr = f.read(192)
        _, _, _, item_cnt, _, data_off, data_sz = struct.unpack(">IIIIQQQ", hdr[8:48])
        iv = hdr[0x70:0x80]
        aes = AES.new(PS3_PKG_KEY, AES.MODE_ECB)

        def read_dec(rel_off, length):
            blk0 = rel_off // 16
            skip = rel_off % 16
            nblks = (skip + length + 15) // 16
            f.seek(data_off + blk0 * 16)
            enc = f.read(nblks * 16)
            iv_int = int.from_bytes(iv, "big") + blk0
            out = bytearray(len(enc))
            for i in range(nblks):
                ks = aes.encrypt(((iv_int + i) & ((1 << 128) - 1)).to_bytes(16, "big"))
                o = i * 16
                chunk = enc[o:o + 16]
                for j, b in enumerate(chunk):
                    out[o + j] = b ^ ks[j]
            return bytes(out[skip:skip + length])

        toc = read_dec(0, min(data_sz, 262144))
        for i in range(item_cnt):
            no, ns, fo, fs, fl, _ = struct.unpack_from(">IIQQII", toc, i * 32)
            name = toc[no:no + ns].decode("utf-8", "replace")
            if "/INT/" in name:
                print(f"  PKG INT file: {name} ({fs}B)")
            elif name.endswith(".pk3") and not any(x in name for x in ("base_f", "base_g", "base_s", "base_d")):
                tail_len = min(fs, 65536)
                tail = read_dec(fo + fs - tail_len, tail_len)
                eocd = tail.rfind(b"PK\x05\x06")
                if eocd >= 0:
                    cd_sz, cd_off = struct.unpack_from("<II", tail, eocd + 12)
                    cd = read_dec(fo + cd_off, cd_sz)
                    pos = 0
                    exts = Counter()
                    text_files = []
                    while pos < len(cd) and cd[pos:pos+4] == b"PK\x01\x02":
                        fn_len, ex_len, cm_len = struct.unpack_from("<HHH", cd, pos + 28)
                        us = struct.unpack_from("<I", cd, pos + 24)[0]
                        fn = cd[pos + 46:pos + 46 + fn_len].decode("latin1", "replace")
                        pos += 46 + fn_len + ex_len + cm_len
                        ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
                        exts[ext] += 1
                        if ext in ("tlk", "urc", "txt", "cfg", "str", "loc"):
                            text_files.append((fn, us))
                    print(f"  PK3 {os.path.basename(name)}: exts={dict(exts.most_common(12))} text_files={len(text_files)}")
                    for tf, us in text_files[:20]:
                        print(f"    {tf} ({us}B)")
                    if len(text_files) > 20:
                        print(f"    ... +{len(text_files)-20} more")


if __name__ == "__main__":
    check_3_unmatched_fuzzy()
    inspect_startup_shadercache()
    inventory_dlc_text_files()
