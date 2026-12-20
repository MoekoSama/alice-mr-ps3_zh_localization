# -*- coding: utf-8 -*-
"""Strict offline verification of HEN Main Game Patch (pure Alibaba PuHuiTi 3.0):
  <REPO_ROOT>\release_hen\BLUS30607_AliceMR_CHS_Patch\
  and ZIP archive BLUS30607_AliceMR_CHS_AlibabaPuHuiTi_HEN_Patch.zip
"""
import os
import re
import sys
import json
import struct
import zipfile
import subprocess
from PIL import Image

from ue3_v690_ps3 import (
    Ps3Package690, walk_props_v690, read_fstr, find_shadercache_skip_offsets_v690
)
from deep_analyze import inspect_swf_fonts
from verify_fonts_poc import decode_dxt5_rgba
from verify_all import load_coal, extract_tags
from local_paths import get_env_path, repo_path

PS3_ORIG_COAL = repo_path('work', 'ps3_extract', 'COALESCED_INT.BIN')
HEN_PATCH_DIR = repo_path('release_hen', 'BLUS30607_AliceMR_CHS_Patch')
HEN_USRDIR = os.path.join(HEN_PATCH_DIR, "PS3_GAME", "USRDIR")
HEN_ALICEGAME = os.path.join(HEN_USRDIR, "ALICEGAME")
HEN_COOKED = os.path.join(HEN_ALICEGAME, "COOKEDPS3")
HEN_ZIP = repo_path('release_hen', 'BLUS30607_AliceMR_CHS_AlibabaPuHuiTi_HEN_Patch.zip')
ALICE1_CHS_WORK = repo_path('work', 'alice1_chs_build')
SCETOOL_DIR = get_env_path("SCETOOL_DIR")
SCETOOL_EXE = os.path.join(SCETOOL_DIR, "tool", "scetool.exe")
REPORT_DIR = repo_path('work', 'reports')
PREV_DIR = repo_path('work', 'analysis_previews')


from pathlib import Path
from collections import Counter
import io


def verify_dlc(root, entries):
    root = Path(root)
    base = root / "base"
    mapping = json.loads((root / "alice1_cjk_map.json").read_text(encoding="utf8"))
    codes = {ch: bytes.fromhex(value) for ch, value in mapping.items()}
    assert len(codes) == len(set(codes.values())) == 1404
    assert all(len(v) == 2 and 184 <= v[0] <= 217 and 128 <= v[1] <= 178 for v in codes.values())
    with zipfile.ZipFile(base / "pak6_chs.pk3") as fonts:
        assert fonts.testzip() is None
        assert set(fonts.namelist()) == {"fonts/asrafel.ritualfont", "fonts/cjk_puhuiti.ritualfont",
                                       "scripts/cjk_font.shader", "gfx/fonts/cjk_puhuiti.tga"}
        with Image.open(io.BytesIO(fonts.read("gfx/fonts/cjk_puhuiti.tga"))) as img:
            img.load()
            assert img.size == (1024, 1024) and img.mode == "RGBA"
            alpha = img.getchannel("A")
            for ch, (hi, lo) in codes.items():
                x, y = (lo-128)*20, (hi-184)*30
                if not ch.isspace():
                    assert alpha.crop((x,y,x+20,y+30)).getbbox(), f"Empty glyph: {ch}"
        rf = fonts.read("fonts/asrafel.ritualfont").decode("latin1")
        slots = list(map(int,rf.split("indirections",1)[1].split("{",1)[1].split("}",1)[0].split()))
        assert slots[184:218] == [254]*34 and slots[128:179] == [255]*51
    actual = {(p.name):p.read_bytes().splitlines() for p in (base/"INT").glob("*.urc")}
    assert len(actual) == 8
    with zipfile.ZipFile(base/"pak4_english.pk3") as voice:
        assert voice.testzip() is None
        lines = {name:voice.read(name).splitlines() for name in voice.namelist() if name.lower().endswith(".tlk")}
    assert len(lines) == 43
    checked = Counter()
    seen = set()
    for r in entries:
        category = r["category"]
        if not r["zh"] or category not in ("ui_urc", "dialog_tlk"):
            continue
        uid = (r["source_file"],r["line"])
        assert uid not in seen
        seen.add(uid)
        text = r["zh"].replace("\r","").replace("\n"," ")
        if category == "ui_urc":
            parts = text.split('"')
            text = parts[0] + "".join(("“" if i%2 else "”")+part for i,part in enumerate(parts[1:],1))
        expected = b"".join(ch.encode("ascii") if ch.isascii() else codes[ch] for ch in text)
        if category == "ui_urc":
            line = actual[Path(uid[0]).name][uid[1]-1]
            assert b'"'+expected+b'"' in line, uid
        else:
            file_lines = lines[uid[0].split("/",1)[1]]
            assert file_lines[uid[1]-1] == expected, uid
            assert file_lines[r["clip_line"]-1].strip() == b'"'+r["clip_id"].encode("latin1")+b'"', uid
        checked[category] += 1
    assert checked == {"ui_urc":78, "dialog_tlk":848}
    print("[PASS] 78 UI entries, 848 dialogue lines with audio paths, 1404 glyph slots.")


def main():
    if not __debug__:
        raise RuntimeError("Verification requires Python assertions enabled")
    staged_only = "--staged-only" in sys.argv
    # 1. Verify COALESCED_INT.BIN
    orig = load_coal(PS3_ORIG_COAL)
    patched = load_coal(os.path.join(HEN_COOKED, "COALESCED_INT.BIN"))
    assert len(orig) == len(patched) == 111
    gfx_need, all_need = set(), set()
    coal_check = {}
    for (fn1, s1), (fn2, s2) in zip(orig, patched):
        assert fn1 == fn2
        bn = os.path.basename(fn1).lower()
        is_ini = bn.endswith(".ini")
        assert len(s1) == len(s2), fn1
        for (sn1, kvs1), (sn2, kvs2) in zip(s1, s2):
            assert sn1 == sn2 and len(kvs1) == len(kvs2), (fn1, sn1)
            for (k1, v1), (k2, v2) in zip(kvs1, kvs2):
                assert k1 == k2, (fn1, sn1, k1, k2)
                if is_ini:
                    assert v1 == v2, f"INI changed: {bn}[{sn1}]{k1}"
                    continue
                coal_check[(bn, sn1.lower(), k1.lower())] = v2
                if bn in ("gfxui.int", "alicegame.int", "ps3.int", "subtitles.int"):
                    for ch in v2:
                        if ord(ch) >= 0x20:
                            all_need.add(ord(ch))
                            if bn in ("gfxui.int", "alicegame.int", "ps3.int"):
                                gfx_need.add(ord(ch))
                assert not (("\\n" in v2 and "\\n" not in v1) or ("\n" in v1 and "\n" not in v2)), f"NL bug {k1}"
                assert extract_tags(v1) == extract_tags(v2), f"Tag bug {k1}: {extract_tags(v1)} vs {extract_tags(v2)}"
                if not (v1.startswith('"') and v1.endswith('"')):
                    assert not ((v2.startswith('"') and v2.endswith('"')) or (v2.startswith('"') and v2.endswith('".'))), f"Quote bug {k1}"
                kl = k1.lower()
                if kl.endswith("_ps3") or kl in ("flashui_movement_control", "flashui_camera", "flashui_weaponupgradehint"):
                    v_clean = re.sub(r"%[A-Za-z0-9_]+%", "", v2).lower()
                    assert not any(w in v_clean for w in ("click", "mouse", "鼠标", "左键", "右键", "按下 a")), f"PS3 leak {k1}"
    audit = json.loads((Path(REPORT_DIR)/"coalesced_audit.json").read_text(encoding="utf8"))
    reviewed = json.loads((Path(REPORT_DIR).parents[1]/"outputs/main_game_en_zh_reviewed.json").read_text(encoding="utf8"))
    edits = [r for r in reviewed["coalesced_entries"] if r.get("editorial_revision")]
    assert len(edits) == audit["stats"]["reviewed_applied"] == 37
    for r in edits:
        fi,si,ki = r["source_indices"]
        assert orig[fi][1][si][1][ki] == (r["key"],r["en"])
        assert patched[fi][1][si][1][ki] == (r["key"],r["zh"])
    overrides = json.loads((Path(REPORT_DIR)/"ps3_console_overrides.json").read_text(encoding="utf8"))
    assert len(overrides) == 66
    for r in overrides:
        assert coal_check[tuple(r[k].lower() for k in ("file","section","key"))] == r["new_zh"], r["key"]
    # Spot-check audited PS3 console wording fixes
    assert coal_check[("gfxui.int", "global", "flashui_back")] == "返回"
    assert coal_check[("gfxui.int", "global", "flashui_deletegamedata")] == "删除存档数据"
    assert coal_check[("gfxui.int", "global", "flashui_extracontent_creditsdescription")] == "浏览制作人员名单"
    assert coal_check[("gfxui.int", "global", "flashui_weaponarming")] == "装备武器"
    assert coal_check[("gfxui.int", "global", "flashui_medium")] == "普通"
    assert coal_check[("gfxui.int", "global", "flashui_chapter1")] == "第 1 章"
    assert all("=制作" not in v and "并须" not in v and "墙个地面" not in v for v in coal_check.values())
    print("[PASS] HEN COALESCED_INT.BIN: 111 files, 0 INI/NL/tag/quote/PS3-control errors + console wording & reviewed terms verified!")

    # 2. Verify all 148 rebuilt voice subtitle packages
    subs_audit = json.load(open(os.path.join(REPORT_DIR, "subtitles_audit.json"), encoding="utf-8"))
    for fn_low in sorted(subs_audit["built_sizes"].keys()):
        p = os.path.join(HEN_COOKED, fn_low.upper())
        assert os.path.exists(p) and os.path.getsize(p) % 0x10000 == 0
        pkg = Ps3Package690(p)
        for e in pkg.exports:
            if pkg.class_name(e["cls"]) != "SoundNodeWave":
                continue
            raw = bytes(e["data"])
            ep, props = walk_props_v690(raw, pkg.names, ">", 4)
            bp = ep
            for _ in range(4):
                assert bp + 16 <= len(raw), (fn_low, e["name"], bp)
                fl, cnt, sz, off = struct.unpack_from(">Iiii", raw, bp)
                if not (fl & 0x01) and not (fl & 0x20):
                    assert off == e["serial_offset"] + bp + 16
                    bp += 16 + sz
                else:
                    bp += 16
            for pn, pt, vp, vs, _ in props:
                if pn == "Subtitles":
                    sc = struct.unpack_from(">i", raw, vp)[0]
                    sp = vp + 4
                    for _ in range(sc):
                        sp, sprops = walk_props_v690(raw, pkg.names, ">", sp)
                        for k, t, p_, _, _ in sprops:
                            if k == "Text":
                                txt, _ = read_fstr(raw, p_, ">")
                                for ch in txt:
                                    if ord(ch) >= 0x20:
                                        all_need.add(ord(ch))
    print("[PASS] All 148 HEN voice subtitle packages roundtrip OK (64KB aligned, all audio BulkData offsets exact)!")

    # 3. Verify pure Alibaba PuHuiTi 3.0 ALICEFONTS.XXX
    af_p = os.path.join(HEN_COOKED, "ALICEFONTS.XXX")
    assert os.path.getsize(af_p) % 0x10000 == 0
    af = Ps3Package690(af_p)
    fe = next(e for e in af.exports if e["name"] == "fonts_en")
    _, fprops = walk_props_v690(fe["data"], af.names, ">", 4)
    vp = next(p[2] for p in fprops if p[0] == "RawData")
    cnt = struct.unpack_from(">i", fe["data"], vp)[0]
    swf = bytes(fe["data"][vp + 4:vp + 4 + cnt])
    vfonts = inspect_swf_fonts(swf, "VERIFY_HEN:ALICEFONTS.XXX")
    assert len(vfonts) == 6
    for vf in vfonts:
        miss = [cp for cp in gfx_need if cp not in vf["codes"]]
        assert not miss, f"ALICEFONTS missing {len(miss)}"
    print(f"[PASS] HEN ALICEFONTS.XXX: 64KB aligned, 6x Alibaba PuHuiTi 3.0 DefineFont2 ({vfonts[0]['num_glyphs']} glyphs, {len(swf)/1024:.1f}KB), 0 MISSING UI GLYPHS!")

    # 4. Verify all 4 pure Alibaba PuHuiTi 3.0 WarfareFonts_Chrom20 packages (incl. STARTUP.XXX!)
    for fn in ("ALICEGAME_LOC_INT.XXX", "ALICEFONTS_LOC_INT.XXX", "STARTUP_LOC_INT.XXX", "STARTUP.XXX"):
        p = os.path.join(HEN_COOKED, fn)
        assert os.path.getsize(p) % 0x10000 == 0
        pkg = Ps3Package690(p)
        target = next(
            e for e in pkg.exports
            if pkg.class_name(e["cls"]) == "Font" and e["name"] == "WarfareFonts_Chrom20"
            and pkg.exports[e["outer"] - 1]["name"] == "Fonts"
            and pkg.exports[pkg.exports[e["outer"] - 1]["outer"] - 1]["name"] == "WarfareFonts"
        )
        ep, props = walk_props_v690(target["data"], pkg.names, ">", 4)
        pm = {pr[0]: pr for pr in props}
        c_cnt = struct.unpack_from(">i", target["data"], pm["Characters"][2])[0]
        t_cnt = struct.unpack_from(">i", target["data"], pm["Textures"][2])[0]
        t_refs = list(struct.unpack_from(f">{t_cnt}i", target["data"], pm["Textures"][2] + 4))
        assert c_cnt >= len(all_need) and t_cnt == 3

        decoded = []
        vram = 0
        for r in t_refs:
            te = pkg.exports[r - 1]
            tend, tprops = walk_props_v690(te["data"], pkg.names, ">", 4)
            tpm = {pr[0]: pr for pr in tprops}
            sx = struct.unpack_from(">i", te["data"], tpm["SizeX"][2])[0]
            sy = struct.unpack_from(">i", te["data"], tpm["SizeY"][2])[0]
            assert (sx & (sx - 1)) == 0 and (sy & (sy - 1)) == 0, "Non-POT texture!"
            _, _, _, sa_off = struct.unpack_from(">Iiii", te["data"], tend)
            assert sa_off == te["serial_offset"] + tend + 16
            _, _, m_sz, m_off = struct.unpack_from(">Iiii", te["data"], tend + 20)
            assert m_off == te["serial_offset"] + tend + 36 and m_sz == sx * sy
            vram += m_sz
            if fn == "STARTUP.XXX":
                decoded.append(decode_dxt5_rgba(bytes(te["data"][tend + 36:tend + 36 + m_sz]), sx, sy))

        tail = target["data"][ep:]
        rcnt = struct.unpack_from(">i", tail, 0)[0]
        assert rcnt == c_cnt and len(tail) == 4 + rcnt * 4
        remap = dict(struct.unpack_from(">HH", tail, 4 + i * 4) for i in range(rcnt))
        miss = [cp for cp in all_need if cp not in remap]
        assert not miss, f"{fn} missing {len(miss)}"

        if fn == "STARTUP.XXX":
            sc = next(e for e in pkg.exports if pkg.class_name(e["cls"]) == "ShaderCache")
            skips = find_shadercache_skip_offsets_v690(bytes(sc["data"]), sc["serial_offset"], pkg.names)
            assert len(skips) == 591
            print(f"[PASS] HEN STARTUP.XXX SeekFreeShaderCache: 591/591 SkipOffsets verified to exact EOF at {sc['serial_offset']:#x}!")

            # Render crisp Alibaba PuHuiTi 3.0 sample straight from rebuilt PS3 BE STARTUP.XXX!
            chars = []
            cvp = pm["Characters"][2]
            for i in range(c_cnt):
                off = cvp + 4 + i * 21
                u, v, w, h = struct.unpack_from(">iiii", target["data"], off)
                tidx = target["data"][off + 16]
                voff = struct.unpack_from(">i", target["data"], off + 17)[0]
                chars.append((u, v, w, h, tidx, voff))

            lines = [
                "爱丽丝：疯狂回归™ — 正在读取游戏数据 (PS3 HEN)",
                "原缺字验收：尚、删档访账馈驻、岭户掩玉登米覆！",
                "心怀感恩之人，往往最能回馈施恩之源。《奇异之果》©®℃",
            ]
            canvas = Image.new("RGBA", (900, 145), (14, 16, 22, 255))
            y = 14
            for line in lines:
                x = 16
                for ch in line:
                    ci = remap[ord(ch)]
                    u, v, w, h, tidx, voff = chars[ci]
                    if ch != " " and w > 0 and h > 0:
                        canvas.alpha_composite(decoded[tidx].crop((u, v, u + w, v + h)), (x, max(0, y + voff)))
                    x += w + 1
                y += 42
            out_png = os.path.join(PREV_DIR, "verify_hen_puhuiti_render.png")
            canvas.save(out_png)
            print(f"  -> Rendered Alibaba PuHuiTi 3.0 proof from rebuilt STARTUP.XXX: {out_png}")

        print(f"[PASS] HEN {fn}: 64KB aligned, 3 pages POT PF_DXT5 (VRAM={vram/(1024*1024):.2f}MB), {c_cnt} glyphs, 0 MISSING!")

    # 5. Verify PS3TOC.TXT & exact mixed-case PS3_GAME/USRDIR/Alice1/bin/alice.ppu.self
    toc_raw = open(os.path.join(HEN_ALICEGAME, "PS3TOC.TXT"), "rb").read()
    assert toc_raw.count(b"\r\n") == toc_raw.count(b"\n") == 1239
    toc_map = {}
    for line in toc_raw.decode("ascii").splitlines():
        pts = line.split(" ")
        if len(pts) >= 4:
            toc_map[os.path.basename(pts[3].replace("\\", "/")).lower()] = int(pts[0])
    cooked_files = [f for f in os.listdir(HEN_COOKED) if os.path.isfile(os.path.join(HEN_COOKED, f))]
    assert len(cooked_files) == 154
    for f in cooked_files:
        assert os.path.getsize(os.path.join(HEN_COOKED, f)) == toc_map[f.lower()]

    # Exact CellFS case check on Alice1/bin/alice.ppu.self
    usrdir_entries = os.listdir(HEN_USRDIR)
    assert "Alice1" in usrdir_entries and "ALICE1" not in usrdir_entries, f"Bad USRDIR case: {usrdir_entries}"
    a1_entries = os.listdir(os.path.join(HEN_USRDIR, "Alice1"))
    assert "bin" in a1_entries and "BIN" not in a1_entries, f"Bad Alice1 case: {a1_entries}"
    bin_entries = os.listdir(os.path.join(HEN_USRDIR, "Alice1", "bin"))
    assert "alice.ppu.self" in bin_entries
    staged_self = os.path.join(HEN_USRDIR, "Alice1", "bin", "alice.ppu.self")
    assert Path(staged_self).read_bytes() == (Path(ALICE1_CHS_WORK)/"alice.ppu.self").read_bytes()
    dlc = Path(REPORT_DIR).parents[1]/"outputs/dlc_alice1_en_zh.json"
    verify_dlc(ALICE1_CHS_WORK, json.loads(dlc.read_text(encoding="utf8"))["entries"])
    chk = subprocess.run([SCETOOL_EXE, "-i", staged_self], cwd=SCETOOL_DIR, capture_output=True, text=True)
    assert chk.returncode == 0 and "Magic           0x53434500 [OK]" in chk.stdout
    # Verify Alice 1 staged pak6_chs.pk3 & ELF dialog patch
    cjk_map = json.load(open(os.path.join(ALICE1_CHS_WORK, "alice1_cjk_map.json"), encoding="utf-8"))
    assert len(cjk_map) >= 1400
    patched_elf = open(os.path.join(ALICE1_CHS_WORK, "alice.ppu.patched.elf"), "rb").read()
    from build_alice1_chs import ELF_HARDCODED_ZH, ELF_XMB_UTF8_ZH
    assert (len(ELF_HARDCODED_ZH), len(ELF_XMB_UTF8_ZH)) == (37, 4)
    for table in (ELF_HARDCODED_ZH, ELF_XMB_UTF8_ZH):
        for address, (_, capacity, text) in table.items():
            if table is ELF_XMB_UTF8_ZH:
                expected = text.encode("utf8")
            else:
                expected = b"".join(ch.encode("ascii") if ch.isascii() else bytes.fromhex(cjk_map[ch])
                                    for ch in text.replace("\r", ""))
            pos = address - 0x10000
            assert len(expected) <= capacity
            assert patched_elf[pos:pos+capacity+1] == expected.ljust(capacity+1, b"\x00"), hex(address)
    print(f"[PASS] Exact mixed-case PS3_GAME/USRDIR/Alice1/bin/alice.ppu.self (scetool -i OK, {len(cjk_map)} CJK slots, 37+4 ELF dialogs patched)!")

    if not staged_only:
        with zipfile.ZipFile(HEN_ZIP, "r") as zf:
            znames = zf.namelist()
            assert len(znames) == 157  # 154 COOKEDPS3 + PS3TOC.TXT + Alice1/bin/alice.ppu.self + README_HEN安装说明.txt
            assert "PS3_GAME/USRDIR/Alice1/bin/alice.ppu.self" in znames
            assert "PS3_GAME/USRDIR/ALICE1/BIN/alice.ppu.self" not in znames
            assert zf.testzip() is None
            folder = Path(HEN_PATCH_DIR)
            assert set(znames) == {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
            for name in znames:
                assert zf.read(name) == (folder/name).read_bytes(), name
        print(f"[PASS] HEN PS3TOC.TXT (154/154 exact, CRLF) & ZIP ({len(znames)} files, exact Alice1/bin case, CRC OK)!")
    else:
        print("[PASS] HEN PS3TOC.TXT (154/154 exact, CRLF) verified (--staged-only: final ZIP/PKG deferred).")
    print("\nALL HEN MAIN PATCH OFFLINE VERIFICATION GATES PASSED!")


if __name__ == "__main__":
    main()
