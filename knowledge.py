"""Offline lexical retrieval over the bundled general and Roblox reference notes.

Ranking prefers chunks that cover the most distinct query terms, then the weighted
term frequency. Nothing here touches the network; the optional live search below is a
separate function that sends only the typed query string.
"""
from pathlib import Path
from functools import lru_cache
import math, re, sqlite3
from collections import Counter
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError
ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
STOP={'the','and','for','how','what','does','make','can','with','from','your','this','that','are','is','do','i','a','to','in','my','it','use','using','roblox'}

# The downloaded official-document index only contains Roblox Creator Hub pages. Offering it for
# a web or general question is worse than offering nothing: "how do I centre a div in CSS?" was
# answered with a Roblox page that merely compares Roblox UI to CSS. These sets decide when that
# corpus is relevant.
ROBLOX_TERMS={'roblox','luau','studio','remoteevent','remotefunction','datastore','modulescript',
              'humanoid','screengui','rbx','brickcolor','cframe','udim2','terrain','place',
              'marketplaceservice','teleport','proximityprompt','tool','workspace','instance',
              'billboardgui','surfacegui','robloxstudio','guiservice','tween','raycast',
              'collectionService','badge','robux','avatar','animation'}
GENERAL_TERMS={'css','html','javascript','typescript','react','vue','svelte','div','flexbox',
               'flex','grid','dom','npm','node','webpack','vite','python','django','flask',
               'sql','postgres','rust','java','go','swift','kotlin','php','ruby','swiftui',
               'accessibility','wcag','aria','contrast','typography','kerning','colour',
               'color','dark','light','palette','spacing','layout','responsive','design',
               'testing','pytest','unittest','git','commit','branch','merge','rebase','docker',
               'api','rest','graphql','http','json','regex','recursion','algorithm','database',
               'security','password','hashing','encryption','performance','memory','leak',
               'profil','debugging','debugger','breakpoint','logging','documentation','readme'}

def _domain(terms):
    """Return 'roblox', 'general' or '' for a query's terms."""
    lowered={t.lower() for t in terms}
    if lowered & ROBLOX_TERMS:
        return 'roblox'
    if lowered & GENERAL_TERMS:
        return 'general'
    return ''

@lru_cache(maxsize=1)
def _base_chunks():
    result=[]
    for file in sorted(DATA.glob('*.md')):
        text=file.read_text(encoding='utf-8')
        for chunk in re.split(r'(?=^## )',text,flags=re.M):
            chunk=chunk.strip()
            if chunk and not chunk.startswith('# '): result.append((file.name,chunk))
    return result

def _official_search(terms):
    db=DATA/'official_docs'/'search_index.sqlite3'
    if not db.exists() or not terms: return []
    match=' OR '.join('"'+t.replace('"','')+'"' for t in terms)
    try:
        with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True,timeout=3) as conn:
            rows=conn.execute("SELECT path,title,snippet(docsearch,2,'[',']',' … ',18) FROM docsearch WHERE docsearch MATCH ? ORDER BY bm25(docsearch) LIMIT 4",(match,)).fetchall()
        return [(str(path),f"{title}\n{snippet}") for path,title,snippet in rows]
    except sqlite3.Error:
        return []

def find_notes(query:str)->str:
    terms=[x for x in re.findall(r'[A-Za-z0-9_]+',query.lower()) if len(x)>2 and x not in STOP]
    if not terms: return 'Enter a topic to search the bundled offline notes.'
    docs=[]
    for filename,content in _base_chunks():
        tokens=re.findall(r'[a-z0-9_]+',content.lower())
        docs.append((filename,content,tokens,Counter(tokens)))
    ranked=[]; n=max(1,len(docs))
    document_frequency={term:sum(1 for _,_,_,f in docs if f.get(term,0)>0) for term in terms}
    for filename,content,tokens,freq in docs:
        score=0.0; matched=0
        for term in terms:
            df=document_frequency[term]
            tf=freq.get(term,0)
            if tf:
                matched+=1
                idf=math.log(1+(n-df+0.5)/(df+0.5))
                score += idf*(tf*2.2)/(tf+1.2*(0.25+0.75*len(tokens)/240))
        if score>0: ranked.append((matched,score,filename,content))
    # Covering more of the user's distinct terms matters more than raw term frequency,
    # so a generic note cannot outrank a section that actually addresses the question.
    ranked.sort(key=lambda item:(item[0],item[1]),reverse=True)
    domain=_domain(terms)
    output=[f"[{filename}]\n{content[:2800]}" for _,_,filename,content in ranked[:2]]
    # Only reach for the Roblox Creator Hub corpus when the question is actually about Roblox,
    # or when nothing local matched and it is at least plausible.
    if domain=='roblox' or (domain=='' and not output):
        output.extend(f"[Official Creator Hub: {path}]\n{text}" for path,text in _official_search(terms)[:4])
    if not output:
        hint=('RemoteEvent, DataStore, ModuleScript, Luau typing, or replication for Roblox.'
              if domain=='roblox' else
              'debugging, testing, git, accessibility, typography, contrast, layout, or CSS for general work.')
        return f'No exact match in the bundled offline notes. Try more specific terms, for example {hint}'
    return '\n\n'.join(output)

def search_live_creator_docs(query:str)->str:
    """Optional live search against Roblox's public Creator Hub docs search endpoint only."""
    query=query.strip()
    if not query:return 'Enter a Roblox/Luau topic to search.'
    url='https://create.roblox.com/docs/api/search?'+urlencode({'q':query})
    req=Request(url,headers={'User-Agent':'Stellar-Local-Assistant/5.5 (Creator Hub documentation search)','Accept':'application/json'})
    try:
        with urlopen(req,timeout=18) as response: payload=json.loads(response.read().decode('utf-8'))
    except (URLError,HTTPError,TimeoutError) as exc:
        return f'Could not reach Roblox Creator Hub search: {exc}. Offline docs remain available.'
    except Exception as exc:
        return f'Creator Hub search returned an unreadable response: {exc}'
    if payload.get('error'):return f"Search request error: {payload['error']}"
    results=payload.get('results',[])
    if not results:return 'Roblox Creator Hub search returned no matches.'
    out=[]
    for row in results[:8]:
        title=row.get('title','Untitled')
        summary=row.get('summary',row.get('description',''))
        path=row.get('url','')
        full=path if path.startswith('http') else 'https://create.roblox.com'+path
        out.append(f"## {title}\n{summary}\n{full}")
    return '\n\n'.join(out)

def search_web(query:str)->str:
    """Optional query-only general web search using Bing's public HTML results."""
    query=query.strip()
    if not query:return 'Enter a search query.'
    url='https://www.bing.com/search?'+urlencode({'q':query})
    req=Request(url,headers={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36','Accept':'text/html'})
    try:
        with urlopen(req,timeout=14) as response: page=response.read(2_000_000).decode('utf-8','replace')
    except Exception as exc:
        return f'Web search failed: {exc}. The bundled offline documentation is still available.'
    from html.parser import HTMLParser
    from urllib.parse import urlparse,parse_qs
    import base64
    class Parser(HTMLParser):
        def __init__(self):super().__init__();self.rows=[];self.cur=None;self.title=False;self.snippet=False
        def handle_starttag(self,tag,attrs):
            a=dict(attrs); classes=a.get('class','').split()
            if tag=='li' and 'b_algo' in classes:self.cur={'title':'','url':'','snippet':''}
            elif self.cur and tag=='h2':self.title=True
            elif self.cur and tag=='a' and self.title:self.cur['url']=a.get('href','')
            elif self.cur and tag=='p' and ('b_lineclamp2' in classes or 'b_caption' in classes):self.snippet=True
        def handle_endtag(self,tag):
            if tag=='h2':self.title=False
            if tag=='p' and self.snippet:self.snippet=False
            if tag=='li' and self.cur:
                if self.cur['title'].strip():self.rows.append(self.cur)
                self.cur=None
        def handle_data(self,data):
            if self.cur and self.title:self.cur['title']+=data
            elif self.cur and self.snippet:self.cur['snippet']+=data
    parser=Parser()
    try:parser.feed(page)
    except Exception:pass
    out=[]
    for row in parser.rows:
        title=' '.join(row['title'].split());link=row['url'].strip();snippet=' '.join(row['snippet'].split())
        # Bing wraps result destinations; decode its URL-safe base64 destination when present.
        try:
            code=parse_qs(urlparse(link).query).get('u',[''])[0]
            if code.startswith('a1'):link=base64.urlsafe_b64decode(code[2:]+'='*(-len(code[2:])%4)).decode('utf-8','replace')
        except Exception:pass
        if title and link.startswith('http'):out.append(f"## {title}\n{snippet}\n{link}")
        if len(out)>=6:break
    return '\n\n'.join(out) if out else 'No readable search results were returned. Try the offline docs search instead.'


def template(kind:str)->str:
    items={
      'server-remote':'''-- Server Script (ServerScriptService). Create ReplicatedStorage.RequestAction as a RemoteEvent first.
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local request = ReplicatedStorage:WaitForChild("RequestAction")
local cooldowns = {}
request.OnServerEvent:Connect(function(player, action)
    if typeof(action) ~= "string" or #action > 32 then return end
    local now = os.clock()
    if now - (cooldowns[player] or 0) < 0.5 then return end
    cooldowns[player] = now
    if action == "Example" then
        -- Validate permissions and state here on the server before changing anything.
    end
end)
game:GetService("Players").PlayerRemoving:Connect(function(player) cooldowns[player] = nil end)''',
      'leaderstats':'''-- Server Script (ServerScriptService)
local Players = game:GetService("Players")
Players.PlayerAdded:Connect(function(player)
    local leaderstats = Instance.new("Folder")
    leaderstats.Name = "leaderstats"
    leaderstats.Parent = player
    local score = Instance.new("IntValue")
    score.Name = "Score"
    score.Value = 0
    score.Parent = leaderstats
end)''',
      'module':'''-- ModuleScript (for example, ReplicatedStorage/Shared/Utility)
local Utility = {}
function Utility.clampWholeNumber(value, minimum, maximum)
    assert(typeof(value) == "number", "value must be a number")
    return math.clamp(math.floor(value), minimum, maximum)
end
return Utility'''
    }
    return items.get(kind.strip().lower(),'Unknown template. Choose: server-remote, leaderstats, module.')
