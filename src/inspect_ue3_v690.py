# -*- coding: utf-8 -*-
"""Inspect UE3 ver 690 (Alice: Madness Returns) PS3 (.xxx) and PC (.upk) packages."""
import os
import struct
import zlib
from local_paths import repo_path

MAGIC = 0x9E2A83C1


def read_fstr(buf, pos, endian=">"):
    ln = struct.unpack_from(endian + "i", buf, pos)[0]
    pos += 4
    if ln == 0:
        return "", pos
    if ln > 0:
        return buf[pos:pos + ln - 1].decode("latin-1", "replace"), pos + ln
    cnt = -ln
    # Check endianness of UTF-16: on PS3 UE3 it's usually UTF-16LE (let's verify!)
    raw = buf[pos:pos + cnt * 2 - 2]
    return raw.decode("utf-16-le", "replace"), pos + cnt * 2


def lzo1x_decompress(src):
    out = bytearray()
    ip = 0
    n = len(src)
    if ip >= n:
        return bytes(out)
    t = src[ip]
    if t > 17:
        ip += 1
        t -= 17
        if t < 4:
            state = "match_next"
        else:
            out.extend(src[ip:ip + t]); ip += t
            state = "first_literal_run"
    else:
        state = "main_loop"
    while True:
        if state == "main_loop":
            t = src[ip]; ip += 1
            if t >= 16:
                state = "match"; continue
            if t == 0:
                while src[ip] == 0:
                    t += 255; ip += 1
                t += 15 + src[ip]; ip += 1
            count = t + 3
            out.extend(src[ip:ip + count]); ip += count
            state = "first_literal_run"; continue
        if state == "first_literal_run":
            t = src[ip]; ip += 1
            if t >= 16:
                state = "match"; continue
            m_pos = len(out) - (1 + 0x0800) - (t >> 2) - (src[ip] << 2)
            ip += 1
            out.append(out[m_pos]); out.append(out[m_pos + 1]); out.append(out[m_pos + 2])
            state = "match_done"; continue
        if state == "match":
            if t >= 64:
                m_pos = len(out) - 1 - ((t >> 2) & 7) - (src[ip] << 3)
                ip += 1
                m_len = ((t >> 5) - 1) + 2
            elif t >= 32:
                t &= 31
                if t == 0:
                    while src[ip] == 0:
                        t += 255; ip += 1
                    t += 31 + src[ip]; ip += 1
                m_pos = len(out) - 1 - ((src[ip] >> 2) + (src[ip + 1] << 6))
                ip += 2
                m_len = t + 2
            elif t >= 16:
                m_pos = len(out) - ((t & 8) << 11)
                t &= 7
                if t == 0:
                    while src[ip] == 0:
                        t += 255; ip += 1
                    t += 7 + src[ip]; ip += 1
                m_pos -= (src[ip] >> 2) + (src[ip + 1] << 6)
                ip += 2
                if m_pos == len(out):
                    return bytes(out)
                m_pos -= 0x4000
                m_len = t + 2
            else:
                m_pos = len(out) - 1 - (t >> 2) - (src[ip] << 2)
                ip += 1
                m_len = 2
            for _ in range(m_len):
                out.append(out[m_pos]); m_pos += 1
            state = "match_done"; continue
        if state == "match_done":
            t = src[ip - 2] & 3
            state = "main_loop" if t == 0 else "match_next"
            continue
        if state == "match_next":
            out.extend(src[ip:ip + t]); ip += t
            t = src[ip]; ip += 1
            state = "match"; continue


class UE3Package690:
    def __init__(self, path):
        self.path = path
        raw = open(path, "rb").read()
        self.raw_size = len(raw)
        tag_le = struct.unpack_from("<I", raw, 0)[0]
        tag_be = struct.unpack_from(">I", raw, 0)[0]
        if tag_le == MAGIC:
            self.endian = "<"
        elif tag_be == MAGIC:
            self.endian = ">"
        else:
            raise ValueError(f"Bad UE3 magic in {path}: {raw[:4].hex()}")
        e = self.endian
        pos = 4
        if e == "<":
            self.file_ver, self.lic_ver = struct.unpack_from("<HH", raw, pos)
        else:
            # BE stores (lic_ver << 16) | file_ver as uint32!
            ver_u32 = struct.unpack_from(">I", raw, pos)[0]
            self.file_ver = ver_u32 & 0xFFFF
            self.lic_ver = (ver_u32 >> 16) & 0xFFFF
        pos += 4
        self.total_header_size = struct.unpack_from(e + "i", raw, pos)[0]; pos += 4
        self.folder_name, pos = read_fstr(raw, pos, e)
        self.pkg_flags = struct.unpack_from(e + "I", raw, pos)[0]; pos += 4
        self.name_count, self.name_offset = struct.unpack_from(e + "ii", raw, pos); pos += 8
        self.export_count, self.export_offset = struct.unpack_from(e + "ii", raw, pos); pos += 8
        self.import_count, self.import_offset = struct.unpack_from(e + "ii", raw, pos); pos += 8
        self.depends_offset = struct.unpack_from(e + "i", raw, pos)[0]; pos += 4
        # UE3 ver >= 623 has ImportExportGuidsOffset, ImportGuidsCount, ExportGuidsCount (3 ints)
        # UE3 ver >= 584 has ThumbnailTableOffset (1 int)
        # Let's check exact layout by comparing pos to guid!
        # Wait: let's inspect fields between depends_offset and engine_ver
        self.import_export_guids_offset = struct.unpack_from(e + "i", raw, pos)[0]; pos += 4
        self.import_guids_count = struct.unpack_from(e + "i", raw, pos)[0]; pos += 4
        self.export_guids_count = struct.unpack_from(e + "i", raw, pos)[0]; pos += 4
        self.thumbnail_table_offset = struct.unpack_from(e + "i", raw, pos)[0]; pos += 4
        self.guid = raw[pos:pos + 16]; pos += 16
        gc = struct.unpack_from(e + "i", raw, pos)[0]; pos += 4
        self.gens = [struct.unpack_from(e + "iii", raw, pos + k * 12) for k in range(gc)]
        pos += 12 * gc
        self.engine_ver, self.cooker_ver, self.comp_flags = struct.unpack_from(e + "III", raw, pos); pos += 12
        cc = struct.unpack_from(e + "i", raw, pos)[0]; pos += 4
        self.chunks_meta = [struct.unpack_from(e + "iiii", raw, pos + k * 16) for k in range(cc)]
        pos += 16 * cc
        self.pkg_source = struct.unpack_from(e + "I", raw, pos)[0]; pos += 4
        add_cnt = struct.unpack_from(e + "i", raw, pos)[0]; pos += 4
        self.additional_pkgs = []
        for _ in range(add_cnt):
            s, pos = read_fstr(raw, pos, e)
            self.additional_pkgs.append(s)
        self.header_end = pos

        # Decompress chunks if compressed
        if self.chunks_meta:
            max_end = max(u_off + u_sz for u_off, u_sz, _, _ in self.chunks_meta)
            virt = bytearray(max_end)
            virt[:self.name_offset] = raw[:self.name_offset]
            for u_off, u_sz, c_off, c_sz in self.chunks_meta:
                magic, blk_sz, ctot, utot = struct.unpack_from(e + "IIII", raw, c_off)
                assert magic == MAGIC and utot == u_sz, f"chunk bad {magic:#x} {utot}!={u_sz}"
                nblks = (utot + blk_sz - 1) // blk_sz
                tbl = c_off + 16
                bmeta = [struct.unpack_from(e + "II", raw, tbl + k * 8) for k in range(nblks)]
                p = tbl + nblks * 8
                up = u_off
                for cs, us in bmeta:
                    if cs == us:
                        dec = raw[p:p + cs]
                    elif self.comp_flags == 1:
                        dec = zlib.decompress(raw[p:p + cs])
                    elif self.comp_flags == 2:
                        dec = lzo1x_decompress(raw[p:p + cs])
                    else:
                        raise ValueError(f"Unsupported comp_flags={self.comp_flags}")
                    assert len(dec) == us, f"dec len {len(dec)} != {us}"
                    virt[up:up + us] = dec
                    p += cs; up += us
            self.virt = bytes(virt)
        else:
            self.virt = raw

        # Parse Names
        p = self.name_offset
        self.names = []
        for _ in range(self.name_count):
            nm, p = read_fstr(self.virt, p, e)
            flags = struct.unpack_from(e + "Q", self.virt, p)[0]; p += 8
            self.names.append((nm, flags))
        assert p == self.import_offset, f"name_end {p:#x} != import_offset {self.import_offset:#x}"

        # Parse Imports
        p = self.import_offset
        self.imports = []
        for _ in range(self.import_count):
            pi, pn, ci, cn, outer, oi, on = struct.unpack_from(e + "iiiiiii", self.virt, p); p += 28
            self.imports.append(dict(
                pkg=self.names[pi][0], cls=self.names[ci][0], outer=outer,
                name=self.names[oi][0], obj_num=on
            ))
        assert p == self.export_offset, f"import_end {p:#x} != export_offset {self.export_offset:#x}"

        # Parse Exports (ver 690)
        p = self.export_offset
        self.exports = []
        for idx in range(self.export_count):
            cls, sup, outer, oi, on, arch = struct.unpack_from(e + "iiiiii", self.virt, p); p += 24
            oflags = struct.unpack_from(e + "Q", self.virt, p)[0]; p += 8
            serial_sz, serial_off = struct.unpack_from(e + "ii", self.virt, p); p += 8
            # In ver 690: ExportFlags (u32), NetObjectCount (TArray<int>), PackageGuid (16B), PackageFlags (u32)
            # Wait: ver 690 dropped ComponentMap (removed at ver 543)! Let's verify against depends_offset!
            exp_flags = struct.unpack_from(e + "I", self.virt, p)[0]; p += 4
            net_cnt = struct.unpack_from(e + "i", self.virt, p)[0]; p += 4
            net_arr = list(struct.unpack_from(e + f"{net_cnt}i", self.virt, p)) if net_cnt > 0 else []
            p += 4 * net_cnt
            pkg_guid = self.virt[p:p + 16]; p += 16
            pkg_flags = struct.unpack_from(e + "I", self.virt, p)[0]; p += 4
            self.exports.append(dict(
                idx=idx + 1, cls_ref=cls, sup_ref=sup, outer_ref=outer,
                name=self.names[oi][0], obj_num=on, arch=arch, oflags=oflags,
                serial_size=serial_sz, serial_offset=serial_off,
                exp_flags=exp_flags, net_arr=net_arr, pkg_guid=pkg_guid, pkg_flags=pkg_flags
            ))
        assert p == self.depends_offset, f"export_end {p:#x} != depends_offset {self.depends_offset:#x}"

    def ref_name(self, ref):
        if ref == 0:
            return "None"
        if ref < 0:
            imp = self.imports[-ref - 1]
            return f"{imp['name']}"
        exp = self.exports[ref - 1]
        return f"{exp['name']}"

    def full_path(self, exp):
        parts = [exp["name"]]
        cur = exp["outer_ref"]
        while cur > 0:
            parent = self.exports[cur - 1]
            parts.append(parent["name"])
            cur = parent["outer_ref"]
        return ".".join(reversed(parts))

    def summary(self):
        from collections import Counter
        cls_cnt = Counter(self.ref_name(x["cls_ref"]) for x in self.exports)
        print(f"=== {os.path.basename(self.path)} ({self.endian}, ver={self.file_ver}/{self.lic_ver}, eng={self.engine_ver}, cook={self.cooker_ver}, comp={self.comp_flags}, chunks={len(self.chunks_meta)}, raw={self.raw_size}, virt={len(self.virt)}) ===")
        print(f"  Names={self.name_count} Imports={self.import_count} Exports={self.export_count} HeaderSize={self.total_header_size:#x}")
        print(f"  Classes: {dict(cls_cnt)}")
        if self.export_count <= 40:
            for x in self.exports:
                print(f"    exp#{x['idx']:3d} [{self.ref_name(x['cls_ref']):20s}] {self.full_path(x):45s} off={x['serial_offset']:#x} sz={x['serial_size']}")
        else:
            # Show interesting classes
            interesting = {'SwfMovie','GFxMovieInfo','Font','MultiFont','Texture2D','SoundNodeWave','SoundCue','DialogueWave','AliceSubtitle'}
            shown = 0
            for x in self.exports:
                cn = self.ref_name(x["cls_ref"])
                if any(k in cn for k in ('Font','Swf','GFx','Sound','Texture','Movie','Sub','Loc','Text')) and shown < 30:
                    print(f"    exp#{x['idx']:3d} [{cn:20s}] {self.full_path(x):55s} off={x['serial_offset']:#x} sz={x['serial_size']}")
                    shown += 1


if __name__ == "__main__":
    ps3 = repo_path('work', 'ps3_extract')
    pc = repo_path('work', 'pc_patch', '【简体】爱丽丝：疯狂回归 汉化 蒹葭汉化V2.1版', 'AliceGame', 'CookedPC')
    files = [
        os.path.join(pc, r"GFx\AliceFonts.upk"),
        os.path.join(ps3, "ALICEFONTS.XXX"),
        os.path.join(ps3, "ALICEFONTS_LOC_INT.XXX"),
        os.path.join(ps3, "GFXUI.XXX"),
        os.path.join(ps3, "STARTUP.XXX"),
        os.path.join(ps3, "STARTUP_LOC_INT.XXX"),
        os.path.join(ps3, "ALICEGAME_LOC_INT.XXX"),
        os.path.join(pc, "AliceGame_LOC_INT.upk"),
        os.path.join(ps3, "CHAPTER1_L1_DOCTOR_S_LOC_INT.XXX"),
        os.path.join(pc, r"Maps\Chapters\Chapter1\Chapter1_L1\Chapter1_L1_Doctor_S_LOC_INT.upk"),
        os.path.join(ps3, "ALICEENTRY_LOC_INT.XXX"),
        os.path.join(ps3, "ALICEENTRY.XXX"),
    ]
    for fp in files:
        try:
            pkg = UE3Package690(fp)
            pkg.summary()
        except Exception as exc:
            print(f"ERR {fp}: {exc}")
