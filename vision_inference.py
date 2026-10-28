"""Local inference for independent scratch-trained vision checkpoints."""
from __future__ import annotations
import base64, io, os, sys, threading
from pathlib import Path
from PIL import Image, ImageFile
import torch
from vision_model import make_model

ROOT=Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parent
VISION_DIR=ROOT/'vision_models'
_CACHE={};_LOCK=threading.Lock();_THREADS_SET=False
ImageFile.LOAD_TRUNCATED_IMAGES=True

def vision_status():
    return {p:(VISION_DIR/p/'best.pt').exists() for p in ('celeron','basite','cerix')}

PROFILES=('celeron','basite','cerix')

def normalise_profile(profile):
    """Map a display name, alias, or unknown value to one of the three real profiles."""
    name=str(profile or '').strip().lower()
    for suffix in ('5.5','5_5'):
        name=name.replace(suffix,'')
    name=name.strip().replace(' ','').replace('-','')
    if name=='celer':name='celeron'
    return name if name in PROFILES else 'basite'

def _load(profile):
    global _THREADS_SET
    profile=normalise_profile(profile)
    with _LOCK:
        if profile in _CACHE:return _CACHE[profile]
        path=VISION_DIR/profile/'best.pt'
        if not path.exists():return None
        if not _THREADS_SET:
            cores=os.cpu_count() or 1
            torch.set_num_threads(1 if cores<=2 else min(2,cores-1))
            _THREADS_SET=True
        ckpt=torch.load(path,map_location='cpu',weights_only=True)
        vocab=ckpt['vocab'];cfg=ckpt['config']
        model=make_model(profile,len(vocab))
        model.load_state_dict(ckpt['state_dict'],strict=False);model.eval()
        _CACHE[profile]=(model,vocab,int(ckpt.get('image_size',96)),ckpt)
        return _CACHE[profile]

def caption_image_data(profile: str, encoded: str):
    profile=normalise_profile(profile)
    loaded=_load(profile)
    if loaded is None:return None
    model,vocab,size,ckpt=loaded
    if ',' in encoded:encoded=encoded.split(',',1)[1]
    raw=base64.b64decode(encoded,validate=False)
    with Image.open(io.BytesIO(raw)) as im:
        im=im.convert('RGB').resize((size,size),Image.Resampling.BILINEAR)
        x=torch.from_numpy(__import__('numpy').array(im,dtype='uint8',copy=True)).permute(2,0,1).unsqueeze(0).float().div_(255.0)
    with torch.inference_mode():
        text=model.generate(x,vocab,max_tokens=32)
        tags=model.predict_visual_labels(x,max_labels=4) if ckpt.get('visual_classes') else []
    if not text and not tags:return None
    return {'caption':text,'visual_tags':tags,'profile':profile,'epoch':int(ckpt.get('epoch',0)),'val_loss':float(ckpt.get('val_loss',0.0)),'steps':int(ckpt.get('steps',0)),'dataset':ckpt.get('dataset','unknown')}
