"""Compatibility entry point used by run_app.cmd and the Windows build."""
import sys
from pathlib import Path

# On open, check GitHub for updates (non-blocking, like Claude) — shows in UI as Up to date / Update
try:
    import updater
    import threading
    def _bg_check():
        try:
            r = updater.check_remote_version()
            if r.get("update_available"):
                print(f"[Stellar] Update available: v{r['local']} → v{r['remote']} — open the app and click Update in the sidebar.")
            else:
                print(f"[Stellar] Up to date (v{r['local']})")
        except Exception as e:
            print(f"[Stellar] Update check skipped: {e}")
    threading.Thread(target=_bg_check, daemon=True).start()
except Exception:
    pass

from web_ui import run

if __name__ == '__main__':
    run()
