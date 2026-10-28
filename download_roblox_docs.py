"""Optional: download official Roblox Creator Hub Markdown for local search.

This downloads documentation, not an AI model. It does not send user prompts.
Only official documentation paths listed by Roblox's indexes are followed.
"""
from __future__ import annotations
import argparse, concurrent.futures, json, re, time
from pathlib import Path
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parent
BASE='https://create.roblox.com'
INDEX_PATHS=['/docs/llms.txt','/docs/reference/engine/llms.txt','/docs/cloud/llms.txt']
LINK_RE=re.compile(r'\]\((/docs/[^)\s]+\.md)(?:#[^)]*)?\)')

def get(url, timeout=40):
    req=Request(url,headers={'User-Agent':'RobloxScratchAI-DocsIndexer/1.0 (local documentation cache)'})
    with urlopen(req,timeout=timeout) as response:
        return response.read()

def main():
    ap=argparse.ArgumentParser(description='Download official Creator Hub Markdown indexes for offline retrieval.')
    ap.add_argument('--limit',type=int,default=0,help='Maximum pages for a trial run; 0 means all selected relevant pages.')
    ap.add_argument('--all',action='store_true',help='Download every page listed in the three indexes (large). Default downloads Roblox Studio/Luau-relevant docs only.')
    ap.add_argument('--workers',type=int,default=3,help='Concurrent downloads (keep modest).')
    args=ap.parse_args()
    urls=set()
    for path in INDEX_PATHS:
        url=BASE+path
        try:
            text=get(url).decode('utf-8',errors='replace')
            urls.update(BASE+match for match in LINK_RE.findall(text))
            print(f'Indexed {path}')
        except Exception as exc:
            print(f'Could not read index {path}: {exc}')
    urls=sorted(urls)
    if not args.all:
        guide_terms=('/scripting','/luau','/projects/client-server','/projects/server-authority','/projects/data-model','/security/','/cloud-services/data-stores','/workspace/','/physics','/animation','/characters','/input','/ui','/players','/performance-optimization','/reference/engine/classes/')
        class_terms=('script','module','remote','datastore','players','player','runservice','workspace','replicatedstorage','serverstorage','serverscriptservice','httpservice','collectionservice','pathfinding','tweenservice','humanoid','basepart','part','tool','animator','userinputservice','contextactionservice','textbutton','proximityprompt','raycast','task')
        urls=[u for u in urls if any(term in u.lower() for term in guide_terms) and (('/reference/engine/classes/' not in u.lower()) or any('/'+name+'.md' in u.lower() for name in class_terms))]
    if args.limit>0: urls=urls[:args.limit]
    outdir=ROOT/'data'/'official_docs'
    outdir.mkdir(parents=True,exist_ok=True)
    print(f'Downloading {len(urls):,} official Markdown pages to {outdir}. This may take a while.')
    manifest=[]
    def one(url):
        path=url.removeprefix(BASE).split('#',1)[0]
        target=outdir/path.lstrip('/')
        target.parent.mkdir(parents=True,exist_ok=True)
        if target.exists() and target.stat().st_size>80:
            return (url,str(target.relative_to(ROOT)), 'cached')
        last=None
        for attempt in range(3):
            try:
                body=get(url)
                target.write_bytes(body)
                return (url,str(target.relative_to(ROOT)),'downloaded')
            except Exception as exc:
                last=exc; time.sleep(0.5*(attempt+1))
        return (url,'','ERROR: '+str(last))
    done=0
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,min(args.workers,6))) as pool:
        for result in pool.map(one,urls):
            manifest.append({'url':result[0],'file':result[1],'status':result[2]})
            done+=1
            if done%100==0 or done==len(urls): print(f'{done}/{len(urls)}')
    (outdir/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    errors=sum(1 for row in manifest if row['status'].startswith('ERROR'))
    # Create a compact full-text index so the MCP tool can search thousands of
    # pages without loading the whole documentation set into memory each time.
    try:
        import sqlite3
        db=outdir/'search_index.sqlite3'
        if db.exists(): db.unlink()
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE VIRTUAL TABLE docsearch USING fts5(title, path UNINDEXED, body, tokenize='unicode61')")
            for row in manifest:
                if not row['file'] or row['status'].startswith('ERROR'): continue
                file=ROOT/row['file']
                try: body=file.read_text(encoding='utf-8',errors='replace')
                except OSError: continue
                title=next((line.lstrip('# ').strip() for line in body.splitlines() if line.startswith('#')),file.stem)
                conn.execute('INSERT INTO docsearch(title,path,body) VALUES(?,?,?)',(title,row['url'],body))
            conn.commit()
        print(f'Built local SQLite full-text index: {db}')
    except Exception as exc:
        print(f'Could not build SQLite FTS5 index: {exc}. The curated notes still work.')
    print(f'Finished. Pages: {len(manifest)}; errors: {errors}. Search with the MCP tool search_local_roblox_notes.')

if __name__=='__main__': main()
