"""Export loose and archived Alice 1 textures from the original DLC tree."""
import hashlib, io, json, re, struct, zipfile
from pathlib import Path
from PIL import Image

root = Path(__file__).resolve().parents[1]
source = root/'work/alice1_dlc_orig'
out = root/'work/image_stage'
items = []
extensions = {'.png','.tga','.jpg','.jpeg','.pcx','.bmp','.ftx','.dds','.gif','.tif','.tiff'}


def export(package, name, raw, index):
    row = dict(package=package, object=name, export_index=index)
    items.append(row)
    try:
        if name.lower().endswith('.ftx'):
            w,h,alpha = struct.unpack_from('<III',raw)
            assert len(raw)==12+4*w*h and alpha in (0,1)
            img = Image.frombytes('RGBA',(w,h),raw[12:])
            row['alpha_flag'] = alpha
        else:
            img = Image.open(io.BytesIO(raw)).convert('RGBA')
        group = re.sub('[^A-Za-z0-9_.-]', '_',Path(package).stem)
        slug = re.sub('[^A-Za-z0-9_.-]', '_',name)[-80:]
        rel = f'DLC/{group}/{len(items):05}__{slug}.png'
        dest = out/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        img.save(dest,compress_level=2)
        row.update(out_png=rel,decoded_w=img.width,decoded_h=img.height,
                   sha256=hashlib.sha256(dest.read_bytes()).hexdigest())
    except Exception as exc:
        row['error'] = repr(exc)


def archive(package, stream):
    with zipfile.ZipFile(stream) as z:
        for i, entry in enumerate(z.infolist(),1):
            name = entry.filename
            ext = Path(name).suffix.lower()
            if ext in extensions:
                export(package,name,z.read(entry),i)
            elif ext in ('.zip','.pk3'):
                archive(package+'!'+name,io.BytesIO(z.read(entry)))


if __name__ == '__main__':
    for p in sorted(source.rglob('*')):
        ext = p.suffix.lower()
        if ext in extensions:
            export('Loose',p.relative_to(source).as_posix(),p.read_bytes(),1)
        elif ext == '.pk3':
            archive(p.relative_to(source).as_posix(),p)
    (out/'DLC/manifest.json').write_text(json.dumps(dict(items=items),indent=2),encoding='utf8')
    print(len(items),[r for r in items if 'error' in r][:4])

