# -*- coding: utf-8 -*-
"""Analyze SoundNodeWave subtitles, GFx font binding, Texture2D formats, and PS3 vs PC file coverage."""
import os
import struct
from collections import Counter
from inspect_ue3_v690 import UE3Package690, read_fstr
from deep_analyze import parse_properties, inspect_coalesced
from local_paths import get_env_path, repo_path


def inspect_sound_and_tex():
    pc = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame', 'CookedPC')
    ps3 = repo_path('work', 'ps3_extract')

    for label, p in [
        ("PC AliceGame_LOC_INT.upk", os.path.join(pc, "AliceGame_LOC_INT.upk")),
        ("PS3 ALICEGAME_LOC_INT.XXX", os.path.join(ps3, "ALICEGAME_LOC_INT.XXX")),
        ("PC Ch1_L1_Doctor", os.path.join(pc, r"Maps\Chapters\Chapter1\Chapter1_L1\Chapter1_L1_Doctor_S_LOC_INT.upk")),
        ("PS3 Ch1_L1_Doctor", os.path.join(ps3, "CHAPTER1_L1_DOCTOR_S_LOC_INT.XXX")),
    ]:
        pkg = UE3Package690(p)
        print(f"\n=== {label} ===")
        for x in pkg.exports:
            cn = pkg.ref_name(x["cls_ref"])
            print(f"  exp#{x['idx']:3d} [{cn:18s}] {pkg.full_path(x)} off={x['serial_offset']:#x} sz={x['serial_size']}")
            if cn == "SoundNodeWave" and x["idx"] <= 5:
                raw = pkg.virt[x["serial_offset"]:x["serial_offset"] + x["serial_size"]]
                print(f"      names={[(i, n[0]) for i, n in enumerate(pkg.names[:40])]}")
                print(f"      hdr[:160]={raw[:160].hex()}")
                try:
                    props, end_pos = parse_properties(pkg, raw, 4)
                    for pname, ptype, vpos, vsz, extra, epos in props:
                        print(f"      prop {pname} ({ptype}, sz={vsz}, extra={extra})")
                        if pname in ("Subtitles", "LocalizedSubtitles"):
                            cnt = struct.unpack_from(pkg.endian + "i", raw, vpos)[0]
                            print(f"        {pname} count={cnt}")
                            sp = vpos + 4
                            for si in range(cnt):
                                sprops, sp = parse_properties(pkg, raw, sp)
                                for spn, spt, svp, svs, sex, sep in sprops:
                                    if spt == "StrProperty":
                                        txt, _ = read_fstr(raw, svp, pkg.endian)
                                        print(f"          [{si}] {spn} = {txt!r}")
                                    elif spt == "FloatProperty":
                                        fv = struct.unpack_from(pkg.endian + "f", raw, svp)[0]
                                        print(f"          [{si}] {spn} = {fv:.3f}")
                        elif ptype == "StrProperty":
                            txt, _ = read_fstr(raw, vpos, pkg.endian)
                            print(f"        = {txt!r}")
                    tail = raw[end_pos:]
                    print(f"      tail len={len(tail)}, first 48B={tail[:48].hex()}")
                except Exception as exc:
                    print(f"      parse err: {exc}")

    # Check Texture2D in ALICEENTRY_LOC_INT.XXX and ALICEENTRY.XXX
    for label, fn in [("ALICEENTRY_LOC_INT.XXX", "ALICEENTRY_LOC_INT.XXX"), ("ALICEENTRY.XXX", "ALICEENTRY.XXX")]:
        pkg = UE3Package690(os.path.join(ps3, fn))
        print(f"\n=== Texture2D sample in {label} ===")
        shown = 0
        for x in pkg.exports:
            if pkg.ref_name(x["cls_ref"]) == "Texture2D" and shown < 5:
                raw = pkg.virt[x["serial_offset"]:x["serial_offset"] + x["serial_size"]]
                props, end_pos = parse_properties(pkg, raw, 4)
                pinfo = {}
                for pname, ptype, vpos, vsz, extra, epos in props:
                    if ptype == "IntProperty":
                        pinfo[pname] = struct.unpack_from(pkg.endian + "i", raw, vpos)[0]
                    elif ptype == "ByteProperty":
                        if extra and extra != "None":
                            ni, nn = struct.unpack_from(pkg.endian + "ii", raw, vpos)
                            pinfo[pname] = pkg.names[ni][0]
                        else:
                            pinfo[pname] = raw[vpos]
                    elif ptype == "NameProperty":
                        ni, nn = struct.unpack_from(pkg.endian + "ii", raw, vpos)
                        pinfo[pname] = pkg.names[ni][0]
                    elif ptype == "BoolProperty":
                        pinfo[pname] = extra
                # Inspect bulkdata header right after props (SourceArt BulkData + MipCount)
                tail = raw[end_pos:]
                # FByteBulkData: Flags(u32), ElemCount(i32), SizeOnDisk(i32), OffsetInFile(i32)
                sa_flags, sa_cnt, sa_sz, sa_off = struct.unpack_from(">Iiii", tail, 0)
                p2 = 16 + (sa_sz if (sa_flags & 0x20) == 0 and sa_sz > 0 and (sa_flags & 1) == 0 else 0)
                mip_cnt = struct.unpack_from(">i", tail, p2)[0]
                m0_flags, m0_cnt, m0_sz, m0_off = struct.unpack_from(">Iiii", tail, p2 + 4)
                print(f"  {pkg.full_path(x)}: sz={x['serial_size']} props={pinfo}")
                print(f"    SourceArt=(flags={sa_flags:#x}, sz={sa_sz}, off={sa_off:#x}) MipCount={mip_cnt} Mip0=(flags={m0_flags:#x}, cnt={m0_cnt}, sz={m0_sz}, off={m0_off:#x})")
                shown += 1


def inspect_gfx_font_mapping():
    ps3 = repo_path('work', 'ps3_extract')
    coal = inspect_coalesced(os.path.join(ps3, "COALESCED_INT.BIN"))
    print("\n=== Searching ALL COALESCED_INT.BIN files for FontMap / FontLib / fonts_en / fonts_jp / GFx ===")
    for fn, secs in coal.items():
        for sn, kvs in secs.items():
            for k, v in kvs:
                if any(w in (sn + k + v).lower() for w in ("fontlib", "fontmap", "fonts_en", "fonts_jp", "gfxfont", "translation")):
                    print(f"  [{os.path.basename(fn)}][{sn}] {k}={v}")

    # Also inspect PS3-AliceUI.ini completely!
    print("\n=== PS3-AliceUI.ini FULL CONTENT ===")
    for fn, secs in coal.items():
        if os.path.basename(fn).lower() == "ps3-aliceui.ini":
            for sn, kvs in secs.items():
                print(f"  [{sn}]")
                for k, v in kvs:
                    print(f"    {k}={v}")

    # Also check AliceGame.int / GFxUI.int if present
    print("\n=== GFxUI.int / AliceFonts refs ===")
    for fn, secs in coal.items():
        bn = os.path.basename(fn).lower()
        if "gfx" in bn or "font" in bn:
            print(f"  FILE: {fn}")
            for sn, kvs in secs.items():
                print(f"    [{sn}]")
                for k, v in kvs:
                    print(f"      {k}={v}")


def compare_loc_lists():
    iso = get_env_path("ALICE_PS3_ISO")
    pc_cooked = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame', 'CookedPC')

    pc_locs = {}
    for root, _, files in os.walk(pc_cooked):
        for f in files:
            if f.lower().endswith("_loc_int.upk"):
                pc_locs[f.lower()[:-4]] = os.path.join(root, f)

    with open(iso, "rb") as f:
        f.seek(17 * 2048)
        vd = f.read(2048)
        root_rec = vd[156:190]
        root_lba = struct.unpack("<I", root_rec[2:6])[0]
        root_len = struct.unpack("<I", root_rec[10:14])[0]
        ps3_locs = {}
        all_xxx = []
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
                else:
                    if name.lower().endswith("_loc_int.xxx"):
                        ps3_locs[name.lower()[:-4]] = (full, flen)
                    if name.lower().endswith(".xxx"):
                        all_xxx.append((name, flen))
        walk(root_lba, root_len, "")

    print(f"\n=== LOC PACKAGE COVERAGE: PS3={len(ps3_locs)}, PC_Jianjia={len(pc_locs)} ===")
    ps3_only = sorted(set(ps3_locs) - set(pc_locs))
    pc_only = sorted(set(pc_locs) - set(ps3_locs))
    common = sorted(set(ps3_locs) & set(pc_locs))
    print(f"  Common: {len(common)}")
    print(f"  PS3 only ({len(ps3_only)}):")
    for k in ps3_only:
        print(f"    {k}.xxx  ({ps3_locs[k][1]} bytes)")
    print(f"  PC only ({len(pc_only)}):")
    for k in pc_only:
        print(f"    {k}.upk")


if __name__ == "__main__":
    inspect_sound_and_tex()
    inspect_gfx_font_mapping()
    compare_loc_lists()
