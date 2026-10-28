"""Build local word/bigram lists for output-quality checks; these are not model weights."""
from pathlib import Path
from collections import Counter
import json,re
ROOT=Path(__file__).resolve().parent
words=set(); bigrams=Counter(); trigrams=Counter()
def ingest(text):
    tokens=[w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9_]{1,}",text)]
    words.update(tokens)
    bigrams.update(zip(tokens,tokens[1:]))
    trigrams.update(zip(tokens,tokens[1:],tokens[2:]))
for path in (ROOT/'data').rglob('*.md'):
    try:text=path.read_text(encoding='utf-8',errors='replace')
    except OSError:continue
    ingest(text)
for line in (ROOT/'data'/'roblox_examples.jsonl').read_text(encoding='utf-8').splitlines():
    if line.strip():
        row=json.loads(line); ingest(row.get('user','')+' '+row.get('assistant',''))
(ROOT/'data'/'known_words.txt').write_text('\n'.join(sorted(words)),encoding='utf-8')
# Retain pairs that appear repeatedly in actual local documentation/examples.
common=[f'{a}\t{b}' for (a,b),count in bigrams.items() if count>=2]
(ROOT/'data'/'known_bigrams.txt').write_text('\n'.join(common),encoding='utf-8')
common_tri=[f'{a}\t{b}\t{c}' for (a,b,c),count in trigrams.items() if count>=2]
(ROOT/'data'/'known_trigrams.txt').write_text('\n'.join(common_tri),encoding='utf-8')
print(f'Wrote {len(words):,} words, {len(common):,} repeated pairs, and {len(common_tri):,} repeated triples.')
