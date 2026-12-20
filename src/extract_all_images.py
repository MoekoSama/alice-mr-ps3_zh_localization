"""Stage original PS3 textures without modifying the installed game."""
import hashlib, io, json, re, struct, zlib
from pathlib import Path
from collections import Counter
from PIL import Image
from inspect_ue3_v690 import UE3Package690
from ue3_v690_ps3 import walk_props_v690

root = Path(__file__).resolve().parents[1]
game = root / 'work/ps3_game/PS3_GAME'
cooked = game / 'USRDIR/ALICEGAME/COOKEDPS3'
out = root / 'work/image_stage'
rows, seen, streams, cached = [], {}, {}, {}
tags, classes = Counter(), Counter()


def save(row, img, group):
    buf = io.BytesIO()
    img.save(buf, 'PNG', compress_level=2)
    raw = buf.getvalue()
    h = hashlib.sha256(raw).hexdigest()
    if h not in seen:
        name = re.sub('[^A-Za-z0-9_.-]', '_', row['object'])[-65:]
        rel = f'Main/{group}/{name}__{h[:20]}.png'
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists() or path.read_bytes() != raw:
            path.write_bytes(raw)
        seen[h] = rel
    row.update(out_png=seen[h], sha256=h, decoded_w=img.width, decoded_h=img.height)


def unpack(blob):
    magic, block, total, size = struct.unpack_from('>4I', blob)
    assert magic == 0x9E2A83C1 and block
    n = (size+block-1)//block
    pos = 16+8*n
    data = bytearray()
    for i in range(n):
        c, u = struct.unpack_from('>II', blob, 16+8*i)
        part = blob[pos:pos+c]
        pos += c
        try:
            part = zlib.decompress(part)
        except zlib.error:
            if c != u:
                raise
        assert len(part) == u
        data.extend(part)
    assert len(data) == size
    return bytes(data)


def texture(row, pkg, data, end, props):
    info = {}
    for key, typ, pos, _, extra in props:
        if key in ('SizeX','SizeY','Format','LODGroup','TextureFileCacheName'):
            v = struct.unpack_from('>i', data, pos)[0]
            info[key] = v if typ == 'IntProperty' else pkg.names[v][0]
    fmt = info.get('Format','')
    tfc = info.get('TextureFileCacheName','')
    row.update(format=fmt, size_x=info.get('SizeX'), size_y=info.get('SizeY'),
               lod_group=info.get('LODGroup',''), tfc=tfc)
    fl, _, length, _ = struct.unpack_from('>4I', data, end)
    pos = end+16+(0 if fl & 33 else length)
    count = struct.unpack_from('>I', data, pos)[0]
    pos += 4
    row['mips'] = count
    for mip in range(count):
        flags, _, size, offset = struct.unpack_from('>4I', data, pos)
        pos += 16
        start = pos
        if not flags & 33:
            pos += size
        w,h = struct.unpack_from('>II', data, pos)
        pos += 8
        if not size or flags & 32:
            continue
        row.update(mip=mip, flags=flags, offset=offset, bytes=size, mip_source=tfc if flags&1 else 'inline')
        key = (fmt,w,h,tfc,offset,size,flags) if flags&1 else (fmt,w,h,hashlib.sha256(data[start:start+size]).digest(),flags)
        if key in cached:
            row.update(cached[key])
            return
        if flags & 1:
            if tfc not in streams:
                streams[tfc] = (cooked/(tfc+'.TFC')).open('rb')
            f = streams[tfc]
            f.seek(offset)
            raw = f.read(size)
        else:
            raw = data[start:start+size]
        if flags & 2:
            raw = unpack(raw)
        if fmt in ('PF_DXT1','PF_DXT3','PF_DXT5','PF_BC5'):
            mode = {'PF_DXT1':1,'PF_DXT3':2,'PF_DXT5':3,'PF_BC5':5}[fmt]
            assert len(raw) == ((w+3)//4)*((h+3)//4)*(8 if mode==1 else 16), (len(raw),w,h)
            img = Image.frombytes('RGB' if mode==5 else 'RGBA',(w,h),raw,'bcn',(mode,))
        elif fmt == 'PF_V8U8':
            # Keep both signed components reversible in PNG red and green.
            planes = [Image.frombytes('L',(w,h),raw[i::2]).point(lambda x: x ^ 128) for i in (0,1)]
            img = Image.merge('RGB',(*planes,Image.new('L',(w,h),255)))
        elif fmt == 'PF_G8':
            img = Image.frombytes('L',(w,h),raw)
        elif fmt == 'PF_A8R8G8B8':
            img = Image.frombytes('RGBA',(w,h),raw,'raw','ARGB')
        else:
            raise ValueError(fmt)
        group = 'Manual' if 'manual' in row['object'].lower() else 'Weapons' if 'weaponfound' in row['object'].lower() else row['lod_group'] or 'Other'
        save(row,img,group)
        cached[key] = {k:row[k] for k in ('out_png','sha256','decoded_w','decoded_h')}
        return
    raise ValueError('No usable mip')


def gfx(row, data, props):
    for name,_,pos,_,_ in props:
        if name != 'RawData':
            continue
        size = struct.unpack_from('>I',data,pos)[0]
        raw = data[pos+4:pos+4+size]
        if not raw:
            return
        body = zlib.decompress(raw[8:]) if raw[:3] in (b'CWS',b'CFX') else raw[8:]
        i = 4+(12+4*(body[0]>>3))//8
        while i < len(body):
            tag,n = divmod(struct.unpack_from('<H',body,i)[0],64)
            i += 2
            if n==63:
                n = struct.unpack_from('<I',body,i)[0]
                i += 4
            tags[tag] += 1
            if tag in (6,20,21,35,36,90):
                item = dict(row, tag=tag, tag_offset=i)
                image = body[i:i+n]
                item['character_id'] = struct.unpack_from('<H',image)[0]
                if tag == 35:
                    length = struct.unpack_from('<I',image,2)[0]
                    img = Image.open(io.BytesIO(image[6:6+length])).convert('RGBA')
                    alpha = zlib.decompress(image[6+length:])
                    assert len(alpha) == img.width*img.height
                    img.putalpha(Image.frombytes('L',img.size,alpha))
                    save(item,img,'GFx')
                elif tag == 21:
                    save(item,Image.open(io.BytesIO(image[2:])),'GFx')
                else:
                    item['error'] = 'Unsupported GFx bitmap'
                rows.append(item)
            i += n
            if tag == 0:
                break


def main():
    out.mkdir(parents=True,exist_ok=True)
    originals = {p.name for p in (root/'work/font_poc').rglob('*.XXX')}
    if len(originals) != 4:
        raise ValueError('Missing original package mapping')
    paths = sorted(cooked.glob('*.XXX'))+list(cooked.glob('*.UPK'))
    for num,path in enumerate(paths,1):
        source = root/'work/ps3_extract'/path.name if path.name in originals else path
        pkg = UE3Package690(str(source))
        for index,e in enumerate(pkg.exports,1):
            cls = pkg.ref_name(e['cls_ref'])
            classes[cls] += 1
            if cls not in ('Texture2D','LightMapTexture2D','ShadowMapTexture2D','TextureFlipBook','TerrainWeightMapTexture','GFxMovieInfo'):
                continue
            row = dict(package=path.name, export_index=index, object=pkg.full_path(e), kind=cls)
            data = pkg.virt[e['serial_offset']:e['serial_offset']+e['serial_size']]
            try:
                end,props = walk_props_v690(data,pkg.names,'>',4)
                if end == len(data) and row['object'].startswith('Default__'):
                    continue
                if cls == 'GFxMovieInfo':
                    gfx(row,data,props)
                    continue
                texture(row,pkg,data,end,props)
            except Exception as exc:
                row['error'] = repr(exc)
            rows.append(row)
        if num%50 == 0:
            print(num,len(rows),len(seen),Counter(x['error'] for x in rows if 'error' in x).most_common(3),flush=True)
    for path in game.rglob('*.PNG'):
        row = dict(package=path.relative_to(game).as_posix(),object=path.name)
        save(row,Image.open(path),'System')
        rows.append(row)
    for path in game.rglob('*.TRP'):
        raw = path.read_bytes()
        count,step = struct.unpack_from('>II',raw,16)
        for i in range(count):
            name,off,n = struct.unpack_from('>32sQQ',raw,64+i*step)
            name = name.rstrip(b'\0').decode()
            if name.upper().endswith('.PNG'):
                row = dict(package=path.name,object=name,offset=off)
                save(row,Image.open(io.BytesIO(raw[off:off+n])),'Trophies')
                rows.append(row)
    result = dict(packages=len(paths),classes=classes,tags=tags,items=rows)
    (out/'main_manifest.json').write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
    print('done',len(rows),len(seen),sum('error' in r for r in rows))


if __name__ == '__main__':
    main()

