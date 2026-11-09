#!/usr/bin/env python3
"""
Community training daemon — uses all spare RAM/CPU, saves to GitHub so everyone gets smarter.

- Runs until /home/user/STOP_TRAINING is created (user says "stop")
- Each chunk resumes from best.pt, validates, and only keeps checkpoint if score improves
- If you have push access to origin, it pushes; otherwise it keeps local commit for you to PR
- Training yourself is never useless: it directly improves your local best.pt and metrics,
  and contributes to global model when pushed

Usage:
  python tools/community_train.py --profile cerix --indefinite   # until STOP
  python tools/community_train.py --all --indefinite              # rotates Celeron/Basite/Cerix, biggest gets most time
  MAX_HOURS=0 python tools/community_train.py --profile cerix     # same as --indefinite
"""
import argparse, os, sys, time, json, subprocess, shutil, platform, pathlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STOP = Path(os.environ.get("STOP", "/home/user/STOP_TRAINING"))
LOG = Path(os.environ.get("LOG", str(ROOT / "cerix_long.log")))

def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except: pass

def has_roblox() -> bool:
    # Windows: tasklist, Linux: pgrep
    try:
        if platform.system() == "Windows":
            out = subprocess.check_output("tasklist", text=True, errors="ignore", timeout=5)
            return "Roblox" in out or "RobloxPlayer" in out
        else:
            out = subprocess.check_output(["pgrep", "-i", "roblox"], text=True, errors="ignore", timeout=5)
            return bool(out.strip())
    except: return False

def spare_resources():
    # returns dict with cpu_count, free_gb, load
    cpu = os.cpu_count() or 2
    # memory
    free_gb = 2.0
    try:
        if platform.system() == "Windows":
            import ctypes
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_=[("dwLength",ctypes.c_ulong),("dwMemoryLoad",ctypes.c_ulong),("ullTotalPhys",ctypes.c_ulonglong),("ullAvailPhys",ctypes.c_ulonglong),("ullTotalPageFile",ctypes.c_ulonglong),("ullAvailPageFile",ctypes.c_ulonglong),("ullTotalVirtual",ctypes.c_ulonglong),("ullAvailVirtual",ctypes.c_ulonglong),("ullAvailExtendedVirtual",ctypes.c_ulonglong)]
            stat=MEMORYSTATUSEX(); stat.dwLength=ctypes.sizeof(MEMORYSTATUSEX); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
            free_gb = stat.ullAvailPhys / (1024**3)
        else:
            with open("/proc/meminfo") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        free_gb = int(line.split()[1]) / 1024 / 1024
                        break
    except: pass
    # cpu load (simple)
    load = 0.5
    try:
        if hasattr(os, "getloadavg"):
            load = os.getloadavg()[0] / cpu
        else:
            # Windows fallback: use psutil if available
            import psutil
            load = psutil.cpu_percent(interval=0.5)/100
    except: pass
    return {"cpu": cpu, "free_gb": free_gb, "load": load}

def choose_batch(free_gb, profile):
    # Cerix 10.9M 144px needs ~3GB for batch 8 accum 2
    # If low RAM, reduce batch but keep effective via accumulate
    if profile == "cerix":
        if free_gb > 6: return (16, 1)
        if free_gb > 3.5: return (8, 2)
        if free_gb > 2: return (4, 4)
        return (4, 2)
    if profile == "basite":
        if free_gb > 4: return (12, 1)
        return (8, 2)
    # celeron
    return (8, 2)

def run_chunk(profile, steps, python):
    res = spare_resources()
    if has_roblox():
        log(f"Roblox running — pausing 120s (free {res['free_gb']:.1f}GB, cpu {res['cpu']} cores)")
        time.sleep(120)
        return 0
    batch, accum = choose_batch(res["free_gb"], profile)
    log(f"spare check: {res['cpu']} cores, {res['free_gb']:.1f}GB free, load {res['load']:.2f} → {profile} batch {batch} accum {accum} for {steps} steps")
    env = os.environ.copy()
    env["OMP_NUM_THREADS"] = str(res["cpu"])
    env["MKL_NUM_THREADS"] = str(res["cpu"])
    env["OPENBLAS_NUM_THREADS"] = str(res["cpu"])
    cmd = [python, "-u", "train_vision_v2.py", "--profile", profile, "--resume", "--steps", str(steps),
           "--batch-size", str(batch), "--accumulate", str(accum), "--val-every", "250", "--val-batches", "15", "--log-every", "20"]
    # Low priority on Windows
    try:
        if platform.system() == "Windows":
            # start below normal
            import psutil
            p = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
            try:
                psutil.Process(p.pid).nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
            except: pass
            p.wait()
            return p.returncode
        else:
            # nice -n 10 on linux
            p = subprocess.Popen(["nice", "-n", "10"] + cmd, cwd=str(ROOT), env=env)
            p.wait()
            return p.returncode
    except:
        # fallback without nice
        return subprocess.call(cmd, cwd=str(ROOT), env=env)

def git_commit(profile):
    try:
        subprocess.check_output(["git", "add", "-A", f"vision_models/{profile}", "version.json", "VERSION"], cwd=ROOT, stderr=subprocess.DEVNULL)
        # check diff
        diff = subprocess.call(["git", "diff", "--cached", "--quiet"], cwd=ROOT)
        if diff == 0:
            log(f"{profile}: nothing new to commit")
            return
        subprocess.check_call(["git", "-c", "user.name=Arena Agent", "-c", "user.email=agent@arena.ai", "commit", "-q", "-m", f"Vision training: {profile} checkpoint and logs"], cwd=ROOT)
        log(f"{profile}: committed locally")
        # push if possible
        branch = subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT, text=True).strip()
        try:
            subprocess.check_call(["git", "push", "-q", "origin", branch], cwd=ROOT, timeout=60)
            log(f"pushed to GitHub ({branch}) — everyone gets smarter")
        except subprocess.CalledProcessError:
            log(f"push deferred (no access or offline) — local improvement still saved, will retry next chunk")
    except Exception as e:
        log(f"commit failed: {e}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="cerix", choices=["celeron","basite","cerix"])
    ap.add_argument("--all", action="store_true", help="rotate all three, Cerix gets most")
    ap.add_argument("--steps", type=int, default=1000)
    ap.add_argument("--max-hours", type=float, default=None, help="0 = indefinite until STOP")
    ap.add_argument("--indefinite", action="store_true", help="run forever until STOP file")
    args = ap.parse_args()

    python = os.environ.get("PY") or (sys.executable)
    if not Path(python).exists():
        python = sys.executable
    # allow MAX_HOURS env as alternative
    max_hours = args.max_hours
    if max_hours is None:
        max_hours = float(os.environ.get("MAX_HOURS", "8"))
    if args.indefinite:
        max_hours = 0
    start = time.time()
    def elapsed_h(): return (time.time()-start)/3600

    indefinite_str = "INDEFINITE until STOP file" if max_hours==0 else f"max {max_hours}h"
    log(f"community_train start: {indefinite_str}, profile={args.profile if not args.all else 'all (celeron/basite/cerix)'}, STOP={STOP}")

    round_n=0
    while not STOP.exists():
        if max_hours!=0 and elapsed_h() >= max_hours:
            log("wall-clock cap reached")
            break
        round_n+=1
        if args.all:
            # scale like train_queue.sh: Cerix always biggest share
            scale = 1.0 + 0.35*(round_n-1)
            for prof, base in [("celeron",500),("basite",800),("cerix",1200)]:
                if STOP.exists(): break
                if max_hours!=0 and elapsed_h() >= max_hours: break
                steps = int(base*scale)
                # limit to --steps if user set small
                if args.steps != 1000:
                    steps = args.steps
                log(f"=== round {round_n}: {prof} +{steps} steps ===")
                rc = run_chunk(prof, steps, python)
                log(f"{prof} exit {rc}")
                if rc!=0: break
                git_commit(prof)
            continue
        else:
            log(f"== {args.profile} chunk {round_n} (+{args.steps} steps) ==")
            rc = run_chunk(args.profile, args.steps, python)
            log(f"{args.profile} chunk {round_n} exit {rc}")
            if rc!=0:
                break
            git_commit(args.profile)

    log(f"community_train done after {round_n} round(s) — stopped via {STOP} or cap")

if __name__ == "__main__":
    main()
