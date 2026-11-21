"""HTML dashboard generator.

Builds a self-contained interactive HTML dashboard from real tabular data of
an uploaded file (no mock data). Charts are rendered client-side via Chart.js
loaded from a CDN, so the generated file needs no build step.

Keeping this module separate from analytics keeps visualization an optional
add-on, aligned with the modular architecture.
"""

import html
import json
import re
from pathlib import Path

from app.core.config import get_settings

_SLUG_MAX = 60


def _sanitize(value) -> str:
    return html.escape(str(value))


def detect_numeric_columns(columns: list[str], rows: list[dict]) -> list[str]:
    numeric = []
    for col in columns:
        vals = [row.get(col) for row in rows[:50]]
        ok = True
        for v in vals:
            if v is None or v == "":
                continue
            try:
                float(str(v).replace(",", ""))
            except (TypeError, ValueError):
                ok = False
                break
        if ok and vals:
            numeric.append(col)
    return numeric


def build_dashboard(filename: str, columns: list[str], rows: list[dict]) -> str:
    """Return serializable object describing where the dashboard was stored."""
    settings = get_settings()
    out_dir = Path(settings.data_dir) / "dashboards"
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-zA-Z0-9_-]", "_", filename or "dashboard")[:_SLUG_MAX]
    path = out_dir / f"{slug}.html"

    numeric = detect_numeric_columns(columns, rows)[:3]
    categorical = [c for c in columns if c not in numeric and c][:2]
    first_numeric = numeric[0] if numeric else (columns[0] if columns else "value")

    # Real per-row data for the chart.
    labels = [str((r.get(columns[0]) if columns else ""))[:20] for r in rows[:100]]
    values = []
    for r in rows[:100]:
        raw = r.get(first_numeric)
        try:
            values.append(round(float(str(raw).replace(",", "").strip()), 4))
        except (TypeError, ValueError):
            values.append(0)

    summary_html = _render_summary(columns, rows, numeric, categorical, first_numeric)
    chart_html = _render_chart(labels, values, first_numeric, filename)

    page = f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{_sanitize(filename)} — Dashboard</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
<style>
  body {{ font-family: 'Segoe UI', Tahoma, Arial, sans-serif; background:#f3f6fa; margin:0; color:#1e2a38; }}
  .wrap {{ max-width: 1080px; margin: 0 auto; padding: 22px; }}
  .card {{ background:#fff; border:1px solid #e0e7ee; border-radius:12px; padding:18px; margin-bottom:16px; box-shadow:0 6px 18px rgba(24,48,76,.06); }}
  h1 {{ font-size:20px; margin:0 0 4px; }}
  .sub {{ color:#66758a; font-size:13px; margin-bottom:18px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; margin-bottom:16px; }}
  .kpi {{ background:#fff; border:1px solid #e0e7ee; border-radius:12px; padding:14px; text-align:center; }}
  .kpi b {{ display:block; font-size:22px; color:#2563eb; }}
  .kpi span {{ color:#66758a; font-size:12px; }}
  .chart-box {{ position:relative; height:340px; }}
  table {{ border-collapse:collapse; width:100%; font-size:13px; }}
  th,td {{ border:1px solid #e0e7ee; padding:7px 9px; text-align:right; }}
  th {{ background:#f0f5fb; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="card"><h1>{_sanitize(filename)}</h1>
  <div class="sub">داشبورد تعاملی از داده‌های واقعی فایل</div>
  </div>
  <div class="kpis">{summary_html}</div>
  <div class="card"><div class="chart-box">{chart_html}</div></div>
  <div class="card"><h2 style="font-size:15px">داده‌های نمونه</h2><div style="overflow-x:auto"><table>{_render_table(columns, rows)}</table></div></div>
</div>
</body>
</html>"""

    path.write_text(page, encoding="utf-8")
    return path.name


def _render_summary(columns, rows, numeric, categorical, first_numeric) -> str:
    total = len(rows)
    parts = [
        f'<div class="kpi"><b>{total}</b><span>تعداد ردیف</span></div>',
        f'<div class="kpi"><b>{len(columns)}</b><span>تعداد ستون</span></div>',
    ]
    if first_numeric:
        vals = []
        for r in rows:
            try:
                vals.append(float(str(r.get(first_numeric)).replace(",", "").strip()))
            except (TypeError, ValueError):
                pass
        if vals:
            parts.append(f'<div class="kpi"><b>{_sanitize(round(max(vals), 2))}</b><span>بیشینه {_sanitize(first_numeric)}</span></div>')
            parts.append(f'<div class="kpi"><b>{_sanitize(round(min(vals), 2))}</b><span>کمینه {_sanitize(first_numeric)}</span></div>')
            parts.append(f'<div class="kpi"><b>{_sanitize(round(sum(vals) / len(vals), 2))}</b><span>میانگین {_sanitize(first_numeric)}</span></div>')
    return "".join(parts)


def _render_chart(labels, values, first_numeric, filename) -> str:
    # Use JSON encoding so labels/values embedded in <script> are valid JS.
    labels_json = json.dumps(labels, ensure_ascii=True).replace("</", "<\\/")
    values_json = json.dumps(values).replace("</", "<\\/")
    label_json = json.dumps(str(first_numeric)).replace("</", "<\\/")
    return (
        '<canvas id="chart"></canvas><script>'
        "new Chart(document.getElementById('chart'),{"
        "type:'bar',data:{labels:" + labels_json + ",datasets:[{"
        "label:" + label_json + ",data:" + values_json
        + ",backgroundColor:'#2563eb',borderRadius:5}]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}}}});"
        "</script>"
    )


def _render_table(columns, rows) -> str:
    head = "".join(f"<th>{_sanitize(c)}</th>" for c in columns[:10])
    body = ""
    for r in rows[:20]:
        cells = "".join(f"<td>{_sanitize(r.get(c))}</td>" for c in columns[:10])
        body += f"<tr>{cells}</tr>"
    return f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody>"
