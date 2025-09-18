# --- DIE DOCUMENT FINDER (Flask backend) ---
# How to run:
# 1) Set DDF_ROOT to the folder that directly contains all CUSTOMER folders.
#    Windows (PowerShell):  $env:DDF_ROOT="C:\Users\WHF-BH-EX01\Desktop\Design Project"
#    UNC example:           $env:DDF_ROOT="\\SERVER\Share\Design Project"
#    macOS/Linux (bash):    export DDF_ROOT="/path/to/Design Project"
# 2) python backend/app.py
# Frontend: http://localhost:5000/

from __future__ import annotations
import os
import mimetypes
import html
from pathlib import Path
from typing import Dict, List, Optional
from datetime import timedelta

from flask import Flask, jsonify, request, send_from_directory, send_file, abort, Response
from openpyxl import load_workbook

APP_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = APP_ROOT / "frontend"
ROOT_PATH = Path(os.environ.get("DDF_ROOT", r"C:\CHANGE_ME\DieRoot")).expanduser()

app = Flask(__name__, static_folder=None)

# -------------------- DEV CACHING CONTROLS --------------------
# Disable Flask's default static caching in DEBUG so edits reflect instantly.
# (In production, you likely want CDN caching + file hashing instead.)
if app.debug:
    # Ensure no default max-age for send_file
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
else:
    # Reasonable prod default; you can tune or use filename hashing/versioning
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = timedelta(days=7)

@app.after_request
def add_no_cache_headers(resp):
    # In debug, be aggressive: no-store disables both browser & proxy caches.
    if app.debug:
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
        resp.headers["Expires"] = "0"
    return resp

def _send_from_frontend(directory: Path, filename: str):
    """
    Helper that serves frontend files with cache busting in DEBUG.
    Avoids 304s by disabling conditional requests when debugging.
    """
    directory = directory.resolve()
    # Flask's send_from_directory accepts 'conditional' and 'max_age'
    return send_from_directory(
        directory,
        filename,
        conditional=not app.debug,           # if debug -> False (no 304)
        max_age=0 if app.debug else None     # if debug -> 0 seconds
    )

# ---------- Canonical structure & aliases ----------
FORGING_SUBFOLDERS = [
    "CSR",
    "Control Plan",
    "Forgings Method Sheet",
    "PFMEA",
    "Process Flow Chart",
    "Product Log Sheet",
    "Simulation Sheet",
    "TFS",
    "TRS",
    "Drawings",  # parent for DRG children
]
DRG_SUBFOLDERS = [
    "Approved Drg",
    "Blocker Drg",
    "Blocker Layout Drg",
    "Finisher Layout Drg",
    "Finisher Sinking Drg",
    "Forging Drg",
    "Machining Drg",
]

ALIASES: Dict[str, List[str]] = {
    # forging subfolders
    "CSR": ["customer specific requirement", "customer specific requirements", "customer-specific-requirement", "csr"],
    "Control Plan": ["control-plan", "cp"],
    "Forgings Method Sheet": ["forging method sheet", "method sheet", "fms"],
    "PFMEA": ["p-fmea"],
    "Process Flow Chart": ["process flowchart", "process-flow-chart"],
    "Product Log Sheet": ["production log sheet", "prod log sheet"],
    "Simulation Sheet": ["simulation approval sheet", "simulation"],
    "TFS": ["tech feasibility study", "technical feasibility study"],
    "TRS": ["technical review sheet", "trs"],
    "Drawings": ["drg", "drawing", "drawings"],

    # DRG children
    "Approved Drg": ["approved drawing", "approved drawings"],
    "Blocker Drg": ["blocker drawing", "blocker drawings"],
    "Blocker Layout Drg": ["blocker layout drawing", "blocker layout"],
    "Finisher Layout Drg": ["finisher layout drawing", "finisher layout"],
    "Finisher Sinking Drg": ["finisher sinking drawing", "finisher sinking"],
    "Forging Drg": ["forging drawing", "forging drawings"],
    "Machining Drg": ["machining drawing", "machining drawings"],
}

# ---------- Helpers ----------
EXCEL_SUFFIXES = {".xlsx", ".xlsm", ".xltx", ".xltm"}

def _is_excel_file(p: Path) -> bool:
    try:
        return p.suffix.lower() in EXCEL_SUFFIXES and _safe_is_file(p)
    except Exception:
        return False

def _norm(s: str) -> str:
    return s.strip().lower()

def _safe_is_dir(p: Path) -> bool:
    try:
        return p.is_dir()
    except Exception:
        return False

def _safe_is_file(p: Path) -> bool:
    try:
        return p.is_file()
    except Exception:
        return False

def _within_root(p: Path) -> bool:
    try:
        rp, rr = p.resolve(), ROOT_PATH.resolve()
        return rp == rr or rr in rp.parents
    except Exception:
        return False

def _file_uri(p: Path) -> str:
    try:
        return p.resolve().as_uri()
    except Exception:
        return "file:///" + str(p.resolve()).replace("\\", "/")

def _children(path: Path) -> List[Path]:
    if not _safe_is_dir(path):
        return []
    try:
        return sorted([path / e.name for e in os.scandir(path)], key=lambda x: (not x.is_dir(), x.name.lower()))
    except Exception:
        return []

def _find_child_dir_ci(parent: Path, name: str) -> Optional[Path]:
    """Find child directory by case-insensitive exact name."""
    t = _norm(name)
    for c in _children(parent):
        if c.is_dir() and _norm(c.name) == t:
            return c
    return None

def _find_child_dir_alias(parent: Path, canonical: str) -> Optional[Path]:
    """Find child directory by canonical name or aliases (case-insensitive)."""
    names = [canonical] + ALIASES.get(canonical, [])
    targets = {_norm(n) for n in names}
    for c in _children(parent):
        if c.is_dir() and _norm(c.name) in targets:
            return c
    return None

def _count_matches(path: Optional[Path], die_q: str) -> int:
    """Immediate children only; count names containing die_q (case-insensitive)."""
    if not path or not die_q:
        return 0
    cnt = 0
    for ch in _children(path):
        if die_q in ch.name.lower():
            cnt += 1
    return cnt

def _list_matches(path: Optional[Path], die_q: str) -> List[Dict]:
    """Immediate children only; return rows for names containing die_q."""
    if not path or not die_q:
        return []
    rows = []
    for ch in _children(path):
        if die_q in ch.name.lower():
            rows.append({
                "name": ch.name,
                "type": "folder" if ch.is_dir() else "file",
                "size": ch.stat().st_size if _safe_is_file(ch) else None,
                "modified": ch.stat().st_mtime,
                "uri": _file_uri(ch),
                "path": str(ch),
                "parent": ch.parent.name
            })
    return rows

# ---------- API ----------
@app.get("/api/customers")
def api_customers():
    if not _safe_is_dir(ROOT_PATH):
        return jsonify([])
    return jsonify([c.name for c in _children(ROOT_PATH) if c.is_dir()])

@app.get("/api/search")
def api_search():
    customer = request.args.get("customer", "All")
    die_q = (request.args.get("die", "") or "").strip().lower()
    category = request.args.get("category", "Both")  # Forging | Machining | Both

    try:
        page = max(1, int(request.args.get("page", "1")))
    except Exception:
        page = 1
    try:
        page_size = max(1, int(request.args.get("page_size", "25")))
    except Exception:
        page_size = 25

    if not _safe_is_dir(ROOT_PATH):
        return jsonify({"total": 0, "page": page, "page_size": page_size, "items": []})

    # Which customers
    if customer and customer.lower() != "all":
        cdir = ROOT_PATH / customer
        cust_dirs = [cdir] if _safe_is_dir(cdir) else []
    else:
        cust_dirs = [c for c in _children(ROOT_PATH) if c.is_dir()]

    items = []
    for cdir in cust_dirs:
        # iterate die folders
        for die_dir in _children(cdir):
            if not die_dir.is_dir():
                continue
            die_name = die_dir.name
            if die_q and die_q not in die_name.lower():
                continue

            forging_dir = _find_child_dir_ci(die_dir, "Forging")
            machining_dir = _find_child_dir_ci(die_dir, "Machining")

            forging_found = forging_dir is not None
            machining_found = machining_dir is not None

            # Build forging subfolders status with die-specific counts
            subfolders = {}
            if category.lower() in ("forging", "both") and forging_found:
                for sub in FORGING_SUBFOLDERS:
                    subdir = _find_child_dir_alias(forging_dir, sub)
                    entry = {
                        "found": bool(subdir),
                        "count": _count_matches(subdir, die_q) if subdir else 0,
                        "path": str(subdir) if subdir else None,
                        "uri": _file_uri(subdir) if subdir else None
                    }
                    if sub == "Drawings" and subdir:
                        drg = {}
                        for dsub in DRG_SUBFOLDERS:
                            ddir = _find_child_dir_alias(subdir, dsub)
                            drg[dsub] = {
                                "found": bool(ddir),
                                "count": _count_matches(ddir, die_q) if ddir else 0,
                                "path": str(ddir) if ddir else None,
                                "uri": _file_uri(ddir) if ddir else None
                            }
                        entry["children"] = drg
                    subfolders[sub] = entry

            # Machining
            machining_matches = _count_matches(machining_dir, die_q) if machining_found else 0

            items.append({
                "customer": cdir.name,
                "die": die_name,
                "paths": {
                    "die": _file_uri(die_dir),
                    "forging": _file_uri(forging_dir) if forging_found else None,
                    "machining": _file_uri(machining_dir) if machining_found else None,
                },
                "status": {
                    "forging": {"found": forging_found},
                    "machining": {"found": machining_found, "matches": machining_matches},
                },
                "subfolders": subfolders,
                "machining_path": str(machining_dir) if machining_dir else None,
                "machining_uri": _file_uri(machining_dir) if machining_dir else None,
            })

    total = len(items)
    start, end = (page - 1) * page_size, (page - 1) * page_size + page_size
    return jsonify({"total": total, "page": page, "page_size": page_size, "items": items[start:end]})

@app.get("/api/preview/folder")
def api_preview_folder():
    raw = request.args.get("path", "")
    q = (request.args.get("q", "") or "").strip().lower()
    if not raw:
        abort(400, "path is required")
    p = Path(raw.replace("file:///", "").replace("file://", ""))
    if not _within_root(p):
        abort(403)
    if not _safe_is_dir(p):
        abort(404)
    rows = []
    for child in _children(p):
        if q and q not in child.name.lower():
            continue
        rows.append({
            "name": child.name,
            "type": "folder" if child.is_dir() else "file",
            "size": child.stat().st_size if _safe_is_file(child) else None,
            "modified": child.stat().st_mtime,
            "uri": _file_uri(child),
            "path": str(child),
            "parent": child.parent.name,
        })
    return jsonify(rows)

# --------- Excel preview helpers & endpoint ---------
def _excel_to_html(path: Path, max_rows: int = 200, max_cols: int = 50) -> str:
    wb = load_workbook(filename=str(path), read_only=True, data_only=True)
    sheets = wb.sheetnames

    def esc(x):
        return "" if x is None else html.escape(str(x))

    head = f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8"/>
  <title>Preview – {html.escape(path.name)}</title>
  <style>
    body{{font-family:system-ui,-apple-system,Segoe UI,Roboto,Ubuntu,sans-serif;background:#0f172a;color:#e5e7eb;margin:0}}
    .bar{{display:flex;align-items:center;gap:12px;padding:12px 16px;background:#111827;position:sticky;top:0;z-index:10}}
    .bar .meta{{color:#94a3b8;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:70%}}
    .tabs{{display:flex;gap:6px;flex-wrap:wrap;padding:8px 16px;background:#0b1220;position:sticky;top:48px;z-index:9}}
    .tab{{border:1px solid #374151;padding:6px 10px;border-radius:8px;cursor:pointer;background:#1f2937;color:#e5e7eb}}
    .tab.active{{background:#3b82f6;border-color:#3b82f6}}
    .sheet{{display:none;padding:12px 16px}}
    .sheet.active{{display:block}}
    table{{border-collapse:collapse;width:100%;background:#0b1220}}
    th,td{{border:1px solid #1f2937;padding:6px 8px;vertical-align:top}}
    thead th{{background:#0b254a;color:#a5b4fc;position:sticky;top:96px;z-index:5}}
    .hint{{color:#94a3b8;margin:12px 0}}
    a.dl{{margin-left:auto;color:#93c5fd;text-decoration:none}}
  </style>
</head>
<body>
  <div class="bar">
    <div class="meta">{html.escape(str(path))}</div>
    <a class="dl" href="/api/download?path={html.escape(str(path))}&attachment=1" target="_blank" rel="noopener">Download original</a>
  </div>
  <div class="tabs">"""

    tabs = []
    bodies = []
    for idx, name in enumerate(sheets):
        tab_id = f"sheet_{idx}"
        tabs.append(f'<button class="tab{" active" if idx==0 else ""}" data-target="{tab_id}">{html.escape(name)}</button>')

        rows_html = []
        for r in wb[name].iter_rows(min_row=1, max_row=max_rows, max_col=max_cols, values_only=True):
            cells = "".join(f"<td>{esc(v)}</td>" for v in r)
            rows_html.append(f"<tr>{cells}</tr>")

        bodies.append(f"""
  <div id="{tab_id}" class="sheet{' active' if idx==0 else ''}">
    <table>
      <thead><tr><th colspan="{max_cols}">{html.escape(name)}</th></tr></thead>
      <tbody>{''.join(rows_html)}</tbody>
    </table>
    <div class="hint">Showing up to {max_rows} rows × {max_cols} columns (read-only preview).</div>
  </div>""")

    tail = f"""
  </div>
  {''.join(bodies)}
  <script>
    const tabs = document.querySelectorAll('.tab');
    const sheets = document.querySelectorAll('.sheet');
    tabs.forEach(t => t.addEventListener('click', () => {{
      tabs.forEach(x => x.classList.remove('active'));
      sheets.forEach(s => s.classList.remove('active'));
      t.classList.add('active');
      document.getElementById(t.getAttribute('data-target')).classList.add('active');
    }}));
  </script>
</body>
</html>"""
    return head + "".join(tabs) + tail

@app.get("/api/preview/excel")
def api_preview_excel():
    raw = request.args.get("path", "")
    if not raw:
        abort(400, "path is required")
    p = Path(raw)
    if not _within_root(p) or not _is_excel_file(p):
        abort(404)
    html_doc = _excel_to_html(p, max_rows=int(request.args.get("rows", 200)))
    return Response(html_doc, mimetype="text/html; charset=utf-8")

# --------- File preview / download ----------
@app.get("/api/preview/file")
def api_preview_file():
    raw = request.args.get("path", "")
    if not raw:
        abort(400, "path is required")
    p = Path(raw.replace("file:///", "").replace("file://", ""))
    if not _within_root(p) or not _safe_is_file(p):
        abort(404)

    # Excel: HTML preview page
    if _is_excel_file(p):
        return jsonify({"previewable": True, "url": f"/api/preview/excel?path={str(p)}"})

    mt, _ = mimetypes.guess_type(str(p))
    previewable = bool(mt and (mt.startswith("image/") or mt == "application/pdf" or mt.startswith("text/")))
    if previewable:
        return jsonify({"previewable": True, "url": f"/api/download?path={str(p)}"})
    return jsonify({"previewable": False, "message": "Preview not available for this file type."})

@app.get("/api/download")
def api_download():
    raw = request.args.get("path", "")
    if not raw:
        abort(400, "path is required")
    p = Path(raw)
    if not _within_root(p) or not _safe_is_file(p):
        abort(404)

    # if ?attachment=1 OR file is Excel -> force download
    force_attachment = request.args.get("attachment", "0") == "1"
    as_attach = force_attachment or _is_excel_file(p)

    mt, _ = mimetypes.guess_type(str(p))
    return send_file(
        p,
        as_attachment=as_attach,
        mimetype=mt or "application/octet-stream",
        download_name=p.name,
        conditional=not app.debug,                  # avoid 304 in debug
        max_age=0 if app.debug else None
    )

# ---------- Frontend & static ----------
@app.get("/health")
def health():
    return {"ok": True, "root": str(ROOT_PATH)}

@app.get("/")
def index_html():
    return _send_from_frontend(FRONTEND_DIR, "index.html")

@app.get("/assets/<path:filename>")
def assets(filename):
    return _send_from_frontend(FRONTEND_DIR / "assets", filename)

@app.get("/favicon.ico")
def favicon():
    icon_path = FRONTEND_DIR / "assets" / "img" / "logo.png"
    if icon_path.exists():
        return _send_from_frontend(icon_path.parent, icon_path.name)
    abort(404)

if __name__ == "__main__":
    print(f"[DIE DOCUMENT FINDER] Using ROOT_PATH: {ROOT_PATH}")
    # Ensure debug prints the mode so you're aware of caching behavior
    print(f"[Mode] debug={app.debug} | SEND_FILE_MAX_AGE_DEFAULT={app.config['SEND_FILE_MAX_AGE_DEFAULT']}")
    app.run(host="0.0.0.0", port=5000, debug=True)
