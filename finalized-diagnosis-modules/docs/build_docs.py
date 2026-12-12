"""Assemble the SDD from its template (permissions table, repository tree, results) and render HTML and PDF.
Run: python3 docs/build_docs.py   (needs system Chrome and internet for the diagram and markdown libraries)"""
import html
import subprocess
import sys
import tempfile
from pathlib import Path

DOCS = Path(__file__).resolve().parent
ROOT = DOCS.parent
sys.path.insert(0, str(ROOT / "backend"))


def rbac() -> str:
    from app.main import app, clinician_only, current_user, patient_only
    rows = []
    for r in app.routes:
        path = getattr(r, "path", "")
        if not path.startswith("/api/") or "docs" in path or "openapi" in path:
            continue
        deps = {d.call for d in r.dependant.dependencies}
        who = "Patient" if patient_only in deps else "Clinician" if clinician_only in deps else "Any signed-in user" if current_user in deps else "Public"
        for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
            rows.append((path, m, who, r.name))
    rows.sort()
    out = ["| Method | Path | Who | Handler |", "|---|---|---|---|"] + [f"| {m} | `{p}` | {w} | `{n}` |" for p, m, w, n in rows]
    return "\n".join(out) + f"\n\n_{len(rows)} operations, generated from the running application._"


def tree() -> str:
    skip = {"node_modules", ".venv", "__pycache__", "dist", ".chroma_nice", "data", "screenshots", "visuals", ".git"}
    lines = []

    def walk(path: Path, prefix: str, depth: int):
        if depth > 3:
            return
        items = sorted([p for p in path.iterdir() if p.name not in skip and not p.name.startswith(".") or p.name in (".env.example",)],
                       key=lambda p: (p.is_file(), p.name))
        for p in items:
            if p.suffix in (".pyc", ".zip", ".log"):
                continue
            lines.append(f"{prefix}{p.name}{'/' if p.is_dir() else ''}")
            if p.is_dir() and depth < 3 and p.name not in ("fixtures", "Evaluation Prompts", "docs 2", "docs 3", "docs 4", "docs 5"):
                walk(p, prefix + "  ", depth + 1)

    walk(ROOT, "", 0)
    return "```text\n" + "\n".join(l for l in lines if not l.startswith("docs ")) + "\n```"


def main():
    text = (DOCS / "_sdd_template.md").read_text(encoding="utf8")
    results = (DOCS / "_results.md").read_text(encoding="utf8") if (DOCS / "_results.md").exists() else "_Results are added when the verification run completes._"
    text = text.replace("<<RBAC_TABLE>>", rbac()).replace("<<TREE>>", tree()).replace("<<RESULTS>>", results)
    (DOCS / "SOFTWARE_DESIGN_DOCUMENT.md").write_text(text, encoding="utf8")
    body = html.escape(text)
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>hawen: Software Design Document</title>
<style>
 body{{font:14px/1.55 -apple-system,Inter,Segoe UI,Arial,sans-serif;color:#26332C;max-width:960px;margin:0 auto;padding:32px}}
 h1,h2,h3{{font-family:Georgia,Lora,serif;color:#2E4D3C}} h1{{border-bottom:2px solid #47715E;padding-bottom:6px}} h2{{border-bottom:1px solid #D5DDCF;padding-bottom:4px;margin-top:34px}}
 table{{border-collapse:collapse;width:100%;margin:12px 0;font-size:12.5px}} th,td{{border:1px solid #D5DDCF;padding:5px 8px;vertical-align:top;text-align:left}} th{{background:#EAF0E5}}
 code{{background:#F1F4EC;padding:1px 4px;border-radius:4px;font-size:12px}} pre{{background:#F1F4EC;padding:10px;border-radius:8px;overflow:auto;font-size:12px}} pre code{{background:none;padding:0}}
 blockquote{{border-left:4px solid #9A4E3F;background:#F4E3DE;margin:12px 0;padding:8px 14px}} .mermaid{{text-align:center;margin:16px 0;page-break-inside:avoid}}
 tr{{page-break-inside:avoid}} h2,h3{{page-break-after:avoid}}
 @media print{{body{{padding:0;max-width:none}}}}
</style>
<script src="https://cdnjs.cloudflare.com/ajax/libs/marked/12.0.2/marked.min.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/mermaid/10.9.1/mermaid.min.js"></script></head><body>
<div id="out">Loading…</div><textarea id="src" style="display:none">{body}</textarea>
<script>
 const md = document.getElementById('src').value;
 marked.use({{renderer:{{code(code, lang){{ if(lang==='mermaid') return '<div class="mermaid">'+code.replace(/&/g,'&amp;').replace(/</g,'&lt;')+'</div>'; return '<pre><code>'+code.replace(/&/g,'&amp;').replace(/</g,'&lt;')+'</code></pre>'; }}}}}});
 document.getElementById('out').innerHTML = marked.parse(md);
 mermaid.initialize({{startOnLoad:false, theme:'neutral', securityLevel:'loose', flowchart:{{htmlLabels:true}}}});
 mermaid.run({{querySelector:'.mermaid'}}).then(()=>{{document.title='READY'}}).catch(e=>{{document.title='READY-ERR '+e}});
</script></body></html>"""
    (DOCS / "SOFTWARE_DESIGN_DOCUMENT.html").write_text(page, encoding="utf8")
    prof = tempfile.mkdtemp()
    cmd = ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "--headless=new", f"--user-data-dir={prof}", "--no-pdf-header-footer",
           "--virtual-time-budget=40000", f"--print-to-pdf={DOCS / 'SOFTWARE_DESIGN_DOCUMENT.pdf'}", f"file://{DOCS / 'SOFTWARE_DESIGN_DOCUMENT.html'}"]
    subprocess.run(cmd, check=True, capture_output=True, timeout=240)
    print("built:", DOCS / "SOFTWARE_DESIGN_DOCUMENT.pdf")


if __name__ == "__main__":
    main()
