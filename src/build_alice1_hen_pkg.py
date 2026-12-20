# -*- coding: utf-8 -*-
r"""Package Alice 1 HD Chinese DLC into PS3 HEN-ready DEBUG PKG:
  <REPO_ROOT>\release_hen\UP0006-BLUS30607_00-ALICE1FULLGAME00_CHS_HEN.pkg
and integrate the 3.55 HEN-signed alice.ppu.self into the Main Game HEN Patch + ZIP.

Reuses & adapts vectorized NumPy SHA-1 CTR DEBUG PKG engine from:
  mirrors_edge_ps3_chs/src/build_dlc_pkg.py
Preserves all original DLC files & flags verbatim (including ALICE1_UNLOCK.EDAT with 0x80000002
and original .rap license compatibility), replaces INT/*.urc (8) & pak4_english.pk3 (848 subtitles),
and adds pak6_chs.pk3 (Alibaba PuHuiTi 3.0 1024x1024 CJK atlas + shader + asrafel width table).
Validates every single entry via full read-back SHA-256 AND Sony make_package_npdrm.exe -c!
"""
import os
import sys
import struct
import shutil
import hashlib
import zipfile
import subprocess
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from Crypto.Cipher import AES
from Crypto.Util import Counter
from local_paths import REPO_ROOT, get_env_path, get_ps3_pkg_key

ROOT = REPO_ROOT
ORIG_PKG = get_env_path("ALICE_DLC_PKG")
DLC_ORIG_DIR = os.path.join(ROOT, "work", "alice1_dlc_orig")
CHS_BUILD = os.path.join(ROOT, "work", "alice1_chs_build")
MAKE_PKG_CHECKER = get_env_path("MAKE_PKG_CHECKER")
SCETOOL_DIR = get_env_path("SCETOOL_DIR")
SCETOOL_EXE = os.path.join(SCETOOL_DIR, "tool", "scetool.exe")

RELEASE_HEN = os.path.join(ROOT, "release_hen")
HEN_PATCH_DIR = os.path.join(RELEASE_HEN, "BLUS30607_AliceMR_CHS_Patch")
HEN_ZIP = os.path.join(RELEASE_HEN, "BLUS30607_AliceMR_CHS_AlibabaPuHuiTi_HEN_Patch.zip")
CONTENT_ID = "UP0006-BLUS30607_00-ALICE1FULLGAME00"
OUT_PKG_PATH = os.path.join(RELEASE_HEN, f"{CONTENT_ID}_CHS_HEN.pkg")

PS3_PKG_KEY = get_ps3_pkg_key()
CHUNK = 8 << 20
WORKERS = min(8, os.cpu_count() or 4)


# ---------- Vectorized NumPy SHA-1 CTR for PS3 DEBUG PKG ----------

def _rol32(x, n):
    return (x << np.uint32(n)) | (x >> np.uint32(32 - n))

def _sha1_compress_vec(H, W0_15):
    W = list(W0_15)
    for t in range(16, 80):
        x = W[t - 3] ^ W[t - 8] ^ W[t - 14] ^ W[t - 16]
        W.append(_rol32(x, 1))
    a, b, c, d, e = H
    for t in range(80):
        if t < 20:
            f = (b & c) | ((~b) & d)
            k = np.uint32(0x5A827999)
        elif t < 40:
            f = b ^ c ^ d
            k = np.uint32(0x6ED9EBA1)
        elif t < 60:
            f = (b & c) | (b & d) | (c & d)
            k = np.uint32(0x8F1BBCDC)
        else:
            f = b ^ c ^ d
            k = np.uint32(0xCA62C1D6)
        temp = _rol32(a, 5) + f + e + k + W[t]
        e, d, c, b, a = d, c, _rol32(b, 30), a, temp
    return [H[0] + a, H[1] + b, H[2] + c, H[3] + d, H[4] + e]

def _keystream_subrange(args):
    qa_u32, start_blk, count = args
    with np.errstate(over="ignore"):
        ctrs = np.arange(start_blk, start_blk + count, dtype=np.uint64)
        ctr_hi = (ctrs >> np.uint64(32)).astype(np.uint32)
        ctr_lo = (ctrs & np.uint64(0xFFFFFFFF)).astype(np.uint32)
        z = np.uint32(0)
        W0 = [
            np.uint32(qa_u32[0]), np.uint32(qa_u32[1]), np.uint32(qa_u32[0]), np.uint32(qa_u32[1]),
            np.uint32(qa_u32[2]), np.uint32(qa_u32[3]), np.uint32(qa_u32[2]), np.uint32(qa_u32[3]),
            z, z, z, z, z, z, ctr_hi, ctr_lo,
        ]
        H0 = [
            np.uint32(0x67452301), np.uint32(0xEFCDAB89), np.uint32(0x98BADCFE),
            np.uint32(0x10325476), np.uint32(0xC3D2E1F0),
        ]
        H1 = _sha1_compress_vec(H0, W0)
        W1 = [np.uint32(0x80000000)] + [z] * 14 + [np.uint32(0x200)]
        H2 = _sha1_compress_vec(H1, W1)
        out = np.empty((count, 4), dtype=">u4")
        for i in range(4):
            out[:, i] = H2[i]
        return out.view(np.uint8).reshape(-1)


class DebugCrypt:
    def __init__(self, qa_digest, pool):
        self.qa = qa_digest
        self.qa_u32 = struct.unpack(">4I", qa_digest)
        self.pool = pool

    def xor_at(self, data, start_off):
        assert start_off % 16 == 0 and len(data) % 16 == 0
        nblks = len(data) // 16
        if nblks == 0:
            return b""
        start_blk = start_off // 16
        if nblks <= 4096:
            ks = _keystream_subrange((self.qa_u32, start_blk, nblks))
        else:
            step = (nblks + WORKERS - 1) // WORKERS
            tasks = []
            cur, rem = start_blk, nblks
            while rem > 0:
                c = min(step, rem)
                tasks.append((self.qa_u32, cur, c))
                cur += c
                rem -= c
            ks = np.concatenate(list(self.pool.map(_keystream_subrange, tasks)))
        arr = np.frombuffer(data, dtype=np.uint8)
        return np.bitwise_xor(arr, ks).tobytes()


def read_original_pkg_manifest():
    """Read exact item ordering and original flags from the untouched Sony retail PKG."""
    with open(ORIG_PKG, "rb") as f:
        hdr = f.read(0xC0)
        item_cnt = struct.unpack_from(">I", hdr, 0x14)[0]
        data_off = struct.unpack_from(">Q", hdr, 0x20)[0]
        iv = hdr[0x70:0x80]

        def dec(rel_off, length):
            blk0 = rel_off // 16
            skip = rel_off % 16
            nblks = (skip + length + 15) // 16
            f.seek(data_off + blk0 * 16)
            enc = f.read(nblks * 16)
            ctr = Counter.new(128, initial_value=int.from_bytes(iv, "big") + blk0)
            return AES.new(PS3_PKG_KEY, AES.MODE_CTR, counter=ctr).decrypt(enc)[skip:skip + length]

        tbl = dec(0, item_cnt * 32)
        items = []
        for i in range(item_cnt):
            no, ns, fo, fs, fl, _ = struct.unpack_from(">IIQQII", tbl, i * 32)
            name = dec(no, ns).decode("utf-8")
            items.append((name, fl, fs))
        return items


def verify_debug_pkg(pkg_path, expected_hashes, pool):
    with open(pkg_path, "rb") as f:
        hdr = f.read(0xC0)
        magic, rev, ptype = struct.unpack_from(">4sHH", hdr, 0)
        assert magic == b"\x7fPKG" and rev == 0x0000 and ptype == 0x0001
        item_cnt = struct.unpack_from(">I", hdr, 0x14)[0]
        tot_sz, data_off, data_sz = struct.unpack_from(">3Q", hdr, 0x18)
        assert tot_sz == os.path.getsize(pkg_path)
        qa_digest = hdr[0x60:0x70]
        dc = DebugCrypt(qa_digest, pool)

        f.seek(data_off)
        tbl = dc.xor_at(f.read(item_cnt * 32), 0)
        checked = 0
        for i in range(item_cnt):
            noff, nsz, foff, fsz, flags, _ = struct.unpack_from(">IIQQII", tbl, i * 32)
            nb_len = ((nsz + 15) // 16) * 16
            f.seek(data_off + noff)
            nm = dc.xor_at(f.read(nb_len), noff)[:nsz].decode("ascii")
            if (flags & 0xFF) == 4:
                continue
            h = hashlib.sha256()
            rem = fsz
            cur_off = foff
            f.seek(data_off + cur_off)
            while rem > 0:
                take = min(CHUNK, rem)
                aligned = ((take + 15) // 16) * 16
                dec = dc.xor_at(f.read(aligned), cur_off)[:take]
                h.update(dec)
                rem -= take
                cur_off += aligned
            assert h.hexdigest() == expected_hashes[nm], f"PKG read-back SHA-256 mismatch on {nm}"
            checked += 1
        assert checked == len(expected_hashes)
        print(f"[PASS] Full PKG read-back SHA-256 verified for all {checked} files!")


def build_dlc_hen_pkg():
    orig_items = read_original_pkg_manifest()
    assert len(orig_items) == 93

    # Build override map for Chinese INT/*.urc + pak4_english.pk3
    overrides = {}
    chs_int_dir = os.path.join(CHS_BUILD, "base", "INT")
    for fn in sorted(os.listdir(chs_int_dir)):
        if fn.endswith(".urc"):
            overrides[f"USRDIR/UNREALENGINE3/Alice1/bin/base/INT/{fn}"] = os.path.join(chs_int_dir, fn)
    overrides["USRDIR/UNREALENGINE3/Alice1/bin/base/pak4_english.pk3"] = os.path.join(CHS_BUILD, "base", "pak4_english.pk3")

    plan = []
    replaced_cnt = 0
    for name, flags, orig_sz in orig_items:
        if (flags & 0xFF) == 4:
            plan.append(dict(name=name, flags=flags, source=("dir", None), size=0))
        elif name in overrides:
            p = overrides[name]
            plan.append(dict(name=name, flags=flags, source=("file", p), size=os.path.getsize(p)))
            replaced_cnt += 1
        else:
            p = os.path.join(DLC_ORIG_DIR, name.replace("/", os.sep))
            assert os.path.getsize(p) == orig_sz, f"Original file size mismatch: {name}"
            # Preserve exact original flags (0x80000002 for ALICE1_UNLOCK.EDAT satisfies DRMType=Local)
            plan.append(dict(name=name, flags=flags, source=("file", p), size=orig_sz))
    assert replaced_cnt == 9, f"Expected 9 replaced files (8 URC + pak4), got {replaced_cnt}"

    # Add pak6_chs.pk3 right after pak5_mod.pk3 (or at end of file entries)
    pak6_p = os.path.join(CHS_BUILD, "base", "pak6_chs.pk3")
    plan.append(dict(
        name="USRDIR/UNREALENGINE3/Alice1/bin/base/pak6_chs.pk3",
        flags=0x80000003,
        source=("file", pak6_p),
        size=os.path.getsize(pak6_p),
    ))
    assert len(plan) == 94

    # Layout 16-byte aligned data area
    item_cnt = len(plan)
    cur = item_cnt * 32
    names_buf = bytearray()
    for item in plan:
        nb = item["name"].encode("ascii")
        item["name_off"] = cur
        item["name_len"] = len(nb)
        pad = (-len(nb)) % 16
        names_buf += nb + bytes(pad)
        cur += len(nb) + pad

    for item in plan:
        item["data_off"] = cur
        if item["size"] > 0:
            pad = (-item["size"]) % 16
            item["pad"] = pad
            cur += item["size"] + pad
        else:
            item["pad"] = 0

    data_size = cur
    assert data_size % 16 == 0
    table_buf = bytearray()
    for item in plan:
        table_buf += struct.pack(
            ">IIQQII",
            item["name_off"], item["name_len"],
            item["data_off"], item["size"],
            item["flags"], 0,
        )

    # Pass 1: QA_Digest & per-file SHA-256
    print("Pass 1: Computing QA_Digest & SHA-256 over 94 PKG entries (~946 MB)...")
    h_qa = hashlib.sha1()
    h_qa.update(table_buf)
    h_qa.update(names_buf)
    expected_hashes = {}
    for item in plan:
        kind, obj = item["source"]
        if kind == "dir":
            continue
        hf = hashlib.sha256()
        first4 = None
        with open(obj, "rb") as pf:
            for chunk in iter(lambda: pf.read(CHUNK), b""):
                if first4 is None:
                    first4 = chunk[:4]
                hf.update(chunk)
                h_qa.update(chunk)
        if item["pad"]:
            h_qa.update(bytes(item["pad"]))
        expected_hashes[item["name"]] = hf.hexdigest()
        if item["name"] == "PARAM.SFO":
            assert first4 == b"\x00PSF"
        elif item["name"].endswith(".EDAT"):
            assert first4 == b"NPD\x00" and item["flags"] == 0x80000002

    qa_digest = h_qa.digest()[3:19]
    klic_dbg = hashlib.sha1(qa_digest + CONTENT_ID.encode("ascii")).digest()[:16]

    # Exact 7-entry GameData metadata matching original Alice 1 DLC PKG!
    meta = bytearray()
    def add_meta(pid, val):
        meta.extend(struct.pack(">II", pid, len(val)) + val)

    add_meta(1, struct.pack(">I", 0x00000002))          # DRMType = Local
    add_meta(2, struct.pack(">I", 0x00000004))          # ContentType = GameData
    add_meta(3, struct.pack(">I", 0x00000008))          # PackageFlag = 0x08
    add_meta(4, struct.pack(">Q", data_size))           # DataSize
    add_meta(5, struct.pack(">I", 0x17540100))          # Revision 1754 + PkgVer 01.00 (matches orig!)
    add_meta(8, struct.pack(">Q", 0x0200000001000000))  # SystemVer 02.00 + Ver 01.00
    add_meta(9, struct.pack(">Q", 0))
    assert len(meta) == 0x60
    meta.extend(hashlib.sha1(bytes(meta)).digest()[3:19] + bytes(48))
    assert len(meta) == 0xA0

    pkg_data_off = 0xC0 + len(meta)  # 0x160
    total_pkg_size = pkg_data_off + data_size + 0x60

    hdr80 = bytearray(0x80)
    struct.pack_into(">4sHHIII", hdr80, 0x00, b"\x7fPKG", 0x0000, 0x0001, 0xC0, 7, len(meta))
    struct.pack_into(">IQQQ", hdr80, 0x14, item_cnt, total_pkg_size, pkg_data_off, data_size)
    cid_b = CONTENT_ID.encode("ascii")
    hdr80[0x30:0x30 + len(cid_b)] = cid_b
    hdr80[0x60:0x70] = qa_digest
    hdr80[0x70:0x80] = klic_dbg
    hdr_digest = hashlib.sha1(bytes(hdr80)).digest()[3:19]
    hdr_full = bytes(hdr80) + hdr_digest + bytes(48) + bytes(meta)
    assert len(hdr_full) == pkg_data_off

    os.makedirs(RELEASE_HEN, exist_ok=True)
    part_path = OUT_PKG_PATH + ".part"

    print("Pass 2: Encrypting & writing HEN DEBUG PKG...")
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        dc = DebugCrypt(qa_digest, pool)
        h_pkg = hashlib.sha1()
        h_enc_data = hashlib.sha1()

        with open(part_path, "wb") as out_f:
            out_f.write(hdr_full)
            h_pkg.update(hdr_full)
            buf = bytearray()
            written = 0

            def flush_buf(final=False):
                nonlocal written
                take = len(buf) if final else (len(buf) // CHUNK) * CHUNK
                if take == 0:
                    return
                plain = bytes(buf[:take])
                del buf[:take]
                enc = dc.xor_at(plain, written)
                out_f.write(enc)
                h_pkg.update(enc)
                h_enc_data.update(enc)
                written += take

            buf.extend(table_buf)
            buf.extend(names_buf)
            if len(buf) >= CHUNK:
                flush_buf()

            for item in plan:
                kind, obj = item["source"]
                if kind == "dir":
                    continue
                with open(obj, "rb") as pf:
                    for chunk in iter(lambda: pf.read(CHUNK), b""):
                        buf.extend(chunk)
                        if len(buf) >= CHUNK:
                            flush_buf()
                if item["pad"]:
                    buf.extend(bytes(item["pad"]))
                    if len(buf) >= CHUNK:
                        flush_buf()

            flush_buf(final=True)
            assert written == data_size

            footer_sig = h_enc_data.digest()[3:19] + bytes(48)
            out_f.write(footer_sig)
            h_pkg.update(footer_sig)
            pkg_digest = h_pkg.digest()
            out_f.write(pkg_digest + bytes(12))
            assert out_f.tell() == total_pkg_size

        print("Pass 3: Full read-back decryption & SHA-256 verification...")
        verify_debug_pkg(part_path, expected_hashes, pool)

    os.replace(part_path, OUT_PKG_PATH)
    print(f"[OK] Built HEN DLC PKG: {OUT_PKG_PATH} ({os.path.getsize(OUT_PKG_PATH)/(1024*1024):.2f} MB)")

    # Sony official checker validation!
    chk = subprocess.run([MAKE_PKG_CHECKER, "-c", OUT_PKG_PATH], capture_output=True, text=True)
    print(f"make_package_npdrm -c rc={chk.returncode}")
    for l in chk.stdout.splitlines():
        if any(k in l for k in ("ContentID", "DRMType", "ContentType", "PackageSize", "Package Check Complete", "ERROR", "Illegal", "Debug")):
            print("  ", l.strip())
    assert chk.returncode == 0 and "Illegal Package" not in chk.stdout, f"make_package_npdrm -c failed:\n{chk.stdout}\n{chk.stderr}"
    print("[PASS] Sony make_package_npdrm.exe -c PASSED (rc=0, valid Local DRM GameData PKG)!")


def integrate_alice1_self_into_main_hen_patch():
    # Copy 3.55 HEN-signed alice.ppu.self into Main Game HEN Patch with EXACT mixed-case path!
    # PS3 CellFS is case-sensitive and EBOOT.BIN launches /Alice1/bin/alice.ppu.self (NOT ALICE1/BIN/).
    usrdir = os.path.join(HEN_PATCH_DIR, "PS3_GAME", "USRDIR")
    from stage_alice1 import stage_self
    dst_self = stage_self(usrdir, os.path.join(CHS_BUILD, "alice.ppu.self"))

    # Verify scetool -i on integrated SELF
    chk = subprocess.run([SCETOOL_EXE, "-i", dst_self], cwd=SCETOOL_DIR, capture_output=True, text=True)
    assert chk.returncode == 0 and "Magic           0x53434500 [OK]" in chk.stdout

    # Update README_HEN安装说明.txt to cover both Main Game + Alice 1 DLC PKG!
    readme = """《爱丽丝：疯狂回归》+ 附赠 1 代 DLC (PS3 美版 BLUS30607) 简体中文正式版（阿里巴巴普惠体 3.0 / HEN 专用）
========================================================================================================

一、交付文件与技术规格
1. 本体补丁包（BLUS30607_AliceMR_CHS_AlibabaPuHuiTi_HEN_Patch.zip，覆盖至本体 PS3_GAME）：
   - 适用版本：PS3 美版/亚版《Alice: Madness Returns》(BLUS30607)，免改本体 EBOOT.BIN，原生兼容 PS3 HEN / CFW。
   - 本体字体：100% 重绘为阿里巴巴普惠体 3.0（65-Medium / 55-Regular），全语料 0 缺字：
     * Scaleform GFx UI 矢量字库 (ALICEFONTS.XXX)：fonts_en（6 组字族）。
     * UE3 原生字幕/读盘字库 (WarfareFonts_Chrom20)：仅 3 页 512×1024 2 的幂次 PF_DXT5（VRAM 峰值 1.50 MB，比官方日版/PC 4 页少 1 页），同步覆盖 ALICEGAME_LOC_INT.XXX / ALICEFONTS_LOC_INT.XXX / STARTUP_LOC_INT.XXX / STARTUP.XXX（含 591/591 SeekFreeShaderCache 精确偏移校验）。
   - 本体文本：COALESCED_INT.BIN 玩家文本 100% 汉化 + 全盘 148 个含字幕语音包（672/672 语音字幕双写 Subtitles 与 LocalizedSubtitles[INT]），已修复全部换行符/占位符/引号/PS3 手柄文案问题。
   - 资源对齐：全部 153 个 .XXX 严格 64KB (0x10000) 末尾对齐、≤1MB 导出边界 zlib 分块；PS3TOC.TXT 1,239 行严格 CRLF 且 154/154 文件字节精确一致。
   - 同时内置 1 代中文补丁所需的 3.55 HEN 零售签名可执行文件：`PS3_GAME/USRDIR/Alice1/bin/alice.ppu.self`（严格匹配原版 EBOOT.BIN 大小写路径，内置 PPC64 双字节中文渲染挂钩 + 37 条硬编码弹窗中文 + 4 条 XMB UTF-8 存档名）。

2. 1 代 DLC 汉化安装包（UP0006-BLUS30607_00-ALICE1FULLGAME00_CHS_HEN.pkg，约 946 MB）：
   - 标准 PS3 HEN 可直接安装的 DEBUG PKG（已通过全量回读 SHA-256 与索尼官方 make_package_npdrm -c 校验）。
   - 完整保留原版零售签名 `ALICE1_UNLOCK.EDAT` 逐字节不变（直接沿用原版 .rap 授权）。
   - 写入 926 条本地化记录（8 个菜单 URC 共 78 条 UI + 43 个 TLK 共 848 条全对白字幕），新增 `pak6_chs.pk3`（内置阿里巴巴普惠体 3.0 1024×1024 字库，VRAM 峰值仅 4.00 MB，已按原版 asrafel 基线对齐，支持自动中文换行不断字）。

二、PS3 HEN 安装方法（请同时安装本体补丁与 DLC PKG！）
【第一步：安装本体汉化补丁（同时会写入 1 代中文所需的 alice.ppu.self）】
- 文件夹版（JB）：将补丁内的 `PS3_GAME` 文件夹覆盖合并到你的游戏目录（如 `/dev_hdd0/GAMES/BLUS30607/` 或外置硬盘 `GAMES/BLUS30607/`）。
- ISO 镜像版：用 PS3 ISO Tools 解包原版 ISO，覆盖 `PS3_GAME` 后重新打包 ISO。
- 【极其重要】进入 PS3 XMB 的「游戏」→「游戏数据实用工具」，删除旧的 `Alice: Madness Returns` 游戏安装数据（存档在「保存数据实用工具」里不受影响！），否则本体仍会读取旧的英文硬盘缓存！

【第二步：安装 1 代 DLC 中文 PKG（必须先启用 HEN）】
1. 确保原版授权文件 `UP0006-BLUS30607_00-ALICE1FULLGAME00.rap` 已放在 PS3 的 `/dev_hdd0/exdata/`（或 U 盘根目录 `exdata/`）下。
2. 启用 HEN，将 `UP0006-BLUS30607_00-ALICE1FULLGAME00_CHS_HEN.pkg` 拷贝至 U 盘或 `/dev_hdd0/packages/`，在 XMB「Package Manager」→「Install Package Files」安装。
3. 挂载本体启动游戏：首次进入本体会自动安装汉化数据，之后本体和主菜单里的「游玩 1 代《爱丽丝梦游魔境》」均全程简体中文！
"""
    open(os.path.join(HEN_PATCH_DIR, "README_HEN安装说明.txt"), "w", encoding="utf-8-sig").write(readme)

    # Repack flat ZIP archive (157 files: 154 COOKEDPS3 + PS3TOC.TXT + Alice1/bin/alice.ppu.self + README)
    with zipfile.ZipFile(HEN_ZIP, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for r, _, fs in os.walk(HEN_PATCH_DIR):
            for fn in sorted(fs):
                full = os.path.join(r, fn)
                arc = os.path.relpath(full, HEN_PATCH_DIR).replace("\\", "/")
                zf.write(full, arc)
    with zipfile.ZipFile(HEN_ZIP, "r") as zf:
        assert zf.testzip() is None
        cnt = len(zf.namelist())
    print(f"[OK] Updated Main HEN Patch ZIP (incl. 3.55 HEN alice.ppu.self): {HEN_ZIP} ({cnt} files, {os.path.getsize(HEN_ZIP)/(1024*1024):.2f} MB, CRC OK!)")


if __name__ == "__main__":
    build_dlc_hen_pkg()
    integrate_alice1_self_into_main_hen_patch()
    print("\nALL HEN RELEASES (MAIN PATCH + ALICE 1 DLC PKG) PACKAGED & VERIFIED!")
