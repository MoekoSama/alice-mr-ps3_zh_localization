"""Verify staged PNGs and write portable manifests before publication."""
import csv, hashlib, json, sys
from pathlib import Path
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from PIL import Image

root = Path(__file__).resolve().parents[1]
stage = root/'work/image_stage'
reports = root/'work/reports'


def check(pair):
    name,r = pair
    path = stage/name
    assert path.resolve().is_relative_to(stage.resolve())
    if hashlib.sha256(path.read_bytes()).hexdigest() != r['sha256']:
        raise ValueError(name)
    with Image.open(path) as img:
        img.load()
        if img.size != (r['decoded_w'],r['decoded_h']):
            raise ValueError(name)


def review_only(records):
    for r in records:
        path = r.get('out_png','')
        if not path or int(r['suspected_regions']):
            continue
        if (path.startswith(('Main/TEXTUREGROUP_UI/', 'Main/Manual/', 'Main/Weapons/',
                             'Main/GFx/', 'Main/System/', 'DLC/Loose/'))
                or r['object'].lower().startswith(('gfx/mainmenu/', 'ui/'))):
            yield r


def manifest():
    main = json.loads((stage/'main_manifest.json').read_text('utf8'))
    dlc = json.loads((stage/'DLC/manifest.json').read_text('utf8'))
    assert main['packages']==1646 and len(dlc['items'])==3593
    scores = {}
    for group, filename in [('Main','main_screen.csv'),('DLC','dlc_fast.csv')]:
        with (reports/filename).open(encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                if not r['exception']:
                    scores[group+'/'+r['relative_path']] = int(r['suspected_regions'])
    unique, ids, errors = {}, set(), []
    rows = main['items']+dlc['items']
    for r in rows:
        key = (r['package'],r.get('export_index'),r['object'],r.get('tag_offset'))
        if key in ids:
            raise ValueError(key)
        ids.add(key)
        if 'error' in r:
            errors.append(r)
            continue
        name = r['out_png']
        if unique.setdefault(name,r)['sha256'] != r['sha256']:
            raise ValueError('Filename collision '+name)
        r['suspected_regions'] = scores[name]
        r['category'] = name.rsplit('/',1)[0]
    actual = {p.relative_to(stage).as_posix() for p in stage.rglob('*.png')}
    assert actual == set(unique),list(actual.symmetric_difference(unique))[:10]
    with ThreadPoolExecutor(6) as pool:
        for _ in pool.map(check,unique.items()):
            pass
    candidates = [r for r in unique.values() if r['suspected_regions']]
    for filename,records in [('results',rows),('fail',errors),('text_candidates',candidates),('manual_review',review_only(unique.values()))]:
        fields = ['out_png','package','export_index','object','tag_offset','format','decoded_w',
                  'decoded_h','lod_group','mip_source','offset','sha256','suspected_regions','error']
        with (stage/(filename+'.csv')).open('w',newline='',encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f,fieldnames=fields,extrasaction='ignore')
            writer.writeheader()
            writer.writerows(records)
    summary = dict(total_extracted_pngs=len(unique),source_instances=len(rows),
                   main_instances=len(main['items']),dlc_instances=len(dlc['items']),
                   main_pngs=sum(k.startswith('Main/') for k in unique),
                   dlc_pngs=sum(k.startswith('DLC/') for k in unique),
                   failed=len(errors),text_candidates=len(candidates),
                   groups=Counter(r['category'] for r in unique.values()))
    print(summary)
    (stage/'images_manifest.json').write_text(json.dumps(dict(**summary,items=rows),ensure_ascii=False),encoding='utf8')
    if errors:
        sys.exit(1)


if __name__ == '__main__':
    manifest()

