# -*- coding: utf-8 -*-
"""Inspect PS3.int, Startup.int, ants_chant_group vs antchant_layer, STARTUP.XXX ShaderCache walk,
and full Texture2D inventory across all PS3 COOKEDPS3 packages."""
import os
import struct
from collections import Counter
from inspect_ue3_v690 import UE3Package690, read_fstr
from ue3_v690_ps3 import Ps3Package690, walk_props_v690
from diagnose_coalesced import load_coalesced
from local_paths import repo_path

PS3_COOKED = repo_path('work', 'ps3_game', 'PS3_GAME', 'USRDIR', 'ALICEGAME', 'COOKEDPS3')
PS3_ORIG_COAL = repo_path('work', 'ps3_extract', 'COALESCED_INT.BIN')
PC_COOKED = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame', 'CookedPC')


def inspect_ps3_int_and_gryphon():
    coal = load_coalesced(PS3_ORIG_COAL)
    for fn, secs in coal:
        bn = os.path.basename(fn).lower()
        if bn in ("ps3.int", "startup.int"):
            print(f"\n=== {bn} ===")
            for sn, kvs in secs:
                for k, v in kvs:
                    print(f"  [{sn}] {k} = {v!r}")
        if bn == "gfxui.int":
            print("\n=== GFxUI.int Gryphon / Mouse / Keyboard / PS3 keys ===")
            for sn, kvs in secs:
                for k, v in kvs:
                    if any(w in k.lower() for w in ("gryphon", "weaponupgradehint", "movement_control", "camera", "block")):
                        print(f"  {k} = {v!r}")


def inspect_ants_chant():
    print("\n=== Ants_Chant_Group (PS3) vs AntChant_Layer (PC) ===")
    ps3_pkg = UE3Package690(os.path.join(PS3_COOKED, "CHAPTER3_W2_TREE_04_S_LOC_INT.XXX"))
    for e in ps3_pkg.exports:
        if ps3_pkg.ref_name(e["cls_ref"]) == "SoundNodeWave":
            raw = ps3_pkg.virt[e["serial_offset"]:e["serial_offset"] + e["serial_size"]]
            _, props = walk_props_v690(raw, ps3_pkg.names, ">", 4)
            for pn, pt, vp, vs, ex in props:
                if pn == "Subtitles":
                    cnt = struct.unpack_from(">i", raw, vp)[0]
                    sp = vp + 4
                    subs = []
                    for _ in range(cnt):
                        sp, sprops = walk_props_v690(raw, ps3_pkg.names, ">", sp)
                        t, tm = "", 0.0
                        for spn, spt, svp, svs, _ in sprops:
                            if spn == "Text": t, _ = read_fstr(raw, svp, ">")
                            elif spn == "Time": tm = struct.unpack_from(">f", raw, svp)[0]
                        subs.append((tm, t))
                    print(f"  PS3 {ps3_pkg.full_path(e)}: {subs}")

    # Find antchant_layer in PC
    for root, _, files in os.walk(PC_COOKED):
        for fn in files:
            if fn.lower().endswith("_loc_int.upk") and "chapter3" in fn.lower():
                pkg = UE3Package690(os.path.join(root, fn))
                for e in pkg.exports:
                    if "antchant" in e["name"].lower():
                        raw = pkg.virt[e["serial_offset"]:e["serial_offset"] + e["serial_size"]]
                        _, props = walk_props_v690(raw, pkg.names, "<", 4)
                        for pn, pt, vp, vs, ex in props:
                            if pn == "Subtitles":
                                cnt = struct.unpack_from("<i", raw, vp)[0]
                                sp = vp + 4
                                subs = []
                                for _ in range(cnt):
                                    sp, sprops = walk_props_v690(raw, pkg.names, "<", sp)
                                    t, tm = "", 0.0
                                    for spn, spt, svp, svs, _ in sprops:
                                        if spn == "Text": t, _ = read_fstr(raw, svp, "<")
                                        elif spn == "Time": tm = struct.unpack_from("<f", raw, svp)[0]
                                    subs.append((tm, t))
                                print(f"  PC  {fn} {pkg.full_path(e)}: {subs}")
                                return


def walk_startup_shadercache():
    print("\n=== WALKING STARTUP.XXX SeekFreeShaderCache ===")
    st = Ps3Package690(os.path.join(PS3_COOKED, "STARTUP.XXX"))
    sc = next(e for e in st.exports if st.class_name(e["cls"]) == "ShaderCache")
    raw = bytes(sc["data"])
    base = sc["serial_offset"]
    p, _ = walk_props_v690(raw, st.names, ">", 4)
    platform = raw[p]; p += 1
    st_crc_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    p += st_crc_cnt * 12  # FName (8) + CRC (4)
    vf_crc_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    p += vf_crc_cnt * 12
    shader_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    print(f"  platform={platform} st_crc={st_crc_cnt} vf_crc={vf_crc_cnt} shaders={shader_cnt} p={p:#x}")
    skip_offsets = []
    for i in range(shader_cnt):
        ni, nn = struct.unpack_from(">ii", raw, p); p += 8
        st_name = st.names[ni][0]
        guid = raw[p:p+16]; p += 16
        skip_off = struct.unpack_from(">i", raw, p)[0]
        skip_offsets.append(("FShader", p, skip_off))
        p += 4
        next_rel = skip_off - base
        assert p <= next_rel <= len(raw), f"Bad FShader[{i}] skip_off={skip_off:#x} (rel={next_rel:#x}, p={p:#x})"
        # Note: check if inner FVertexFactoryParameterRef exists inside FShader!
        # Let's check Mirror's Edge pattern: FShader has Target(2B) + Code(TArray<u8>) + ParamMapCRC(4B) + Guid(16B) + Type(8B) + NumInstr(4B) + optional VFType + VF SkipOffset!
        p = next_rel
    print(f"  Walked ALL {shader_cnt} FShaders cleanly! Now at rel={p:#x}/{len(raw):#x}")
    # Next is MaterialShaderMaps!
    if p + 4 <= len(raw):
        msm_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
        print(f"  MaterialShaderMaps count={msm_cnt}, next bytes={raw[p:p+48].hex()}")
        for m in range(msm_cnt):
            # In UE3 v690: StaticParameterSet (BaseMaterialId 16B + 3 TArrays) + Version(4B) + LicenseeVer(4B) + SkipOffset(4B) ...
            # Let's dump the first MaterialShaderMap header to parse it cleanly!
            print(f"    MSM[{m}] @ rel={p:#x}: {raw[p:p+64].hex()}")
            # Search for next valid SkipOffset in [base+p, base+len(raw)]
            for scan in range(p, min(p + 128, len(raw) - 4)):
                v = struct.unpack_from(">i", raw, scan)[0]
                if base + scan < v <= base + len(raw):
                    print(f"      candidate skip at +{scan-p} (rel={scan:#x}): {v:#x} -> next rel={v-base:#x}")
            break


def count_textures_quick():
    print("\n=== QUICK TEXTURE2D INVENTORY (PS3 COOKEDPS3) ===")
    # Inspect key UI/LOC packages first
    ui_pkgs = [
        "ALICEENTRY.XXX", "ALICEENTRYEXTRA.XXX", "ALICEENTRYMANUAL.XXX",
        "ALICEENTRY_LOC_INT.XXX", "ALICEENTRYMANUAL_LOC_INT.XXX",
        "ALICEGAME.XXX", "STARTUP.XXX", "STARTUP_LOC_INT.XXX",
        "CHAPTER1_W1_VOT_05_S_LOC_INT.XXX", "CHAPTER1_W1_VOT_06_S_LOC_INT.XXX",
        "CHAPTER2_W1_ICE1_01_S_LOC_INT.XXX", "CHAPTER3_L1_VOD_02_S_LOC_INT.XXX",
    ]
    tot_ui_tex = 0
    for fn in ui_pkgs:
        p = os.path.join(PS3_COOKED, fn)
        if not os.path.exists(p): continue
        pkg = UE3Package690(p)
        texs = [e for e in pkg.exports if pkg.ref_name(e["cls_ref"]) == "Texture2D"]
        tot_ui_tex += len(texs)
        print(f"  {fn:38s} Texture2D={len(texs):4d}")
    print(f"  Subtotal in core UI/LOC packages: {tot_ui_tex}")


if __name__ == "__main__":
    inspect_ps3_int_and_gryphon()
    inspect_ants_chant()
    walk_startup_shadercache()
    count_textures_quick()
