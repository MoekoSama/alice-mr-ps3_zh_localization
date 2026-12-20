# -*- coding: utf-8 -*-
"""Check missing-char breakdown by .int file, inspect Chapter1_W1_VOT_05_S_LOC_INT.XXX,
inspect STARTUP.XXX ShaderCache, and inspect Alice 1 pak0.pk3 font/text assets."""
import os
import io
import struct
import zipfile
from collections import Counter
from Crypto.Cipher import AES
from inspect_ue3_v690 import UE3Package690
from deep_analyze import parse_properties, extract_gfx_rawdata, inspect_swf_fonts
from local_paths import get_env_path, get_ps3_pkg_key, repo_path

PC_ROOT = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame')
PS3_DIR = repo_path('work', 'ps3_extract')
ISO_PATH = get_env_path("ALICE_PS3_ISO")


def check_missing_by_int():
    pc_fonts = UE3Package690(os.path.join(PC_ROOT, r"CookedPC\GFx\AliceFonts.upk"))
    gfx_chars = None
    for exp in pc_fonts.exports:
        if exp["name"] == "fonts_en":
            _, _, rbytes, _ = extract_gfx_rawdata(pc_fonts, exp)
            fonts = inspect_swf_fonts(rbytes, "PC:fonts_en")
            gfx_chars = set.intersection(*(f["codes"] for f in fonts))

    pc_loc = UE3Package690(os.path.join(PC_ROOT, r"CookedPC\AliceGame_LOC_INT.upk"))
    ufont_chars = set()
    for exp in pc_loc.exports:
        if exp["name"] == "WarfareFonts_Chrom20":
            raw = pc_loc.virt[exp["serial_offset"]:exp["serial_offset"] + exp["serial_size"]]
            _, end_pos = parse_properties(pc_loc, raw, 4)
            tail = raw[end_pos:]
            cnt = struct.unpack_from("<i", tail, 0)[0]
            for i in range(cnt):
                k, _ = struct.unpack_from("<HH", tail, 4 + i * 4)
                ufont_chars.add(k)

    int_dir = os.path.join(PC_ROOT, r"Localization\INT")
    print("\n=== Missing chars per PC Jianjia .int file ===")
    for fn in sorted(os.listdir(int_dir)):
        if not fn.lower().endswith(".int"):
            continue
        raw = open(os.path.join(int_dir, fn), "rb").read()
        if raw.startswith(b"\xff\xfe"):
            txt = raw[2:].decode("utf-16-le", "replace")
        elif raw.startswith(b"\xef\xbb\xbf"):
            txt = raw[3:].decode("utf-8", "replace")
        else:
            try:
                txt = raw.decode("utf-8")
            except UnicodeDecodeError:
                txt = raw.decode("gb18030", "replace")
        chars = set()
        for line in txt.splitlines():
            if "=" in line:
                for ch in line.split("=", 1)[1]:
                    if ord(ch) > 0x7F:
                        chars.add(ord(ch))
        if not chars:
            continue
        m_gfx = sorted(c for c in chars if c not in gfx_chars)
        m_uf = sorted(c for c in chars if c not in ufont_chars)
        print(f"  {fn:32s} nonASCII={len(chars):4d}  miss_GFx={len(m_gfx):3d} ({''.join(chr(c) for c in m_gfx[:20])})  miss_UFont={len(m_uf):3d} ({''.join(chr(c) for c in m_uf[:20])})")


def extract_and_inspect_chapter_loc():
    with open(ISO_PATH, "rb") as f:
        f.seek(17 * 2048)
        vd = f.read(2048)
        root_rec = vd[156:190]
        root_lba = struct.unpack("<I", root_rec[2:6])[0]
        root_len = struct.unpack("<I", root_rec[10:14])[0]
        def walk(lba, dlen, prefix):
            f.seek(lba * 2048)
            data = f.read(dlen)
            pos = 0
            while pos < len(data):
                rlen = data[pos]
                if rlen == 0:
                    ns = ((pos // 2048) + 1) * 2048
                    if ns >= len(data): break
                    pos = ns; continue
                flba = struct.unpack("<I", data[pos+2:pos+6])[0]
                flen = struct.unpack("<I", data[pos+10:pos+14])[0]
                flags = data[pos+25]
                nlen = data[pos+32]
                rn = data[pos+33:pos+33+nlen]
                pos += rlen
                if rn in (b"\x00", b"\x01"): continue
                name = rn.decode("utf-16-be", "replace").split(";")[0]
                full = prefix + "/" + name if prefix else name
                if flags & 2: walk(flba, flen, full)
                elif name.lower() in ("chapter1_w1_vot_05_s_loc_int.xxx", "chapter1_w1_vot_06_s_loc_int.xxx"):
                    dst = os.path.join(PS3_DIR, name)
                    f.seek(flba * 2048)
                    open(dst, "wb").write(f.read(flen))
                    pkg = UE3Package690(dst)
                    pkg.summary()
        walk(root_lba, root_len, "")

    # Also check STARTUP.XXX SeekFreeShaderCache size
    st = UE3Package690(os.path.join(PS3_DIR, "STARTUP.XXX"))
    for x in st.exports:
        if st.ref_name(x["cls_ref"]) == "ShaderCache":
            print(f"\nSTARTUP.XXX ShaderCache: exp#{x['idx']} {x['name']} off={x['serial_offset']:#x} sz={x['serial_size']}")
    # Check ALICEFONTS.XXX SeekFreeShaderCache
    af = UE3Package690(os.path.join(PS3_DIR, "ALICEFONTS.XXX"))
    for x in af.exports:
        if af.ref_name(x["cls_ref"]) == "ShaderCache":
            raw = af.virt[x["serial_offset"]:x["serial_offset"]+x["serial_size"]]
            print(f"ALICEFONTS.XXX ShaderCache: exp#{x['idx']} {x['name']} off={x['serial_offset']:#x} sz={x['serial_size']} hex={raw.hex()}")


def inspect_alice1_pak0_fonts():
    print("\n=== Alice 1 DLC pak0.pk3 font/ui/text entries (reading ZIP central dir only!) ===")
    PS3_PKG_KEY = get_ps3_pkg_key()
    pkg_path = get_env_path("ALICE_DLC_PKG")
    with open(pkg_path, "rb") as f:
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
            if name.endswith("pak0.pk3") or name.endswith("base_d.pk3"):
                # Read last 64KB to find ZIP EOCD, then central directory!
                tail_len = min(fs, 65536)
                tail = read_dec(fo + fs - tail_len, tail_len)
                eocd = tail.rfind(b"PK\x05\x06")
                if eocd >= 0:
                    cd_sz, cd_off = struct.unpack_from("<II", tail, eocd + 12)
                    cd = read_dec(fo + cd_off, cd_sz)
                    pos = 0
                    entries = []
                    while pos < len(cd) and cd[pos:pos+4] == b"PK\x01\x02":
                        fn_len, ex_len, cm_len = struct.unpack_from("<HHH", cd, pos + 28)
                        us = struct.unpack_from("<I", cd, pos + 24)[0]
                        fn = cd[pos + 46:pos + 46 + fn_len].decode("latin1", "replace")
                        entries.append((fn, us))
                        pos += 46 + fn_len + ex_len + cm_len
                    hits = [e for e in entries if any(k in e[0].lower() for k in ("font", ".fnt", "gfx/2d", "ui/", "dialog/", "loc", ".tlk", ".urc"))]
                    print(f"  {os.path.basename(name)}: total={len(entries)} entries, font/ui/dialog hits={len(hits)}")
                    for fn, us in hits[:35]:
                        print(f"    {fn:50s} {us:8d}B")


if __name__ == "__main__":
    check_missing_by_int()
    extract_and_inspect_chapter_loc()
    inspect_alice1_pak0_fonts()
