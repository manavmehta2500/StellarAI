"""StellarAI MCP Server (stdio). Tools for the AI to interact with Stellar.
Now also drives Roblox Studio via the local bridge queue — multiple clients (Studio+Blender) can connect simultaneously.
Roblox plugin auto-connects on Studio open (polls /health then /studio/poll).
"""
import inspect
import base64
import io
import urllib.request, urllib.parse, json as _json, os, time

from mcp.server.fastmcp import FastMCP

from engine import Engine
from assistant import find_notes
vision_mod = inspect.getmodule(Engine)

mcp = FastMCP("stellar-mcp")
engine = Engine()

# Bridge helper — enqueues commands for Studio, waits for result if requested
def _bridge_url():
    port=int(os.getenv('STELLAR_BRIDGE_PORT','8765') or 8765)
    return f'http://127.0.0.1:{port}'

def _bridge_token():
    try:
        import pathlib
        p=pathlib.Path(__file__).parent/'settings.json'
        cfg=_json.loads(p.read_text(encoding='utf-8')) if p.exists() else {}
        return os.getenv('ROBLOX_MCP_TOKEN', cfg.get('bridge_token',''))
    except Exception: return ''

def _enqueue_studio(command: str, args: dict, wait: bool=False, timeout: float=8.0):
    """Enqueue a command for Studio; optionally wait for execution result."""
    token=_bridge_token()
    url=_bridge_url()+'/studio/enqueue'
    payload=_json.dumps({'command':command,'args':args}).encode('utf-8')
    req=urllib.request.Request(url, data=payload, headers={'Content-Type':'application/json', 'X-Bridge-Token':token})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            resp=_json.loads(r.read().decode('utf-8'))
            cid=resp.get('id')
    except Exception as e:
        return f'Bridge enqueue failed: {e} — is Stellar running? Port { _bridge_url() }'
    if not wait or not cid:
        return f'Queued {command} id={cid or "?"} args={args}. Studio will execute on next poll.'
    # wait for Studio result
    result_url=_bridge_url()+f'/studio/result/{cid}'
    deadline=time.time()+timeout
    while time.time()<deadline:
        try:
            req2=urllib.request.Request(result_url, headers={'X-Bridge-Token':token})
            with urllib.request.urlopen(req2, timeout=3) as r2:
                j=_json.loads(r2.read().decode('utf-8'))
                if j.get('result') is not None:
                    return f'Studio executed {command}: {j["result"]}'
        except Exception:
            pass
        time.sleep(0.5)
    return f'Queued {command} id={cid} — waiting for Studio result timed out, still pending. Check /studio/pending.'

@mcp.tool()
def list_stellar_projects() -> str:
    """List available .memory.md projects and their paths"""
    base = engine.base
    projects = [str(p) for p in base.glob("*.memory.md")]
    if not projects:
        return "No projects found."
    return "\n".join(projects)

@mcp.tool()
def get_project_notes(project_file: str) -> str:
    """Read the text of a given .memory.md project"""
    import pathlib
    from core.text import read_text_file
    full = pathlib.Path(project_file)
    text = read_text_file(full)
    return text[:5000] if len(text) > 5000 else text

@mcp.tool()
def ask_stellar(question: str, context: str = "") -> str:
    """Send a question (and optional context) to the local Stellar model"""
    return engine.ask(question, context)

@mcp.tool()
def caption_image(image_base64: str, context: str = "", question: str = "") -> str:
    """Generate alt text for a base64-encoded image (PNG/JPG/WEBP/GIF)"""
    return vision_mod.caption_base64(image_base64, context=context, question=question, engine=engine)

@mcp.tool()
def inspect_image(image_base64: str, question: str) -> str:
    """Answer a question based on a base64-encoded image"""
    return vision_mod.answer_base64(image_base64, question, engine=engine)

@mcp.tool()
def stellar_status() -> str:
    """Get Stellar's training status, params, and device. Call at the start of a session."""
    st = vision_mod.get_status(engine)
    return (
        f"Model trained: {st['trained']}"
        f" | Steps: {st['steps']}"
        f" | Params: {st['params']}"
        f" | Device: {st['device']}"
        f" | Knowledge: {st['knowledge_bytes']}"
        f" | Bridge: {st.get('bridge', 'n/a')}"
    )

@mcp.tool()
def search_reference(question: str, top_k: int = 3, max_chars: int = 1500) -> str:
    """Find the closest matching reference texts in memory (local text notes)."""
    if not question.strip():
        return "No question provided."
    ctx = find_notes(question, top_k=top_k, max_chars=max_chars)
    if not ctx:
        return "No matching notes found."
    return ctx

@mcp.tool()
def ask_roblox_ai(question: str, context: str = "") -> str:
    """Answer a Roblox development question using your grounded Stellar Lua/API knowledge base (server authoritative)."""
    return engine.ask(question, context)

# === Roblox Studio Control via bridge queue (auto-connect, multi-client) ===
@mcp.tool()
def roblox_create_part(part_type: str = "Part", name: str = "StellarPart", color: str = "Bright blue", position: str = "0,5,0", size: str = "4,1,2") -> str:
    """Create a Part/Model in Roblox Studio. Studio must be open (auto-connects). Colors like 'Bright red', 'Medium stone grey', or RGB '255,0,0'. Supports multiple Studio+Blender."""
    return _enqueue_studio('create_part', {'partType':part_type,'name':name,'color':color,'position':position,'size':size}, wait=True)

@mcp.tool()
def roblox_create_model(model_name: str, parts_desc: str) -> str:
    """Create a model in Studio from a description (e.g. 'house with 2 windows, red roof'). Auto-generates proper scale and colors."""
    return _enqueue_studio('create_model', {'modelName':model_name,'description':parts_desc}, wait=True)

@mcp.tool()
def roblox_set_color(instance_path: str, color: str) -> str:
    """Set BrickColor/Color3 of an instance in Studio (e.g. Workspace.Part)."""
    return _enqueue_studio('set_color', {'path':instance_path,'color':color}, wait=True)

@mcp.tool()
def roblox_list_workspace(max_items: int = 50) -> str:
    """List children in Workspace via Studio bridge (see everything)."""
    return _enqueue_studio('list_workspace', {'max':max_items}, wait=True)

@mcp.tool()
def roblox_enqueue_command(command: str, args_json: str = "{}") -> str:
    """Enqueue any raw Studio command (create_part, set_property, get_children, delete, etc.). Studio auto-executes on poll."""
    try: args=_json.loads(args_json) if args_json.strip() else {}
    except Exception: args={'raw':args_json}
    return _enqueue_studio(command, args, wait=False)

@mcp.tool()
def roblox_exec_lua(lua_code: str) -> str:
    """Execute arbitrary Lua in Studio (via bridge). Use for advanced model/color/material operations."""
    return _enqueue_studio('exec_lua', {'code':lua_code}, wait=True)

def main():
    # The MCP server runs with stdio; MCP clients (Claude, Windsurf, etc.) handle concurrency.
    # This server is stateless and supports multiple simultaneous Studio+Blender bridges via the HTTP bridge.
    mcp.run()

if __name__ == "__main__":
    main()
