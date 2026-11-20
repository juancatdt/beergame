"""One self-contained HTML report for a run. Standard library only (charts are inline SVG).
Written only when the user passes --report."""
import html, os
from . import FIELD_SOURCES
from .runs import code_hash

OI = ["#0072B2", "#E69F00", "#009E73", "#D55E00"]
STAGES = ["Retailer", "Wholesaler", "Distributor", "Factory"]
GREEN, AMBER, RED, GREY = "#198754", "#ffc107", "#dc3545", "#adb5bd"
SHADE = ["#d7efe3", "#e6f2d5", "#f6f0c8", "#fbe3b5", "#f9cfb0", "#f4b8ab", "#ec9c9c", "#e07b7b"]


def shade(v, base, th): return SHADE[min(7, sum(v / base >= x for x in th))]


def svg_orders(traj, ymax=45, w=300, h=150):
    n = len(traj.weeks); p = 30
    sx = lambda i: p + i * (w - p - 6) / (n - 1); sy = lambda v: h - 18 - min(v, ymax) / ymax * (h - 30)
    out = [f'<svg viewBox="0 0 {w} {h}" width="100%" role="img">']
    for g in (0, 15, 30, 45): out.append(f'<line x1="{p}" x2="{w-6}" y1="{sy(g):.1f}" y2="{sy(g):.1f}" stroke="#e5e5e5"/><text x="{p-4}" y="{sy(g)+3:.1f}" font-size="8" text-anchor="end" fill="#777">{g}</text>')
    for i in range(len(STAGES)):
        pts = " ".join(f"{sx(k):.1f},{sy(w_.orders[i]):.1f}" for k, w_ in enumerate(traj.weeks))
        out.append(f'<polyline points="{pts}" fill="none" stroke="{OI[i]}" stroke-width="1.8"/>')
    out.append(f'<text x="{w/2}" y="{h-4}" font-size="8" text-anchor="middle" fill="#777">week</text></svg>')
    return "".join(out)


CSS = """body{margin:0;font:16px/1.6 -apple-system,"Segoe UI",Helvetica,Arial,sans-serif;color:#212529}main{max-width:900px;margin:0 auto;padding:30px 24px 80px}
h1{font-size:2.2rem;margin:0}h2{font-size:1.45rem;border-bottom:1px solid #dee2e6;padding-bottom:4px;margin-top:2em}.sub{color:#6c757d}
table{border-collapse:collapse;width:100%;font-size:.9rem;font-variant-numeric:tabular-nums}th{border-bottom:2px solid #212529;text-align:right;padding:5px 9px}td{padding:5px 9px;text-align:right;border-bottom:1px solid #dee2e6}th:first-child,td:first-child{text-align:left}
.callout{border-left:5px solid #ffc107;background:#fff8e1;padding:8px 14px;border-radius:4px;margin:1em 0;font-size:.95rem}.note{border-color:#0d6efd;background:#eef4ff}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}.grid h4{margin:0;font-size:.8rem;font-weight:600}.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}
.todo{background:#f4f4f4;border:1px dashed #bbb;color:#777;font-style:italic;padding:10px 14px;border-radius:6px}footer{color:#6c757d;font-size:.8rem;margin-top:3em}"""


def render(cfg, trajs, grid, combos, policy_rows=None, today=""):
    e = html.escape
    best = min(t.total_cost for t in trajs.values())
    o = [f"<!doctype html><meta charset=utf-8><title>Beer game: mit_baseline</title><style>{CSS}</style><main>",
         f"<h1>Beer game on mit_baseline</h1><div class=sub>{e(today)} · code {code_hash()} · {cfg.n_stages} stages, T={cfg.horizon}, stock {cfg.init_inventory:g}</div>",
         "<div class='callout'><b>Read before comparing to the baseline.</b> Initial stock, initial flow and whole-case orders are conventions the published setup does not confirm; the sensitivity table shows how much they can matter. These teams are hand-written policies, not results about LLM agents.</div>",
         "<h2>Teams</h2><table><tr><th>Team</th><th>Cost</th><th>Peak backlog</th><th>R</th><th>W</th><th>D</th><th>F</th></tr>"]
    for n, t in trajs.items():
        bw = "".join(f"<td style='background:{shade(x, 1, [1.5, 5, 10, 25, 60, 200, 1000])}'>{x:.2f}</td>" for x in t.bullwhip())
        o.append(f"<tr><td>{e(n)}</td><td style='background:{shade(t.total_cost, best, [1.5, 2.5, 4, 8, 20, 50, 100])}'><b>{t.total_cost:.1f}</b></td><td>{t.peak_backlog:.0f}</td>{bw}</tr>")
    o.append("</table><p class=sub>Bullwhip = variance of orders at the stage ÷ variance of customer demand. Shading is relative to the best cost, or to 1.</p>")
    if policy_rows:
        o.append("<h2>Your policy vs baseline</h2><table><tr><th>Policy</th><th></th><th>Cost</th><th>vs baseline</th></tr>")
        base = {"local": policy_rows[0][2].total_cost, "tower": policy_rows[2][2].total_cost}
        for name, who, t in policy_rows:
            d = t.total_cost / base["local" if name.startswith("local") else "tower"] - 1
            o.append(f"<tr><td>{e(name)}</td><td>{who}</td><td>{t.total_cost:.1f}</td><td>{'baseline' if who == 'baseline' else f'{d:+.0%}'}</td></tr>")
        o.append("</table>")
    o.append("<h2>Orders by stage</h2><div class=grid>")
    for n, t in trajs.items(): o.append(f"<div><h4>{e(n)}</h4>{svg_orders(t)}</div>")
    legend = " ".join(f"<span><span class=dot style='background:{c}'></span>{s}</span>" for c, s in zip(OI, STAGES))
    o.append(f"<div style='align-self:center;font-size:.85rem'>{legend}<br><span class=sub>axis clipped at 45 cases</span></div></div>")
    o.append("<h2>Sensitivity to conventions</h2><table><tr><th>Team</th>" + "".join(f"<th>stock {i:g}, {'whole' if g else 'real'}</th>" for i, g in combos) + "<th>max/min</th></tr>")
    for n, r in grid.items():
        cells = "".join(f"<td style='background:{shade(x, min(r), [1.02, 1.1, 1.25, 1.5, 2, 3, 4, 6])}'>{x:.1f}</td>" for x in r)
        o.append(f"<tr><td>{e(n)}</td>{cells}<td><b>×{max(r)/min(r):.1f}</b></td></tr>")
    o.append("</table><h2>Policies: reference and reflection</h2><div class=todo>To write per policy: what the theory predicts, whether this run agrees, and why.</div>")
    o.append("<h2>Settings</h2><table><tr><th>Setting</th><th style='text-align:left'>Source</th></tr>")
    for k, v in FIELD_SOURCES.items():
        c = GREEN if v.startswith("paper") else RED if "UNCONFIRMED" in v else AMBER if v.startswith("convention") else GREY
        o.append(f"<tr><td>{k}</td><td style='text-align:left'><span class=dot style='background:{c}'></span>{e(v.replace('the paper', 'the baseline').replace('paper', 'baseline'))}</td></tr>")
    o.append("</table><footer>Generated by python3 -m beergame --report</footer></main>")
    return "".join(o)


def write(folder, *args, **kw):
    path = os.path.join(folder, "report.html")
    open(path, "w", encoding="utf-8").write(render(*args, **kw))
    return path
