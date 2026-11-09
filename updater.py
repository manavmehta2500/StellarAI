"""
Stellar auto-updater — GitHub is the source of truth.

On app open, checks https://raw.githubusercontent.com/manavmehta2500/StellarAI/main/VERSION
against local VERSION. If remote is newer, UI shows "Update" else "Up to date (vX.Y.Z)".
Update itself is incremental: if .git exists, `git pull --ff-only`; otherwise downloads release zip delta.

Also handles community-training checkpoint sync: best checkpoints are pushed to GitHub via commits,
and updater can pull latest best.pt for all profiles so everyone's app gets smarter over time.
"""
from __future__ import annotations
import json, os, sys, subprocess, urllib.request, urllib.error
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parent
VERSION_FILE = ROOT / "VERSION"
GITHUB_USER = "manavmehta2500"
GITHUB_REPO = "StellarAI"
REMOTE_VERSION_URL = f"https://raw.githubusercontent.com/{GITHUB_USER}/{GITHUB_REPO}/main/VERSION"
REMOTE_VERSION_JSON = f"https://raw.githubusercontent.com/{GITHUB_USER}/{GITHUB_REPO}/main/version.json"
GITHUB_API_LATEST = f"https://api.github.com/repos/{GITHUB_USER}/{GITHUB_REPO}/releases/latest"
GITHUB_API_TAGS = f"https://api.github.com/repos/{GITHUB_USER}/{GITHUB_REPO}/tags"

CACHE_PATH = ROOT / ".update_cache.json"
CACHE_TTL = 3600  # 1 hour

def read_local_version() -> str:
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip().split()[0]
    except Exception:
        return "5.5.0"

def _fetch(url: str, timeout=8) -> str | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "StellarUpdater/1.0", "Accept": "application/vnd.github+json"})
        # optional token to avoid rate limit if available
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", errors="ignore")
    except Exception:
        return None

def parse_version(v: str) -> tuple:
    # "5.5.0" -> (5,5,0), handles "5.5.0-2" etc
    parts=[]
    for p in v.strip().lstrip("v").split("."):
        num=""
        for c in p:
            if c.isdigit():
                num+=c
            else:
                break
        try:
            parts.append(int(num) if num else 0)
        except:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:4])

def check_remote_version(force: bool = False) -> dict:
    """
    Returns dict: {local, remote, remote_url, up_to_date: bool, update_available: bool, checked_at, error?}
    Uses cache to avoid hammering GitHub on every open.
    """
    local = read_local_version()
    cached = None
    if CACHE_PATH.exists() and not force:
        try:
            cached = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            if time.time() - cached.get("checked_at", 0) < CACHE_TTL:
                # re-evaluate against current local
                remote = cached.get("remote", local)
                cmp = parse_version(remote) > parse_version(local)
                cached["local"] = local
                cached["up_to_date"] = not cmp
                cached["update_available"] = cmp
                return cached
        except Exception:
            pass

    # try version.json first (richer), fallback to VERSION
    remote = None
    source = REMOTE_VERSION_JSON
    data = _fetch(source)
    if data:
        try:
            j = json.loads(data)
            remote = str(j.get("version") or j.get("tag") or "").strip()
            if not remote:
                remote = None
        except:
            remote = None
    if not remote:
        source = REMOTE_VERSION_URL
        data = _fetch(source)
        if data:
            remote = data.strip().split()[0].strip()
    if not remote:
        # fallback: try GitHub API tags
        data = _fetch(GITHUB_API_TAGS)
        if data:
            try:
                tags = json.loads(data)
                if tags and isinstance(tags, list) and tags[0].get("name"):
                    remote = tags[0]["name"].lstrip("v")
            except:
                pass
    if not remote:
        # no remote info, assume up to date
        result = {"local": local, "remote": local, "remote_url": f"https://github.com/{GITHUB_USER}/{GITHUB_REPO}", "up_to_date": True, "update_available": False, "checked_at": time.time(), "error": "could not reach GitHub"}
        return result

    up_to_date = parse_version(remote) <= parse_version(local)
    result = {
        "local": local,
        "remote": remote,
        "remote_url": f"https://github.com/{GITHUB_USER}/{GITHUB_REPO}/releases",
        "up_to_date": up_to_date,
        "update_available": not up_to_date,
        "checked_at": time.time(),
        "source": source,
    }
    try:
        CACHE_PATH.write_text(json.dumps(result), encoding="utf-8")
    except Exception:
        pass
    return result

def do_update() -> dict:
    """
    Performs incremental update. Returns {ok, message, details}
    If git is available and .git exists, does git pull.
    Otherwise, fetches release zip for remote version and overlays changed files (keeps user data).
    """
    status = check_remote_version(force=True)
    if status.get("up_to_date"):
        return {"ok": True, "message": f"Already up to date (v{status['local']})", "status": status}

    # Prefer git pull if we are a git checkout
    git_dir = ROOT / ".git"
    git_bin = "git"
    if git_dir.exists():
        try:
            # stash local checkpoint changes? we want to keep them but also get upstream
            # Use pull --ff-only to avoid merge commits, but we have local training commits not on origin main
            # For arena branch, we pull origin main? Actually we update from main branch
            # Use fetch + merge strategy: fetch origin, then merge origin/main
            # Simpler: git pull --ff-only origin main if on main, else git fetch
            branch = subprocess.check_output([git_bin, "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT, text=True).strip()
            # fetch
            subprocess.run([git_bin, "fetch", "origin"], cwd=ROOT, check=True, capture_output=True, timeout=60)
            # try to fast-forward current branch from origin/main or origin/branch
            # First try origin/branch if exists
            remotes = subprocess.check_output([git_bin, "branch", "-r"], cwd=ROOT, text=True)
            target = None
            if f"origin/{branch}" in remotes:
                target = f"origin/{branch}"
            elif "origin/main" in remotes:
                target = "origin/main"
            if target:
                # merge --ff-only if possible, else rebase
                res = subprocess.run([git_bin, "merge", "--ff-only", target], cwd=ROOT, capture_output=True, text=True, timeout=60)
                if res.returncode == 0:
                    # update VERSION cache
                    try:
                        CACHE_PATH.unlink(missing_ok=True)
                    except:
                        pass
                    return {"ok": True, "message": f"Updated via git to {target}", "status": check_remote_version(force=True), "details": res.stdout}
                # if ff fails, try pull with --autostash --rebase
                res2 = subprocess.run([git_bin, "pull", "--rebase", "--autostash", "origin", branch if target==f"origin/{branch}" else "main"], cwd=ROOT, capture_output=True, text=True, timeout=90)
                if res2.returncode == 0:
                    try:
                        CACHE_PATH.unlink(missing_ok=True)
                    except:
                        pass
                    return {"ok": True, "message": f"Updated via git rebase to {target}", "status": check_remote_version(force=True), "details": res2.stdout}
                return {"ok": False, "message": "Git update needs manual merge", "details": res.stdout + "\n" + res.stderr + "\n" + res2.stdout + res2.stderr, "status": status}
            return {"ok": False, "message": "No remote branch to update from", "status": status}
        except subprocess.CalledProcessError as e:
            return {"ok": False, "message": f"Git update failed: {e}", "details": getattr(e, 'stdout', '') or str(e), "status": status}
        except Exception as e:
            return {"ok": False, "message": f"Update error: {e}", "status": status}
    else:
        # Portable install (no git): download release zip
        # This path is for Windows built releases; we fetch the latest release zip
        try:
            api_data = _fetch(GITHUB_API_LATEST)
            if not api_data:
                return {"ok": False, "message": "Could not fetch release info from GitHub", "status": status}
            rel = json.loads(api_data)
            assets = rel.get("assets", [])
            zip_url = None
            for a in assets:
                if a.get("name", "").endswith(".zip"):
                    zip_url = a.get("browser_download_url")
                    break
            if not zip_url:
                zip_url = rel.get("zipball_url")
            if not zip_url:
                return {"ok": False, "message": "No downloadable asset found", "status": status}
            # Download to temp and extract overlay (keep user data)
            import tempfile, zipfile
            tmp = Path(tempfile.gettempdir()) / f"stellar_update_{status['remote']}.zip"
            # download
            req = urllib.request.Request(zip_url, headers={"User-Agent": "StellarUpdater/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r, open(tmp, 'wb') as f:
                f.write(r.read())
            # Keep user data: settings.json, vision_models/best.pt if newer? Actually best.pt should be updated
            # We'll extract but preserve settings.json and .memory.md files
            preserve = []
            for keep in [ROOT / "settings.json", ROOT / ".update_cache.json"]:
                if keep.exists():
                    preserve.append((keep, keep.read_bytes()))
            with zipfile.ZipFile(tmp, 'r') as z:
                # find root prefix
                names = z.namelist()
                prefix = names[0].split('/')[0] if names and '/' in names[0] else ""
                for member in z.infolist():
                    # skip directories
                    if member.is_dir():
                        continue
                    # strip prefix
                    rel_path = member.filename
                    if prefix and rel_path.startswith(prefix + "/"):
                        rel_path = rel_path[len(prefix)+1:]
                    if not rel_path:
                        continue
                    # skip preserving user files from archive? keep existing
                    dest = ROOT / rel_path
                    # don't overwrite user memories and settings blindly? but we saved them
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(member) as src, open(dest, 'wb') as dst:
                        dst.write(src.read())
            # restore preserved
            for path, data in preserve:
                path.write_bytes(data)
            try:
                CACHE_PATH.unlink(missing_ok=True)
            except:
                pass
            return {"ok": True, "message": f"Updated to v{status['remote']} via release zip", "status": check_remote_version(force=True)}
        except Exception as e:
            return {"ok": False, "message": f"Download update failed: {e}", "status": status}

def sync_checkpoints_from_github() -> dict:
    """
    For community training: pull latest best.pt checkpoints from origin so local app benefits.
    Called periodically or on update check.
    """
    git_dir = ROOT / ".git"
    if not git_dir.exists():
        return {"ok": False, "message": "Not a git install, cannot sync checkpoints"}
    try:
        subprocess.run(["git", "fetch", "origin"], cwd=ROOT, check=True, capture_output=True, timeout=30)
        # Try to merge vision_models from origin/main
        # We don't want to overwrite local work in progress, but we want to get better checkpoints
        # Use git checkout origin/main -- vision_models/*/best.pt (if score better)
        # Simpler: git merge --ff-only origin/main if clean
        # Instead, just report that update check will bring them
        return {"ok": True, "message": "Fetched origin, use Update to get latest checkpoints"}
    except Exception as e:
        return {"ok": False, "message": str(e)}

if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--check", action="store_true")
    p.add_argument("--update", action="store_true")
    p.add_argument("--version", action="store_true")
    args = p.parse_args()
    if args.check:
        print(json.dumps(check_remote_version(force=True), indent=2))
    elif args.update:
        print(json.dumps(do_update(), indent=2))
    elif args.version:
        print(read_local_version())
    else:
        print(json.dumps(check_remote_version(), indent=2))
