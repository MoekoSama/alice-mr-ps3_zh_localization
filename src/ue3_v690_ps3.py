# -*- coding: utf-8 -*-
"""UE3 ver 690 / Licensee 0 / Cooker 107 PS3 (.xxx) reader, modifier, and rebuilder
for Alice: Madness Returns (BLUS30607).

Adapted from proven Mirror's Edge PS3 ue3_ps3.py patterns, updated for UE3 v690 binary layout:
  - FPackageFileSummary includes ImportExportGuidsOffset, ImportGuidsCount, ExportGuidsCount,
    ThumbnailTableOffset (16 bytes between DependsOffset and Guid).
  - FObjectExport dropped ComponentMap (removed at ver 543).
  - BoolProperty is 1 byte (VER_BOOL_PROPERTY_ONE_BYTE = 673).
  - ByteProperty includes 8-byte EnumName FName (ver >= 633).
  - PS3 .XXX files are zlib-compressed (comp_flags=1, 64KB blocks) and 64KB (0x10000) tail-aligned.
  - FByteBulkData.OffsetInFile relocation for Texture2D, TextureCube, SoundNodeWave.
"""
import os
import struct
import zlib

MAGIC = 0x9E2A83C1


def read_fstr(buf, pos, endian=">"):
    ln = struct.unpack_from(endian + "i", buf, pos)[0]
    pos += 4
    if ln == 0:
        return "", pos
    if ln > 0:
        return buf[pos:pos + ln - 1].decode("latin-1", "replace"), pos + ln
    cnt = -ln
    return buf[pos:pos + cnt * 2 - 2].decode("utf-16-le", "replace"), pos + cnt * 2


def pack_fstr_ansi(text, endian=">"):
    if not text:
        return struct.pack(endian + "i", 0)
    raw = text.encode("latin-1") + b"\x00"
    return struct.pack(endian + "i", len(raw)) + raw


def pack_fstr_utf16le(text, endian=">"):
    if not text:
        return struct.pack(endian + "i", 0)
    raw = text.encode("utf-16-le") + b"\x00\x00"
    return struct.pack(endian + "i", -(len(raw) // 2)) + raw


def pack_fstr_auto(text, endian=">"):
    if not text:
        return struct.pack(endian + "i", 0)
    if all(ord(c) < 128 for c in text):
        return pack_fstr_ansi(text, endian)
    return pack_fstr_utf16le(text, endian)


def walk_props_v690(buf, names, endian=">", start=4):
    """Walk UE3 v690 tagged properties. Returns (end_pos, list of (name, type, val_pos, val_size, extra))."""
    pos = start
    props = []
    while pos + 8 <= len(buf):
        ni, nn = struct.unpack_from(endian + "ii", buf, pos)
        pos += 8
        pname = names[ni][0]
        if pname == "None":
            return pos, props
        ti, tn = struct.unpack_from(endian + "ii", buf, pos)
        pos += 8
        ptype = names[ti][0]
        sz, arr_idx = struct.unpack_from(endian + "ii", buf, pos)
        pos += 8
        extra = None
        if ptype == "StructProperty":
            si, sn = struct.unpack_from(endian + "ii", buf, pos)
            pos += 8
            extra = names[si][0]
        elif ptype == "ByteProperty":
            ei, en = struct.unpack_from(endian + "ii", buf, pos)
            pos += 8
            extra = names[ei][0]
        elif ptype == "BoolProperty":
            bval = buf[pos]
            pos += 1
            props.append((pname, ptype, pos - 1, 1, bval))
            continue
        val_pos = pos
        if ptype == "StructProperty" and extra in ("FontImportOptionsData",):
            next_pos, _ = walk_props_v690(buf, names, endian, pos)
            sz = next_pos - pos
        elif ptype == "ArrayProperty" and pname in ("Subtitles", "LocalizedSubtitles"):
            cnt = struct.unpack_from(endian + "i", buf, pos)[0]
            sp = pos + 4
            for _ in range(cnt):
                sp, _ = walk_props_v690(buf, names, endian, sp)
            next_pos = sp
            sz = next_pos - pos
        else:
            next_pos = pos + sz
            # Handle Jianjia 2011 PC patcher off-by-4 ArrayProperty.Size bug
            if endian == "<" and ptype == "ArrayProperty" and next_pos + 8 <= len(buf):
                n0, _ = struct.unpack_from("<ii", buf, next_pos)
                t0 = struct.unpack_from("<i", buf, next_pos + 8)[0] if next_pos + 12 <= len(buf) else -1
                ok0 = (0 <= n0 < len(names)) and (names[n0][0] == "None" or (0 <= t0 < len(names) and names[t0][0].endswith("Property")))
                if not ok0 and next_pos + 12 <= len(buf):
                    n4, _ = struct.unpack_from("<ii", buf, next_pos + 4)
                    t4 = struct.unpack_from("<i", buf, next_pos + 12)[0] if next_pos + 16 <= len(buf) else -1
                    ok4 = (0 <= n4 < len(names)) and (names[n4][0] == "None" or (0 <= t4 < len(names) and names[t4][0].endswith("Property")))
                    if ok4:
                        sz += 4
                        next_pos += 4
        pos = next_pos
        props.append((pname, ptype, val_pos, sz, extra))
    raise RuntimeError("Property stream reached EOF without None")


def find_shadercache_skip_offsets_v690(raw, base, names):
    """Structurally parse UE3 v690 PS3 UShaderCache and return list of (kind, rel_pos, abs_target)."""
    p, _ = walk_props_v690(raw, names, ">", 4)
    p += 1  # Platform byte
    st_crc_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    p += st_crc_cnt * 12
    vf_crc_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    p += vf_crc_cnt * 12

    skips = []
    shader_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
    for i in range(shader_cnt):
        p += 24  # FName (8) + FGuid (16)
        skip_pos = p
        skip_abs = struct.unpack_from(">i", raw, p)[0]; p += 4
        next_rel = skip_abs - base
        assert p <= next_rel <= len(raw), f"FShader[{i}] bad skip {skip_abs:#x}"
        skips.append(("FShader", skip_pos, skip_abs))
        p = next_rel

    if p + 4 <= len(raw):
        comp_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
        assert comp_cnt == 0, f"Unsupported CompressedShaderCaches={comp_cnt}"
    if p + 4 <= len(raw):
        msm_cnt = struct.unpack_from(">i", raw, p)[0]; p += 4
        for m in range(msm_cnt):
            p += 16  # BaseMaterialId GUID
            while struct.unpack_from(">i", raw, p)[0] == 0:
                p += 4
            ver, lic = struct.unpack_from(">ii", raw, p); p += 8
            assert ver == 690, f"MSM[{m}] expected ver=690, got {ver}"
            mskip_pos = p
            mskip_abs = struct.unpack_from(">i", raw, p)[0]; p += 4
            mnext_rel = mskip_abs - base
            assert p <= mnext_rel <= len(raw), f"MSM[{m}] bad skip {mskip_abs:#x}"
            skips.append(("MaterialShaderMap", mskip_pos, mskip_abs))
            p = mnext_rel
    assert p == len(raw), f"ShaderCache did not reach EOF: {p:#x} != {len(raw):#x}"
    return skips


def relocate_bulkdata_v690(data, class_name, new_serial_offset, names, old_serial_offset=None):
    """Relocate FByteBulkData.OffsetInFile (and UShaderCache SkipOffsets) for PS3 UE3 v690."""
    if class_name == "ShaderCache":
        if old_serial_offset is None or new_serial_offset == old_serial_offset:
            return
        delta = new_serial_offset - old_serial_offset
        skips = find_shadercache_skip_offsets_v690(bytes(data), old_serial_offset, names)
        for _, rel_pos, old_abs in skips:
            struct.pack_into(">i", data, rel_pos, old_abs + delta)
        return

    if class_name == "Texture2D":
        end_pos, _ = walk_props_v690(data, names, ">", 4)
        p = end_pos
        # SourceArt FByteBulkData
        flags, cnt, sz, off = struct.unpack_from(">Iiii", data, p)
        if not (flags & 0x01) and not (flags & 0x20):  # not stored externally and not unused
            new_off = new_serial_offset + p + 16
            struct.pack_into(">i", data, p + 12, new_off)
            p += 16 + sz
        else:
            p += 16
        # Mips TArray<FTexture2DMipMap>
        mip_cnt = struct.unpack_from(">i", data, p)[0]
        p += 4
        for _ in range(mip_cnt):
            m_flags, m_cnt, m_sz, m_off = struct.unpack_from(">Iiii", data, p)
            if not (m_flags & 0x01) and not (m_flags & 0x20):
                new_off = new_serial_offset + p + 16
                struct.pack_into(">i", data, p + 12, new_off)
                p += 16 + m_sz
            else:
                p += 16
            p += 8  # SizeX, SizeY
        return

    if class_name == "TextureCube":
        end_pos, _ = walk_props_v690(data, names, ">", 4)
        p = end_pos
        if p + 16 <= len(data):
            flags, cnt, sz, off = struct.unpack_from(">Iiii", data, p)
            if not (flags & 0x01) and not (flags & 0x20):
                struct.pack_into(">i", data, p + 12, new_serial_offset + p + 16)
        return

    if class_name == "SoundNodeWave":
        end_pos, _ = walk_props_v690(data, names, ">", 4)
        p = end_pos
        # UE3 v690 SoundNodeWave has 4 consecutive FByteBulkData:
        # RawData, CompressedPCData, CompressedXbox360Data, CompressedPS3Data
        for _ in range(4):
            if p + 16 > len(data):
                break
            flags, cnt, sz, off = struct.unpack_from(">Iiii", data, p)
            if not (flags & 0x01) and not (flags & 0x20):
                struct.pack_into(">i", data, p + 12, new_serial_offset + p + 16)
                p += 16 + sz
            else:
                p += 16
        return


class Ps3Package690:
    def __init__(self, path):
        self.path = path
        raw = open(path, "rb").read()
        self.orig_file_size = len(raw)
        pos = 0
        tag = struct.unpack_from(">I", raw, pos)[0]; pos += 4
        assert tag == MAGIC, f"Bad PS3 magic {tag:#x} in {path}"
        self.lic_ver, self.file_ver = struct.unpack_from(">HH", raw, pos); pos += 4
        assert self.file_ver == 690, f"Unexpected ver {self.file_ver}"
        self.total_header_size = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        self.folder_name, pos = read_fstr(raw, pos, ">")
        self.pkg_flags = struct.unpack_from(">I", raw, pos)[0]; pos += 4
        self.name_count, self.name_offset = struct.unpack_from(">ii", raw, pos); pos += 8
        self.export_count, self.export_offset = struct.unpack_from(">ii", raw, pos); pos += 8
        self.import_count, self.import_offset = struct.unpack_from(">ii", raw, pos); pos += 8
        self.depends_offset = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        self.import_export_guids_offset = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        self.import_guids_count = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        self.export_guids_count = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        self.thumbnail_table_offset = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        self.guid = raw[pos:pos + 16]; pos += 16
        gc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        self.gens = [list(struct.unpack_from(">iii", raw, pos + k * 12)) for k in range(gc)]
        pos += 12 * gc
        self.engine_ver, self.cooker_ver, self.comp_flags = struct.unpack_from(">III", raw, pos); pos += 12
        cc = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        self.chunks_meta = [struct.unpack_from(">iiii", raw, pos + k * 16) for k in range(cc)]
        pos += 16 * cc
        self.pkg_source = struct.unpack_from(">I", raw, pos)[0]; pos += 4
        add_cnt = struct.unpack_from(">i", raw, pos)[0]; pos += 4
        self.additional_pkgs = []
        for _ in range(add_cnt):
            s, pos = read_fstr(raw, pos, ">")
            self.additional_pkgs.append(s)

        if self.chunks_meta:
            max_end = max(u_off + u_sz for u_off, u_sz, _, _ in self.chunks_meta)
            virt = bytearray(max_end)
            virt[:self.name_offset] = raw[:self.name_offset]
            for u_off, u_sz, c_off, c_sz in self.chunks_meta:
                magic, blk_sz, ctot, utot = struct.unpack_from(">IIII", raw, c_off)
                assert magic == MAGIC and utot == u_sz
                nblks = (utot + blk_sz - 1) // blk_sz
                tbl = c_off + 16
                bmeta = [struct.unpack_from(">II", raw, tbl + k * 8) for k in range(nblks)]
                p = tbl + nblks * 8
                up = u_off
                for cs, us in bmeta:
                    if cs == us:
                        dec = raw[p:p + cs]
                    else:
                        do = zlib.decompressobj()
                        dec = do.decompress(raw[p:p + cs])
                        assert do.eof and len(dec) == us
                    virt[up:up + us] = dec
                    p += cs; up += us
            self.virt = bytes(virt)
        else:
            self.virt = raw

        # Names
        p = self.name_offset
        self.names = []
        self.name_to_idx = {}
        for idx in range(self.name_count):
            nm, p = read_fstr(self.virt, p, ">")
            flags = struct.unpack_from(">Q", self.virt, p)[0]; p += 8
            self.names.append([nm, flags])
            if nm not in self.name_to_idx:
                self.name_to_idx[nm] = idx
        assert p == self.import_offset

        # Imports
        p = self.import_offset
        self.imports = []
        for _ in range(self.import_count):
            pi, pn, ci, cn, outer, oi, on = struct.unpack_from(">iiiiiii", self.virt, p); p += 28
            self.imports.append(dict(
                pkg_idx=pi, pkg_num=pn, cls_idx=ci, cls_num=cn,
                outer=outer, obj_idx=oi, obj_num=on, name=self.names[oi][0]
            ))
        assert p == self.export_offset

        # Exports
        p = self.export_offset
        self.exports = []
        for idx in range(self.export_count):
            cls, sup, outer, oi, on, arch = struct.unpack_from(">iiiiii", self.virt, p); p += 24
            oflags = struct.unpack_from(">Q", self.virt, p)[0]; p += 8
            ssz, soff = struct.unpack_from(">ii", self.virt, p); p += 8
            ef = struct.unpack_from(">I", self.virt, p)[0]; p += 4
            nc = struct.unpack_from(">i", self.virt, p)[0]; p += 4
            net_arr = list(struct.unpack_from(f">{nc}i", self.virt, p)) if nc > 0 else []
            p += 4 * nc
            guid = self.virt[p:p + 16]; p += 16
            pflags = struct.unpack_from(">I", self.virt, p)[0]; p += 4
            self.exports.append(dict(
                idx=idx + 1, cls=cls, sup=sup, outer=outer,
                name_idx=oi, name_num=on, name=self.names[oi][0],
                archetype=arch, obj_flags=oflags,
                serial_size=ssz, serial_offset=soff,
                export_flags=ef, net_arr=net_arr, guid=guid, pkg_flags=pflags,
                data=bytearray(self.virt[soff:soff + ssz])
            ))
        assert p == self.depends_offset

        # DependsTable + ImportExportGuids (between depends_offset and total_header_size)
        self.depends_len = self.import_export_guids_offset - self.depends_offset
        assert self.depends_len == 4 * self.export_count, f"depends_len {self.depends_len} != {4*self.export_count}"
        self.depends = list(struct.unpack_from(f">{self.export_count}i", self.virt, self.depends_offset))
        assert all(d == 0 for d in self.depends), "Non-zero depends table entry"
        self.guids_tail = self.virt[self.import_export_guids_offset:self.total_header_size]

    def class_name(self, cls_ref):
        if cls_ref < 0:
            return self.imports[-cls_ref - 1]["name"]
        if cls_ref > 0:
            return self.exports[cls_ref - 1]["name"]
        return "Class"

    def ensure_name(self, name_str, flags=0x0007001000000000):
        if name_str in self.name_to_idx:
            return self.name_to_idx[name_str]
        idx = len(self.names)
        self.names.append([name_str, flags])
        self.name_to_idx[name_str] = idx
        return idx

    def find_import(self, obj_name, cls_name=None):
        for k, imp in enumerate(self.imports):
            if imp["name"] == obj_name:
                if cls_name is None or self.names[imp["cls_idx"]][0] == cls_name:
                    return -(k + 1)
        raise KeyError(f"Import not found: {obj_name} ({cls_name})")

    def _pack_summary(self, total_header_size, name_count, name_offset,
                      export_count, export_offset, import_count, import_offset,
                      depends_offset, ie_guids_offset, gens, comp_flags, chunks_meta):
        out = bytearray()
        out += struct.pack(">IHH", MAGIC, self.lic_ver, self.file_ver)
        out += struct.pack(">i", total_header_size)
        out += pack_fstr_ansi(self.folder_name, ">")
        out += struct.pack(">I", self.pkg_flags)
        out += struct.pack(">ii", name_count, name_offset)
        out += struct.pack(">ii", export_count, export_offset)
        out += struct.pack(">ii", import_count, import_offset)
        out += struct.pack(">i", depends_offset)
        out += struct.pack(">iiii", ie_guids_offset, self.import_guids_count, self.export_guids_count, self.thumbnail_table_offset)
        out += self.guid
        out += struct.pack(">i", len(gens))
        for ge, gn, gnet in gens:
            out += struct.pack(">iii", ge, gn, gnet)
        out += struct.pack(">III", self.engine_ver, self.cooker_ver, comp_flags)
        out += struct.pack(">i", len(chunks_meta))
        for u_off, u_sz, c_off, c_sz in chunks_meta:
            out += struct.pack(">iiii", u_off, u_sz, c_off, c_sz)
        out += struct.pack(">Ii", self.pkg_source, len(self.additional_pkgs))
        for ap in self.additional_pkgs:
            out += pack_fstr_ansi(ap, ">")
        return bytes(out)

    def build_uncompressed(self):
        name_buf = bytearray()
        for nm, fl in self.names:
            name_buf += pack_fstr_ansi(nm, ">")
            name_buf += struct.pack(">Q", fl)

        imp_buf = bytearray()
        for imp in self.imports:
            imp_buf += struct.pack(
                ">iiiiiii",
                imp["pkg_idx"], imp["pkg_num"], imp["cls_idx"], imp["cls_num"],
                imp["outer"], imp["obj_idx"], imp["obj_num"]
            )

        exp_table_size = sum(40 + 4 + 4 + 4 * len(e["net_arr"]) + 20 for e in self.exports)
        dep_table_size = 4 * len(self.exports)

        name_offset = self.name_offset  # 0x7D (125)
        import_offset = name_offset + len(name_buf)
        export_offset = import_offset + len(imp_buf)
        depends_offset = export_offset + exp_table_size
        ie_guids_offset = depends_offset + dep_table_size
        total_header_size = ie_guids_offset + len(self.guids_tail)

        cur_off = total_header_size
        new_offsets = []
        relocated_datas = []
        for e in self.exports:
            cn = self.class_name(e["cls"])
            data = bytearray(e["data"])
            if len(data) > 0:
                relocate_bulkdata_v690(data, cn, cur_off, self.names, old_serial_offset=e["serial_offset"])
            new_offsets.append(cur_off)
            relocated_datas.append(data)
            cur_off += len(data)

        exp_buf = bytearray()
        for e, noff, rdata in zip(self.exports, new_offsets, relocated_datas):
            exp_buf += struct.pack(
                ">iiiiiiQii",
                e["cls"], e["sup"], e["outer"], e["name_idx"], e["name_num"],
                e["archetype"], e["obj_flags"], len(rdata), noff
            )
            exp_buf += struct.pack(">Ii", e["export_flags"], len(e["net_arr"]))
            for nv in e["net_arr"]:
                exp_buf += struct.pack(">i", nv)
            exp_buf += e["guid"]
            exp_buf += struct.pack(">I", e["pkg_flags"])
        assert len(exp_buf) == exp_table_size

        dep_buf = b"\x00" * dep_table_size

        gens = [list(g) for g in self.gens]
        if gens:
            gens[0] = [len(self.exports), len(self.names), gens[0][2]]

        body = bytearray()
        body += name_buf
        body += imp_buf
        body += exp_buf
        body += dep_buf
        body += self.guids_tail
        for rdata in relocated_datas:
            body += rdata

        meta = dict(
            total_header_size=total_header_size,
            name_count=len(self.names), name_offset=name_offset,
            export_count=len(self.exports), export_offset=export_offset,
            import_count=len(self.imports), import_offset=import_offset,
            depends_offset=depends_offset, ie_guids_offset=ie_guids_offset,
            gens=gens, export_offsets=new_offsets,
            export_sizes=[len(d) for d in relocated_datas],
        )
        return bytes(body), meta

    def save_compressed(self, out_path, chunk_target_size=0x100000, block_size=0x10000,
                        zlib_level=6, tail_align=0x10000):
        """Rebuild and write a valid PS3 zlib-compressed .XXX aligned to 64KB (0x10000)."""
        body, meta = self.build_uncompressed()
        name_off = meta["name_offset"]
        exp_offs = meta["export_offsets"]
        exp_sizes = meta["export_sizes"]

        # Split chunks strictly on export boundaries (never split a single export across chunks)
        chunk_ranges = []
        cur_start = 0
        cur_end = meta["total_header_size"] - name_off
        for eoff, esz in zip(exp_offs, exp_sizes):
            rel_off = eoff - name_off
            rel_end = rel_off + esz
            if cur_end > cur_start and (rel_end - cur_start) > chunk_target_size:
                chunk_ranges.append((cur_start, cur_end))
                cur_start = rel_off
            cur_end = rel_end
        if cur_end > cur_start or not chunk_ranges:
            chunk_ranges.append((cur_start, len(body)))
        assert chunk_ranges[0][0] == 0 and chunk_ranges[-1][1] == len(body)

        raw_chunks = []
        for r_start, r_end in chunk_ranges:
            piece = body[r_start:r_end]
            sub_meta = []
            sub_data = bytearray()
            sp = 0
            while sp < len(piece):
                blk = piece[sp:sp + block_size]
                z = zlib.compress(blk, zlib_level)
                sub_meta.append((len(z), len(blk)))
                sub_data += z
                sp += len(blk)
            chunk_blob = bytearray()
            chunk_blob += struct.pack(">IIII", MAGIC, block_size, len(sub_data), len(piece))
            for cs, us in sub_meta:
                chunk_blob += struct.pack(">II", cs, us)
            chunk_blob += sub_data
            raw_chunks.append((name_off + r_start, len(piece), bytes(chunk_blob)))

        dummy_meta = [(0, 0, 0, 0)] * len(raw_chunks)
        hdr_size = len(self._pack_summary(
            meta["total_header_size"], meta["name_count"], meta["name_offset"],
            meta["export_count"], meta["export_offset"], meta["import_count"], meta["import_offset"],
            meta["depends_offset"], meta["ie_guids_offset"], meta["gens"], 1, dummy_meta
        ))
        chunks_meta = []
        c_cursor = hdr_size
        for u_off, u_sz, blob in raw_chunks:
            chunks_meta.append((u_off, u_sz, c_cursor, len(blob)))
            c_cursor += len(blob)

        final_hdr = self._pack_summary(
            meta["total_header_size"], meta["name_count"], meta["name_offset"],
            meta["export_count"], meta["export_offset"], meta["import_count"], meta["import_offset"],
            meta["depends_offset"], meta["ie_guids_offset"], meta["gens"], 1, chunks_meta
        )
        assert len(final_hdr) == hdr_size

        out = bytearray(final_hdr)
        for _, _, blob in raw_chunks:
            out += blob
        if tail_align > 0:
            rem = len(out) % tail_align
            if rem != 0:
                out += b"\x00" * (tail_align - rem)

        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "wb") as f:
            f.write(out)
        return len(out)
