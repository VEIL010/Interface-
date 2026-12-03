#!/usr/bin/env python3
"""Minimal, idempotent installation; never overwrite other Interface code."""
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
main = root / "webui/app/main.py"
bridge = root / "webui/app/ckks_bridge.py"
router = root / "webui/app/ckks_routes.py"
page = root / "webui/app/templates/ckks/page.html"
if not all(p.is_file() for p in (main, bridge, router, page)):
    sys.exit("ERROR: missing files. Extract ZIP into Interface- repository root first.")
text = main.read_text(encoding="utf-8")
marker = "# CyperCare CKKS web demo router (local only)"
if marker in text:
    print("Already installed: CKKS router is present in webui/app/main.py")
    sys.exit(0)
if 'app = FastAPI(' not in text:
    sys.exit("ERROR: Cannot locate FastAPI app. main.py untouched; install manually.")
backup = main.with_suffix(".py.before_ckks")
if not backup.exists():
    backup.write_text(text, encoding="utf-8")
main.write_text(text.rstrip() + "\n\n" + marker + "\nfrom .ckks_routes import router as ckks_router\napp.include_router(ckks_router)\n", encoding="utf-8")
print("Installed CKKS web demo at /ckks. Original main.py backup:", backup)
print("Note: .py.before_ckks is a local backup; do not commit it.")
