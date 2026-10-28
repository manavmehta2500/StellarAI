"""A tiny decoder-only byte transformer written for this project; random initialization, no pretrained weights."""
from __future__ import annotations
import torch
from torch import nn

VOCAB_SIZE = 258  # UTF-8 bytes 0..255, EOS 256, reserved PAD 257
EOS = 256

class TinyGPT(nn.Module):
    def __init__(self, width=128, heads=4, layers=4, context=512, dropout=0.05):
        super().__init__()
        self.context = context
        self.token = nn.Embedding(VOCAB_SIZE, width)
        self.pos = nn.Embedding(context, width)
        block = nn.TransformerEncoderLayer(d_model=width, nhead=heads, dim_feedforward=4*width,
            dropout=dropout, batch_first=True, activation="gelu", norm_first=True)
        self.blocks = nn.TransformerEncoder(block, num_layers=layers, enable_nested_tensor=False)
        self.norm = nn.LayerNorm(width)
        self.head = nn.Linear(width, VOCAB_SIZE, bias=False)
        self.head.weight = self.token.weight
        self.apply(self._init)
    @staticmethod
    def _init(m):
        if isinstance(m, (nn.Linear, nn.Embedding)):
            nn.init.normal_(m.weight, mean=0.0, std=0.02)
            if isinstance(m, nn.Linear) and m.bias is not None: nn.init.zeros_(m.bias)
    def forward(self, ids):
        b, t = ids.shape
        if t > self.context: ids = ids[:, -self.context:]; t = ids.shape[1]
        positions = torch.arange(t, device=ids.device).unsqueeze(0)
        x = self.token(ids) + self.pos(positions)
        # Causal mask: each position sees only itself and the past.
        mask = torch.triu(torch.ones(t, t, device=ids.device, dtype=torch.bool), diagonal=1)
        x = self.blocks(x, mask=mask)
        return self.head(self.norm(x))

def encode(text: str): return list(text.encode('utf-8', errors='replace'))
def decode(ids): return bytes([int(x) for x in ids if 0 <= int(x) <= 255]).decode('utf-8', errors='replace')
