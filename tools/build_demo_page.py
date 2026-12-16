#!/usr/bin/env python3
"""Build the self-contained demo page from the real pipeline output."""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

with open(os.path.join(ROOT, "examples", "ablation.json")) as f:
    ablation = json.load(f)
with open(os.path.join(ROOT, "examples", "demo_run.json")) as f:
    demo = json.load(f)

payload = {
    "ablation": ablation,
    "alerts": demo["alerts"],
    "summary": demo["summary"],
}

tpl_path = os.path.join(ROOT, "tools", "demo_page.template.html")
with open(tpl_path) as f:
    html = f.read()

html = html.replace("/*__DATA__*/null", json.dumps(payload, separators=(",", ":")))

out = os.path.join(ROOT, "docs", "index.html")
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, "w") as f:
    f.write(html)

print(f"wrote {out}  ({len(html)/1024:.0f} KB)")
sys.exit(0)
