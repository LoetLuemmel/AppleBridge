"""Rebuild the article body (article_body.md) from article_template.md + the evidence in this folder.

    /usr/bin/python3 docs/evidence/testbed-2026-12/assemble.py      # run from the repository root

Grades, the measured table and the heatmap come from host/tools/testbed/grade.py; nothing is typed by hand.
The body was then PUT to pit.390er.de (applebridge/applebridge-test-bed-capability-assessment.md).
"""
import json, os, sys
S = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, "host/tools/testbed")
import grade
D = "docs/evidence/testbed-2026-12"
cols, g = grade.matrix(D, ["dev2019", "mbp2013", "claudia", "odroid-c2", "g4", "g4-classic", "duo", "se30"])
runs, lives, guis = grade.load(D)
inv = open(f"{S}/inventory.md").read().strip()
rules = "\n".join(f"- **{lbl}**: {grade.RULES[k]}" for k, lbl in grade.ROWS)
v = lambda x: "—" if x is None else str(x)
keys = [("Base checks (s)", "base_seconds"), ("Echo (s)", "echo_s"), ("SC once (s)", "sc_s"), ("68K Link, MPW tool (s)", "link68k_s"),
        ("MrC once (s)", "mrc_s"), ("PPCLink (s)", "ppclink_s"), ("5× SC (s)", "sc5_s"), ("5× MrC (s)", "mrc5_s"),
        ("Put 256 KB (KB/s)", "put_kbs"), ("Get 256 KB (KB/s)", "get_kbs"), ("Full-frame shot (s)", "full_shot_s"),
        ("Region shot (s)", "region_shot_s"), ("NBP entities", "nbp_entities")]
t = ["| Measured | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
for lbl, k in keys:
    t.append(f"| {lbl} | " + " | ".join(v(runs[c]["metrics"].get(k)) for c in cols) + " |")
t.append("| TBGui build, on guest (s) | " + " | ".join(v(guis.get(c, {}).get("gui_build_s")) for c in cols) + " |")
t.append("| TBGui checks passed | " + " | ".join(
    (lambda a: f"{sum(x['ok'] for x in a.values())}/{len(a)}" if a else "—")(guis.get(c, {}).get("app")) for c in cols) + " |")
t.append("| Restart: back after (s) | " + " | ".join(v(lives.get(c, {}).get("back_s")) for c in cols) + " |")
t.append("| Restart: operator needed | " + " | ".join(("yes" if lives.get(c, {}).get("operator") else "no") if c in lives else "—" for c in cols) + " |")
body = open(f"{S}/article_template.md").read()
body = (body.replace("{{INVENTORY}}", inv).replace("{{MATRIX}}", grade.markdown(cols, g, []))
        .replace("{{RULES}}", rules).replace("{{NOTES}}", "\n".join(t))
        .replace("{{VEGA}}", json.dumps(grade.vega(cols, g), indent=1))
        .replace("{{MERMAID}}", open(f"{S}/mermaid.txt").read().strip()))
assert "{{" not in body
open(f"{S}/article_body.md", "w").write(body)
print(len(body))
