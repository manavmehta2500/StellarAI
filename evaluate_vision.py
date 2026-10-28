"""Qualitative held-out caption and weak-label smoke test for installed profiles."""
from __future__ import annotations
import argparse, json, base64
from pathlib import Path
from vision_inference import caption_image_data, vision_status
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'vision_data'/'vizwiz'

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--count',type=int,default=12);args=ap.parse_args()
    rows=[json.loads(x) for x in (DATA/'val.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()][:args.count]
    report=[]
    for row in rows:
        raw=(DATA/'images'/row['file_name']).read_bytes();encoded=base64.b64encode(raw).decode()
        predicted={}
        for profile,ready in vision_status().items():
            if not ready:continue
            result=caption_image_data(profile,encoded) or {}
            predicted[profile]={'caption':result.get('caption'),'visual_tags':result.get('visual_tags',[])}
        report.append({'file_name':row['file_name'],'references':row['captions'],'predictions':predicted})
        print(json.dumps({'image':row['file_name'],'predictions':predicted,'reference':row['captions'][:2]},ensure_ascii=False),flush=True)
    out=ROOT/'VISION_SMOKE_TEST.json';out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'Wrote {out}')
if __name__=='__main__':main()
