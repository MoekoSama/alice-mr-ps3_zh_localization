# -*- coding: utf-8 -*-
"""Strict offline verification of rebuilt PS3 font PoC packages & COALESCED_INT.BIN."""
import os
import hashlib
import struct
from PIL import Image
from inspect_ue3_v690 import UE3Package690
from ue3_v690_ps3 import Ps3Package690, walk_props_v690, read_fstr
from deep_analyze import inspect_swf_fonts
from local_paths import repo_path

OUT_ROOT = repo_path('work', 'font_poc')
OUT_COOKED = os.path.join(OUT_ROOT, "ALICEGAME", "COOKEDPS3")
PC_ROOT = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame')
PREV_DIR = repo_path('work', 'analysis_previews')
os.makedirs(PREV_DIR, exist_ok=True)


def decode_dxt5_rgba(data, w, h):
    img = Image.new("RGBA", (w, h))
    px = img.load()
    bw, bh = w // 4, h // 4
    pos = 0
    for by in range(bh):
        for bx in range(bw):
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
                atab[6] = 0; atab[7] = 255
            c0, c1, cbits = struct.unpack_from("<HHI", data, pos); pos += 8
            r0, g0, b0 = ((c0 >> 11) & 31) * 255 // 31, ((c0 >> 5) & 63) * 255 // 63, (c0 & 31) * 255 // 31
            r1, g1, b1 = ((c1 >> 11) & 31) * 255 // 31, ((c1 >> 5) & 63) * 255 // 63, (c1 & 31) * 255 // 31
            ctab = [
                (r0, g0, b0), (r1, g1, b1),
                ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3),
                ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3),
            ]
            for py in range(4):
                for pxi in range(4):
                    idx = py * 4 + pxi
                    r, g, b = ctab[(cbits >> (idx * 2)) & 3]
                    a = atab[(abits >> (idx * 3)) & 7]
                    px[bx * 4 + pxi, by * 4 + py] = (r, g, b, a)
    return img


def verify_alicefonts():
    pc_pkg = UE3Package690(os.path.join(PC_ROOT, r"CookedPC\GFx\AliceFonts.upk"))
    pc_exp = next(e for e in pc_pkg.exports if e["name"] == "fonts_en")
    pc_raw = pc_pkg.virt[pc_exp["serial_offset"]:pc_exp["serial_offset"] + pc_exp["serial_size"]]
    _, pc_props = walk_props_v690(pc_raw, pc_pkg.names, "<", 4)
    pc_vp = next(p[2] for p in pc_props if p[0] == "RawData")
    pc_cnt = struct.unpack_from("<i", pc_raw, pc_vp)[0]
    pc_swf = pc_raw[pc_vp + 4:pc_vp + 4 + pc_cnt]

    ps3_path = os.path.join(OUT_COOKED, "ALICEFONTS.XXX")
    assert os.path.getsize(ps3_path) % 0x10000 == 0
    ps3_pkg = Ps3Package690(ps3_path)
    ps3_exp = next(e for e in ps3_pkg.exports if e["name"] == "fonts_en")
    _, ps3_props = walk_props_v690(ps3_exp["data"], ps3_pkg.names, ">", 4)
    ps3_vp = next(p[2] for p in ps3_props if p[0] == "RawData")
    ps3_cnt = struct.unpack_from(">i", ps3_exp["data"], ps3_vp)[0]
    ps3_swf = bytes(ps3_exp["data"][ps3_vp + 4:ps3_vp + 4 + ps3_cnt])

    assert hashlib.sha256(pc_swf).hexdigest() == hashlib.sha256(ps3_swf).hexdigest(), "SWF SHA-256 mismatch!"
    fonts = inspect_swf_fonts(ps3_swf, "REBUILT_PS3:fonts_en")
    assert len(fonts) == 6 and all(f["num_glyphs"] == 1989 for f in fonts)
    print(f"[PASS] ALICEFONTS.XXX roundtrip OK, 64KB aligned, SWF SHA256={hashlib.sha256(ps3_swf).hexdigest()[:16]}...")


def verify_ufont_pkg(fn, render_preview=False):
    p = os.path.join(OUT_COOKED, fn)
    assert os.path.getsize(p) % 0x10000 == 0
    pkg = Ps3Package690(p)
    target = None
    for e in pkg.exports:
        if pkg.class_name(e["cls"]) == "Font" and e["name"] == "WarfareFonts_Chrom20":
            o1 = pkg.exports[e["outer"] - 1]
            o2 = pkg.exports[o1["outer"] - 1]
            if o1["name"] == "Fonts" and o2["name"] == "WarfareFonts":
                target = e
                break
    assert target is not None
    endp, props = walk_props_v690(target["data"], pkg.names, ">", 4)
    pm = {pr[0]: pr for pr in props}
    c_cnt = struct.unpack_from(">i", target["data"], pm["Characters"][2])[0]
    t_cnt = struct.unpack_from(">i", target["data"], pm["Textures"][2])[0]
    t_refs = list(struct.unpack_from(f">{t_cnt}i", target["data"], pm["Textures"][2] + 4))
    assert c_cnt == 2277 and t_cnt == 4

    # Verify every Texture2D page's FByteBulkData.OffsetInFile matches its exact virtual stream position!
    decoded_pages = []
    for r in t_refs:
        te = pkg.exports[r - 1]
        assert pkg.class_name(te["cls"]) == "Texture2D"
        tend, tprops = walk_props_v690(te["data"], pkg.names, ">", 4)
        tpm = {pr[0]: pr for pr in tprops}
        sx = struct.unpack_from(">i", te["data"], tpm["SizeX"][2])[0]
        sy = struct.unpack_from(">i", te["data"], tpm["SizeY"][2])[0]
        sa_fl, sa_cnt, sa_sz, sa_off = struct.unpack_from(">Iiii", te["data"], tend)
        assert sa_off == te["serial_offset"] + tend + 16, f"SourceArt OffsetInFile mismatch on {te['name']}"
        mc = struct.unpack_from(">i", te["data"], tend + 16)[0]
        assert mc == 1
        m_fl, m_cnt, m_sz, m_off = struct.unpack_from(">Iiii", te["data"], tend + 20)
        assert m_off == te["serial_offset"] + tend + 36, f"Mip0 OffsetInFile mismatch on {te['name']}"
        assert m_sz == sx * sy
        if render_preview:
            pix = bytes(te["data"][tend + 36:tend + 36 + m_sz])
            decoded_pages.append(decode_dxt5_rgba(pix, sx, sy))

    # Verify CharRemap tail
    tail = target["data"][endp:]
    rcnt = struct.unpack_from(">i", tail, 0)[0]
    assert rcnt == 2277 and len(tail) == 4 + rcnt * 4
    remap = dict(struct.unpack_from(">HH", tail, 4 + i * 4) for i in range(rcnt))

    if render_preview:
        # Render a real Chinese subtitle test string straight from the rebuilt PS3 BE UFont!
        chars = []
        cvp = pm["Characters"][2]
        for i in range(c_cnt):
            off = cvp + 4 + i * 21
            u, v, w, h = struct.unpack_from(">iiii", target["data"], off)
            tidx = target["data"][off + 16]
            voff = struct.unpack_from(">i", target["data"], off + 17)[0]
            chars.append((u, v, w, h, tidx, voff))

        lines = [
            "爱丽丝: 疯狂回归 PS3 字幕字库测试",
            "有些病家实在太浮浅; 他们总是很怪.",
            "欢迎回到仙境! 按下开始继续游戏.",
        ]
        canvas = Image.new("RGBA", (860, 150), (16, 18, 24, 255))
        y = 14
        for line in lines:
            x = 18
            for ch in line:
                if ch == " ":
                    x += 12; continue
                cidx = remap.get(ord(ch))
                assert cidx is not None, f"Missing preview char {ch}"
                u, v, w, h, tidx, voff = chars[cidx]
                if w > 0 and h > 0:
                    glyph = decoded_pages[tidx].crop((u, v, u + w, v + h))
                    canvas.alpha_composite(glyph, (x, y + voff))
                x += w + 1
            y += 44
        out_png = os.path.join(PREV_DIR, "ps3_chrom20_render_verify.png")
        canvas.save(out_png)
        print(f"  -> Rendered PS3 BE UFont sample preview: {out_png}")

    print(f"[PASS] {fn} roundtrip OK, 64KB aligned, Chrom20={c_cnt} chars, 4 pages, all BulkData offsets exact!")


def verify_coalesced():
    p = os.path.join(OUT_COOKED, "COALESCED_INT.BIN")
    raw = open(p, "rb").read()
    pos = 0
    fc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
    assert fc == 111
    total_int_keys = 0
    zh_keys = 0
    sample_zh = []
    for _ in range(fc):
        fn, pos = read_fstr(raw, pos, ">")
        sc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        for _ in range(sc):
            sn, pos = read_fstr(raw, pos, ">")
            kc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
            for _ in range(kc):
                k, pos = read_fstr(raw, pos, ">")
                v, pos = read_fstr(raw, pos, ">")
                if fn.lower().endswith(".int"):
                    total_int_keys += 1
                    if any(0x4E00 <= ord(c) <= 0x9FFF for c in v):
                        zh_keys += 1
                        if len(sample_zh) < 8:
                            sample_zh.append((os.path.basename(fn), sn, k, v))
    assert pos == len(raw)
    print(f"[PASS] COALESCED_INT.BIN roundtrip OK: 111 files, total_int_keys={total_int_keys}, zh_keys={zh_keys}")
    for s in sample_zh:
        print(f"  sample: [{s[0]}][{s[1]}] {s[2]} = {s[3]}")


if __name__ == "__main__":
    verify_alicefonts()
    verify_ufont_pkg("ALICEGAME_LOC_INT.XXX", render_preview=True)
    verify_ufont_pkg("ALICEFONTS_LOC_INT.XXX", render_preview=False)
    verify_ufont_pkg("STARTUP_LOC_INT.XXX", render_preview=False)
    verify_coalesced()
    print("\nALL OFFLINE VERIFICATION GATES PASSED!")
