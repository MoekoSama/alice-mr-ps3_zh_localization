# -*- coding: utf-8 -*-
"""Verify exact UE3 v690 UShaderCache SkipOffset walker on STARTUP.XXX and inspect PageD free space."""
import os
import struct
from ue3_v690_ps3 import Ps3Package690, walk_props_v690
from build_fonts_poc import extract_pc_chrom20
from local_paths import repo_path

PS3_COOKED = repo_path('work', 'ps3_game', 'PS3_GAME', 'USRDIR', 'ALICEGAME', 'COOKEDPS3')


def find_shadercache_skip_offsets_v690(raw, base, names):
    """Structurally parse UE3 v690 PS3 UShaderCache and return list of (kind, rel_pos, abs_target)."""
    p, _ = walk_props_v690(raw, names, ">", 4)
    platform = raw[p]; p += 1
    st_crc_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    p += st_crc_cnt * 12
    vf_crc_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    p += vf_crc_cnt * 12

    skips = []
    shader_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    for i in range(shader_cnt):
        ni, nn = struct.unpack_from(">ii", raw, p); p += 8
        p += 16  # FGuid
        skip_pos = p
        skip_abs = struct.unpack_from(">i", raw, p)[0]; p += 4
        next_rel = skip_abs - base
        assert p <= next_rel <= len(raw), f"FShader[{i}] bad skip {skip_abs:#x}"
        skips.append(("FShader", skip_pos, skip_abs))
        # Inspect inside [p, next_rel) for inner FVertexFactoryParameterRef SkipOffset!
        # In UE3 FShader::Serialize: Target(2B) + Code(TArray<u8>) + ParamMapCRC(4B) + Guid(16B) + Type(8B FName) + NumInstructions(4B)
        # Then FMeshMaterialShader::Serialize adds: bHasVF(u32 or FName VFType + SkipOffset)!
        ip = p
        if ip + 6 <= next_rel:
            ip += 2  # Target (Frequency u8 + Platform u8)
            code_len = struct.unpack_from(">i", raw, ip)[0]; ip += 4
            if 0 <= code_len <= next_rel - ip:
                ip += code_len
                ip += 4 + 16 + 8 + 4  # ParamMapCRC + Guid + Type(FName) + NumInstr
                # Scan remaining bytes in [ip, next_rel) for any FName + SkipOffset pointing strictly into (scan+4, next_rel]
                # Specifically FVertexFactoryType FName (ends with VertexFactory) followed immediately by SkipOffset!
                scan = ip
                while scan + 12 <= next_rel:
                    vni, vnn = struct.unpack_from(">ii", raw, scan)
                    if 0 <= vni < len(names) and vnn == 0 and "VertexFactory" in names[vni][0]:
                        v_skip_pos = scan + 8
                        v_skip_abs = struct.unpack_from(">i", raw, v_skip_pos)[0]
                        v_rel = v_skip_abs - base
                        if v_skip_pos + 4 <= v_rel <= next_rel:
                            skips.append(("VFParamRef", v_skip_pos, v_skip_abs))
                            scan = v_rel
                            continue
                    scan += 1
        p = next_rel

    # Persistent MaterialShaderMaps:
    # In UE3 v690: first comes int32 NumCompressedShaderCaches (0 here), then int32 NumMaterialShaderMaps!
    comp_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    assert comp_cnt == 0, f"Unexpected CompressedShaderCaches={comp_cnt}"
    msm_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    for m in range(msm_cnt):
        # FStaticParameterSet: BaseMaterialId(16B) + StaticSwitchParams + StaticComponentMaskParams + NormalParams (3 or 4 TArrays)
        # Wait: let's parse FStaticParameterSet carefully!
        p += 16  # BaseMaterialId GUID
        # TArray<FStaticSwitchParameter>: count + items
        for arr_idx in range(2):
            ac = struct.unpack_from(">i", raw, p)[0]; p += 4
            if ac > 0:
                raise RuntimeError(f"Non-empty StaticParameterSet array {arr_idx} count={ac} at {p:#x}")
        # Check if 3rd/4th array exists before Ver(690)
        while struct.unpack_from(">i", raw, p)[0] == 0:
            p += 4
        ver, lic = struct.unpack_from(">ii", raw, p); p += 8
        assert ver == 690, f"MSM[{m}] expected ver=690, got {ver} at {p-8:#x}"
        mskip_pos = p
        mskip_abs = struct.unpack_from(">i", raw, p)[0]; p += 4
        mnext_rel = mskip_abs - base
        assert p <= mnext_rel <= len(raw), f"MSM[{m}] bad skip {mskip_abs:#x}"
        skips.append(("MaterialShaderMap", mskip_pos, mskip_abs))
        p = mnext_rel
    assert p == len(raw), f"ShaderCache did not reach EOF: {p:#x} != {len(raw):#x}"
    return skips


if __name__ == "__main__":
    st = Ps3Package690(os.path.join(PS3_COOKED, "STARTUP.XXX"))
    sc = next(e for e in st.exports if st.class_name(e["cls"]) == "ShaderCache")
    skips = find_shadercache_skip_offsets_v690(bytes(sc["data"]), sc["serial_offset"], st.names)
    from collections import Counter
    print("STARTUP.XXX SeekFreeShaderCache parsed 100% to EOF! Skips:", Counter(k for k, _, _ in skips))

    # Also check PageD usage of PC WarfareFonts_Chrom20
    c20 = extract_pc_chrom20()
    for p_idx in range(len(c20["pages"])):
        sx, sy, _ = c20["pages"][p_idx]
        p_chars = [c for c in c20["chars"] if c[4] == p_idx and c[2] > 0 and c[3] > 0]
        max_y = max((c[1] + c[3] for c in p_chars), default=0)
        print(f"  Page {p_idx} ({sx}x{sy}): {len(p_chars)} glyphs, max_y={max_y}/{sy} (free_rows={sy - max_y})")
