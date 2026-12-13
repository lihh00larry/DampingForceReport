"""Inject custom per-speed-point relaxation panel into a side report HTML."""
from __future__ import annotations
import re
from pathlib import Path

CUSTOM_RELAX_CSS = """
<style>
.custom-relax-panel{margin:40px 0 24px;padding-top:28px;background:transparent;border:0;border-top:2px solid #1e557d;border-radius:0;box-shadow:none}
.custom-relax-panel .virtual-kicker{color:#617487;font-size:13px;font-weight:700;margin:0 0 6px;letter-spacing:.06em}
.custom-relax-panel,.custom-relax-panel button,.custom-relax-panel select,.custom-relax-panel input{font-family:"Microsoft YaHei",Arial,sans-serif}
.custom-relax-panel h2{font-size:22px;color:#1e557d;border-bottom:1px solid var(--line,#dce5ec);padding-bottom:8px;margin:0 0 14px}
.custom-relax-panel .panel-note{color:#617487;font-size:13px;margin:0 0 12px;line-height:1.6}
.relax-current-tabs{display:inline-flex;gap:6px;flex-wrap:wrap;margin:0 0 8px}
.relax-current-tabs button{border:1px solid #c9d7e1;background:#fff;color:#31546d;border-radius:18px;padding:7px 13px;cursor:pointer;font-size:15px}
.relax-current-tabs button.active{background:#168c8c;color:#fff;border-color:#168c8c}
.relax-table-wrap{overflow:auto;background:#fff;border:1px solid var(--line,#dce5ec)}
.relax-table{width:100%;border-collapse:collapse;font-size:13px;min-width:980px}
.relax-table th,.relax-table td{border-bottom:1px solid #e8eef2;padding:8px 10px;text-align:center;vertical-align:middle}
.relax-table th{background:#edf4f8;color:#31546d;font-weight:700}
.relax-table tr.two-speed-row{background:#fff2c9}
.relax-table select,.relax-table input[type=number]{border:1px solid #c9d7e1;border-radius:4px;padding:7px 9px;background:#fff;color:#18324b;font:15px/1.6 "Microsoft YaHei",Arial,sans-serif;max-width:120px}
.relax-table .limit-cell{display:flex;gap:6px;align-items:center;justify-content:center;flex-wrap:wrap}
.relax-apply-row{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-top:12px}
.relax-apply-row button{border:1px solid #168c8c;border-radius:18px;background:#168c8c;color:#fff;padding:7px 13px;font-size:15px;font-weight:700;cursor:pointer}
.relax-apply-row .hint{color:#617487;font-size:13px}
.relax-end-banner{margin:12px 0 0;padding:12px 16px;border:1px solid #d9b56a;border-left:6px solid #c48a14;border-radius:10px;background:#fff8e8;color:#4a3510;font-size:15px;line-height:1.7;font-weight:700}
.relax-end-banner strong{color:#8a4b00;font-weight:800}
.relax-result-banner{margin:0 0 10px}
.relax-apply-confirm{margin:12px 0 0;padding:16px 18px;border:1px solid #c48a14;border-left:6px solid #c48a14;border-radius:12px;background:#fff3d6;color:#4a3510;box-shadow:0 2px 8px #c48a1426}
.relax-apply-confirm-kicker{margin:0 0 6px;font-size:12px;font-weight:800;letter-spacing:.12em;color:#8a4b00}
.relax-apply-confirm h3{margin:0 0 8px;font-size:20px;font-weight:800;color:#8a4b00}
.relax-apply-confirm p{margin:0 0 12px;font-size:15px;line-height:1.7;font-weight:700}
.relax-apply-confirm-actions{display:flex;gap:10px;justify-content:flex-end;flex-wrap:wrap}
.relax-apply-confirm-actions button{appearance:none;cursor:pointer;border-radius:18px;padding:7px 16px;font:inherit;font-size:15px;font-weight:700}
#relaxApplyConfirmCancel{border:1px solid #8a4b00;background:#fff;color:#8a4b00}
#relaxApplyConfirmOk{border:1px solid #8a4b00;background:#8a4b00;color:#fff}
.relax-results{margin-top:16px}
.relax-results h3{font-size:16px;color:#29536f;margin:20px 0 6px}
.relax-kpi-pair{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:12px 0 8px}
.relax-kpi-block{background:#fff;border:1px solid var(--line,#dce5ec);border-radius:16px;padding:16px 20px}
.relax-kpi-block .block-title{font-size:16px;font-weight:800;color:#29536f;margin:0 0 10px}
.relax-kpi-block .change{margin:0;font-variant-numeric:tabular-nums}
.relax-kpi-block .change dt{font-size:12px;color:#617487;margin:0 0 2px}
.relax-kpi-block .change dd{margin:0 0 8px;font-size:20px;font-weight:800;color:#147f76;line-height:1.3}
.relax-kpi-block .change dd .den{font-size:13px;font-weight:700;color:#34566f}
.relax-kpi-block .change dd.add{color:#147f76}
.relax-new-summary{margin:4px 0 16px;padding:14px 20px;background:#fff;border:1px solid var(--line,#dce5ec);border-radius:16px}
.relax-new-summary h3{margin:0 0 8px;font-size:16px;color:#29536f}
.relax-new-summary .nums{display:flex;flex-wrap:wrap;gap:20px 32px;align-items:baseline;margin:0;padding:0;list-style:none;font-variant-numeric:tabular-nums}
.relax-new-summary .nums li{margin:0;color:#34566f;font-size:13px;font-weight:700;line-height:1.4}
.relax-new-summary .nums strong{display:inline-block;margin-left:6px;font-size:22px;font-weight:800;color:#147f76;line-height:1.1}
.relax-new-summary .note{margin:8px 0 0;color:#617487;font-size:13px;line-height:1.55}
.relax-new-roster{margin:8px 0 12px;padding-top:10px;border-top:1px solid var(--line,#dce5ec)}
.relax-new-roster[hidden]{display:none}
.relax-new-roster .list-head{margin:0 0 8px;color:#31546d;font-size:13px;font-weight:700}
.relax-new-roster .roster{margin:0;padding:0;list-style:none;display:grid;gap:6px}
.relax-new-roster .roster li{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:baseline;font-size:13px;color:#18324b;line-height:1.4}
.relax-new-roster .roster .sn{font-variant-numeric:tabular-nums;font-weight:700}
.relax-new-roster .roster .caliber{color:#147f76;font-weight:700}
.relax-new-roster .empty{margin:0;color:#617487;font-size:13px}
.chart-row{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:8px}
.chart-card{background:#fff;border:1px solid var(--line,#dce5ec);border-radius:16px;padding:8px 8px 4px;overflow:hidden}
#relaxPassCompare,#relaxSpeedBars{width:100%;height:auto;display:block;background:transparent;border:0}
#relaxPassCompare text,#relaxSpeedBars text,#relaxNewCurve text{font-family:"Microsoft YaHei",Arial,sans-serif}
@media(max-width:980px){.relax-kpi-pair,.chart-row{grid-template-columns:1fr}}
#relaxNewCurve{width:100%;height:auto;display:block}
.curve-tabs-row{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;padding:0 2px;box-sizing:border-box}
.curve-side-badge{display:inline-flex;align-items:center;justify-content:center;border:1px solid #168c8c;border-radius:18px;padding:7px 13px;background:#168c8c;color:#fff;font:inherit;font-size:13px;font-weight:700;line-height:1;user-select:none;cursor:default}
#relaxCurveBox{position:relative;border-radius:16px;padding:18px;box-shadow:0 1px 2px #18324b0d;background:#fff;border:1px solid var(--line,#dce5ec);margin-top:8px}
#relaxCurveBox .curve-expand-toggle{position:static;margin-left:auto}
.relax-overband .download-btn-row{margin-left:auto;display:flex;gap:8px;align-items:center;flex-wrap:wrap}.download-filtered-button{margin-left:auto!important;border:1px solid #174f77!important;background:#174f77!important;color:#fff!important;font-weight:700}.relax-overband .download-btn-row .download-filtered-button{margin-left:0!important}
.overband-wrap{max-height:620px;overflow:auto}
.overband-wrap thead th{position:sticky;top:0;z-index:2}
.base-dev{color:#b54545;font-weight:700}
.relaxed-pass{color:#16786f;font-weight:700}
.relaxed-fail{color:#7543a5;font-weight:700}
.relax-overband{margin-top:22px}
.relax-overband h3{font-size:16px;color:#29536f;margin:20px 0 8px}
.relax-overband .controls{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:10px 0}
.relax-overband .section-summary{color:#245e8a;font-size:15px;line-height:1.75;margin:2px 0 16px}
.relax-overband .section-summary strong{color:#174d75;font-weight:800}
.relax-overband .overband-filters>span{color:#31546d;font-size:13px;font-weight:700;white-space:nowrap;flex:0 0 auto}
.relax-overband .overband-filters button{border:1px solid #c9d7e1;background:#fff;color:#31546d;border-radius:18px;padding:7px 13px;cursor:pointer;font-size:14px}
.relax-overband .overband-filters button.active{background:#245e8a;color:#fff;border-color:#245e8a}
.relax-overband .overband-filters button[data-over-filter$="-pass"]{background:#e5f4ed;color:#26724f;border-color:#b9dfcb}
.relax-overband .overband-filters button[data-over-filter$="-pass"].active{background:#287c55;color:#fff;border-color:#287c55}
.relax-overband .overband-filters button[data-over-filter$="-fail"]{background:#fbeaea;color:#a94444;border-color:#efc1c1}
.relax-overband .overband-filters button[data-over-filter$="-fail"].active{background:#b74343;color:#fff;border-color:#b74343}
.relax-overband .overband-filters button[data-over-filter="new-only"]{background:#fff;color:#31546d;border-color:#c9d7e1}
.relax-overband .overband-filters button[data-over-filter="new-only"].active{background:#245e8a;color:#fff;border-color:#245e8a}
.curve-filters button[data-relax-curve-filter="new-only"]{background:#fff;color:#31546d;border-color:#c9d7e1}
.curve-filters button[data-relax-curve-filter="new-only"].active{background:#245e8a;color:#fff;border-color:#245e8a}
</style>
"""
ENGINE_DIR = Path(__file__).resolve().parent
CUSTOM_RELAX_JS = (ENGINE_DIR / "custom_relax.js").read_text(encoding="utf-8")
OVERBAND_JS = (ENGINE_DIR / "overband_inject.js").read_text(encoding="utf-8")


def strip_old_tolerance(page: str) -> str:
    page = re.sub(
        r"<script>\(\(\)=>\{\s*const section=document\.querySelector\('#summary'\).*?</script>",
        "",
        page,
        count=1,
        flags=re.S,
    )
    page = re.sub(
        r"<script>\(\(\)=>\{\s*const source=document\.querySelector\('#source'\);if\(!source\)return;const presets=\[0,2,5,8.*?</script>",
        "",
        page,
        count=1,
        flags=re.S,
    )
    return page


def inject_custom_relax(page: str) -> str:
    page = strip_old_tolerance(page)
    page = page.replace(".tolerance-toolbar{", ".tolerance-toolbar-removed{")
    if "id='custom-relax'" in page or 'id="custom-relax"' in page:
        return page
    if "</head>" in page:
        page = page.replace("</head>", CUSTOM_RELAX_CSS + "</head>", 1)
    else:
        page = CUSTOM_RELAX_CSS + page
    hook = CUSTOM_RELAX_JS + OVERBAND_JS
    if "</body></html>" in page:
        page = page.replace("</body></html>", hook + "</body></html>", 1)
    elif "</body>" in page:
        page = page.replace("</body>", hook + "</body>", 1)
    else:
        page = page + hook
    return page


def enhance_side_report(path: Path, *, variant: str, device_html: str = "", retest_html: str = "") -> None:
    page = path.read_text(encoding="utf-8")
    page = page.replace("两点两速", "两电两速").replace("两点全速", "两电全速")
    extras = ""
    nav = ""
    if device_html and 'id="device-comparison"' not in page:
        extras += device_html
        nav += '<a href="#device-comparison">设备对比</a>'
    if retest_html and 'id="retest-comparison"' not in page:
        extras += retest_html
        nav += '<a href="#retest-comparison">复测对比</a>'
    if extras:
        anchor = '<section class="section" id="source">'
        page = page.replace(anchor, extras + anchor, 1)
        if nav:
            page = page.replace(
                '<a href="#source">数据口径</a>',
                nav + '<a href="#source">数据口径</a>',
                1,
            )
    if variant == "tune":
        page = inject_custom_relax(page)
    path.write_text(page, encoding="utf-8")
