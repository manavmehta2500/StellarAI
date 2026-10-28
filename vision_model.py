"""Scratch-initialized small image-captioning model for the Stellar vision profiles.
No pretrained vision or language weights are loaded. Architecture: CNN + spatial attention + GRU.
"""
from __future__ import annotations
import re
from collections import Counter
from typing import Iterable
import torch
from torch import nn
import torch.nn.functional as F

PAD, BOS, EOS, UNK = 0, 1, 2, 3
VISUAL_CLASSES = ('person','hand','table','bottle','box','can','package','food','label','screen','text','computer','phone','cup','bag','shirt','floor','wall','desk','book','keyboard','laptop','glass','device','product','dog','cat','car','chair','bed','room','kitchen','water','card','container','button','paper','plant','flower','sign','receipt','remote','television','monitor','shoe','clothing','medicine','drawer','refrigerator','fish','meat','chicken','bread','fruit','window','shelf','coffee','soap','drink','toy','counter','cupboard')
TOKEN_RE = re.compile(r"[a-z0-9]+(?:['’-][a-z0-9]+)*|[^\w\s]", re.IGNORECASE)

TIERS = {
    "celeron": {"channels": (16, 24, 32, 48), "embed": 64, "hidden": 96, "max_epochs": 6, "lr": 0.0015},
    "basite":  {"channels": (32, 48, 64, 96), "embed": 128, "hidden": 192, "max_epochs": 12, "lr": 0.0012},
    "cerix":   {"channels": (48, 64, 96, 128), "embed": 192, "hidden": 256, "max_epochs": 40, "lr": 0.0009},
}


def tokenize(text: str) -> list[str]:
    return [x.lower() for x in TOKEN_RE.findall(text)][:38]


def build_vocab(captions: Iterable[str], min_freq: int = 2, max_size: int = 7000) -> dict[str, int]:
    counts = Counter(tok for text in captions for tok in tokenize(text))
    words = [w for w, c in counts.most_common(max_size - 4) if c >= min_freq]
    return {"<pad>": PAD, "<bos>": BOS, "<eos>": EOS, "<unk>": UNK, **{w: i + 4 for i, w in enumerate(words)}}


def encode_caption(text: str, vocab: dict[str, int], max_len: int = 40) -> list[int]:
    ids = [BOS] + [vocab.get(t, UNK) for t in tokenize(text)[:max_len - 2]] + [EOS]
    return ids


class ConvBlock(nn.Module):
    def __init__(self, cin: int, cout: int):
        super().__init__()
        self.block = nn.Sequential(
            nn.Conv2d(cin, cout, 3, stride=2, padding=1, bias=False),
            nn.GroupNorm(min(8, cout), cout), nn.GELU(),
            nn.Conv2d(cout, cout, 3, padding=1, bias=False),
            nn.GroupNorm(min(8, cout), cout), nn.GELU(),
        )
    def forward(self, x): return self.block(x)


class ScratchVisionCaptioner(nn.Module):
    def __init__(self, vocab_size: int, channels=(24, 32, 48, 64), embed=96, hidden=144, dropout=0.15):
        super().__init__()
        blocks=[]; cin=3
        for cout in channels:
            blocks.append(ConvBlock(cin, cout)); cin=cout
        self.encoder = nn.Sequential(*blocks)
        self.image_proj = nn.Linear(cin, hidden)
        self.key_proj = nn.Linear(cin, hidden, bias=False)
        self.query_proj = nn.Linear(hidden, hidden, bias=False)
        self.attn_score = nn.Linear(hidden, 1, bias=False)
        self.embedding = nn.Embedding(vocab_size, embed, padding_idx=PAD)
        self.dropout = nn.Dropout(dropout)
        self.cell = nn.GRUCell(embed + cin, hidden)
        self.out = nn.Linear(hidden + cin, vocab_size)
        self.visual_classifier = nn.Linear(cin, len(VISUAL_CLASSES))
        self.hidden_dim=hidden
        self.apply(self._init)
        with torch.no_grad(): self.embedding.weight[PAD].zero_()
    @staticmethod
    def _init(m):
        if isinstance(m, (nn.Conv2d, nn.Linear, nn.Embedding)):
            nn.init.xavier_uniform_(m.weight) if m.weight.ndim >= 2 else nn.init.normal_(m.weight, std=0.02)
            if getattr(m, "bias", None) is not None: nn.init.zeros_(m.bias)
    def encode_image(self, images):
        fmap=self.encoder(images)
        feats=fmap.flatten(2).transpose(1,2)  # B, spatial, channels
        init=torch.tanh(self.image_proj(feats.mean(dim=1)))
        keys=self.key_proj(feats)
        return feats, keys, init
    def step(self, token, hidden, feats, keys):
        scores=self.attn_score(torch.tanh(keys+self.query_proj(hidden).unsqueeze(1))).squeeze(-1)
        weights=torch.softmax(scores,dim=1)
        context=torch.bmm(weights.unsqueeze(1),feats).squeeze(1)
        emb=self.dropout(self.embedding(token))
        hidden=self.cell(torch.cat([emb,context],dim=-1),hidden)
        logits=self.out(torch.cat([hidden,context],dim=-1))
        return logits,hidden
    def forward(self, images, captions):
        feats,keys,hidden=self.encode_image(images)
        outputs=[]
        for t in range(captions.size(1)-1):
            logits,hidden=self.step(captions[:,t],hidden,feats,keys)
            outputs.append(logits)
        class_logits=self.visual_classifier(feats.mean(dim=1))
        return torch.stack(outputs,dim=1),class_logits
    @torch.inference_mode()
    def predict_visual_labels(self,image,max_labels=4):
        self.eval();feats,_,_=self.encode_image(image)
        scores=torch.sigmoid(self.visual_classifier(feats.mean(dim=1)))[0]
        values,indices=torch.topk(scores,min(max_labels,len(VISUAL_CLASSES)))
        return [{'label':VISUAL_CLASSES[int(i)],'score':float(v)} for v,i in zip(values,indices) if float(v)>=0.12]
    @torch.inference_mode()
    def generate(self, image, vocab, max_tokens=32):
        inv={i:w for w,i in vocab.items()}
        self.eval(); feats,keys,hidden=self.encode_image(image)
        token=torch.tensor([BOS],device=image.device)
        out=[];unknown_count=0;generated_count=0
        for _ in range(max_tokens):
            logits,hidden=self.step(token,hidden,feats,keys)
            logits[:,PAD]=-1e9; logits[:,BOS]=-1e9
            token=logits.argmax(-1)
            idx=int(token.item())
            if idx==EOS: break
            generated_count+=1
            if idx==UNK:unknown_count+=1;continue
            out.append(inv.get(idx,""))
        # Restore spacing and remove dangling function words left after unknown tokens.
        while out and out[-1].lower() in {'of','with','and','a','an','the','in','on','to','at','for','by'}:out.pop()
        text=" ".join(out)
        text=re.sub(r"\s+([.,!?;:%])",r"\1",text)
        text=re.sub(r"\s+(['’])",r"\1",text)
        if unknown_count>=2 and unknown_count/max(1,generated_count)>0.20:return ''
        if re.search(r"\b(?:a|an|the)\s+(?:and|with|on|in|of|to)\b",text.lower()):return ''
        return text.strip().capitalize()


def make_model(profile: str, vocab_size: int):
    cfg=TIERS[profile]
    return ScratchVisionCaptioner(vocab_size,channels=cfg["channels"],embed=cfg["embed"],hidden=cfg["hidden"])
