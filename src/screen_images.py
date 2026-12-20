"""Flag possible lettering with a DB text detector. Counts are review hints."""
import csv, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort
import rapidocr_onnxruntime as rapid

cv2.setNumThreads(1)
opts = ort.SessionOptions()
opts.intra_op_num_threads = 1
opts.inter_op_num_threads = 1
model = next(Path(rapid.__file__).parent.rglob('*det_infer.onnx'))
sess = ort.InferenceSession(str(model), opts, providers=['CPUExecutionProvider'])
input_name = sess.get_inputs()[0].name
mean = np.float32([.485,.456,.406])
std = np.float32([.229,.224,.225])


def detect(p):
    try:
        img = cv2.imread(str(p),cv2.IMREAD_COLOR)
        h,w = img.shape[:2]
        limit = 416 if 'Manual' in p.parts or 'TEXTUREGROUP_UI' in p.parts else 224
        ratio = min(limit/max(h,w), 2.0)
        size = tuple(max(32,round(d*ratio/32)*32) for d in (w,h))
        x = cv2.resize(img,size,interpolation=cv2.INTER_LINEAR)
        x = ((x.astype(np.float32)/255-mean)/std).transpose(2,0,1)[None]
        score = sess.run(None,{input_name:x})[0][0,0]
        n, _, stats, _ = cv2.connectedComponentsWithStats((score>.30).astype('uint8'))
        return sum(int(area>=8 and width>=3) for _,_,width,height,area in stats[1:]),''
    except Exception as exc:
        return '',str(exc)


if __name__ == '__main__':
    src,dst = map(Path,sys.argv[1:3])
    done = set()
    if dst.exists():
        with dst.open(encoding='utf-8-sig') as f:
            done.update(r['relative_path'] for r in csv.DictReader(f) if not r['exception'])
    with dst.open('a',encoding='utf-8-sig',newline='') as f, ThreadPoolExecutor(6) as pool:
        writer = csv.writer(f)
        if not f.tell():
            writer.writerow(['relative_path','suspected_regions','exception'])
        while True:
            final = '--watch' not in sys.argv or (src.parent/'main_manifest.json').exists()
            files = [p for p in sorted(src.rglob('*.png')) if p.relative_to(src).as_posix() not in done]
            for p,(count,err) in zip(files,pool.map(detect,files)):
                name = p.relative_to(src).as_posix()
                writer.writerow([name,count,err])
                if not err:
                    done.add(name)
            f.flush()
            if final:
                break
            time.sleep(3)
    print('screened',len(done))

