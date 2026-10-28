"""Train three independent randomly initialized vision-caption models.
Run after prepare_vizwiz_subset.py. No pretrained weights or cloud inference.
"""
from __future__ import annotations
import json, os, random, sys, time, subprocess
from pathlib import Path
from collections import Counter
import numpy as np
from PIL import Image, ImageFile
import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader
from vision_model import TIERS, VISUAL_CLASSES, build_vocab, encode_caption, make_model, PAD, tokenize

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'vision_data'/'vizwiz'
OUT=ROOT/'vision_models'
IMAGE_SIZE=128
BATCH_SIZE=16
SEED=20261028
ImageFile.LOAD_TRUNCATED_IMAGES=True

def wait_if_roblox_active():
    """Yield training while Roblox Player or Studio is running on Windows."""
    if os.name!='nt':return
    targets=('robloxplayerbeta.exe','robloxstudio.exe','robloxstudiobeta.exe')
    while True:
        try:
            out=subprocess.run(['tasklist','/FO','CSV','/NH'],capture_output=True,text=True,timeout=5,check=False).stdout.lower()
        except Exception:return
        active=next((x for x in targets if x in out),None)
        if not active:return
        print(f'Roblox process {active} detected; pausing training so gameplay/Studio has CPU time.',flush=True)
        time.sleep(30)

class CaptionData(Dataset):
    def __init__(self, records, vocab, cache):
        self.rows=[];self.images={};self.class_targets={}
        for record in records:
            name=record['file_name']; p=DATA/'images'/name
            if not p.exists(): continue
            if cache and name not in self.images:
                with Image.open(p) as im:
                    im=im.convert('RGB').resize((IMAGE_SIZE,IMAGE_SIZE),Image.Resampling.BILINEAR)
                    self.images[name]=torch.from_numpy(np.array(im,dtype=np.uint8,copy=True)).permute(2,0,1).contiguous()
            words=set(tok for cap in record['captions'] for tok in tokenize(cap))
            target=torch.tensor([float(cls in words) for cls in VISUAL_CLASSES],dtype=torch.float32)
            self.class_targets[name]=target
            for cap in record['captions']:
                ids=encode_caption(cap,vocab)
                if len(ids)>2:self.rows.append((name,ids,target))
        self.vocab=vocab;self.cache=cache
    def __len__(self):return len(self.rows)
    def __getitem__(self,i):
        name,ids,labels=self.rows[i]
        if self.cache:image=self.images[name]
        else:
            with Image.open(DATA/'images'/name) as im:
                im=im.convert('RGB').resize((IMAGE_SIZE,IMAGE_SIZE),Image.Resampling.BILINEAR)
                image=torch.from_numpy(np.array(im,dtype=np.uint8,copy=True)).permute(2,0,1).contiguous()
        return image,torch.tensor(ids,dtype=torch.long),labels

def collate(batch):
    images=torch.stack([x[0] for x in batch]).float().div_(255.0)
    n=max(len(x[1]) for x in batch)
    caps=torch.full((len(batch),n),PAD,dtype=torch.long)
    for i,(_,ids,_) in enumerate(batch):caps[i,:len(ids)]=ids
    labels=torch.stack([x[2] for x in batch])
    return images,caps,labels

def load_records(file):
    return [json.loads(x) for x in file.read_text(encoding='utf-8').splitlines() if x.strip()]

def save_checkpoint(path, checkpoint):
    tmp=path.with_suffix(path.suffix+'.tmp')
    torch.save(checkpoint,tmp)
    os.replace(tmp,path)

def run_profile(profile, train_data, val_data, vocab, epochs_override=None, resume=False):
    cfg=TIERS[profile]
    max_epochs=epochs_override if epochs_override is not None else cfg['max_epochs']
    if max_epochs<=0:
        print(f'{profile}: skipped by zero-epoch continuation schedule.',flush=True)
        return
    model=make_model(profile,len(vocab))
    model_dir=OUT/profile;model_dir.mkdir(parents=True,exist_ok=True)
    base_steps=0;base_epoch=0
    prior_path=model_dir/'best.pt'
    if resume and prior_path.exists():
        prior=torch.load(prior_path,map_location='cpu',weights_only=True)
        incompatible=model.load_state_dict(prior['state_dict'],strict=False)
        if incompatible.unexpected_keys:raise ValueError(f'Checkpoint has unexpected weights: {incompatible.unexpected_keys}')
        progress_path=model_dir/'last.pt'
        progress=torch.load(progress_path,map_location='cpu',weights_only=True) if progress_path.exists() else prior
        base_steps=int(progress.get('steps',prior.get('steps',0)));base_epoch=int(progress.get('epoch',prior.get('epoch',0)))
        print(f"{profile}: continuing its independently scratch-trained best checkpoint; prior run reached epoch {base_epoch}, {base_steps} updates",flush=True)
    device='cuda' if torch.cuda.is_available() else 'cpu'
    model.to(device)
    params=sum(p.numel() for p in model.parameters())
    opt=torch.optim.AdamW(model.parameters(),lr=cfg['lr']*(0.5 if resume else 1.0),weight_decay=0.02)
    sched=torch.optim.lr_scheduler.ReduceLROnPlateau(opt,mode='min',factor=0.5,patience=2,min_lr=0.00003)
    criterion=nn.CrossEntropyLoss(ignore_index=PAD,label_smoothing=0.02)
    all_targets=torch.stack(list(train_data.class_targets.values()))
    positives=all_targets.sum(dim=0)
    pos_weight=((len(all_targets)-positives)/(positives+1.0)).sqrt().clamp_(1.0,6.0).to(device)
    class_criterion=nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    class_weight=0.30
    generator=torch.Generator().manual_seed(SEED+len(profile))
    train_loader=DataLoader(train_data,batch_size=BATCH_SIZE,shuffle=True,collate_fn=collate,num_workers=0,generator=generator)
    val_loader=DataLoader(val_data,batch_size=BATCH_SIZE,shuffle=False,collate_fn=collate,num_workers=0)
    best=float('inf');best_epoch=base_epoch;steps=base_steps;stale=0
    log=model_dir/'training_log.jsonl'
    with log.open('a',encoding='utf-8') as lf:
        for epoch in range(1,max_epochs+1):
            wait_if_roblox_active()
            t0=time.time();model.train();tr_sum=0.;tr_tokens=0;tr_cls_sum=0.;tr_batches=0
            for batch_idx,(imgs,caps,labels) in enumerate(train_loader):
                if batch_idx%25==0:wait_if_roblox_active()
                imgs=imgs.to(device);caps=caps.to(device);labels=labels.to(device)
                opt.zero_grad(set_to_none=True)
                logits,class_logits=model(imgs,caps)
                target=caps[:,1:]
                caption_loss=criterion(logits.reshape(-1,logits.size(-1)),target.reshape(-1))
                class_loss=class_criterion(class_logits,labels)
                loss=caption_loss+class_weight*class_loss
                if not torch.isfinite(loss):continue
                loss.backward();nn.utils.clip_grad_norm_(model.parameters(),1.0)
                opt.step();steps+=1
                count=int((target!=PAD).sum().item());tr_sum+=float(caption_loss.item())*count;tr_tokens+=count
                tr_cls_sum+=float(class_loss.item());tr_batches+=1
            model.eval();va_sum=0.;va_tokens=0;va_cls_sum=0.;va_batches=0
            with torch.inference_mode():
                for imgs,caps,labels in val_loader:
                    imgs=imgs.to(device);caps=caps.to(device);labels=labels.to(device)
                    logits,class_logits=model(imgs,caps);target=caps[:,1:]
                    caption_loss=criterion(logits.reshape(-1,logits.size(-1)),target.reshape(-1))
                    class_loss=class_criterion(class_logits,labels)
                    count=int((target!=PAD).sum().item());va_sum+=float(caption_loss.item())*count;va_tokens+=count
                    va_cls_sum+=float(class_loss.item());va_batches+=1
            train_loss=tr_sum/max(1,tr_tokens);val_loss=va_sum/max(1,va_tokens)
            train_cls=tr_cls_sum/max(1,tr_batches);val_cls=va_cls_sum/max(1,va_batches)
            score=val_loss+class_weight*val_cls
            sched.step(score)
            record={'profile':profile,'epoch':base_epoch+epoch,'phase_epoch':epoch,'max_epochs':max_epochs,'step':steps,'train_loss':round(train_loss,5),'train_class_loss':round(train_cls,5),'val_loss':round(val_loss,5),'val_class_loss':round(val_cls,5),'val_score':round(score,5),'lr':opt.param_groups[0]['lr'],'seconds':round(time.time()-t0,1),'params':params,'train_pairs':len(train_data),'val_pairs':len(val_data),'seed':SEED}
            lf.write(json.dumps(record)+'\n');lf.flush();print(json.dumps(record),flush=True)
            ckpt={'profile':profile,'state_dict':model.state_dict(),'vocab':vocab,'config':cfg,'image_size':IMAGE_SIZE,'max_tokens':32,'visual_classes':list(VISUAL_CLASSES),'steps':steps,'epoch':base_epoch+epoch,'train_loss':train_loss,'val_loss':val_loss,'val_class_loss':val_cls,'val_score':score,'params':params,'dataset':'VizWiz-Captions 1.0 train subset','dataset_license':'CC BY 4.0','dataset_attribution':'VizWiz-Captions Consortium, https://vizwiz.org','seed':SEED}
            save_checkpoint(model_dir/'last.pt',ckpt)
            if score<best-0.0005:
                best=score;best_epoch=base_epoch+epoch;stale=0;save_checkpoint(model_dir/'best.pt',ckpt)
            else:stale+=1
            if stale>=8:
                print(f'{profile}: early stop at epoch {epoch}; best epoch {best_epoch}, val_score={best:.5f}',flush=True);break
    print(f'{profile} COMPLETE: {steps} updates, {params:,} params; best epoch {best_epoch}, val_score {best:.5f}',flush=True)

def main():
    if os.name=='nt':
        try:
            import ctypes
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(),0x00004000) # BELOW_NORMAL_PRIORITY_CLASS
        except Exception:pass
    else:
        try:os.nice(10)
        except Exception:pass
    cpu_count=os.cpu_count() or 1
    threads=1 if cpu_count<=2 else min(4,cpu_count-1)
    torch.set_num_threads(max(1,threads))
    try:torch.set_num_interop_threads(1)
    except RuntimeError:pass
    import argparse
    ap=argparse.ArgumentParser();ap.add_argument('--resume',action='store_true',help='continue each profile from its own best scratch-trained checkpoint')
    ap.add_argument('--continue-epochs',default='celeron=4,basite=8,cerix=24',help='additional epochs per profile during resume')
    args=ap.parse_args()
    extend={}
    for item in args.continue_epochs.split(','):
        if '=' in item:
            k,v=item.split('=',1);extend[k.strip()]=int(v)
    random.seed(SEED);np.random.seed(SEED);torch.manual_seed(SEED)
    train_records=load_records(DATA/'train.jsonl');val_records=load_records(DATA/'val.jsonl')
    captions=[c for x in train_records for c in x['captions']]
    vocab_path=OUT/'vocab.json'
    if args.resume and vocab_path.exists():
        vocab=json.loads(vocab_path.read_text(encoding='utf-8'))
    else:
        vocab=build_vocab(captions,min_freq=2,max_size=7000)
    print(f"{'Continuing' if args.resume else 'Scratch training'} on CPU/GPU={torch.cuda.is_available()} with {len(train_records)} train images, {len(val_records)} val images, {len(vocab)} words",flush=True)
    print(f'Caching {IMAGE_SIZE}x{IMAGE_SIZE} uint8 RGB images; this is raw pixel data, not pretrained embeddings.',flush=True)
    train_data=CaptionData(train_records,vocab,cache=True)
    val_data=CaptionData(val_records,vocab,cache=True)
    OUT.mkdir(exist_ok=True)
    vocab_path.write_text(json.dumps(vocab,ensure_ascii=False,indent=2),encoding='utf-8')
    # Independent initialization/checkpoints; Cerix receives the largest architecture and most total epochs.
    for profile in ('celeron','basite','cerix'):
        torch.manual_seed(SEED+{'celeron':11,'basite':22,'cerix':33}[profile])
        run_profile(profile,train_data,val_data,vocab,epochs_override=extend.get(profile) if args.resume else None,resume=args.resume)
    print('All three independent vision models trained. Checkpoints: vision_models/{celeron,basite,cerix}/best.pt',flush=True)

if __name__=='__main__':main()
