# -*- coding: utf-8 -*-
"""Inspect WarfareFonts_Chrom20 UFont & Texture2D (PC vs PS3), Jianjia GFxUI.int,
sample PS3 Texture2D decoding, and Alice 1 DLC PKG internal structure."""
import os
import io
import struct
import zipfile
from Crypto.Cipher import AES
from PIL import Image
from inspect_ue3_v690 import UE3Package690, read_fstr
from deep_analyze import parse_properties, extract_gfx_rawdata, inspect_swf_fonts
from local_paths import get_env_path, get_ps3_pkg_key, repo_path

PS3_DIR = repo_path('work', 'ps3_extract')
PC_ROOT = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame')
OUT_DIR = repo_path('work', 'analysis_previews')
os.makedirs(OUT_DIR, exist_ok=True)


def inspect_ufont(pkg, exp_name_substr="WarfareFonts_Chrom20"):
    e = pkg.endian
    for x in pkg.exports:
        if pkg.ref_name(x["cls_ref"]) == "Font" and exp_name_substr in x["name"]:
            raw = pkg.virt[x["serial_offset"]:x["serial_offset"] + x["serial_size"]]
            net_idx = struct.unpack_from(e + "i", raw, 0)[0]
            props, end_pos = parse_properties(pkg, raw, 4)
            print(f"\n=== UFont {pkg.full_path(x)} in {os.path.basename(pkg.path)} ({e}) sz={x['serial_size']} net={net_idx} ===")
            for pname, ptype, vpos, vsz, extra, epos in props:
                if ptype == "IntProperty":
                    val = struct.unpack_from(e + "i", raw, vpos)[0]
                elif ptype == "FloatProperty":
                    val = struct.unpack_from(e + "f", raw, vpos)[0]
                elif ptype == "BoolProperty":
                    val = extra
                elif ptype == "ArrayProperty":
                    cnt = struct.unpack_from(e + "i", raw, vpos)[0]
                    val = f"Array(count={cnt}, bytes={vsz})"
                    if pname == "Characters" and cnt > 0:
                        elem_sz = (vsz - 4) / cnt
                        val += f" elem_sz={elem_sz}"
                    elif pname == "Textures" and cnt > 0:
                        refs = struct.unpack_from(e + f"{cnt}i", raw, vpos + 4)
                        val += " -> " + str([pkg.ref_name(r) for r in refs])
                else:
                    val = f"({ptype}, sz={vsz})"
                print(f"  prop {pname:22s} = {val}")
            tail = raw[end_pos:]
            print(f"  tail len={len(tail)}, hex[:64]={tail[:64].hex()}")
            # Parse CharRemap TMap<u16, u16> in tail!
            if len(tail) >= 4:
                cnt = struct.unpack_from(e + "i", tail, 0)[0]
                print(f"  tail[0:4] as i32 = {cnt} (expected 4 + cnt*4 = {4 + cnt*4} vs tail len {len(tail)})")
                if 4 + cnt * 4 <= len(tail) and cnt > 0:
                    pairs = [struct.unpack_from(e + "HH", tail, 4 + i * 4) for i in range(cnt)]
                    cjk = [k for k, v in pairs if 0x4E00 <= k <= 0x9FFF]
                    print(f"  CharRemap count={cnt}, CJK={len(cjk)}, sample={[(hex(k), v) for k, v in pairs[:8]]} ... {[(hex(k), v) for k, v in pairs[-5:]]}")
                    rem = tail[4 + cnt * 4:]
                    print(f"  after CharRemap remaining={len(rem)} bytes: {rem.hex()}")
                    return set(k for k, v in pairs)
    return set()


def inspect_font_textures(pkg, substr="WarfareFonts_Chrom20"):
    e = pkg.endian
    for x in pkg.exports:
        if pkg.ref_name(x["cls_ref"]) == "Texture2D" and substr in pkg.full_path(x):
            raw = pkg.virt[x["serial_offset"]:x["serial_offset"] + x["serial_size"]]
            props, end_pos = parse_properties(pkg, raw, 4)
            pinfo = {}
            for pname, ptype, vpos, vsz, extra, epos in props:
                if ptype == "IntProperty":
                    pinfo[pname] = struct.unpack_from(e + "i", raw, vpos)[0]
                elif ptype == "ByteProperty":
                    if extra and extra != "None":
                        ni, nn = struct.unpack_from(e + "ii", raw, vpos)
                        pinfo[pname] = pkg.names[ni][0]
                    else:
                        pinfo[pname] = raw[vpos]
                elif ptype == "NameProperty":
                    ni, nn = struct.unpack_from(e + "ii", raw, vpos)
                    pinfo[pname] = pkg.names[ni][0]
                elif ptype == "BoolProperty":
                    pinfo[pname] = extra
            tail = raw[end_pos:]
            sa_flags, sa_cnt, sa_sz, sa_off = struct.unpack_from(e + "Iiii", tail, 0)
            p2 = 16
            if sa_sz > 0 and (sa_flags & 0x20) == 0 and (sa_flags & 1) == 0:
                p2 += sa_sz
            mip_cnt = struct.unpack_from(e + "i", tail, p2)[0]
            p2 += 4
            mips = []
            for mi in range(mip_cnt):
                m_flags, m_cnt, m_sz, m_off = struct.unpack_from(e + "Iiii", tail, p2)
                p2 += 16
                data_start = p2
                if m_sz > 0 and (m_flags & 0x20) == 0 and (m_flags & 1) == 0:
                    p2 += m_sz
                w, h = struct.unpack_from(e + "ii", tail, p2)
                p2 += 8
                mips.append((m_flags, m_cnt, m_sz, m_off, w, h, tail[data_start:data_start + m_sz] if m_sz > 0 and (m_flags & 0x21) == 0 else b""))
            print(f"  Tex {pkg.full_path(x)} ({e}): props={pinfo} mip_cnt={mip_cnt} tail_rem={len(tail)-p2} rem={tail[p2:].hex()}")
            for mi, (mf, mc, ms, mo, w, h, mdata) in enumerate(mips):
                print(f"    Mip[{mi}]: {w}x{h} flags={mf:#x} cnt={mc} sz={ms} off={mo:#x} data_len={len(mdata)}")
                if mi == 0 and len(mdata) > 0:
                    fmt = pinfo.get("Format", "")
                    out_png = os.path.join(OUT_DIR, f"{os.path.basename(pkg.path)}_{x['name']}.png")
                    if fmt == "PF_G8" and len(mdata) == w * h:
                        Image.frombytes("L", (w, h), mdata).save(out_png)
                        print(f"      -> Saved G8 preview: {out_png}")
                    elif fmt == "PF_DXT5" and len(mdata) == w * h:
                        save_dxt_preview(mdata, w, h, True, out_png)
                        print(f"      -> Saved DXT5 preview: {out_png}")
                    elif fmt == "PF_DXT1" and len(mdata) == (w * h) // 2:
                        save_dxt_preview(mdata, w, h, False, out_png)
                        print(f"      -> Saved DXT1 preview: {out_png}")


def decode_rgb565(c):
    r = ((c >> 11) & 31) * 255 // 31
    g = ((c >> 5) & 63) * 255 // 63
    b = (c & 31) * 255 // 31
    return r, g, b


def save_dxt_preview(data, w, h, is_dxt5, out_png):
    img = Image.new("RGBA", (w, h))
    px = img.load()
    bw, bh = w // 4, h // 4
    pos = 0
    for by in range(bh):
        for bx in range(bw):
            if is_dxt5:
                a0, a1 = data[pos], data[pos + 1]
                abits = int.from_bytes(data[pos + 2:pos + 8], "little")
                pos += 8
                atab = [a0, a1, 0, 0, 0, 0, 0, 0]
                if a0 > a1:
                    for i in range(1, 7):
                        atab[i + 1] = ((7 - i) * a0 + i * a1) // 7
                else:
                    for i in range(1, 5):
                        atab[i + 1] = ((5 - i) * a0 + i * a1) // 5
                    atab[6] = 0
                    atab[7] = 255
            c0, c1, cbits = struct.unpack_from("<HHI", data, pos)
            pos += 8
            r0, g0, b0 = decode_rgb565(c0)
            r1, g1, b1 = decode_rgb565(c1)
            if is_dxt5 or c0 > c1:
                ctab = [
                    (r0, g0, b0, 255),
                    (r1, g1, b1, 255),
                    ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3, 255),
                    ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3, 255),
                ]
            else:
                ctab = [
                    (r0, g0, b0, 255),
                    (r1, g1, b1, 255),
                    ((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2, 255),
                    (0, 0, 0, 0),
                ]
            for py in range(4):
                for px_i in range(4):
                    idx = py * 4 + px_i
                    r, g, b, a = ctab[(cbits >> (idx * 2)) & 3]
                    if is_dxt5:
                        a = atab[(abits >> (idx * 3)) & 7]
                    px[bx * 4 + px_i, by * 4 + py] = (r, g, b, a)
    img.save(out_png)


def inspect_pc_gfxui_int():
    p = os.path.join(PC_ROOT, r"Localization\INT\GFxUI.int")
    if os.path.exists(p):
        raw = open(p, "rb").read()
        print("\n=== PC Jianjia GFxUI.int ===")
        if raw.startswith(b"\xff\xfe"):
            print(raw.decode("utf-16-le"))
        else:
            print(raw.decode("utf-8", "replace"))
    else:
        print("\nPC Jianjia has NO GFxUI.int")


def inspect_alice1_dlc_pkg():
    print("\n================ ALICE 1 DLC PKG INSPECTION ================")
    PS3_PKG_KEY = get_ps3_pkg_key()
    pkg_path = get_env_path("ALICE_DLC_PKG")
    with open(pkg_path, "rb") as f:
        hdr = f.read(192)
        meta_off, meta_cnt, meta_sz, item_cnt, total_sz, data_off, data_sz = struct.unpack(">IIIIQQQ", hdr[8:48])
        iv = hdr[0x70:0x80]

        def read_dec(rel_off, length):
            # AES-CTR with 128-bit BE counter from iv
            blk0 = rel_off // 16
            skip = rel_off % 16
            total = skip + length
            nblks = (total + 15) // 16
            f.seek(data_off + blk0 * 16)
            enc = f.read(nblks * 16)
            aes = AES.new(PS3_PKG_KEY, AES.MODE_ECB)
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
        items = []
        for i in range(item_cnt):
            no, ns, fo, fs, fl, _ = struct.unpack_from(">IIQQII", toc, i * 32)
            name = toc[no:no + ns].decode("utf-8", "replace")
            items.append((name, fo, fs, fl))

        # Inspect INT/main2.urc and pak4_english.pk3 and pak5_mod.pk3 (ZIP central dir!)
        for target in (
            "USRDIR/UNREALENGINE3/Alice1/bin/base/INT/main2.urc",
            "USRDIR/UNREALENGINE3/Alice1/bin/base/pak4_english.pk3",
            "USRDIR/UNREALENGINE3/Alice1/bin/base/pak5_mod.pk3",
        ):
            for name, fo, fs, fl in items:
                if name == target:
                    data = read_dec(fo, fs)
                    if target.endswith(".urc"):
                        print(f"\n--- {target} ({fs}B) first 400 chars ---")
                        print(data[:400].decode("latin1", "replace"))
                    elif target.endswith(".pk3"):
                        zf = zipfile.ZipFile(io.BytesIO(data))
                        names = zf.namelist()
                        print(f"\n--- {target} ({fs}B) ZIP entries: {len(names)} ---")
                        for zn in names[:30]:
                            print(f"  {zn} ({zf.getinfo(zn).file_size}B)")
                        if len(names) > 30:
                            # Show font / loc / string / menu / subtitle files
                            interesting = [zn for zn in names if any(k in zn.lower() for k in ("font", "loc", "sub", "str", "menu", "ui", "txt", "cfg", "dialog", "urc", "fnt"))]
                            print(f"  ... ({len(names)-30} more), interesting font/text entries ({len(interesting)}):")
                            for zn in interesting[:40]:
                                print(f"    {zn} ({zf.getinfo(zn).file_size}B)")


if __name__ == "__main__":
    pc_loc = UE3Package690(os.path.join(PC_ROOT, r"CookedPC\AliceGame_LOC_INT.upk"))
    ps3_loc = UE3Package690(os.path.join(PS3_DIR, "ALICEGAME_LOC_INT.XXX"))
    ps3_startup = UE3Package690(os.path.join(PS3_DIR, "STARTUP_LOC_INT.XXX"))
    ps3_entry = UE3Package690(os.path.join(PS3_DIR, "ALICEENTRY_LOC_INT.XXX"))

    pc_remap = inspect_ufont(pc_loc)
    ps3_remap = inspect_ufont(ps3_loc)
    inspect_ufont(ps3_startup)

    print("\n=== Font Texture2D comparison ===")
    inspect_font_textures(pc_loc, "WarfareFonts_Chrom20")
    inspect_font_textures(ps3_loc, "WarfareFonts_Chrom20")
    print("\n=== Sample PS3 Manual Texture2D decode ===")
    inspect_font_textures(ps3_entry, "Manual_I1")

    inspect_pc_gfxui_int()
    inspect_alice1_dlc_pkg()
