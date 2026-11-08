"""Stellar MCP server.

Stellar is a local, privacy-first assistant for coding, design, and understanding. This
server exposes the assistant over MCP stdio using only the bundled from-scratch text
checkpoint, the offline documentation index, and the three independent scratch-trained
vision profiles (Celeron 5.5, Basite 5.5, Cerix 5.5).

No cloud inference, hosted API, or pretrained weight is used anywhere in this file.
Images passed to the vision tools are decoded, resized, and captioned in this process
and are never uploaded.
"""
from pathlib import Path
import base64, io, sys
from PIL import Image
try:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError as exc:  # mcp 2.x renamed the class and changed the API
    raise SystemExit(
        'Stellar needs the 1.x MCP SDK (pip install "mcp>=1.9,<2"). The installed 2.x release '
        'renamed FastMCP to MCPServer and this server has not been ported yet.'
    ) from exc
from assistant import LocalAssistant
from knowledge import find_notes, search_live_creator_docs, template
from bridge import start_bridge
from vision_inference import caption_image_data, vision_status

PRODUCT = 'Stellar'
VERSION = '5.5.0'
PROFILES = ('celeron', 'basite', 'cerix')

# The display name is what MCP clients show for this server.
mcp = FastMCP(PRODUCT)
engine = LocalAssistant()


def _normalise_profile(profile: str) -> str:
    name = str(profile or '').strip().lower()
    for suffix in ('5.5', '5_5'):
        name = name.replace(suffix, '')
    name = name.strip().replace(' ', '')
    if name == 'celer':
        name = 'celeron'
    return name if name in PROFILES else 'cerix'


def _image_argument(image_base64: str = '', image_path: str = ''):
    """Accept raw base64, a data URL, or an explicit local path. Returns (base64, error)."""
    if image_path:
        path = Path(image_path).expanduser()
        if not path.is_file():
            return None, 'Image path does not exist or is not a file.'
        if path.stat().st_size > 50_000_000:
            return None, 'Local image exceeds the 50 MB source limit.'
        try:
            with Image.open(path) as im:
                im = im.convert('RGB')
                im.thumbnail((1100, 1100))
                buf = io.BytesIO()
                im.save(buf, format='JPEG', quality=85, optimize=True)
                image_base64 = base64.b64encode(buf.getvalue()).decode('ascii')
        except Exception as exc:
            return None, f'Could not decode local image: {exc}'
    if not image_base64:
        return None, 'Pass image_base64 (base64 or data URL) or an explicit local image_path.'
    if ',' in image_base64[:64]:
        image_base64 = image_base64.split(',', 1)[1]
    if len(image_base64) > 2_500_000:
        return None, 'Image is too large for this local MCP tool; resize to about 1100 pixels on its longest side.'
    return image_base64, None


def _caption(profile: str, image_base64: str, image_path: str):
    """Shared captioning path for the general and Roblox-named vision tools."""
    image_base64, error = _image_argument(image_base64, image_path)
    if error:
        return None, error
    profile = _normalise_profile(profile)
    status = vision_status()
    if not status.get(profile):
        ready = ', '.join(k for k, v in status.items() if v) or 'none'
        return None, (f'No vision weights are installed for {profile}. '
                      f'Available vision profiles: {ready}. Run train_vision.cmd after the dataset subset is prepared.')
    result = caption_image_data(profile, image_base64)
    if not result:
        return None, 'The local vision model could not produce a caption.'
    return result, None


def _format_caption(profile: str, result: dict) -> str:
    caption = result.get('caption') or 'No reliable sentence caption.'
    tags = ', '.join(t['label'] for t in result.get('visual_tags', []))
    tag_note = f' Weak visual-tag guesses: {tags}.' if tags else ''
    return (f'{profile.title()} 5.5 scratch-trained caption (experimental): {caption}.{tag_note}\n'
            'Trained on a small set of everyday photos, so scenes, text, and interface details '
            'may be misread. Treat this as a rough guess, not a description you can rely on.')


# ---------------------------------------------------------------------------
# General assistant tools (the main product surface)
# ---------------------------------------------------------------------------

@mcp.tool()
def ask_stellar(question: str, project_context: str = '') -> str:
    """Ask the local Stellar assistant. Answers come from the bundled from-scratch text model plus the offline documentation index; no cloud API or pretrained model is used."""
    return engine.ask(question, project_context)


@mcp.tool()
def caption_image(image_base64: str = '', profile: str = 'cerix', image_path: str = '') -> str:
    """Caption a local image with the selected scratch-trained vision profile (Celeron, Basite, or Cerix 5.5). Pass base64/data URL or an explicit local image_path. The image never leaves this machine. Experimental."""
    result, error = _caption(profile, image_base64, image_path)
    if error:
        return error
    return _format_caption(_normalise_profile(profile), result)


@mcp.tool()
def inspect_image(image_base64: str = '', question: str = 'Describe what is visible in this image.', profile: str = 'cerix', image_path: str = '') -> str:
    """Caption a local image, then answer a question about it using the local text model. Images stay on this machine. Experimental: the captioner is a small scratch-trained model and the text model is small too."""
    result, error = _caption(profile, image_base64, image_path)
    if error:
        return error
    profile = _normalise_profile(profile)
    caption = result.get('caption') or 'No reliable sentence caption.'
    tags = ', '.join(t['label'] for t in result.get('visual_tags', []))
    context = f'Experimental local caption from {profile} 5.5: {caption}. Weak visual tags: {tags}'
    answer = engine.ask(question, context, max_new_tokens=320)
    return (f'Local {profile.title()} 5.5 visual caption (experimental): {caption}.'
            f"{' Weak visual tags: ' + tags + '.' if tags else ''}\n"
            'The caption comes from a small model trained on everyday photos, so visible details may be wrong.\n\n'
            f'{answer}')


@mcp.tool()
def stellar_status() -> str:
    """Report the local text checkpoint and the three independent vision profiles, with no network calls."""
    vision = ', '.join(f'{k}={"ready" if v else "not trained"}' for k, v in vision_status().items())
    if engine.model is None:
        return (f'{PRODUCT} {VERSION}: no model.pt checkpoint loaded. Retrieval remains available; '
                f'train_model.cmd creates the text checkpoint from random weights. Vision checkpoints: {vision}.')
    return (f"{PRODUCT} {VERSION}: local text model loaded from model.pt. "
            f"Steps trained: {engine.metadata.get('trained_steps', 'unknown'):,}; "
            f"corpus bytes: {engine.metadata.get('corpus_tokens', 0):,}. "
            f"Separate vision checkpoints: {vision}. No external model or API is used.")


@mcp.tool()
def search_reference(query: str) -> str:
    """Search the bundled offline documentation index (312 Roblox Creator Hub pages plus hand-written guides). No network access."""
    return find_notes(query)


@mcp.tool()
def search_live_docs(query: str) -> str:
    """Search the public Roblox Creator Hub documentation index. Only this query string is sent to Roblox; no prompt, code, memory, or image is sent."""
    return search_live_creator_docs(query)


@mcp.tool()
def get_code_template(kind: str) -> str:
    """Get a local starter template: server-remote, leaderstats, or module."""
    return template(kind)


# ---------------------------------------------------------------------------
# Roblox Studio integration (optional; kept for existing clients)
# ---------------------------------------------------------------------------

@mcp.tool()
def ask_roblox_ai(question: str, project_context: str = '') -> str:
    """Ask the locally trained Stellar model a Roblox/Luau question. Same local engine as ask_stellar; no pretrained weights or cloud API."""
    return engine.ask(question, project_context)


@mcp.tool()
def inspect_roblox_screenshot(image_base64: str = '', question: str = 'Describe this Roblox screenshot and point out visible gameplay/UI details.', profile: str = 'cerix', image_path: str = '') -> str:
    """Caption a Roblox Studio screenshot with the selected local scratch-trained vision profile, then answer. Pass base64/data URL or an explicit local image_path; the image stays on this machine. Experimental; Roblox-specific accuracy is not guaranteed."""
    result, error = _caption(profile, image_base64, image_path)
    if error:
        return error
    profile = _normalise_profile(profile)
    caption = result.get('caption') or 'No reliable sentence caption.'
    tags = ', '.join(t['label'] for t in result.get('visual_tags', []))
    context = f'Experimental local scratch-trained image caption from {profile}: {caption}. Weak visual tags: {tags}'
    answer = engine.ask(question, context, max_new_tokens=320)
    return (f'Local {profile.title()} 5.5 visual caption (experimental): {caption}.'
            f"{' Visual-tag guesses: ' + tags + '.' if tags else ''}\n\n"
            'Roblox-scene warning: training data is everyday photography, not Roblox gameplay; '
            f'scene details, UI state, and mechanics can be wrong.\n\n{answer}')


@mcp.tool()
def caption_roblox_screenshot(image_base64: str = '', profile: str = 'cerix', image_path: str = '') -> str:
    """Return only the local scratch-trained visual caption for a screenshot. Pass base64/data URL or an explicit local image_path; local paths are resized to 1100 px. No image leaves this machine."""
    result, error = _caption(profile, image_base64, image_path)
    if error:
        return error
    return _format_caption(_normalise_profile(profile), result)


@mcp.tool()
def explain_roblox_error(error: str, script_type: str = 'unknown', code: str = '') -> str:
    """Use the local model and offline docs to explain a Roblox Studio error."""
    return engine.ask(f'Diagnose this Roblox Studio error. Explain cause, fix, placement, and verification. Script type: {script_type}. Error: {error}', code)


@mcp.tool()
def review_luau_script(code: str, script_type: str = 'unknown', goal: str = '') -> str:
    """Review Luau for correctness, server/client boundaries, and security."""
    return engine.ask(f'Review this Roblox Luau code. Identify the most important bugs and security risks first, then give a corrected complete version if possible. Script type: {script_type}. Goal: {goal}', code)


@mcp.tool()
def plan_roblox_system(game_feature: str, requirements: str = '') -> str:
    """Plan a Roblox system, Explorer hierarchy, networking, and testing checklist."""
    return engine.ask(f'Design a Roblox implementation plan for: {game_feature}. Include Explorer hierarchy, script types/placements, client/server responsibilities, security checks, implementation stages, and tests. Requirements: {requirements}')


@mcp.tool()
def search_roblox_docs(query: str) -> str:
    """Search the bundled 300+ official Roblox docs pages and the offline guide."""
    return find_notes(query)


@mcp.tool()
def search_live_roblox_docs(query: str) -> str:
    """Search the public Roblox Creator Hub documentation index. Only the search query is sent to Roblox; no AI prompt, code, or image is sent."""
    return search_live_creator_docs(query)


@mcp.tool()
def get_luau_template(kind: str) -> str:
    """Get a local starter template: server-remote, leaderstats, or module."""
    return template(kind)


@mcp.tool()
def local_model_status() -> str:
    """Report text-model metadata and each independent local vision checkpoint."""
    vision = ', '.join(f'{k}={"ready" if v else "not trained"}' for k, v in vision_status().items())
    if engine.model is None:
        return (f'{PRODUCT}: no model.pt checkpoint loaded. Retrieval remains available; '
                f'train_model.cmd creates it from random weights. Vision checkpoints: {vision}.')
    return (f"{PRODUCT}: original text model loaded from local model.pt. "
            f"Steps trained: {engine.metadata.get('trained_steps', 'unknown'):,}; "
            f"corpus bytes: {engine.metadata.get('corpus_tokens', 0):,}. "
            f'Separate vision checkpoints: {vision}. No external model/API is used.')


if __name__ == '__main__':
    start_bridge(engine)
    mcp.run(transport='stdio')
