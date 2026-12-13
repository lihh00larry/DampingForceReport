from __future__ import annotations

import argparse, base64, json, re, html

from pathlib import Path

import sys

from collections import defaultdict, Counter

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))
from drawing_codes import extract_serial
from product_catalog import load_catalog
load_catalog()

from statistics import mean, median

parser = argparse.ArgumentParser(description='Build one side of the locked damper batch report template.')

parser.add_argument('--position', choices=['front', 'rear'], required=True)

parser.add_argument('--source-003', type=Path, required=True)

parser.add_argument('--source-11', type=Path, required=True)

parser.add_argument('--source-19', type=Path, required=True)

parser.add_argument('--output-dir', type=Path, required=True)

parser.add_argument('--deemed-pass-missing', action='append', default=[], metavar='DAMPER_ID')

parser.add_argument('--download-xlsx', type=Path, help='Embed the generated report-data Excel workbook for offline download from the report.')

args = parser.parse_args()

OUT = args.output_dir.resolve()

IS_FRONT = args.position == 'front'

PRODUCT_NAME = '前减振器' if IS_FRONT else '后减振器'

ID_PREFIX = 'EQ' if IS_FRONT else 'AQ'

OUT.mkdir(parents=True, exist_ok=True)

SOURCES = [

  ('0.03A', args.source_003.resolve()),

  ('1.1A', args.source_11.resolve()),

  ('1.9A', args.source_19.resolve()),

]

for _, source_path in SOURCES:

    if not source_path.is_file():

        parser.error(f'source file not found: {source_path}')

DOWNLOAD_XLSX = args.download_xlsx.resolve() if args.download_xlsx else None

if DOWNLOAD_XLSX and not DOWNLOAD_XLSX.is_file():

    parser.error(f'download workbook not found: {DOWNLOAD_XLSX}')

DOWNLOAD_XLSX_BYTES = DOWNLOAD_XLSX.read_bytes() if DOWNLOAD_XLSX else None

SPEEDS = [0.052, 0.131, 0.262, 0.393, 0.524, 1.048]

DIRS = ['R', 'C']

DEEMED_PASS_MISSING = set(args.deemed_pass_missing)

def parse_number(value):

    text = str(value).strip().replace(',', '')

    if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)', text):

        raise ValueError(f'not numeric: {value!r}')

    number = float(text)

    return int(number) if number.is_integer() else number

def numbers_from_spec(lines, label):

    for line in lines:

        if label in line:

            values=[]

            for item in line.split('\t'):

                try: values.append(parse_number(item))

                except ValueError: pass

            return values[-12:]

    raise ValueError(f'missing {label}')

def read_current(name, path):

    lines = path.read_text(encoding='utf-8-sig').splitlines()

    upper, lower = numbers_from_spec(lines, 'Upper'), numbers_from_spec(lines, 'Lower')

    specs = [{'lsl': min(a,b), 'usl': max(a,b)} for a,b in zip(upper,lower)]

    grouped = defaultdict(list)

    for line_no, line in enumerate(lines, 1):

        cols = line.split('\t')
        labels = {str(c).strip() for c in cols}
        if labels & {"Upper", "Lower", "Nominal"}:
            continue
        if any(key in line for key in ("速度Velocity", "Damping Force", "Rebound[N]", "Compression[N]")) and not extract_serial(cols[0] if cols else ""):
            continue

        ix = next((i for i,c in enumerate(cols) if extract_serial(c)), None)

        if ix is None:
            # Custom 图号 may not match EQ/AQ/SQE/SQA; take first cell if the row has 12 force values and a 1/2/3 marker.
            nonempty = [(i,c) for i,c in enumerate(cols) if str(c).strip()]
            if not nonempty:
                continue
            first = nonempty[0][0]
            marker_cell = cols[first+1].strip() if first+1 < len(cols) else ""
            if marker_cell not in {"1", "2", "3"}:
                continue
            try:
                [parse_number(cols[first+2+i]) for i in range(6)] + [parse_number(cols[first+9+i]) for i in range(6)]
                ix = first
            except Exception:
                continue

        if ix is None: continue

        marker = cols[ix+1].strip() if ix+1 < len(cols) else ''

        vals = []

        for offset in list(range(2, 8)) + list(range(9, 15)):

            if ix + offset >= len(cols):

                vals.append(None)

            else:

                text = str(cols[ix+offset]).strip().replace(',', '')

                if not text or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)', text):

                    vals.append(None)

                else:

                    number = float(text)

                    vals.append(int(number) if number.is_integer() else number)

        grouped[cols[ix]].append({'sourceLine': line_no, 'marker': marker, 'values': vals})

    sidecar_path = path.with_name(path.stem + ".specs.json")
    per_serial = {}
    if sidecar_path.is_file():
        per_serial = json.loads(sidecar_path.read_text(encoding="utf-8"))
        # catalog format: list of {direction,speed,lsl,usl} -> 12-point list like specs
        converted = {}
        for damper, rows in per_serial.items():
            if rows and isinstance(rows[0], dict) and "lsl" in rows[0]:
                converted[damper] = [{"lsl": min(item["lsl"], item["usl"]), "usl": max(item["lsl"], item["usl"])} for item in rows]
            else:
                converted[damper] = rows
        per_serial = converted
    return specs, grouped, per_serial

def distance_score(values, specs):

    if values is None: return (999, 999999.0)

    out=0

    norm=0.0

    for v,s in zip(values,specs):

        width=max(s['usl']-s['lsl'], 1e-9)

        if v is None:

            out+=1

            norm+=1_000_000

            continue

        e=max(s['lsl']-v, 0, v-s['usl'])

        out+=int(e>0)

        norm+=(e/width)**2

    return (out, norm)

currents={}; duplicate_audit=[]; source_rows={}

per_serial_specs={}

for name,path in SOURCES:

    specs, grouped, file_specs=read_current(name,path)

    selected={}

    source_rows[name]=sum(map(len,grouped.values()))
    per_serial_specs[name]=file_specs

    for damper, records in grouped.items():

        ranked=sorted(records, key=lambda r: (distance_score(r['values'],specs), r['sourceLine']))

        selected[damper]=ranked[0]

        if len(records)>1:

            duplicate_audit.append({'current':name,'damperId':damper,'keptLine':ranked[0]['sourceLine'],'discardedLines':[r['sourceLine'] for r in ranked[1:]],'candidateScores':[{'line':r['sourceLine'],'outOfSpecPoints':distance_score(r['values'],specs)[0],'normalizedExcessSquared':round(distance_score(r['values'],specs)[1],6)} for r in ranked]})

    currents[name]={'specs':specs,'records':selected,'sourcePath':str(path)}

TWO_IDX=(1,4,7,10)

def _num(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool)

def _limit_ok(spec):
    return bool(spec) and _num(spec.get('lsl')) and _num(spec.get('usl'))

def _eight_complete(damper):
    for current in ('0.03A','1.9A'):
        rec=(currents.get(current) or {}).get('records',{}).get(damper)
        if rec is None:
            return False
        vals=rec.get('values') or []
        specs=per_serial_specs.get(current, {}).get(damper) or currents[current]['specs']
        for i in TWO_IDX:
            value=vals[i] if i < len(vals) else None
            spec=specs[i] if i < len(specs) else {}
            if not _num(value) or not _limit_ok(spec):
                return False
    return True

ids=sorted({damper for current in ('0.03A','1.9A') for damper in (currents.get(current) or {}).get('records',{}) if _eight_complete(damper)})

products=[]; point_rows=[]

for damper in ids:

    per_current={}; all_pass=True; full_failed=0; missing=0; complete_points=0; judged_points=0

    for current, cd in currents.items():

        record=cd['records'].get(damper)
        vals=None if record is None else record.get('values')
        results=[]

        product_specs=per_serial_specs.get(current, {}).get(damper) or cd['specs']

        for i in range(12):

            spec=product_specs[i]

            value = None if vals is None or i >= len(vals) else vals[i]

            if value is None:

                result='missing'; value=None; excess=None; excess_pct=None

            elif not _limit_ok(spec):

                result='no-limit'; excess=None; excess_pct=None

            elif value < spec['lsl']:

                result='below'; excess=spec['lsl']-value; excess_pct=excess/abs(spec['lsl'])*100

            elif value > spec['usl']:

                result='above'; excess=value-spec['usl']; excess_pct=excess/abs(spec['usl'])*100

            else:

                result='pass'; excess=0; excess_pct=0

            results.append({'direction': 'R' if i<6 else 'C','speed':SPEEDS[i%6],'value':value,'lsl':spec['lsl'],'usl':spec['usl'],'result':result,'excess':excess,'excessPct':excess_pct})

            if result in ('below','above'): full_failed+=1; all_pass=False

            if result=='missing': missing+=1
            else:
                judged_points+=1
                if _limit_ok(spec) and _num(value):
                    complete_points+=1

            point_rows.append({'damperId':damper,'current':current,**results[-1]})

        deemed_missing = damper in DEEMED_PASS_MISSING and current == '1.1A' and all(r['result']=='missing' for r in results)

        per_current[current]={'marker': (record or {}).get('marker'),'sourceLine':(record or {}).get('sourceLine'),'results':results,'pass':all(r['result']=='pass' for r in results) or deemed_missing,'deemedPassMissingPoints':len(results) if deemed_missing else 0,'complete':all(r['result']=='pass' or r['result'] in ('below','above') for r in results)}

    two_points=[]

    for current in ['0.03A','1.9A']:

        for di,direction in enumerate(DIRS):

            for speed in [0.131,0.524]:

                idx=(1 if speed==0.131 else 4)+(6 if direction=='C' else 0)

                two_points.append(per_current[current]['results'][idx])

    two_pass=all(r['result']=='pass' for r in two_points)

    def _current_or_empty(current):
        if current in per_current:
            return per_current[current]['results']
        return [{'result':'missing','value':None,'lsl':None,'usl':None} for _ in range(12)]

    two_full_points=[r for current in ['0.03A','1.9A'] for r in _current_or_empty(current)]
    two_full_complete=all(r['result'] in ('pass','below','above') for r in two_full_points)
    two_full_pass=all(r['result']=='pass' for r in two_full_points) if two_full_complete else None

    full_points=[r for current in ['0.03A','1.1A','1.9A'] for r in _current_or_empty(current)]
    full_complete=all(r['result'] in ('pass','below','above') for r in full_points)
    # missing must never be treated as full-pass; deemed-pass path is not used for this eligibility change
    full_pass=all(r['result']=='pass' for r in full_points) if full_complete else None

    products.append({'damperId':damper,'currents':per_current,'twoCurrentTwoSpeedPass':two_pass,'twoCurrentFullSpeedPass':two_full_pass,'fullCurrentFullSpeedPass':full_pass,'twoCurrentFullSpeedComplete':two_full_complete,'fullCurrentFullSpeedComplete':full_complete,'fullFailedPoints':full_failed,'missingPoints':missing,'deemedPassMissingPoints':0})

per_current_summary={}

for current,cd in currents.items():

    pass_n=sum(p['currents'][current]['pass'] for p in products)

    values=[r for p in products for r in p['currents'][current]['results']]

    per_current_summary[current]={'products':len(products),'passProducts':pass_n,'failProducts':len(products)-pass_n,'yieldPct':100*pass_n/len(products),'measuredPoints':sum(r['value'] is not None for r in values),'missingPoints':sum(r['value'] is None for r in values),'deemedPassProducts':sum(p['currents'][current]['deemedPassMissingPoints']>0 for p in products),'failedPointResults':sum(r['result'] in ('below','above') for r in values)}

point_summary=[]

for current,cd in currents.items():

    for i in range(12):

        d='R' if i<6 else 'C'; speed=SPEEDS[i%6]

        vals=[p['currents'][current]['results'][i]['value'] for p in products if p['currents'][current]['results'][i]['value'] is not None]

        res=[p['currents'][current]['results'][i]['result'] for p in products]

        vals_sorted=sorted(vals)

        def quant(q):

            if not vals_sorted:return None

            t=(len(vals_sorted)-1)*q; k=int(t); f=t-k

            return vals_sorted[k]*(1-f)+vals_sorted[min(k+1,len(vals_sorted)-1)]*f

        width=(cd['specs'][i]['usl']-cd['specs'][i]['lsl']) if _limit_ok(cd['specs'][i]) else None
        point_summary.append({'current':current,'direction':d,'speed':speed,'n':len(vals),'missing':res.count('missing')+res.count('no-limit'),'pass':res.count('pass'),'below':res.count('below'),'above':res.count('above'),'lsl':cd['specs'][i]['lsl'],'usl':cd['specs'][i]['usl'],'p10':quant(.1),'q1':quant(.25),'p50':quant(.5),'q3':quant(.75),'p90':quant(.9),'mean':mean(vals) if vals else None,'min':min(vals) if vals else None,'max':max(vals) if vals else None,'p10P90SharePct':(100*(quant(.9)-quant(.1))/width if vals and width else None),'p50PositionPct':(100*(quant(.5)-cd['specs'][i]['lsl'])/width if vals and width else None)})

two_pass=sum(bool(p['twoCurrentTwoSpeedPass']) for p in products)

def _crit_summary(key, complete_key, included):
    complete=[p for p in included if p.get(complete_key)]
    inc=len(included)-len(complete)
    passed=sum(bool(p[key]) for p in complete)
    failed=sum(p[key] is False for p in complete)
    payload={'pass':passed,'fail':failed,'incomplete':inc,'complete':len(complete),'total':len(included)}
    if included:
        payload['yieldPct']=100*passed/len(included)
    else:
        payload['yieldPct']=None
    return payload

two_summary={'pass':two_pass,'fail':len(products)-two_pass,'incomplete':0,'complete':len(products),'total':len(products),'yieldPct':(100*two_pass/len(products) if products else None)}
two_full_summary=_crit_summary('twoCurrentFullSpeedPass','twoCurrentFullSpeedComplete',products)
full_summary=_crit_summary('fullCurrentFullSpeedPass','fullCurrentFullSpeedComplete',products)
two_full_pass=two_full_summary['pass']
full_pass=full_summary['pass']

partial=sum(bool(p['twoCurrentTwoSpeedPass']) and p.get('fullCurrentFullSpeedPass') is False for p in products)

delivery_fail=sum(not p['twoCurrentTwoSpeedPass'] for p in products)

failed_point_total=sum(x['below']+x['above'] for x in point_summary)

user_dispositions=[{'damperId':damper_id,'current':'1.1A','missingPoints':12,'disposition':'deemed_pass','basis':'Explicit user instruction; missing points remain disclosed and are not imputed.'} for damper_id in sorted(DEEMED_PASS_MISSING)]

missing_method=('No missing measurements.' if not any(x['missing'] for x in point_summary) else ('Blank measurements remain missing and are excluded from measured-value statistics. Explicitly authorized deemed-pass products: '+(', '.join(sorted(DEEMED_PASS_MISSING)) if DEEMED_PASS_MISSING else 'none')+'. Missing points remain disclosed and are not imputed.'))

snapshot={'buildStatus':'complete','scope':{'product':PRODUCT_NAME,'batch':'批次/日期从产品编号提取','testScope':'首测/复测标记含义未提供时，所有可解析数据均保留；重复编号依固定择优规则处理。','currentsA':[0.03,1.1,1.9],'directions':['R','C'],'speedsMps':SPEEDS,'productCount':len(products),'expectedDampingPoints':len(products)*36,'measuredDampingPoints':sum(x['n'] for x in point_summary),'missingDampingPoints':sum(x['missing'] for x in point_summary)},'sources':[{'file':p.name,'current':name,'path':str(p),'rawRows':source_rows[name]} for name,p in SOURCES],'method':{'specification':'Each condition uses the Upper and Lower rows supplied in its source file; numeric min/max are treated as LSL/USL so negative compression limits are ordered correctly. Boundary values pass.','duplicateResolution':'For duplicate damper IDs within a current file, retain the row with fewer out-of-spec points; ties use the smaller sum of squared excess normalized by each point tolerance width.','missing':missing_method,'retention':'No documented retest flag or date was supplied; no rows were excluded as retests.','criteria':{'twoCurrentTwoSpeed':'0.03A and 1.9A × R/C × 0.131 and 0.524 m/s = 8 points; all must pass.','twoCurrentFullSpeed':'0.03A and 1.9A × R/C × 6 speeds = 24 points; all must pass.','fullCurrentFullSpeed':'3 currents × R/C × 6 speeds = 36 points; all must pass.'}},'duplicateAudit':duplicate_audit,'summary':{'perCurrent':per_current_summary,'twoCurrentTwoSpeed':two_summary,'twoCurrentFullSpeed':two_full_summary,'fullCurrentFullSpeed':full_summary,'groups':{'fullPass':full_pass,'partial':partial,'deliveryFail':delivery_fail},'failedPointResults':failed_point_total,'aboveUSLPoints':sum(x['above'] for x in point_summary),'belowLSLPoints':sum(x['below'] for x in point_summary)},'points':point_summary,'products':products,'pointResults':point_rows,'userDispositions':user_dispositions}

snapshot['downloadWorkbook'] = ({'file': DOWNLOAD_XLSX.name, 'bytes': len(DOWNLOAD_XLSX_BYTES), 'embedded': True} if DOWNLOAD_XLSX else None)

(OUT/'reviewed.json').write_text(json.dumps(snapshot,ensure_ascii=False,separators=(',',':')),encoding='utf-8')

report_snapshot={k:v for k,v in snapshot.items() if k!='pointResults'}

data=json.dumps(report_snapshot,ensure_ascii=False,separators=(',',':')).replace('</','<\\/')

page=r'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>阻尼力数据分析</title><style>

:root{--ink:#18324b;--muted:#617487;--blue:#245e8a;--teal:#168c8c;--red:#c55252;--amber:#bd7a19;--line:#dce5ec;--soft:#f4f8fb;--white:#fff}*{box-sizing:border-box}body{margin:0;background:#f2f6f9;color:var(--ink);font:15px/1.6 "Microsoft YaHei",Arial,sans-serif}.page{max-width:1440px;margin:auto;padding:28px 34px 60px}.hero{padding:12px 0 16px;border-bottom:2px solid #d8e5ee}.hero h1{font-size:30px;margin:0;color:#173c5c}.scope{margin-top:8px;color:#536a7e;font-size:13px}.nav{position:sticky;top:0;background:#f2f6f9ed;padding:10px 0;z-index:4;border-bottom:1px solid var(--line);display:flex;gap:18px;overflow:auto}.nav a{white-space:nowrap;color:#41627d;text-decoration:none;font-size:13px}.section{padding-top:28px}.section h2{font-size:22px;color:#1e557d;border-bottom:1px solid var(--line);padding-bottom:8px;margin:0 0 14px}.section h3{font-size:16px;color:#29536f;margin:20px 0 6px}.muted{color:var(--muted);font-size:13px}.summary-layout{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,.9fr);gap:18px;align-items:stretch}.summary-left .kpis{grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:0 0 12px}.summary-left .kpi{min-width:0}.summary-chart{height:100%}.summary-chart svg{min-height:0}.summary-chart .note{margin-bottom:0}.kpis{display:grid;grid-template-columns:repeat(5,minmax(130px,1fr));gap:12px;margin:18px 0}.kpi{background:white;border:1px solid var(--line);padding:13px 16px}.kpi label{display:block;color:var(--muted);font-size:12px}.kpi .kpi-primary{display:block;font-size:31px;line-height:1.2;color:#147f76;font-weight:800}.kpi .kpi-primary.neutral{color:#1f5e7d}.kpi .kpi-count{display:block;margin-top:3px;color:#34566f;font-size:16px;line-height:1.3;font-weight:700}.kpi .kpi-detail{display:block;margin-top:2px;color:var(--muted);font-size:11px}.table-wrap{overflow:auto;background:white;border:1px solid var(--line)}table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid #e8eef2;padding:8px 10px;text-align:right;white-space:nowrap}th{background:#edf4f8;color:#31546d;font-weight:700}td:first-child,th:first-child{text-align:left}.left{text-align:left}.pass{color:#16786f}.fail{color:#b54545}.warn{color:#a86918}.tag{padding:2px 7px;border-radius:10px;background:#edf3f7;font-size:11px}.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:#52687a;margin:8px 0}.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:5px}.controls{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:10px 0}.controls select,.controls input,.controls button{border:1px solid #c9d7e1;border-radius:4px;padding:7px 9px;background:white;color:var(--ink)}button{cursor:pointer}.curve-current-tabs{display:inline-flex;gap:6px}.curve-current-tabs button{border:1px solid #c9d7e1;border-radius:18px;padding:7px 13px;background:white;color:#31546d}.curve-current-tabs button.active{background:#168c8c;color:white;border-color:#168c8c}.curve-current-tabs button:disabled{opacity:.42;cursor:not-allowed;background:#edf1f4;color:#8897a3}
.curve-tabs-row{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;padding:0 2px;box-sizing:border-box;}
.curve-side-badge{display:inline-flex;align-items:center;justify-content:center;border:1px solid #168c8c;border-radius:18px;padding:7px 13px;background:#168c8c;color:#fff;font:inherit;font-size:13px;font-weight:700;line-height:1;user-select:none;cursor:default;}
.curve-filters{gap:8px;margin-top:12px}.curve-filters button{border:1px solid #c9d7e1;border-radius:18px;padding:7px 13px;background:white;color:#31546d}.curve-filters button.active{background:#245e8a;color:white;border-color:#245e8a}.curve-filters button[data-curve-filter$="-pass"]{background:#e5f4ed;color:#26724f;border-color:#b9dfcb}.curve-filters button[data-curve-filter$="-pass"].active{background:#287c55;color:white;border-color:#287c55}.curve-filters button[data-curve-filter$="-fail"]{background:#fbeaea;color:#a94444;border-color:#efc1c1}.curve-filters button[data-curve-filter$="-fail"].active{background:#b74343;color:white;border-color:#b74343}.chartbox{position:relative;background:white;border:1px solid var(--line);padding:12px;overflow:visible}.curve-tabs-right{display:inline-flex;align-items:center;gap:8px;flex:0 0 auto;margin-left:auto;}#curveBox .curve-expand-toggle{position:static;right:auto;top:auto;margin-left:0;display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;padding:0;flex:0 0 auto;z-index:auto;appearance:none;cursor:pointer;border:1px solid #174f77;background:#174f77;color:#fff;border-radius:8px;line-height:0;}#curveBox .curve-expand-toggle:hover{background:#0f3e61;border-color:#0f3e61}#curveBox .curve-expand-toggle svg{display:block}#curveBox .curve-expand-toggle.is-expanded,#relaxCurveBox .curve-expand-toggle.is-expanded{width:auto;min-width:32px;height:auto;padding:6px 12px;gap:6px;line-height:1;font:inherit;font-size:13px;font-weight:700;color:#fff;white-space:nowrap;}.curve-exit-mark{font-size:18px;font-weight:800;line-height:1;display:inline-block;}.curve-fs-tools{width:100%;box-sizing:border-box}.curve-tabs-row{position:relative;z-index:7;padding-right:0}.fail-layout{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;align-items:stretch}.fail-card{min-width:0;height:100%;background:#fff;border:1px solid var(--line);border-radius:10px;padding:18px}.fail-card h3{margin:0 0 4px}.current-summary{font-size:12px;margin:8px 0 12px}.current-summary th,.current-summary td{padding:6px 7px;text-align:center}.mini-heat{font-size:12px}.mini-heat th,.mini-heat td{min-width:54px;text-align:center;padding:7px 5px}.mini-heat th:first-child,.mini-heat td:first-child{min-width:112px;text-align:left}.mini-heat tbody tr,.mini-heat tbody td{height:52px}.mini-heat tbody td{vertical-align:middle}.mini-heat .axis{background:#edf4f8;font-weight:600}.mini-heat .cell small{display:block;color:#815c17;font-size:10px;line-height:12px}.contrib-wrap{max-height:720px;overflow:auto}.contrib-wrap thead th{position:sticky;top:0;z-index:1}.contrib-wrap th,.contrib-wrap td{text-align:center;padding:8px 10px}.contrib-wrap th:first-child,.contrib-wrap td:first-child{text-align:left}.curve-detail-panel{margin-top:4px;padding-top:10px;border-top:1px solid #e7edf1}.curve-detail-heading{display:flex;align-items:baseline;gap:12px;margin:0 2px 6px}.curve-detail-heading strong{font-size:14px;color:#31546d;white-space:nowrap}.curve-detail-heading .muted{font-size:12px}.curve-detail-wrap{overflow:auto}.curve-details{min-width:100%}.curve-details th,.curve-details td{padding:6px 6px;text-align:center;min-width:108px}.curve-details th:first-child{min-width:72px}.curve-details th{background:#f5f8fa}.force-pair{display:grid;gap:3px}.force-line{display:flex;align-items:center;justify-content:center;gap:4px;white-space:nowrap;font-size:12px;font-variant-numeric:tabular-nums}.force-standard{color:#111;font-style:italic;font-weight:400}.force-separator{color:#111}.force-value{color:#111;font-weight:700}.force-dir{color:#718294;font-size:11px}.force-deviation{font-weight:700}.force-line.over-high .force-value,.force-line.over-high .force-deviation{color:#9b1b1b;background:#ffd0d0}.force-line.over-low .force-value,.force-line.over-low .force-deviation{color:#6b5a00;background:#fff59a}.force-line.missing .force-value{color:#a86918}.spec-limit-key{display:inline-block;width:26px;border-top:3px dashed #e32626;vertical-align:middle;margin-right:5px}.dev-below{color:#6b5a00}.dev-above{color:#9b1b1b}.curve-expanded{position:fixed;inset:3vh 2vw;z-index:20;box-shadow:0 8px 36px #18324b55}.curve-expanded svg{min-width:1050px}svg{display:block;width:100%;height:auto;min-height:300px}.heat td{min-width:56px;text-align:center;padding:6px}.heat th{min-width:56px;text-align:center}.heat.merged-heat th[rowspan="2"]{min-width:86px}.heat.merged-heat th:first-child,.heat.merged-heat td:first-child{text-align:left;min-width:70px}.heat.merged-heat td:nth-child(2),.heat.merged-heat td:nth-child(3),.heat.merged-heat td:nth-child(4),.heat.merged-heat td:nth-child(5),.heat.merged-heat td:nth-child(6){min-width:82px;text-align:center}.heat .axis{font-weight:600;text-align:left}.heat .cell{font-variant-numeric:tabular-nums}.note{color:#506a7e;font-size:13px;margin:8px 0}.split{display:grid;grid-template-columns:1fr 1fr;gap:18px}.detail{max-height:620px;overflow:auto}.small{font-size:12px}.pill{display:inline-block;padding:1px 7px;border:1px solid var(--line);border-radius:12px;margin-right:4px}.warning{padding:10px 0;color:#685b42}.search{min-width:240px}.hidden{display:none}.footer{margin-top:38px;border-top:1px solid var(--line);padding-top:12px;color:#687e90;font-size:12px}@media(max-width:900px){.page{padding:18px}.fail-layout{grid-template-columns:1fr}.summary-layout{grid-template-columns:1fr}.summary-left .kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.kpis{grid-template-columns:repeat(2,1fr)}.split{grid-template-columns:1fr}.hero h1{font-size:24px}}

.failure-visuals{grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:20px}.failure-visuals .fail-card{padding:22px 24px;display:flex;flex-direction:column}.failure-title{display:flex;align-items:center;gap:7px;font-size:18px!important;color:#172f47!important;margin:0 0 18px!important}.info-mark{display:inline-flex;align-items:center;justify-content:center;width:16px;height:16px;border:1px solid #7d8993;border-radius:50%;font:700 10px/1 Arial;color:#647482}.heat-scroll{overflow-x:auto;padding:4px 0 2px}.point-heat{display:grid;grid-template-columns:minmax(118px,1.35fr) repeat(6,minmax(76px,1fr));gap:8px;min-width:680px;align-items:center}.point-heat .heat-head{padding:6px 4px;text-align:center;color:#4d6578;font-size:13px;font-weight:700;border-radius:8px;background:#e8eef3}.point-heat .heat-corner{text-align:right;padding:6px 14px 6px 4px;background:#e8eef3;color:#4d6578}.point-heat .heat-label{font-weight:700;color:#142d45;white-space:nowrap;border-radius:8px;padding:8px 10px;text-align:right;background:#e8eef3}.point-heat .heat-head.two-axis,.point-heat .heat-label.two-axis{background:#cfe6e1;color:#0d6b68}.point-heat .heat-cell{height:56px;border:0;border-radius:10px;display:flex;align-items:center;justify-content:center;gap:4px;font-size:16px;font-weight:700;color:#111f2d;font-variant-numeric:tabular-nums}.point-heat .heat-cell.hot{color:#fff;text-shadow:0 1px 1px #8b3030}.point-heat .heat-cell small{font-size:9px;font-weight:600;color:inherit}.point-heat .heat-cell.two-point{border:3px solid #18324b}.heat-legend{margin:10px 0 0;color:#697989;font-size:12px;line-height:1.55}.failure-bars{display:grid;gap:10px;margin-top:4px}.failure-bar-row{display:grid;grid-template-columns:minmax(165px,1.45fr) minmax(150px,2.6fr) 48px minmax(100px,.9fr);gap:10px;align-items:center;min-height:37px}.failure-bar-label{font-weight:700;color:#142d45;white-space:nowrap}.failure-bar-zone{height:24px;display:flex;align-items:center}.failure-bar{height:24px;min-width:4px;border-radius:7px;background:#c95a50}.failure-bar-count{font-weight:700;color:#142d45;white-space:nowrap}.failure-bar-share{text-align:right;color:#697989;font-size:12px;white-space:nowrap}.failure-empty{color:#697989;padding:40px 0;text-align:center}@media(max-width:1100px){.failure-bar-row{grid-template-columns:minmax(145px,1.35fr) minmax(110px,2fr) 44px}.failure-bar-share{grid-column:2/4;text-align:left;margin-top:-8px}.point-heat{min-width:620px}}@media(max-width:900px){.failure-visuals{grid-template-columns:1fr}.failure-bar-row{grid-template-columns:minmax(155px,1.2fr) minmax(140px,2fr) 48px minmax(100px,.8fr)}.failure-bar-share{grid-column:auto;text-align:right;margin-top:0}}

#curveBox{border-radius:16px;padding:18px;box-shadow:0 1px 2px #18324b0d}.p50-toggle{border:1px solid #b9c2df!important;border-radius:999px!important;padding:7px 13px!important;background:#eef0fa!important;color:#4e5f94!important;font-weight:700}.p50-toggle.active{background:#5f6fa8!important;border-color:#5f6fa8!important;color:white!important}.solo-selected-toggle{border:1px solid #b9c2df!important;border-radius:999px!important;padding:7px 13px!important;background:#eef0fa!important;color:#4e5f94!important;font-weight:700}.solo-selected-toggle.active{background:#5f6fa8!important;border-color:#5f6fa8!important;color:white!important}.solo-selected-toggle:disabled{opacity:.45;cursor:not-allowed}.curve-details th,.curve-details td{text-align:left!important;vertical-align:top}.curve-details th:first-child{min-width:112px}.curve-details td{min-width:145px}.detail-row-label{display:flex;flex-direction:column;gap:1px;line-height:1.35}.detail-row-label strong{color:#203f58}.detail-row-label span{color:#6c7e8e;font-size:11px}.force-line{justify-content:flex-start!important;gap:5px}.force-standard{min-width:70px}.tolerance-band-key{display:inline-block;width:28px;height:14px;border-radius:7px;background:#dcefee;vertical-align:middle;margin-right:5px}.p50-key{display:inline-block;width:28px;border-top:4px solid #0d8584;vertical-align:middle;margin-right:5px}.product-line-key{display:inline-block;width:28px;border-top:2px solid #7790a0;opacity:.65;vertical-align:middle;margin-right:5px}.curve-expanded{border-radius:16px;background:#fff}.curve-expanded .curve-detail-panel{background:#fff}

:root{--card-radius:16px;--control-radius:999px}.kpi,.table-wrap,.fail-card,.chartbox{border-radius:var(--card-radius)}.failure-visuals{gap:18px}.failure-visuals .fail-card{padding:18px}.failure-title{font-size:16px!important;line-height:1.45;margin:0 0 14px!important}.point-heat{grid-template-columns:minmax(106px,1.25fr) repeat(6,minmax(58px,1fr));gap:7px;min-width:0}.point-heat .heat-head{padding:0 3px 8px;font-size:12px}.point-heat .heat-corner{padding-right:10px}.point-heat .heat-label{font-size:13px}.point-heat .heat-cell{height:52px;border-radius:12px;font-size:15px}.failure-bars{gap:8px}.failure-bar-row{grid-template-columns:minmax(155px,1.45fr) minmax(140px,2.6fr) 44px minmax(96px,.9fr);gap:8px;min-height:35px}.failure-bar-label,.failure-bar-count{font-size:13px}.failure-bar-zone,.failure-bar{height:22px}.failure-bar{border-radius:7px}.curve-current-tabs button,.curve-filters button{border-radius:var(--control-radius)}#distribution,#products,.nav a[href="#distribution"],.nav a[href="#products"]{display:none!important}@media(max-width:1100px){.point-heat{min-width:590px}}@media(max-width:900px){.curve-details td{min-width:135px}}


.curve-stage{position:relative;}
.curve-inframe-controls,.relax-inframe-controls{
  position:static;z-index:6;
  display:flex;gap:8px;align-items:center;flex-wrap:wrap;
  background:transparent;box-shadow:none;
}
#curveBox,#relaxCurveBox{position:relative;padding-top:8px;}
.curve-svg-title{display:none;}
.curve-filters{display:flex;flex-wrap:wrap;align-items:center;position:relative;z-index:9;}.curve-toolbar-actions{display:inline-flex;align-items:center;gap:8px;margin-left:auto;flex:0 0 auto;position:relative;z-index:10;}.curve-copy-btn,.other-measure-btn{position:relative;z-index:11;appearance:none;cursor:pointer;border:1px solid #174f77;background:#174f77;color:#fff;font:inherit;font-size:13px;font-weight:700;padding:6px 12px;border-radius:999px}.curve-copy-btn:hover,.other-measure-btn:hover{background:#0f3e61}.other-measures-entry{margin:12px 0 8px;text-align:left;display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px}.other-measures-status{margin:0;color:#174f77;font-size:15px;line-height:1.6;font-weight:800}.other-measures-panel{flex:1 0 100%;margin:10px 0 0}.other-measure-caption{margin:14px 0 6px;color:#31546d;font-size:13px;font-weight:700}.selected-measure-caption{margin:0 2px 8px;color:#31546d;font-size:13px;font-weight:700;line-height:1.5}.selected-measure-caption[hidden]{display:none}.other-measure-caption:first-child{margin-top:0}.other-measures-panel .curve-detail-wrap{margin:0 0 14px}#curveStage.curve-expanded,#relaxCurveStage.curve-expanded{
  position:fixed;inset:16px;z-index:40;
  background:#fff;border:1px solid var(--line,#d5e1e9);
  border-radius:16px;padding:16px;
  display:flex;flex-direction:column;overflow:hidden;
  box-shadow:0 8px 36px #18324b55;
}
#curveStage.curve-expanded .curve-filters,#relaxCurveStage.curve-expanded .curve-filters{
  flex:0 0 auto;position:relative;z-index:23;background:transparent;box-shadow:none;
}
#curveStage.curve-expanded #curveBox,#relaxCurveStage.curve-expanded #relaxCurveBox{
  border-radius:0;flex:1 1 auto;min-height:0;overflow:auto;
}
.curve-exit-full{display:none !important;}
.curve-zoom-tools{display:none;position:absolute;right:148px;top:10px;z-index:22;gap:8px;align-items:center;background:transparent;box-shadow:none;}
#curveStage.curve-expanded .curve-zoom-tools,#relaxCurveStage.curve-expanded .curve-zoom-tools{display:inline-flex;}
.curve-zoom-tools button{border:1px solid #c9d7e1;border-radius:18px;padding:7px 13px;background:#fff;color:#31546d;font-weight:700;cursor:pointer;}
.curve-zoom-tools button.active,.curve-zoom-tools button[aria-pressed="true"]{background:#168c8c;color:#fff;border-color:#168c8c;}
#curveBox.is-panning,#relaxCurveBox.is-panning{cursor:grab;}
#curveBox.is-panning:active,#relaxCurveBox.is-panning:active{cursor:grabbing;}
.curve-fs-bar{display:flex;flex-direction:column;align-items:stretch;gap:6px;width:100%;flex:0 0 auto;padding:0 0 8px;box-sizing:border-box;position:relative;z-index:6;background:transparent;box-shadow:none;}.curve-fs-tools{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-height:36px;}
.curve-fs-title{display:block;text-align:center;font-size:16px;font-weight:700;color:#31546d;line-height:1.3;padding:2px 8px 0;}#curveStage #curveChartTitle{display:none;}
#curveStage.curve-expanded .curve-fs-bar,#relaxCurveStage.curve-expanded .curve-fs-bar{
  display:flex;flex-direction:column;align-items:stretch;gap:6px;flex:0 0 auto;width:100%;
  min-height:0;padding:8px 0 10px 0;box-sizing:border-box;
  position:sticky;top:0;z-index:30;background:transparent;box-shadow:none;
}
#curveStage.curve-expanded .curve-inframe-controls,#relaxCurveStage.curve-expanded .relax-inframe-controls{
  position:static;left:auto;right:auto;top:auto;transform:none;
  flex:1 1 auto;max-width:none;flex-wrap:wrap;
}
#curveStage.curve-expanded .curve-fs-tools,#relaxCurveStage.curve-expanded .curve-fs-tools{display:flex;align-items:center;gap:8px;flex-wrap:wrap;}
#curveStage.curve-expanded .curve-fs-title,#relaxCurveStage.curve-expanded .curve-fs-title{
  display:block;flex:0 0 auto;min-width:0;text-align:center;
  font-size:16px;font-weight:700;color:#31546d;line-height:1.3;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap;pointer-events:none;
}
#curveStage.curve-expanded .curve-zoom-tools,#relaxCurveStage.curve-expanded .curve-zoom-tools{
  display:inline-flex;position:static;right:auto;top:auto;flex:0 0 auto;
}
#curveStage.curve-expanded .curve-expand-toggle,#relaxCurveStage.curve-expanded .curve-expand-toggle{
  position:static;flex:0 0 auto;
}
#curveStage.curve-expanded #curveBox,#relaxCurveStage.curve-expanded #relaxCurveBox{padding-top:8px;}
#curveStage.curve-expanded .curve-svg-title,#relaxCurveStage.curve-expanded .curve-svg-title{display:none;}
#curveStage.curve-expanded #curvePicked,#relaxCurveStage.curve-expanded #relaxCurvePicked{display:none;}
#curveStage.curve-expanded .serial-batch-host,
#curveStage.curve-expanded .serial-filter-label,
#curveStage.curve-expanded .serial-search-btn,
#curveStage.curve-expanded .serial-batch-box,
#curveStage.curve-expanded .serial-batch-panel,
#curveStage.curve-expanded .serial-batch-status,
#curveStage.curve-expanded .serial-curve-gallery,
#curveStage.curve-expanded #downloadFilteredData,
#curveStage.curve-expanded .download-filtered-button,
#relaxCurveStage.curve-expanded .serial-batch-host,
#relaxCurveStage.curve-expanded .serial-filter-label,
#relaxCurveStage.curve-expanded .serial-search-btn,
#relaxCurveStage.curve-expanded .serial-batch-box,
#relaxCurveStage.curve-expanded .serial-batch-panel,
#relaxCurveStage.curve-expanded .serial-batch-status,
#relaxCurveStage.curve-expanded .serial-curve-gallery,
#relaxCurveStage.curve-expanded .download-filtered-button{
  display:none !important;
}
body.curve-is-full{overflow:hidden;}
.curve-detail-wrap{overflow:auto;max-height:none;}
.force-line.over-high .force-value,.force-line.over-high .force-deviation,.over-high{color:#9b1b1b;background:#ffd0d0}.force-line.over-low .force-value,.force-line.over-low .force-deviation,.over-low{color:#6b5a00;background:#fff59a}.curve-tone-legend{display:inline-flex;gap:8px;align-items:center;margin-left:10px;flex-wrap:wrap;vertical-align:middle}.curve-tone-legend .tone-swatch{display:inline-block;padding:1px 7px;border-radius:3px;font-weight:700}</style></head><body><main class="page"><header class="hero"><h1 id="unitTitle"></h1><p class="scope" id="scope"></p></header>

<section class="section" id="summary"><h2>1. 数据摘要</h2><div class="summary-layout"><div class="summary-left"><div class="kpis" id="kpis"></div><p class="note" id="sumline"></p><p class="note" id="dispositionNote"></p></div><div class="summary-right"><div class="chartbox summary-chart"><svg id="composition" viewBox="0 0 640 252" role="img" aria-label="全部样品、全电全速和两电两速合格统计"></svg><div class="legend"><span><i class="dot" style="background:#168c8c"></i>合格</span><span><i class="dot" style="background:#c55252"></i>不合格</span></div><p class="note">全电全速不合格53件中，25件两电两速合格，28件两项口径均不合格。</p></div></div></div></section>

<section class="section" id="failures"><h2>2. 阻尼力测量点异常分布、异常占比</h2><div class="fail-layout failure-visuals"><div class="fail-card"><h3 class="failure-title">36个测点异常支数 <span class="info-mark" title="格内数字为对应电流、方向、速度下的异常产品数；颜色越深，异常数越多。深色边框标出两电两速判定点（0.03A、1.9A × 0.131、0.524 m/s）。">i</span></h3><div class="heat-scroll" id="heatmap"></div></div><div class="fail-card"><h3 class="failure-title">阻尼力测点不良贡献TOP10 <span class="info-mark" title="按异常点数从高到低排列；占比为该工况异常点数占全部异常点数的比例。">i</span></h3><div id="topFailures"></div></div></div><div id="contribTopPoints"></div></section>

<section class="section" id="curves"><h2>3. 阻尼力曲线</h2><p class="muted">红虚线为规格上下限。P50、P10–P90 按六速度归一后取中位数；超出 0%–100% 表示 P50 已超公差带。点击曲线查看明细。</p><div class="curve-stage" id="curveStage"><div class="controls curve-filters" role="group" aria-label="产品合格结果筛选"><button type="button" class="active" data-curve-filter="all" aria-pressed="true">全部</button><button type="button" data-curve-filter="two-pass" aria-pressed="false">OK（两电两速）</button><button type="button" data-curve-filter="two-fail" aria-pressed="false">NG（两电两速）</button><button type="button" data-curve-filter="two-full-pass" aria-pressed="false">OK（两电全速）</button><button type="button" data-curve-filter="two-full-fail" aria-pressed="false">NG（两电全速）</button><button type="button" data-curve-filter="full-pass" aria-pressed="false">OK（全电全速）</button><button type="button" data-curve-filter="full-fail" aria-pressed="false">NG（全电全速）</button><span id="curveFilterCount" class="muted"></span></div><div class="chartbox" id="curveBox"><div class="curve-fs-bar"><span class="curve-fs-title" id="curveChartTitle"></span><div class="curve-tabs-row"><div class="curve-current-tabs" role="group" aria-label="曲线电流选择"><button type="button" data-curve-current="0.03A" aria-pressed="false">0.03A</button><button type="button" class="active" data-curve-current="1.1A" aria-pressed="true">1.1A</button><button type="button" data-curve-current="1.9A" aria-pressed="false">1.9A</button></div><div class="curve-tabs-right"><button id="expandCurve" class="curve-expand-toggle" type="button" title="放大曲线并横向查看" aria-label="放大曲线并横向查看"><svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" focusable="false"><circle cx="10" cy="10" r="6.2" fill="none" stroke="currentColor" stroke-width="2"></circle><line x1="14.6" y1="14.6" x2="20.2" y2="20.2" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"></line><line x1="10" y1="7.1" x2="10" y2="12.9" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"></line><line x1="7.1" y1="10" x2="12.9" y2="10" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"></line></svg></button><span class="curve-side-badge" id="curveSideBadge" role="status">后减</span></div></div><div class="curve-fs-tools"><div class="curve-inframe-controls"><button id="toggleP50" class="p50-toggle active" type="button" aria-pressed="true">隐藏 P50</button><button id="toggleSoloSelected" class="solo-selected-toggle" type="button" aria-pressed="false" disabled>仅看当前选定件</button><span id="curvePicked" class="muted">点击曲线查看产品明细</span></div><div class="curve-zoom-tools" id="curveZoomTools"><button type="button" id="curveZoomOut">缩小</button><button type="button" id="curveZoomIn">放大</button><button type="button" id="curveZoomReset">还原</button><button type="button" id="curvePanHand" aria-pressed="false">小手</button></div></div></div><button type="button" class="curve-exit-full" id="exitCurveFull" hidden>退出全屏</button><svg id="curve" viewBox="0 0 1100 774" role="img" aria-label="筛选产品的复原与压缩阻尼力曲线"></svg><div class="curve-detail-panel"><div class="curve-detail-heading"><strong>所选产品测量明细</strong><span class="muted" id="curveDetailIntro">点击曲线后显示；先列复原，再列压缩，速度点横向排列。</span><span class="curve-tone-legend" aria-label="颜色示意"><span class="tone-swatch over-high">↑ 超上限</span><span class="tone-swatch over-low">↓ 超下限</span></span></div><p class="selected-measure-caption" id="selectedMeasureMeta" hidden></p><div class="curve-detail-wrap"><table class="curve-details"><thead><tr><th>电流 / 方向</th><th>0.052 m/s</th><th>0.131 m/s</th><th>0.262 m/s</th><th>0.393 m/s</th><th>0.524 m/s</th><th>1.048 m/s</th></tr></thead><tbody id="curveDetail"></tbody></table></div></div></div></div><!--curve-stage-end--><div class="legend"><span><i class="product-line-key"></i>产品实测曲线（颜色区分产品，可点击）</span><span><i class="spec-limit-key"></i>规格上限 / 下限</span><span><i class="p50-key"></i>所选产品中位数 P50（中间值，可开关，线条统一青绿色）</span><span><b class="dev-below">↓</b> 超下限</span><span><b class="dev-above">↑</b> 超上限</span><span>○ 实测点</span><span><i style="display:inline-block;width:28px;height:16px;vertical-align:middle;border-radius:8px;background:#fff2c9;margin-right:5px"></i>两电两速速度点（仅0.03A和1.9A参与判定）</span></div><div class="other-measures-entry" id="otherMeasuresEntry"><p class="other-measures-status" id="otherMeasuresStatus"></p><button type="button" id="viewOtherMeasures" class="other-measure-btn" hidden>查看其他次测量</button><div id="otherMeasuresPanel" class="other-measures-panel" hidden></div></div><p class="note">图内位置说明：P50公差带位置按0%–&lt;20%靠近下限、20%–&lt;40%位于公差带偏下区域、40%–60%位于公差带中部、&gt;60%–80%位于公差带偏上区域、&gt;80%–100%靠近上限；低于0%或高于100%表示P50已超出公差带。P10–P90带宽占比≤25%为一致性优秀、&gt;25%–40%为较好、&gt;40%–60%为一般、&gt;60%为较差。上述文字只描述位置与集中程度，不代表产品合格结论，也不替代Cp/Cpk判定。</p></section>

<section class="section" id="distribution"><h2>4. 分布统计</h2><p class="muted">P10–P90表示中间80%读数的跨度；占公差带比例越高，读数分散度越大。Q1–Q3覆盖中间50%，用于描述集中程度，不是规格区间。</p><div class="controls"><label>电流 <select id="distCurrent"></select></label><label>方向 <select id="distDirection"><option value="all">复原 + 压缩</option><option value="R">复原</option><option value="C">压缩</option></select></label></div><div class="table-wrap"><table><thead><tr><th>方向</th><th>速度 m/s</th><th>有效 n</th><th>缺失</th><th>超差数</th><th>规格下限</th><th>规格上限</th><th>P10</th><th>Q1</th><th>P50</th><th>Q3</th><th>P90</th><th>P10–P90/公差</th></tr></thead><tbody id="distTable"></tbody></table></div></section>

<section class="section" id="products"><h2>5. 产品明细</h2><p class="muted">选择“仅看不合格”可快速定位需要复核的样品；展开产品可查看各电流、方向、速度读数及超差量。</p><div class="controls"><input id="search" class="search" placeholder="搜索产品编号"><label><input type="checkbox" id="failOnly" checked> 仅看不合格</label><span id="productCount" class="muted"></span></div><div class="table-wrap detail"><table><thead><tr><th>产品编号</th><th>两电两速</th><th>全电全速</th><th>超差点数</th><th>缺失点数</th><th>读数详情</th></tr></thead><tbody id="productTable"></tbody></table></div></section>

<section class="section" id="other-notes"><h2>5. 测量错误风险产品清单</h2><div id="continuousRisk"></div></section><footer class="footer"></footer></main><script>const D=__DATA__;

window.absForceTone=window.absForceTone||((v,a,b)=>{if(v==null||v===''||a==null||b==null)return '';const f=Math.abs(Number(v)),hi=Math.max(Math.abs(Number(a)),Math.abs(Number(b))),lo=Math.min(Math.abs(Number(a)),Math.abs(Number(b)));if(!Number.isFinite(f)||!Number.isFinite(hi)||!Number.isFinite(lo))return '';if(f>hi)return 'over-high';if(f<lo)return 'over-low';return '';});
const $=s=>document.querySelector(s), fmt=n=>n==null?'—':Number(n).toLocaleString('zh-CN',{maximumFractionDigits:1}), pct=n=>n==null||n===undefined?'—':Number(n).toFixed(2)+'%',critText=(s,total)=>{const inc=(s&&s.incomplete)||0,pass=s?s.pass:0,fail=s?s.fail:0,n=total||0;if(!n)return {primary:'-',count:'-',html:'-',inc,pass,fail};const rate=(s&&s.yieldPct!=null)?s.yieldPct:(100*pass/n);const html=`合格 ${pass}/${n}（${pct(rate)}）`+(inc?`；数据不完整 ${inc} 只`:'');return {primary:pct(rate),count:`${pass}/${n}`+(inc?` · 数据不完整 ${inc}`:''),html,inc,pass,fail};}, currs=Object.keys(D.summary.perCurrent), prod=D.products, pts=D.points;

$('#scope').textContent=`${D.scope.product} · ${D.scope.productCount} 个唯一编号 · 3档电流 · 复原/压缩 · 6个速度 · 仅含可解析阻尼力读数`;

$('#unitTitle').textContent=D.scope.product==='前减振器'?'前减':'后减';const failedPointPct=D.scope.expectedDampingPoints?100*D.summary.failedPointResults/D.scope.expectedDampingPoints:0;const kpis=[{label:'样品数',primary:D.scope.productCount,detail:'唯一产品编号',neutral:true},{label:'全电全速合格',primary:critText(D.summary.fullCurrentFullSpeed,D.scope.productCount).primary,count:critText(D.summary.fullCurrentFullSpeed,D.scope.productCount).count},{label:'两电两速合格',primary:pct(D.summary.twoCurrentTwoSpeed.yieldPct),count:`${D.summary.twoCurrentTwoSpeed.pass}/${D.scope.productCount}`},{label:'超差测量点',primary:pct(failedPointPct),count:`${D.summary.failedPointResults}/${D.scope.expectedDampingPoints}`,detail:`低于下限 ${D.summary.belowLSLPoints} · 高于上限 ${D.summary.aboveUSLPoints}`},{label:'缺失测点',primary:D.scope.missingDampingPoints,count:`总测量点 ${D.scope.expectedDampingPoints}`,neutral:true}];$('#kpis').innerHTML=kpis.map(x=>`<div class="kpi"><label>${x.label}</label><strong class="kpi-primary${x.neutral?' neutral':''}">${x.primary}</strong>${x.count?`<span class="kpi-count">${x.count}</span>`:''}${x.detail?`<small class="kpi-detail">${x.detail}</small>`:''}</div>`).join('');$('#sumline').textContent=`全电全速合格 ${D.summary.groups.fullPass} 件；两电两速通过但全电全速未通过 ${D.summary.groups.partial} 件；两电两速未通过 ${D.summary.groups.deliveryFail} 件。`;$('[id=dispositionNote]').textContent=D.userDispositions.length?`按用户判定，${D.userDispositions[0].damperId} 的 1.1A 全部12点缺测视同合格；缺测仍单独披露，不作为实测值参与分布统计。`:'';

const total=D.scope.productCount, plotX=116, plotW=492, barH=42;const rows=[{label:'全部样品',segments:[{n:total,color:'#54748d',text:`${total}件 · 100.0%`}]},{label:'全电全速',segments:(()=>{const s=D.summary.fullCurrentFullSpeed,inc=s.incomplete||0;const segs=[{n:s.pass,color:'#168c8c',text:inc?`合格 ${s.pass}`:`合格 ${s.pass} · ${(s.yieldPct||0).toFixed(1)}%`},{n:s.fail,color:'#c55252',text:inc?`不合格 ${s.fail}`:`${s.fail} · ${(100*s.fail/total).toFixed(1)}%`}];if(inc)segs.push({n:inc,color:'#8a8f96',text:`数据不完整 ${inc}`});return segs;})()},{label:'两电两速',segments:[{n:D.summary.twoCurrentTwoSpeed.pass,color:'#168c8c',text:`合格 ${D.summary.twoCurrentTwoSpeed.pass} · ${D.summary.twoCurrentTwoSpeed.yieldPct.toFixed(1)}%`},{n:D.summary.twoCurrentTwoSpeed.fail,color:'#c55252',text:`${D.summary.twoCurrentTwoSpeed.fail} · ${(100*D.summary.twoCurrentTwoSpeed.fail/total).toFixed(1)}%`}]}];let bars=`<text x="${plotX}" y="22" fill="#31546d" font-size="14">件数与占总数比例</text>`;for(let i=0;i<rows.length;i++){const row=rows[i],y=42+i*68;bars+=`<text x="14" y="${y+barH/2+4}" fill="#31546d" font-size="13" font-weight="700">${row.label}</text>`;let x=plotX;for(const seg of row.segments){const w=plotW*seg.n/total;bars+=`<rect x="${x}" y="${y}" width="${w}" height="${barH}" fill="${seg.color}"/><text x="${x+w/2}" y="${y+26}" text-anchor="middle" fill="white" font-size="${w<100?10:12}" font-weight="700">${seg.text}</text>`;x+=w}}$('#composition').innerHTML=bars;$('.summary-chart .note').textContent=`全电全速不合格${D.summary.fullCurrentFullSpeed.fail}件中，${D.summary.groups.partial}件两电两速合格，${D.summary.groups.deliveryFail}件两项口径均不合格。`;

$('#distCurrent').innerHTML=currs.map(c=>`<option value=\"${c}\">${c}</option>`).join('');let curveCurrent='1.1A',selectedCurveId=null,curveSoloSelected=false,curveFilter='all',showP50=true;const filteredCurveProducts=()=>prod.filter(p=>curveFilter==='two-pass'?p.twoCurrentTwoSpeedPass:curveFilter==='two-fail'?!p.twoCurrentTwoSpeedPass:curveFilter==='two-full-pass'?p.twoCurrentFullSpeedPass:curveFilter==='two-full-fail'?p.twoCurrentFullSpeedPass===false:curveFilter==='full-pass'?p.fullCurrentFullSpeedPass:curveFilter==='full-fail'?p.fullCurrentFullSpeedPass===false:true);

function renderHeat(){

  const speeds=[.052,.131,.262,.393,.524,1.048],maxFail=Math.max(1,...D.points.map(p=>p.below+p.above));

  let heat=`<div class="point-heat"><div class="heat-head heat-corner">速度 m/s</div>${speeds.map(v=>`<div class="heat-head${(v===.131||v===.524)?' two-axis':''}">${v}</div>`).join('')}`;

  for(const c of currs){

    for(const d of ['R','C']){

      const currentLabel=`${Number.parseFloat(c).toFixed(2)}A`,directionLabel=d==='R'?'复原':'压缩';

      const twoCurrent=(c==='0.03A'||c==='1.9A');
      heat+=`<div class="heat-label${twoCurrent?' two-axis':''}">${currentLabel} · ${directionLabel}</div>`;

      for(const p of D.points.filter(x=>x.current===c&&x.direction===d).sort((a,b)=>a.speed-b.speed)){

        const failures=p.below+p.above,missing=p.missing,intensity=failures/maxFail,alpha=.055+intensity*.78,hot=intensity>=.44,zero=failures===0;

        const twoPoint=(c==='0.03A'||c==='1.9A')&&(p.speed===.131||p.speed===.524);
        heat+=`<div class="heat-cell${hot?' hot':''}${twoPoint?' two-point':''}" title="${twoPoint?'两电两速判定点。':''}异常${failures}（低于下限${p.below}、高于上限${p.above}），缺失${missing}，有效n=${p.n}" style="background:${zero?'#edf6f4':`rgba(197,82,82,${alpha.toFixed(3)})`}"><span>${failures}</span>${missing?`<small>+${missing}缺</small>`:''}</div>`;

      }

    }

  }

  $('#heatmap').innerHTML=heat+'</div><p class="heat-legend">坐标轴已加底纹；绿色底纹标出两电两速的电流（0.03A、1.9A 的复原与压缩）与速度（0.131、0.524 m/s）。深色边框为对应的 8 个判定点，其余格子不加边框。</p>';

  const contributions=D.points.filter(p=>p.below+p.above>0).sort((a,b)=>(b.below+b.above)-(a.below+a.above)||a.current.localeCompare(b.current)||a.direction.localeCompare(b.direction)||a.speed-b.speed).slice(0,10);

  if(!contributions.length){$('#topFailures').innerHTML='<div class="failure-empty">本批次没有异常测点。</div>';return}

  const maxN=Math.max(...contributions.map(p=>p.below+p.above));

  $('#topFailures').innerHTML=`<div class="failure-bars">${contributions.map(p=>{const n=p.below+p.above,share=100*n/Math.max(1,D.summary.failedPointResults),width=100*n/maxN,label=`${Number.parseFloat(p.current).toFixed(2)}A · ${p.direction==='R'?'复原':'压缩'} · ${p.speed}m/s`;return `<div class="failure-bar-row" title="${label}：异常${n}点，占全部异常${share.toFixed(1)}%"><div class="failure-bar-label">${label}</div><div class="failure-bar-zone"><div class="failure-bar" style="width:${width.toFixed(1)}%"></div></div><div class="failure-bar-count">${n}点</div><div class="failure-bar-share">占全部异常 ${share.toFixed(1)}%</div></div>`}).join('')}</div>`;

};renderHeat();


const measurementSources=()=>{
  try{
    if(window.parent&&window.parent!==window&&Array.isArray(window.parent.reportMeasurementSources))
      return window.parent.reportMeasurementSources;
  }catch(error){}
  return window.reportMeasurementSources||[];
};
const sameSerial=(a,b)=>{
  const x=String(a||'').replace(/：/g,':').trim().toLowerCase();
  const y=String(b||'').replace(/：/g,':').trim().toLowerCase();
  return x&&y&&(x===y||x.includes(y)||y.includes(x));
};
const otherMeasureSessions=(sn)=>{
  const rows=measurementSources().filter(r=>sameSerial(r.serial,sn));
  const groups=new Map();
  for(const r of rows){
    const key=(r.file&&String(r.file))||[r.device||'',r.time||'',r.family||''].join('\t');
    if(!groups.has(key)) groups.set(key,{file:r.file,device:r.device,time:r.time,family:r.family,records:[],selected:false});
    const g=groups.get(key);
    g.records.push(r);
    if(r.selected===true) g.selected=true;
  }
  const others=[...groups.values()].filter(g=>!g.selected);
  others.sort((a,b)=>String(a.time||'').localeCompare(String(b.time||''),'zh'));
  return others;
};

const selectedMeasureSession=(sn)=>{
  const rows=measurementSources().filter(r=>sameSerial(r.serial,sn));
  const groups=new Map();
  for(const r of rows){
    const key=(r.file&&String(r.file))||[r.device||'',r.time||'',r.family||''].join('\t');
    if(!groups.has(key)) groups.set(key,{file:r.file,device:r.device,time:r.time,family:r.family,records:[],selected:false});
    const g=groups.get(key);
    g.records.push(r);
    if(r.selected===true){
      g.selected=true;
      if(r.time) g.time=r.time;
      if(r.device) g.device=r.device;
    }
  }
  const selected=[...groups.values()].filter(g=>g.selected);
  return selected[0]||null;
};
const updateSelectedMeasureMeta=()=>{
  const el=$('#selectedMeasureMeta');
  if(!el)return;
  if(!selectedCurveId){
    el.hidden=true;
    el.textContent='';
    return;
  }
  const session=selectedMeasureSession(selectedCurveId);
  const time=(session&&session.time)||'—';
  const device=(session&&session.device)||'—';
  el.textContent='测量时间：'+time+'　设备：'+device;
  el.hidden=false;
};
const renderOtherMeasureTable=(session)=>{
  const speeds=[.052,.131,.262,.393,.524,1.048];
  const currents=['0.03A','1.1A','1.9A'];
  const byCurrent={};
  for(const rec of session.records||[]) if(rec.current) byCurrent[rec.current]=rec;
  const used=currents.filter(c=>byCurrent[c]).concat(Object.keys(byCurrent).filter(c=>!currents.includes(c)));
  const list=used.length?used:currents;
  const detailRows=['R','C'].flatMap(dir=>list.map(cur=>({cur,dir})));
  const pointAt=(rec,dir,speed)=>{
    if(!rec) return {value:null,lsl:null,usl:null,excess:null,tone:''};
    const idx=speeds.indexOf(speed);
    const pos=idx<0?-1:(dir==='R'?idx:idx+6);
    const values=rec.values||[];
    const bands=(rec.bands&&(rec.bands[rec.current]||rec.bands[String(rec.current)]))||[];
    const spec=pos>=0&&bands[pos]?bands[pos]:{};
    const value=pos>=0&&pos<values.length?values[pos]:null;
    const lsl=spec.lsl??spec.LSL??spec.lower??null;
    const usl=spec.usl??spec.USL??spec.upper??null;
    const f=(value==null||value==='')?null:Math.abs(Number(value));
    const lo=(lsl==null||usl==null)?null:Math.min(Math.abs(Number(lsl)),Math.abs(Number(usl)));
    const hi=(lsl==null||usl==null)?null:Math.max(Math.abs(Number(lsl)),Math.abs(Number(usl)));
    let excess=null, tone='';
    if(f!=null&&Number.isFinite(f)&&lo!=null&&hi!=null){
      if(f>hi){tone='over-high';excess=f-hi;}
      else if(f<lo){tone='over-low';excess=lo-f;}
    }
    return {value,lsl,usl,excess,tone};
  };
  const body=detailRows.map(({cur,dir})=>`<tr><th><div class="detail-row-label"><strong>${cur}</strong><span>${dir==='R'?'复原':'压缩'}</span></div></th>${speeds.map(speed=>{
    const r=pointAt(byCurrent[cur],dir,speed);
    const tone=r.tone||((window.absForceTone&&window.absForceTone(r.value,r.lsl,r.usl))||'');
    const dev=tone==='over-low'?`↓${fmt(r.excess)}`:tone==='over-high'?`↑${fmt(r.excess)}`:'';
    const missing=(r.value==null||r.value==='');
    const value=missing?'缺测':fmt(r.value);
    const tip=missing?`${cur} ${dir==='R'?'复原':'压缩'} ${speed}m/s：${value}`:`${cur} ${dir==='R'?'复原':'压缩'} ${speed}m/s：实测${fmt(r.value)}N，规格${fmt(r.lsl)}–${fmt(r.usl)}N${dev?`，${tone==='over-low'?'低于下限':'高于上限'}${fmt(r.excess)}N`:''}`;
    return `<td><div class="force-line ${missing?'missing':tone}" title="${tip}"><span class="force-standard">[${fmt(r.lsl)}–${fmt(r.usl)}]</span><span class="force-separator">/</span><span class="force-value">${value}</span>${dev?`<span class="force-deviation">${dev}</span>`:''}</div></td>`;
  }).join('')}</tr>`).join('');
  const time=session.time||'—';
  const device=session.device||'—';
  return `<p class="other-measure-caption">测量时间：${time}　设备：${device}</p><div class="curve-detail-wrap"><table class="curve-details"><thead><tr><th>电流 / 方向</th><th>0.052 m/s</th><th>0.131 m/s</th><th>0.262 m/s</th><th>0.393 m/s</th><th>0.524 m/s</th><th>1.048 m/s</th></tr></thead><tbody>${body}</tbody></table></div>`;
};
let otherMeasuresOpen=false;
const updateOtherMeasureButton=()=>{
  const status=$('#otherMeasuresStatus');
  const btn=$('#viewOtherMeasures');
  const panel=$('#otherMeasuresPanel');
  if(!status||!btn||!panel)return;
  if(!selectedCurveId){
    status.textContent='点击上方曲线选择一只产品后，这里显示是否有其他次测量。';
    btn.hidden=true;
    panel.hidden=true;
    panel.innerHTML='';
    otherMeasuresOpen=false;
    window.notifyParentFit?.();
    return;
  }
  const sessions=otherMeasureSessions(selectedCurveId);
  if(!sessions.length){
    status.textContent='';
    btn.hidden=true;
    panel.hidden=true;
    panel.innerHTML='';
    otherMeasuresOpen=false;
    window.notifyParentFit?.();
    return;
  }
  status.textContent=`另有 ${sessions.length} 次其他测量`;
  btn.hidden=false;
  btn.textContent='查看其他次测量';
  btn.setAttribute('aria-expanded',otherMeasuresOpen?'true':'false');
  if(otherMeasuresOpen){
    panel.hidden=false;
    panel.innerHTML=sessions.map(renderOtherMeasureTable).join('');
  }else{
    panel.hidden=true;
  }
  window.notifyParentFit?.();
};
const toggleOtherMeasures=()=>{
  if(!selectedCurveId)return;
  if(!otherMeasureSessions(selectedCurveId).length)return;
  otherMeasuresOpen=!otherMeasuresOpen;
  updateOtherMeasureButton();
};
const copyCurveGraphic=async()=>{
  const svg=$('#curve');
  if(!svg) throw new Error('没有可复制的曲线');
  const pickedText=($('#curvePicked')?.textContent||'').trim();
  const picked=/^已选产品/.test(pickedText)?pickedText:'';
  const clone=svg.cloneNode(true);
  if(!clone.getAttribute('xmlns')) clone.setAttribute('xmlns','http://www.w3.org/2000/svg');
  clone.querySelectorAll('.curve-svg-title,button,foreignObject,.curve-zoom-tools,.curve-exit-full,.curve-expand-toggle,#curveZoomReset,#curveZoomIn,#curveZoomOut,#curvePanHand').forEach(el=>el.remove());
  const vb=(clone.getAttribute('viewBox')||'').trim().split(/[\s,]+/).map(Number);
  const svgW=Math.round(Number(clone.getAttribute('width'))||(vb.length===4?vb[2]:0)||svg.clientWidth||1100);
  const svgH=Math.round(Number(clone.getAttribute('height'))||(vb.length===4?vb[3]:0)||svg.clientHeight||760);
  const scale=Math.max(2,Math.min(3,window.devicePixelRatio||2));
  clone.setAttribute('width', String(Math.round(svgW*scale)));
  clone.setAttribute('height', String(Math.round(svgH*scale)));
  const xml=new XMLSerializer().serializeToString(clone);
  const blob=new Blob([xml],{type:'image/svg+xml;charset=utf-8'});
  const url=URL.createObjectURL(blob);
  try{
    const img=new Image();
    const loaded=new Promise((resolve,reject)=>{img.onload=resolve;img.onerror=()=>reject(new Error('曲线图无法转成图片'));});
    img.src=url;
    await loaded;
    const tabs=['0.03A','1.1A','1.9A'];
    const headerH=picked?80:64, pad=16, width=Math.max(1100, svgW), height=headerH+svgH+pad;
    const canvas=document.createElement('canvas');
    canvas.width=Math.round(width*scale); canvas.height=Math.round(height*scale);
    const ctx=canvas.getContext('2d');
    if(!ctx) throw new Error('无法生成图片');
    ctx.setTransform(scale,0,0,scale,0,0);
    ctx.fillStyle='#ffffff'; ctx.fillRect(0,0,width,height);
    let x=pad;
    const pill=(label, px, active)=>{
      ctx.font='700 14px "Microsoft YaHei",Arial,sans-serif';
      const tw=Math.ceil(ctx.measureText(label).width)+24;
      ctx.fillStyle=active?'#147f76':'#ffffff';
      ctx.strokeStyle=active?'#147f76':'#8aa4b6';
      ctx.lineWidth=2;
      ctx.beginPath();
      const r=12,y=16,h=28;
      ctx.moveTo(px+r,y); ctx.lineTo(px+tw-r,y); ctx.quadraticCurveTo(px+tw,y,px+tw,y+r);
      ctx.lineTo(px+tw,y+h-r); ctx.quadraticCurveTo(px+tw,y+h,px+tw-r,y+h);
      ctx.lineTo(px+r,y+h); ctx.quadraticCurveTo(px,y+h,px,y+h-r);
      ctx.lineTo(px,y+r); ctx.quadraticCurveTo(px,y,px+r,y); ctx.closePath();
      ctx.fill(); ctx.stroke();
      ctx.fillStyle=active?'#ffffff':'#31546d';
      ctx.font='700 14px "Microsoft YaHei",Arial,sans-serif';
      ctx.fillText(label, px+12, y+19);
      return tw;
    };
    tabs.forEach(tab=>{
      const tw=pill(tab, x, tab===curveCurrent);
      x+=tw+8;
    });
    const sideLabel=(D.scope.product==='前减振器'?'前减':'后减');
    ctx.font='700 14px "Microsoft YaHei",Arial,sans-serif';
    const sideW=ctx.measureText(sideLabel).width+24;
    pill(sideLabel, width-pad-sideW, true);
    if(picked){
      ctx.fillStyle='#617487';
      ctx.font='600 14px "Microsoft YaHei",Arial,sans-serif';
      ctx.fillText(picked, pad, 60);
    }
    ctx.drawImage(img, 0, headerH, width, svgH);
    const png=await new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(new Error('无法生成图片')),'image/png'));
    if(window.isSecureContext&&navigator.clipboard&&window.ClipboardItem){
      try{
        await navigator.clipboard.write([new ClipboardItem({'image/png':png})]);
        return 'copied';
      }catch(error){
        // HTTP、权限策略或浏览器实现不支持图片剪贴板时，仍提供图片下载。
      }
    }
    const downloadUrl=URL.createObjectURL(png);
    const currentLabel=String(curveCurrent||'').endsWith('A')?String(curveCurrent||''):`${curveCurrent}A`;
    const name=(picked||`${D.scope.product||'阻尼力'}_${currentLabel}`).replace(/[^\w\u4e00-\u9fff.-]+/g,'_')+'.png';
    const panelId='curveCopyDownloadPanel';
    document.getElementById(panelId)?.remove();
    const panel=document.createElement('div');
    panel.id=panelId;
    const frame=window.frameElement, frameRect=frame?frame.getBoundingClientRect():null;
    const parentHeight=frame?(window.parent?.innerHeight||window.innerHeight):window.innerHeight;
    const visibleTop=frameRect?Math.max(0,-frameRect.top):0;
    const visibleHeight=frameRect?Math.max(260,Math.min(frameRect.bottom,parentHeight)-Math.max(frameRect.top,0)):window.innerHeight;
    panel.style.cssText=`position:${frameRect?'absolute':'fixed'};top:${visibleTop}px;left:0;right:0;height:${visibleHeight}px;z-index:99999;background:rgba(14,36,52,.58);display:flex;align-items:center;justify-content:center;padding:18px`;
    const card=document.createElement('div');
    card.style.cssText=`width:min(920px,96vw);max-height:${Math.max(220,visibleHeight-24)}px;overflow:auto;background:#fff;border-radius:14px;padding:18px;box-shadow:0 18px 60px #0005`;
    const hint=document.createElement('p');
    hint.style.cssText='margin:0 0 12px;color:#18324b;font:600 15px "Microsoft YaHei",Arial,sans-serif';
    hint.textContent='当前浏览器或 HTTP 环境不支持直接复制图片。图片已生成，请点击“下载 PNG”保存，或右键预览图片复制。';
    const preview=document.createElement('img');
    preview.src=downloadUrl;
    preview.alt='阻尼力曲线图片';
    preview.style.cssText=`display:block;width:100%;max-height:${Math.max(120,visibleHeight-170)}px;object-fit:contain;border:1px solid #d7e3eb;background:#fff`;
    const actions=document.createElement('div');
    actions.style.cssText='display:flex;gap:10px;justify-content:flex-end;margin:0 0 14px;flex-wrap:wrap;position:sticky;top:0;z-index:2;padding:4px 0;background:#fff';
    const save=document.createElement('a');
    save.href=downloadUrl; save.download=name; save.textContent='下载 PNG';
    save.style.cssText='display:inline-block;padding:8px 16px;border-radius:999px;background:#174f77;color:#fff;text-decoration:none;font-weight:700';
    save.addEventListener('click',async event=>{
      event.preventDefault();
      const old=save.textContent;
      save.textContent='正在准备下载…';
      try{
        const response=await fetch('/batch_portable/api/png-export',{
          method:'POST',
          headers:{
            'Content-Type':'image/png',
            'X-File-Name-B64':btoa(unescape(encodeURIComponent(name)))
          },
          body:png
        });
        const result=await response.json();
        if(!response.ok)throw new Error(result.error||`下载准备失败（HTTP ${response.status}）`);
        (window.frameElement?window.parent:window).location.href=result.url;
      }catch(error){
        save.textContent=old;
        alert(error.message||error);
      }
    });
    const open=document.createElement('a');
    open.href=downloadUrl; open.target='_blank'; open.rel='noopener'; open.textContent='新窗口打开';
    open.addEventListener('click',event=>{
      if(!window.frameElement)return;
      event.preventDefault();
      window.parent.open(downloadUrl,'_blank','noopener');
    });
    open.style.cssText='display:inline-block;padding:8px 16px;border-radius:999px;border:1px solid #9ab2c3;color:#174f77;text-decoration:none;font-weight:700';
    const close=document.createElement('button');
    close.type='button'; close.textContent='关闭';
    close.style.cssText='padding:8px 16px;border:1px solid #b8c8d3;border-radius:999px;background:#fff;color:#31546d;font-weight:700;cursor:pointer';
    close.onclick=()=>{panel.remove();setTimeout(()=>URL.revokeObjectURL(downloadUrl),1000)};
    panel.addEventListener('click',event=>{if(event.target===panel) close.click()});
    actions.append(save,open,close); card.append(hint,actions,preview); panel.append(card); document.body.append(panel);
    return 'prepared';
  }finally{
    URL.revokeObjectURL(url);
  }
};
function renderCurve(){let c=curveCurrent, W=1100,H=760,L=78,R=24,T=30,B=48, speeds=[.052,.131,.262,.393,.524,1.048], rows=D.points.filter(p=>p.current===c), filteredProd=filteredCurveProducts(), vals=[0,...rows.flatMap(p=>[p.lsl,p.usl,p.min,p.max].filter(Number.isFinite))],lo=Math.min(...vals),hi=Math.max(...vals),pad=(hi-lo)*.055||1;lo-=pad;hi+=pad;$('#curveFilterCount').textContent=`显示 ${filteredProd.length} / ${prod.length} 件`;if(selectedCurveId&&!filteredProd.some(p=>p.damperId===selectedCurveId)){selectedCurveId=null;curveSoloSelected=false;}const visibleProd=(curveSoloSelected&&selectedCurveId)?filteredProd.filter(p=>p.damperId===selectedCurveId):filteredProd;const sx=v=>L+(v-speeds[0])*(W-L-R)/(speeds.at(-1)-speeds[0]),sy=v=>T+(hi-v)*(H-T-B)/(hi-lo);let svg=`<text class="curve-svg-title" x="${W/2}" y="18" text-anchor="middle" font-size="16" font-weight="700" fill="#31546d">阻尼力曲线</text>`;for(let i=0;i<=8;i++){let y=T+i*(H-T-B)/8,val=hi-i*(hi-lo)/8;svg+=`<line x1="${L}" x2="${W-R}" y1="${y}" y2="${y}" stroke="#e1e6ea"/><text x="${L-10}" y="${y+4}" text-anchor="end" font-size="11" fill="#657786">${fmt(val)}</text>`}for(const v of speeds){svg+=`<line x1="${sx(v)}" x2="${sx(v)}" y1="${T}" y2="${H-B}" stroke="#e8ecef"/>`;if(v===.131||v===.524)svg+=`<rect x="${sx(v)-17}" y="${sy(0)+8}" width="34" height="20" rx="10" fill="#fff2c9"/>`;svg+=`<text x="${sx(v)}" y="${sy(0)+22}" text-anchor="middle" font-size="11" font-weight="${v===.131||v===.524?700:400}" fill="#657786">${v}</text>`}svg+=`<line x1="${L}" x2="${W-R}" y1="${sy(0)}" y2="${sy(0)}" stroke="#9baab3" stroke-width="1.4"/><line x1="${L}" x2="${L}" y1="${T}" y2="${H-B}" stroke="#9baab3"/><text x="${L+8}" y="${T+14}" font-size="12" fill="#435b6d">复原</text><text x="${L+8}" y="${H-B-10}" font-size="12" fill="#435b6d">压缩</text><text x="16" y="${(T+H-B)/2}" transform="rotate(-90 16 ${(T+H-B)/2})" text-anchor="middle" font-size="12" fill="#52697a">力值 N</text><text x="${W/2}" y="${H-6}" text-anchor="middle" font-size="12" fill="#52697a">速度 m/s</text>`;for(const dir of ['R','C']){let arr=rows.filter(p=>p.direction===dir).sort((a,b)=>a.speed-b.speed);for(const key of ['usl','lsl']){let d=arr.map((p,i)=>`${i?'L':'M'}${sx(p.speed)} ${sy(p[key])}`).join(' ');svg+=`<path d="${d}" fill="none" stroke="#e32626" stroke-width="2.6" stroke-dasharray="7 5" pointer-events="none"/>`}}const palette=['#2878b5','#e17c32','#2c8c63','#c74d4d','#7956a5','#9b7a00','#008f9c','#bd5b9a','#52677d','#69a33b','#b15b27','#3857a6','#167c70','#d05083','#6d7884','#a88b2a'];for(const [pi,p] of visibleProd.entries()){const color=palette[pi%palette.length];for(const dir of ['R','C']){let arr=p.currents[c].results.filter(r=>r.direction===dir).sort((a,b)=>a.speed-b.speed),points=arr.filter(r=>r.value!=null);if(!points.length)continue;let d='',open=false;for(const r of arr){if(r.value==null){open=false;continue}d+=`${open?'L':'M'}${sx(r.speed)} ${sy(r.value)} `;open=true}let selected=p.damperId===selectedCurveId;svg+=`<path d="${d}" fill="none" stroke="transparent" stroke-width="12" pointer-events="stroke" data-product="${p.damperId}" style="cursor:pointer"></path><path d="${d}" fill="none" stroke="${color}" stroke-width="${selected?3.2:1.7}" opacity="${selected?1:.84}" data-product="${p.damperId}" style="cursor:pointer"><title>${p.damperId} · ${dir==='R'?'复原':'压缩'}（点击查看明细）</title></path>`;for(const r of points)svg+=`<circle cx="${sx(r.speed)}" cy="${sy(r.value)}" r="${selected?4:2.6}" fill="${color}" opacity="${selected?1:.88}" stroke="white" stroke-width=".5" data-product="${p.damperId}" style="cursor:pointer"><title>${p.damperId} · ${dir==='R'?'复原':'压缩'} · ${r.speed}m/s · ${r.value}N</title></circle>`}}$('#curve').innerHTML=svg;$('#curve').querySelectorAll('[data-product]').forEach(el=>el.addEventListener('click',()=>{selectedCurveId=el.getAttribute('data-product');renderCurve();}));if(selectedCurveId){let p=prod.find(x=>x.damperId===selectedCurveId);$('#curvePicked').textContent=`已选产品：${selectedCurveId} · ${c}`;$('#curveDetailIntro').textContent=`${selectedCurveId} · ${c}：${curveFilter.startsWith('two-')?'两电两速筛选，仅展示0.03A和1.9A；':'展示三档电流；'}速度横排；格式为“复/压 [下限–上限] / 实测值”，规格用黑色斜体，实测值加粗，超上限红、超下限黄；悬停查看规格范围。`;$('#curveDetail').innerHTML=(curveFilter.startsWith('two-')?['0.03A','1.9A']:['0.03A','1.1A','1.9A']).map(cur=>`<tr><th>${cur}</th>${[.052,.131,.262,.393,.524,1.048].map(speed=>`<td><div class="force-pair">${['R','C'].map(dir=>{const r=p.currents[cur].results.find(x=>x.direction===dir&&x.speed===speed),name=dir==='R'?'复':'压',dev=r.result==='below'?`↓${fmt(r.excess)}`:r.result==='above'?`↑${fmt(r.excess)}`:'',value=r.value==null?(p.deemedPassMissingPoints?'视同合格':'缺测'):fmt(r.value),tip=r.value==null?`${cur} ${name} ${speed}m/s：${value}`:`${cur} ${name} ${speed}m/s：实测${fmt(r.value)}N，规格${r.lsl}–${r.usl}N${dev?`，${r.result==='below'?'低于下限':'高于上限'}${fmt(r.excess)}N`:''}`;return `<div class="force-line ${r.value==null?'missing':((window.absForceTone(r.value,r.lsl,r.usl)||''))}" title="${tip}"><span class="force-dir">${name}</span><span class="force-standard">[${fmt(r.lsl)}–${fmt(r.usl)}]</span><span class="force-separator">/</span><span class="force-value">${value}</span>${dev?`<span class="force-deviation">${dev}</span>`:''}</div>`}).join('')}</div></td>`).join('')}</tr>`).join('')}else{$('#curvePicked').textContent='点击曲线查看产品明细';$('#curveDetailIntro').textContent='点击曲线后在图表下方查看明细；两电两速筛选仅显示0.03A和1.9A，其他筛选显示三档电流。格式为“复/压 [下限–上限] / 实测值”，超上限红、超下限黄。';$('#curveDetail').innerHTML=''}}

function renderCurveEnhanced(){

  const c=curveCurrent;const _fsTitle=$('#curveChartTitle');if(_fsTitle)_fsTitle.textContent='';const _sideBadge=$('#curveSideBadge');if(_sideBadge)_sideBadge.textContent=(D.scope.product==='前减振器'?'前减':'后减');const W=1100,H=774,L=78,R=24,T=30,B=62,speeds=[.052,.131,.262,.393,.524,1.048],rows=D.points.filter(p=>p.current===c),filteredProd=filteredCurveProducts(),signedVal=(dir,v)=>v==null||!Number.isFinite(Number(v))?v:(dir==='C'?-Math.abs(Number(v)):Number(v));
  const CURVE_AXIS_LOCK={'前减':{'0.03A':[-3000,4000],'1.1A':[-4000,6000],'1.9A':[-6000,9000]},'后减':{'0.03A':[-2000,3000],'1.1A':[-3000,5000],'1.9A':[-5000,8000]}};const CURVE_X_MAX=1.1;const curveAxisOf=(side,current)=>{const table=CURVE_AXIS_LOCK[side]||CURVE_AXIS_LOCK['前减'];return table[current]||table['1.9A'];};
  const _axisSide=(D.scope.product==='前减振器'?'前减':'后减'),_axis=curveAxisOf(_axisSide,c);let lo=_axis[0],hi=_axis[1];

  $('#curveFilterCount').textContent=`显示 ${filteredProd.length} / ${prod.length} 件`;

  if(selectedCurveId&&!filteredProd.some(p=>p.damperId===selectedCurveId)){selectedCurveId=null;curveSoloSelected=false;}const visibleProd=(curveSoloSelected&&selectedCurveId)?filteredProd.filter(p=>p.damperId===selectedCurveId):filteredProd;

  const sx=v=>L+(v-speeds[0])*(W-L-R)/(CURVE_X_MAX-speeds[0]),sy=v=>T+(hi-v)*(H-T-B)/(hi-lo),quantile=(arr,q)=>{const s=arr.filter(Number.isFinite).sort((a,b)=>a-b),n=s.length;if(!n)return null;const pos=(n-1)*q,lo=Math.floor(pos),hi=Math.ceil(pos);return lo===hi?s[lo]:s[lo]+(s[hi]-s[lo])*(pos-lo)},median=arr=>quantile(arr,.5);

  let svg=`<text class="curve-svg-title" x="${W/2}" y="18" text-anchor="middle" font-size="16" font-weight="700" fill="#31546d">阻尼力曲线</text>`;

  for(let i=0;i<=8;i++){const y=T+i*(H-T-B)/8,val=hi-i*(hi-lo)/8;svg+=`<line x1="${L}" x2="${W-R}" y1="${y}" y2="${y}" stroke="#e6ebee"/><text x="${L-10}" y="${y+4}" text-anchor="end" font-size="11" fill="#657786">${fmt(val)}</text>`}

  for(const v of speeds){svg+=`<line x1="${sx(v)}" x2="${sx(v)}" y1="${T}" y2="${H-B}" stroke="#eef1f3"/>`;if(v===.131||v===.524)svg+=`<rect x="${sx(v)-17}" y="${sy(0)+8}" width="34" height="20" rx="10" fill="#fff2c9"/>`;svg+=`<text x="${sx(v)}" y="${sy(0)+22}" text-anchor="middle" font-size="11" font-weight="${v===.131||v===.524?700:400}" fill="#657786">${v}</text>`}

  svg+=`<line x1="${L}" x2="${W-R}" y1="${sy(0)}" y2="${sy(0)}" stroke="#9baab3" stroke-width="1.4"/><line x1="${L}" x2="${L}" y1="${T}" y2="${H-B}" stroke="#9baab3"/><text x="${L+8}" y="${T+14}" font-size="12" font-weight="700" fill="#435b6d">复原</text><text x="${L+8}" y="${H-B-10}" font-size="12" font-weight="700" fill="#435b6d">压缩</text><text x="16" y="${(T+H-B)/2}" transform="rotate(-90 16 ${(T+H-B)/2})" text-anchor="middle" font-size="12" fill="#52697a">力值 N</text><text x="${W-R-4}" y="${H-B-8}" text-anchor="end" font-size="12" fill="#52697a">速度 m/s</text><text class="curve-foot-notes" x="${L}" y="${H-B+22}" font-size="11" fill="#6a7b88">*P50公差带位置：0%~20%靠近下限，20%~40%偏下，40%~60%中部，60%~80%偏上，80%~100%靠近上限；低于0%或高于100%表示已超出公差带。</text><text class="curve-foot-notes" x="${L}" y="${H-B+37}" font-size="11" fill="#6a7b88">*P10–P90带宽占比：0%~25%一致性优秀，25%~40%较好，40%~60%一般，60%以上较差。</text><text class="curve-foot-notes" x="${L}" y="${H-B+52}" font-size="11" fill="#6a7b88">*以上只说明位置和集中程度，不代表合格结论，也不替代Cp/Cpk。</text>`;

  svg+=`<defs><clipPath id="curvePlotClip"><rect x="${L}" y="${T}" width="${W-L-R}" height="${H-T-B}"/></clipPath></defs><g clip-path="url(#curvePlotClip)">`;
  const boundaryPaths=[];

  for(const dir of ['R','C']){

    const arr=rows.filter(p=>p.direction===dir).sort((a,b)=>a.speed-b.speed);

    for(const key of ['usl','lsl']){const d=arr.map((p,i)=>`${i?'L':'M'}${sx(p.speed)} ${sy(signedVal(dir,p[key]))}`).join(' ');boundaryPaths.push(d)}

  }

  const palette=['#4472c4','#ed7d31','#70ad47','#ffc000','#5b9bd5','#c00000','#7030a0','#00b0f0','#548235','#bf9000','#2f5597','#c55a11','#a5a5a5','#00a6a6','#e83e8c','#7f6000'];

for(const [pi,p] of [...visibleProd].sort((a,b)=>(a.damperId===selectedCurveId)-(b.damperId===selectedCurveId)).entries()){

    const color=palette[pi%palette.length];

    for(const dir of ['R','C']){

      const arr=p.currents[c].results.filter(r=>r.direction===dir).sort((a,b)=>a.speed-b.speed),points=arr.filter(r=>r.value!=null);if(!points.length)continue;

      let d='',open=false;for(const r of arr){if(r.value==null){open=false;continue}d+=`${open?'L':'M'}${sx(r.speed)} ${sy(signedVal(dir,r.value))} `;open=true}

      const selected=p.damperId===selectedCurveId;

svg+=`<path d="${d}" fill="none" stroke="transparent" stroke-width="12" pointer-events="stroke" data-product="${p.damperId}" style="cursor:pointer"></path><path d="${d}" fill="none" stroke="${color}" stroke-width="${selected?2.6:1.55}" opacity="${selected?1:.84}" data-product="${p.damperId}" style="cursor:pointer"><title>${p.damperId} · ${dir==='R'?'复原':'压缩'}（点击查看明细）</title></path>`;

for(const r of points)svg+=`<circle cx="${sx(r.speed)}" cy="${sy(signedVal(dir,r.value))}" r="${selected?3.8:2.2}" fill="${color}" opacity="${selected?1:.86}" stroke="white" stroke-width="${selected?'.7':'.3'}" data-product="${p.damperId}" style="cursor:pointer"><title>${p.damperId} · ${dir==='R'?'复原':'压缩'} · ${r.speed}m/s · ${r.value}N</title></circle>`;

    }

  }

  for(const d of boundaryPaths)svg+=`<path d="${d}" fill="none" stroke="#fff" stroke-width="3.2" stroke-dasharray="6 5" stroke-linecap="round" pointer-events="none"></path><path d="${d}" fill="none" stroke="#d63b34" stroke-width="1.35" stroke-dasharray="6 5" stroke-linecap="round" pointer-events="none"></path>`;

  const curveStats={};

  for(const dir of ['R','C']){

    const perSpeed=speeds.map(speed=>{

      const spec=rows.find(r=>r.direction===dir&&r.speed===speed),values=filteredProd.map(p=>p.currents[c].results.find(r=>r.direction===dir&&r.speed===speed)?.value).filter(Number.isFinite);

      if(!spec||!values.length||spec.usl===spec.lsl)return null;

      const q10=quantile(values,.1),q50=quantile(values,.5),q90=quantile(values,.9),toPosition=value=>dir==='C'?(Math.abs(value)-Math.min(Math.abs(spec.lsl),Math.abs(spec.usl)))/(Math.max(Math.abs(spec.lsl),Math.abs(spec.usl))-Math.min(Math.abs(spec.lsl),Math.abs(spec.usl)))*100:(value-spec.lsl)/(spec.usl-spec.lsl)*100;

      return{speed,p50:q50,p50Position:toPosition(q50),bandShare:Math.abs(toPosition(q90)-toPosition(q10))};

    }).filter(Boolean),p50pos=quantile(perSpeed.map(x=>x.p50Position),.5),share=quantile(perSpeed.map(x=>x.bandShare),.5),outside=perSpeed.filter(x=>x.p50Position<0||x.p50Position>100).length;

    curveStats[dir]={perSpeed,p50pos,share,outside,abnormal:p50pos!=null&&(p50pos<0||p50pos>100)};

  }

  for(const [dir,y] of [['R',T+38],['C',H-B-48]]){

    const stat=curveStats[dir],p50pos=stat.p50pos,share=stat.share,x=L+56,p50Text=p50pos==null?'—':`${p50pos.toFixed(1)}%`,shareText=share==null?'—':`${share.toFixed(1)}%`,halo='paint-order:stroke;stroke:#fff;stroke-width:3px;stroke-linejoin:round';

    svg+=`<g pointer-events="none"><text x="${x}" y="${y}" font-size="12" font-weight="700" fill="#52697a" style="${halo}">P50公差带位置 <tspan fill="#0d8584">${p50Text}</tspan></text><text x="${x}" y="${y+21}" font-size="12" font-weight="700" fill="#52697a" style="${halo}">P10–P90 带宽占比 <tspan fill="#347fae">${shareText}</tspan></text></g>`;

  }

  if(showP50&&filteredProd.length){

    for(const dir of ['R','C']){

      const points=curveStats[dir].perSpeed.map(x=>({speed:x.speed,value:signedVal(dir,x.p50),position:x.p50Position}));if(!points.length)continue;

      const d=points.map((p,i)=>`${i?'L':'M'}${sx(p.speed)} ${sy(p.value)}`).join(' ');

      const lineColor='#0d8584';

      svg+=`<path d="${d}" fill="none" stroke="#fff" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round" pointer-events="none"></path><path d="${d}" fill="none" stroke="${lineColor}" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" pointer-events="none"><title>P50 · ${dir==='R'?'复原':'压缩'}${curveStats[dir].outside?` · ${curveStats[dir].outside}/6速度超公差带`:''}</title></path>`;

      for(const p of points)svg+=`<circle cx="${sx(p.speed)}" cy="${sy(p.value)}" r="3.6" fill="#0d8584" stroke="white" stroke-width=".9" pointer-events="none"><title>P50 · ${dir==='R'?'复原':'压缩'} · ${p.speed}m/s · ${fmt(p.value)}N · 公差带位置${p.position.toFixed(1)}%</title></circle>`

    }

  }

  svg+=`</g>`;
  $('#curve').innerHTML=svg;

  $('#curve').querySelectorAll('[data-product]').forEach(el=>el.addEventListener('click',()=>{selectedCurveId=el.getAttribute('data-product');renderCurve()}));

  const p50Button=$('#toggleP50');p50Button.textContent=showP50?'隐藏 P50':'显示 P50';p50Button.classList.toggle('active',showP50);p50Button.setAttribute('aria-pressed',String(showP50));const soloButton=$('#toggleSoloSelected');if(soloButton){soloButton.disabled=!selectedCurveId;soloButton.classList.toggle('active',!!curveSoloSelected);soloButton.setAttribute('aria-pressed',String(!!curveSoloSelected));}

  if(selectedCurveId){

    const p=prod.find(x=>x.damperId===selectedCurveId),detailCurrents=curveFilter.startsWith('two-')?['0.03A','1.9A']:['0.03A','1.1A','1.9A'],detailRows=['R','C'].flatMap(dir=>detailCurrents.map(cur=>({cur,dir})));

    $('#curvePicked').textContent=`已选产品：${selectedCurveId} · ${c}`;

    $('#curveDetailIntro').textContent=`${selectedCurveId}：${detailRows.length}行，先复原后压缩；规格为黑色斜体，实测值加粗。`;updateSelectedMeasureMeta();updateOtherMeasureButton();

    $('#curveDetail').innerHTML=detailRows.map(({cur,dir})=>`<tr><th><div class="detail-row-label"><strong>${cur}</strong><span>${dir==='R'?'复原':'压缩'}</span></div></th>${speeds.map(speed=>{const r=p.currents[cur].results.find(x=>x.direction===dir&&x.speed===speed),tone=(window.absForceTone(r.value,r.lsl,r.usl)||''),dev=tone==='over-low'?`↓${fmt(r.excess)}`:tone==='over-high'?`↑${fmt(r.excess)}`:'',value=r.value==null?(p.deemedPassMissingPoints?'视同合格':'缺测'):fmt(r.value),tip=r.value==null?`${cur} ${dir==='R'?'复原':'压缩'} ${speed}m/s：${value}`:`${cur} ${dir==='R'?'复原':'压缩'} ${speed}m/s：实测${fmt(r.value)}N，规格${r.lsl}–${r.usl}N${dev?`，${tone==='over-low'?'低于下限':'高于上限'}${fmt(r.excess)}N`:''}`;return `<td><div class="force-line ${r.value==null?'missing':((window.absForceTone(r.value,r.lsl,r.usl)||''))}" title="${tip}"><span class="force-standard">[${fmt(r.lsl)}–${fmt(r.usl)}]</span><span class="force-separator">/</span><span class="force-value">${value}</span>${dev?`<span class="force-deviation">${dev}</span>`:''}</div></td>`}).join('')}</tr>`).join('');

  }else{

    $('#curvePicked').textContent='点击曲线查看产品明细';

    $('#curveDetailIntro').textContent='点击曲线后在图表下方查看明细；先列复原，再列压缩，速度点横向排列。';updateSelectedMeasureMeta();updateOtherMeasureButton();

    $('#curveDetail').innerHTML='';

  }

}

renderCurve=renderCurveEnhanced;

$('#toggleP50').onclick=()=>{showP50=!showP50;renderCurve()};const _copyBtn=$('#copyCurveGraphic');if(_copyBtn&&!_copyBtn.dataset.bound){_copyBtn.dataset.bound='1';_copyBtn.addEventListener('click',()=>copyCurveGraphic().then(result=>{if(result==='copied')alert('图形已复制');}).catch(err=>alert(err.message||err)));}const _otherBtn=$('#viewOtherMeasures');if(_otherBtn&&!_otherBtn.dataset.bound){_otherBtn.dataset.bound='1';_otherBtn.addEventListener('click',toggleOtherMeasures);}updateOtherMeasureButton();$('#toggleSoloSelected')&&($('#toggleSoloSelected').onclick=()=>{if(!selectedCurveId)return;curveSoloSelected=!curveSoloSelected;renderCurve();});

const syncCurveCurrentTabs=()=>{const restricted=curveFilter.startsWith('two-'),tab11=document.querySelector('[data-curve-current="1.1A"]');tab11.disabled=restricted;tab11.title=restricted?'1.1A不参与两电两速判定':'';if(restricted&&curveCurrent==='1.1A')curveCurrent='0.03A';document.querySelectorAll('[data-curve-current]').forEach(b=>{const active=b.dataset.curveCurrent===curveCurrent;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active))})};document.querySelectorAll('[data-curve-current]').forEach(btn=>btn.addEventListener('click',()=>{if(btn.disabled)return;curveCurrent=btn.dataset.curveCurrent;document.querySelectorAll('[data-curve-current]').forEach(b=>{const active=b===btn;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active))});renderCurve()}));document.querySelectorAll('[data-curve-filter]').forEach(btn=>btn.addEventListener('click',()=>{curveFilter=btn.dataset.curveFilter;document.querySelectorAll('[data-curve-filter]').forEach(b=>{const active=b===btn;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active))});syncCurveCurrentTabs();renderCurve()}));window.bindCurveViewport=(boxId,svgId,zoomInId,zoomOutId,handId,resetId)=>{const box=document.querySelector(boxId),svg=document.querySelector(svgId),handBtn=document.querySelector(handId);const st={scale:1,hand:false,drag:false,sx:0,sy:0,sl:0,st0:0};const apply=()=>{if(!svg)return;svg.style.width=(st.scale*100)+'%';svg.style.maxWidth=st.scale===1?'':'none';};const setHand=(on)=>{st.hand=!!on;st.drag=false;if(handBtn){handBtn.setAttribute('aria-pressed',String(st.hand));handBtn.classList.toggle('active',st.hand);}if(box)box.classList.toggle('is-panning',st.hand);};const reset=()=>{st.scale=1;st.drag=false;if(svg){svg.style.width='';svg.style.maxWidth='';}if(box){box.scrollLeft=0;box.scrollTop=0;}setHand(false);};document.querySelector(resetId)?.addEventListener('click',()=>reset());document.querySelector(zoomInId)?.addEventListener('click',()=>{st.scale=Math.min(4,+(st.scale*1.25).toFixed(3));apply();setHand(true);});document.querySelector(zoomOutId)?.addEventListener('click',()=>{st.scale=Math.max(1,+(st.scale/1.25).toFixed(3));apply();});handBtn?.addEventListener('click',()=>setHand(!st.hand));if(box){box.addEventListener('pointerdown',ev=>{if(!st.hand)return;if(ev.target&&ev.target.closest&&ev.target.closest('button,input,label,a'))return;st.drag=true;st.sx=ev.clientX;st.sy=ev.clientY;st.sl=box.scrollLeft;st.st0=box.scrollTop;try{box.setPointerCapture(ev.pointerId)}catch(e){}ev.preventDefault();});box.addEventListener('pointermove',ev=>{if(!st.drag)return;box.scrollLeft=st.sl-(ev.clientX-st.sx);box.scrollTop=st.st0-(ev.clientY-st.sy);});box.addEventListener('pointerup',()=>{st.drag=false});box.addEventListener('pointercancel',()=>{st.drag=false});}return {reset,setHand};};
const curveViewport=window.bindCurveViewport('#curveBox','#curve','#curveZoomIn','#curveZoomOut','#curvePanHand','#curveZoomReset');const applyCurveExpanded=(open)=>{const stage=$('#curveStage')||$('#curveBox');if(!stage)return;stage.classList.toggle('curve-expanded',!!open);const btn=$('#expandCurve');if(btn){if(!btn.dataset.expandHtml)btn.dataset.expandHtml=btn.innerHTML;const label=open?'退出全屏':'放大曲线并横向查看';btn.setAttribute('title',label);btn.setAttribute('aria-label',label);btn.classList.toggle('is-expanded',!!open);btn.innerHTML=open?'<span class="curve-exit-mark" aria-hidden="true">×</span><span class="curve-exit-text">退出全屏</span>':btn.dataset.expandHtml;}document.body.classList.toggle('curve-is-full',!!open);if(open&&curveViewport&&curveViewport.setHand)curveViewport.setHand(true);if(!open&&curveViewport)curveViewport.reset();try{if(window.parent&&window.parent!==window)window.parent.postMessage({type:'damper-expand-curve',open:!!open},'*');}catch(error){}};window.exitCurveFullScreen=()=>applyCurveExpanded(false);$('#expandCurve').onclick=()=>{const stage=$('#curveStage')||$('#curveBox');applyCurveExpanded(!(stage&&stage.classList.contains('curve-expanded')));};const exitFull=$('#exitCurveFull');if(exitFull)exitFull.onclick=()=>applyCurveExpanded(false);document.addEventListener('keydown',ev=>{if(ev.key==='Escape'&&document.body.classList.contains('curve-is-full'))applyCurveExpanded(false);});renderCurve();

function renderDist(){let c=$('#distCurrent').value,d=$('#distDirection').value;$('#distTable').innerHTML=D.points.filter(p=>p.current===c&&(d==='all'||p.direction===d)).map(p=>`<tr><td>${p.direction==='R'?'复原':'压缩'}</td><td>${p.speed}</td><td>${p.n}</td><td class="${p.missing?'warn':''}">${p.missing}</td><td class="${p.below+p.above?'fail':'pass'}">${p.below+p.above}（低${p.below}/高${p.above}）</td><td>${p.lsl}</td><td>${p.usl}</td><td>${fmt(p.p10)}</td><td>${fmt(p.q1)}</td><td>${fmt(p.p50)}</td><td>${fmt(p.q3)}</td><td>${fmt(p.p90)}</td><td>${pct(p.p10P90SharePct)}</td></tr>`).join('')};$('#distCurrent').onchange=renderDist;$('#distDirection').onchange=renderDist;renderDist();

function renderProducts(){let q=$('#search').value.trim().toLowerCase(), fail=$('#failOnly').checked, rows=prod.filter(p=>window.batchAllows(p)&&(window.sideAllows?window.sideAllows(p):true)&&(!q||p.damperId.toLowerCase().includes(q))&&(!fail||( !p.twoCurrentTwoSpeedPass||p.fullCurrentFullSpeedPass===false))).slice(0,200);$('#productCount').textContent=`显示 ${rows.length} / ${prod.length} 件（最多展示200件）`;$('#productTable').innerHTML=rows.map(p=>{let details=currs.map(c=>`<div><b>${c}</b>：`+p.currents[c].results.map(r=>{let label=`${r.direction==='R'?'复':'压'}${r.speed}:${r.value==null?'缺失':r.value}`;return r.result==='pass'?label:`<span class="fail ${window.absForceTone(r.value,r.lsl,r.usl)}">${label}（${r.result==='below'?'超下限':'超上限'}${fmt(r.excess)}N，${fmt(r.excessPct)}%）</span>`}).join(' · ')+'</div>').join('');return `<tr><td>${p.damperId}</td><td class="${p.twoCurrentTwoSpeedPass?'pass':'fail'}">${p.twoCurrentTwoSpeedPass?'合格':'不合格'}</td><td class="${p.fullCurrentFullSpeedPass?'pass':'fail'}">${p.fullCurrentFullSpeedPass?'合格':'不合格'}</td><td class="${p.fullFailedPoints?'fail':'pass'}">${p.fullFailedPoints}</td><td>${p.missingPoints}</td><td class="left"><details><summary>展开</summary>${details}</details></td></tr>`}).join('')};$('#search').oninput=renderProducts;$('#failOnly').onchange=renderProducts;renderProducts();

const methodEl=$('#method'); if(methodEl) methodEl.textContent=`未在来源中找到可确认的批次日期、首测/复测标志或状态码定义；因此纳入所有有编号的原始记录，不宣称首测口径。每档电流以源表 Upper/Lower 行的逐点边界判定。对重复编号按“超差点少优先；若相同，按各点公差宽度归一化超差平方和较小优先”保留记录。${D.userDispositions.length?`缺失读数不补值并从分布统计排除；产品 ${D.userDispositions[0].damperId} 的 1.1A 12 个缺测点依用户指示视同合格。`:'本批次未发现缺失测点。'}`;

const sourceTable=$('#sourceTable'); if(sourceTable) sourceTable.innerHTML=D.sources.map(s=>`<tr><td>${s.file}</td><td>${s.current}</td><td>${s.rawRows}</td><td>${D.scope.productCount}</td><td>按编号去重</td></tr>`).join('');const dupeNote=$('#dupeNote'); if(dupeNote) dupeNote.textContent=D.duplicateAudit.length?`重复编号处理：${D.duplicateAudit.map(x=>`${x.current} ${x.damperId}，保留源行 ${x.keptLine}，剔除 ${x.discardedLines.join(', ')}`).join('；')}。`: '未发现重复编号。';</script></body></html>'''.replace('__DATA__',data)

if DOWNLOAD_XLSX:

    download_css='''.hero{position:relative;padding-right:190px}.download-data-button{position:absolute;right:0;top:14px;border:1px solid #168c8c;border-radius:999px;background:#168c8c;color:#fff;padding:9px 16px;font:700 13px/1.2 "Microsoft YaHei",Arial,sans-serif;box-shadow:0 2px 6px #168c8c2e;cursor:pointer}.download-data-button:hover{background:#117b7b;border-color:#117b7b}.download-data-button:focus-visible{outline:3px solid #9fd7d7;outline-offset:2px}@media(max-width:760px){.hero{padding-right:0}.download-data-button{position:static;margin-top:10px}}'''

    page=page.replace('</style>',download_css+'</style>',1)

    page=page.replace('<p class="scope" id="scope"></p></header>','<p class="scope" id="scope"></p><button class="download-data-button" id="downloadData" type="button">下载阻尼力Excel</button></header>',1)

section_layout_css='''.section-summary{color:#245e8a;font-size:15px;line-height:1.75;margin:2px 0 16px}.section-summary strong{color:#174d75;font-weight:800}.rule-notes{margin-top:14px;border-top:1px solid #dce5ec;padding-top:9px;color:#617487}.rule-notes summary{cursor:pointer;color:#496b84;font-size:13px;font-weight:700;list-style-position:inside}.rule-notes summary::marker{color:#7e96a8}.rule-notes[open] summary{margin-bottom:7px}.rule-notes-body p{margin:5px 0;font-size:12px;line-height:1.7;color:#617487}.force-detail-disclosure>summary{display:inline-flex;align-items:center;cursor:pointer;border:1px solid #9cb5c8;border-radius:999px;padding:8px 18px;background:#fff;color:#245e8a;font-weight:800;list-style:none}.force-detail-disclosure>summary::-webkit-details-marker{display:none}.force-detail-disclosure>summary::before{content:'＋';margin-right:7px}.force-detail-disclosure[open]>summary::before{content:'－'}.force-detail-content{margin-top:14px}.chartbox svg *{animation:none!important;transition:none!important}.force-detail-wrap{max-height:760px;overflow:auto;background:#fff;border:1px solid var(--line);border-radius:var(--card-radius)}.force-data-table{width:100%;min-width:0;table-layout:fixed}.force-data-table th,.force-data-table td{text-align:left;vertical-align:top;padding:6px 5px;white-space:normal}.force-data-table thead th{position:sticky;top:0;z-index:2;background:#edf4f8}.force-data-table tbody tr:hover{background:#f8fbfd}.force-data-table th:first-child,.force-data-table td:first-child{position:sticky;left:0;z-index:1;background:inherit}.force-data-table thead th:first-child{z-index:3;background:#edf4f8}.detail-status{display:inline-block;min-width:48px;padding:2px 6px;border-radius:999px;text-align:center;font-size:10.5px;font-weight:700}.detail-status.pass{background:#e5f4ed;color:#26724f}.detail-status.fail{background:#fbeaea;color:#a94444}.detail-measure{display:flex;align-items:center;gap:2px;white-space:nowrap;font-size:10.5px;line-height:1.45}.detail-measure+.detail-measure{margin-top:3px}.detail-dir{color:#718294}.detail-measure strong{color:#111;font-weight:700}.detail-measure b{font-weight:800}.detail-measure.below strong,.detail-measure.below b,.detail-measure.over-low strong,.detail-measure.over-low b{color:#6b5a00}.detail-measure.above strong,.detail-measure.above b,.detail-measure.over-high strong,.detail-measure.over-high b{color:#9b1b1b}.detail-measure.missing strong{color:#a86918}.detail-point-count{font-variant-numeric:tabular-nums;font-weight:700}.detail-point-count.has-fail{color:#b54545}.detail-point-count.has-missing{color:#a86918}.detail-current-tabs{display:inline-flex;gap:6px}.detail-current-tabs button{border:1px solid #c9d7e1;border-radius:var(--control-radius);padding:7px 13px;background:#fff;color:#31546d}.detail-current-tabs button.active{background:#168c8c;color:#fff;border-color:#168c8c}.detail-current-tabs button:disabled{opacity:.42;cursor:not-allowed;background:#edf1f4;color:#8897a3}.detail-filters button{border:1px solid #c9d7e1;border-radius:var(--control-radius);padding:7px 13px;background:#fff;color:#31546d}.detail-filters button.active{background:#245e8a;color:#fff;border-color:#245e8a}.detail-filters button[data-detail-filter$="-pass"]{background:#e5f4ed;color:#26724f;border-color:#b9dfcb}.detail-filters button[data-detail-filter$="-pass"].active{background:#287c55;color:#fff;border-color:#287c55}.detail-filters button[data-detail-filter$="-fail"]{background:#fbeaea;color:#a94444;border-color:#efc1c1}.detail-filters button[data-detail-filter$="-fail"].active{background:#b74343;color:#fff;border-color:#b74343}'''

page=page.replace('</style>',section_layout_css+'</style>',1)

detail_header_css='''.force-data-table thead tr{height:126px}.force-data-table thead th{vertical-align:top!important;background:#edf4f8!important}.detail-speed-head{min-width:0}.detail-speed-head>span{display:block;font-weight:800}.detail-spec{margin-top:4px;padding-top:4px;border-top:1px solid #d7e2e9;font-size:9px;line-height:1.4;color:#657786;font-weight:400;white-space:normal;overflow-wrap:anywhere}.detail-spec span{display:block}.detail-spec .spec-r{color:#4c667a}.detail-spec .spec-c{color:#718294}.detail-spec .relax-delta{padding-top:3px;color:#596f80;font-size:8.5px;line-height:1.3}.detail-spec .relax-delta b{font-weight:700;color:#34566f}'''

page=page.replace('</style>',detail_header_css+'</style>',1)

detail_overlap_css='''.force-detail-wrap{overflow-x:auto}.force-data-table{min-width:1290px;table-layout:fixed}.force-data-table th:first-child,.force-data-table td:first-child{min-width:120px;width:120px;white-space:nowrap;background:#fff!important;box-shadow:1px 0 0 #dce5ec}.force-data-table thead th:first-child{background:#edf4f8!important}.force-data-table tbody tr:hover td:first-child{background:#f8fbfd!important}.force-data-table th:nth-child(2),.force-data-table td:nth-child(2),.force-data-table th:nth-child(3),.force-data-table td:nth-child(3){min-width:78px;width:78px}.force-data-table th:nth-child(4),.force-data-table td:nth-child(4){min-width:115px;width:115px}.force-data-table th:nth-child(n+5),.force-data-table td:nth-child(n+5){min-width:150px;width:150px}.force-data-table thead th{overflow:hidden}.force-data-table td{overflow-wrap:anywhere}@media(max-width:1350px){.force-data-table{min-width:1290px}}'''

page=page.replace('</style>',detail_overlap_css+'</style>',1)

section_layout_js=r'''<script>(()=>{

  const failures=document.querySelector('#failures'),curves=document.querySelector('#curves');

  const failureRows=D.points.map(p=>({...p,failures:p.below+p.above})).sort((a,b)=>b.failures-a.failures),worst=failureRows[0],totalFailures=D.summary.failedPointResults,worstShare=totalFailures?100*worst.failures/totalFailures:0;

  const failureSummary=document.createElement('p');failureSummary.className='section-summary';failureSummary.innerHTML=`本批次共记录 <strong>${totalFailures} 个异常测点</strong>；异常数最高的工况为 <strong>${worst.current} · ${worst.direction==='R'?'复原':'压缩'} · ${worst.speed} m/s</strong>，共 <strong>${worst.failures} 个</strong>，占全部异常 <strong>${worstShare.toFixed(1)}%</strong>。`;failures.querySelector('h2').after(failureSummary);

  failures.querySelectorAll('.info-mark').forEach(el=>el.remove());

  const failureNotes=document.createElement('details');failureNotes.className='rule-notes';failureNotes.innerHTML='<summary>查看规则与备注</summary><div class="rule-notes-body"><p>热力图数字为对应电流、方向、速度下的异常产品数；颜色越深表示异常数越多，0异常使用浅青灰色单独区分。</p><p>不良贡献占比＝该工况异常点数 ÷ 全部异常点数；图中按异常点数从高到低展示前10项。这里统计的是测量点异常，不等同于产品不合格率。</p></div>';failures.append(failureNotes);

  const curveSummary=document.createElement('p');curveSummary.className='section-summary';curveSummary.innerHTML=`两电两速合格 <strong>${D.summary.twoCurrentTwoSpeed.pass}/${D.scope.productCount}（${D.summary.twoCurrentTwoSpeed.yieldPct.toFixed(2)}%）</strong>；全电全速合格 <strong>${D.summary.fullCurrentFullSpeed.pass}/${D.scope.productCount}（${D.summary.fullCurrentFullSpeed.yieldPct==null?'数据不完整':D.summary.fullCurrentFullSpeed.yieldPct.toFixed(2)+'%'}）</strong>。曲线可按电流和判定口径筛选，重点查看批次P50位置、P10–P90带宽及偏离公差带的产品。`;curves.querySelector('h2').after(curveSummary);

  const intro=[...curves.children].find(el=>el.matches('p.muted')),positionNote=[...curves.children].find(el=>el.matches('p.note')),curveNotes=document.createElement('details');curveNotes.className='rule-notes';curveNotes.innerHTML='<summary>查看规则与备注</summary><div class="rule-notes-body"></div>';const curveNotesBody=curveNotes.querySelector('.rule-notes-body');if(intro)curveNotesBody.append(intro);if(positionNote)curveNotesBody.append(positionNote);curves.append(curveNotes);

  const detailSection=document.createElement('section');detailSection.className='section';detailSection.id='force-details';detailSection.innerHTML=`<h2>4. 阻尼力数据明细</h2><details class="force-detail-disclosure"><summary>查看明细</summary><div class="force-detail-content"><p class="section-summary" id="forceDetailSummary"></p><div class="controls"><span>电流</span><div class="detail-current-tabs" role="group" aria-label="明细电流选择">${currs.map(c=>`<button type="button" data-detail-current="${c}" aria-pressed="false">${c}</button>`).join('')}</div></div><div class="controls detail-filters" role="group" aria-label="明细产品合格结果筛选"><button type="button" class="active" data-detail-filter="all" aria-pressed="true">全部</button><button type="button" data-detail-filter="two-pass" aria-pressed="false">OK（两电两速）</button><button type="button" data-detail-filter="two-fail" aria-pressed="false">NG（两电两速）</button><button type="button" data-detail-filter="full-pass" aria-pressed="false">OK（全电全速）</button><button type="button" data-detail-filter="full-fail" aria-pressed="false">NG（全电全速）</button><span id="forceDetailCount" class="muted"></span></div><div class="force-detail-wrap"><table class="force-data-table"><thead><tr><th>产品编号（后5位）</th><th>两电两速</th><th>全电全速</th><th>当前电流异常 / 缺测</th>${[.052,.131,.262,.393,.524,1.048].map(v=>`<th>${v} m/s</th>`).join('')}</tr></thead><tbody id="forceDetailBody"></tbody></table></div><div class="legend"><span><b class="dev-below">↓ 黄色</b> 低于下限及超差额</span><span><b class="dev-above">↑ 红色</b> 高于上限及超差额</span><span><i class="dot" style="background:#111"></i>公差内实测值</span></div><details class="rule-notes"><summary>查看规则与备注</summary><div class="rule-notes-body"><p>每个速度格先列复原、再列压缩；黑色为公差内实测值，黄色“↓”表示低于下限（超下限），红色“↑”表示高于上限（超上限），箭头后的数值为超差额（N）。悬停可查看该点规格范围。</p><p>“两电两速”和“全电全速”两列分别按各自固定判定范围显示产品级合格结果；切换电流只改变右侧测量明细，不改变这两列的判定口径。两电两速筛选时，1.1A不参与判定，因此不可选择。</p></div></details></div></details>`;curves.insertAdjacentElement('afterend',detailSection);

  [...detailSection.querySelectorAll('thead th')].slice(4).forEach((th,i)=>{const speed=[.052,.131,.262,.393,.524,1.048][i];th.className='detail-speed-head';th.dataset.detailSpeed=String(speed);th.innerHTML=`<span>${speed} m/s</span><div class="detail-spec"></div>`});


  let detailCurrent='1.1A',detailFilter='all',detailLoaded=false;window.getDetailFilter=()=>detailFilter;window.getDetailCurrent=()=>detailCurrent;const detailSpeeds=[.052,.131,.262,.393,.524,1.048],detailProducts=()=>prod.filter(p=>detailFilter==='two-pass'?p.twoCurrentTwoSpeedPass:detailFilter==='two-fail'?!p.twoCurrentTwoSpeedPass:detailFilter==='full-pass'?p.fullCurrentFullSpeedPass:detailFilter==='full-fail'?p.fullCurrentFullSpeedPass===false:true),statusBadge=pass=>`<span class="detail-status ${pass==null?'incomplete':pass?'pass':'fail'}">${pass==null?'数据不完整':pass?'合格':'不合格'}</span>`;

  const renderForceDetails=()=>{if(!detailLoaded)return;const rows=detailProducts();document.querySelector('#forceDetailCount').textContent=`显示 ${rows.length} / ${prod.length} 件`;document.querySelector('#forceDetailSummary').innerHTML=`当前显示 <strong>${detailCurrent}</strong> 测量明细，共 <strong>${rows.length} 件产品</strong>；产品级结果同时保留两电两速与全电全速两个判断维度。`;document.querySelector('#forceDetailBody').innerHTML=rows.map(p=>{const results=p.currents[detailCurrent].results,currentFailed=results.filter(r=>r.result==='below'||r.result==='above').length,currentMissing=results.filter(r=>r.value==null).length,cells=detailSpeeds.map(speed=>`<td>${['R','C'].map(dir=>{const r=results.find(x=>x.direction===dir&&x.speed===speed),dirText=dir==='R'?'复':'压',missing=r.value==null,value=missing?(p.deemedPassMissingPoints?'视同合格':'缺测'):`${fmt(r.value)} N`,dev=r.result==='below'?`↓${fmt(r.excess)} N`:r.result==='above'?`↑${fmt(r.excess)} N`:'',cls=r.result==='below'?'below':r.result==='above'?'above':missing?'missing':'pass',tip=missing?`${detailCurrent} ${dir==='R'?'复原':'压缩'} ${speed}m/s：${value}`:`${detailCurrent} ${dir==='R'?'复原':'压缩'} ${speed}m/s：规格${fmt(r.lsl)}–${fmt(r.usl)}N，实测${fmt(r.value)}N${dev?`，超差${fmt(r.excess)}N`:''}`;return `<div class="detail-measure ${cls}" title="${tip}"><span class="detail-dir">${dirText}</span><strong>${value}</strong>${dev?`<b>${dev}</b>`:''}</div>`}).join('')}</td>`).join('');return `<tr><td title="${p.damperId}">${p.damperId.slice(-5)}</td><td>${statusBadge(p.twoCurrentTwoSpeedPass)}</td><td>${statusBadge(p.fullCurrentFullSpeedPass)}</td><td><span class="detail-point-count ${currentFailed?'has-fail':''} ${currentMissing?'has-missing':''}">${currentFailed} / ${currentMissing}</span></td>${cells}</tr>`}).join('');document.querySelectorAll('[data-detail-current]').forEach(btn=>{const active=btn.dataset.detailCurrent===detailCurrent;btn.classList.toggle('active',active);btn.setAttribute('aria-pressed',String(active))})};

  const syncDetailCurrentTabs=()=>{const restricted=detailFilter.startsWith('two-'),tab11=document.querySelector('[data-detail-current="1.1A"]');tab11.disabled=restricted;tab11.title=restricted?'1.1A不参与两电两速判定':'';if(restricted&&detailCurrent==='1.1A')detailCurrent='0.03A'};document.querySelectorAll('[data-detail-current]').forEach(btn=>btn.addEventListener('click',()=>{if(btn.disabled)return;detailCurrent=btn.dataset.detailCurrent;renderForceDetails()}));document.querySelectorAll('[data-detail-filter]').forEach(btn=>btn.addEventListener('click',()=>{detailFilter=btn.dataset.detailFilter;document.querySelectorAll('[data-detail-filter]').forEach(b=>{const active=b===btn;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active))});syncDetailCurrentTabs();renderForceDetails()}));syncDetailCurrentTabs();

  const updateDetailSpecs=()=>{if(!detailLoaded)return;document.querySelectorAll('[data-detail-speed]').forEach(th=>{const speed=Number(th.dataset.detailSpeed),r=D.points.find(p=>p.current===detailCurrent&&p.direction==='R'&&p.speed===speed),c=D.points.find(p=>p.current===detailCurrent&&p.direction==='C'&&p.speed===speed),box=th.querySelector('.detail-spec'),cm=(v)=>v==null?'—':fmt(Math.abs(v));box.innerHTML=`<span class="spec-r">复 [${fmt(r?.lsl)}–${fmt(r?.usl)}] N</span><span class="spec-c">压 [${cm(c?.usl)}–${cm(c?.lsl)}] N（绝对值）</span>`})};detailSection.addEventListener('click',e=>{if(e.target.closest('[data-detail-current],[data-detail-filter]'))queueMicrotask(updateDetailSpecs)});const detailDisclosure=detailSection.querySelector('.force-detail-disclosure');detailDisclosure.addEventListener('toggle',()=>{if(detailDisclosure.open&&!detailLoaded){detailLoaded=true;renderForceDetails();updateDetailSpecs()}window.parent?.postMessage?.({type:'damper-fit-iframe'},'*')});window.refreshForceDetails=()=>{renderForceDetails();updateDetailSpecs()};

})()</script>'''

page=page.replace('</body></html>',section_layout_js+'</body></html>',1)

two_full_css='''.force-data-table{min-width:1369px;table-layout:fixed}.force-data-table th:first-child,.force-data-table td:first-child{width:120px;min-width:120px}.force-data-table th:nth-child(2),.force-data-table td:nth-child(2),.force-data-table th:nth-child(3),.force-data-table td:nth-child(3),.force-data-table th:nth-child(4),.force-data-table td:nth-child(4){width:78px;min-width:78px}.force-data-table th:nth-child(5),.force-data-table td:nth-child(5){width:115px;min-width:115px}.force-data-table th:nth-child(n+6),.force-data-table td:nth-child(n+6){width:150px;min-width:150px}'''

page=page.replace('</style>',two_full_css+'</style>',1)

page=page.replace('<button type="button" data-detail-filter="two-fail" aria-pressed="false">NG（两电两速）</button><button type="button" data-detail-filter="full-pass"', '<button type="button" data-detail-filter="two-fail" aria-pressed="false">NG（两电两速）</button><button type="button" data-detail-filter="two-full-pass" aria-pressed="false">OK（两电全速）</button><button type="button" data-detail-filter="two-full-fail" aria-pressed="false">NG（两电全速）</button><button type="button" data-detail-filter="full-pass"',1)

page=page.replace('<th>两电两速</th><th>全电全速</th><th>当前电流异常 / 缺测</th>', '<th>两电两速</th><th>两电全速</th><th>全电全速</th><th>当前电流异常 / 缺测</th>',1)

page=page.replace("detailFilter==='two-fail'?!p.twoCurrentTwoSpeedPass:detailFilter==='full-pass'", "detailFilter==='two-fail'?!p.twoCurrentTwoSpeedPass:detailFilter==='two-full-pass'?p.twoCurrentFullSpeedPass:detailFilter==='two-full-fail'?p.twoCurrentFullSpeedPass===false:detailFilter==='full-pass'",1)

page=page.replace("<td>${statusBadge(p.twoCurrentTwoSpeedPass)}</td><td>${statusBadge(p.fullCurrentFullSpeedPass)}</td><td><span class=\"detail-point-count", "<td>${statusBadge(p.twoCurrentTwoSpeedPass)}</td><td>${statusBadge(p.twoCurrentFullSpeedPass)}</td><td>${statusBadge(p.fullCurrentFullSpeedPass)}</td><td><span class=\"detail-point-count",1)

page=page.replace('产品级结果同时保留两电两速与全电全速两个判断维度。', '产品级结果同时保留两电两速、两电全速与全电全速三个判断维度。',1)

page=page.replace('“两电两速”和“全电全速”两列分别按各自固定判定范围显示产品级合格结果；', '“两电两速”“两电全速”和“全电全速”三列分别按各自固定判定范围显示产品级合格结果；',1)

page=page.replace("[...detailSection.querySelectorAll('thead th')].slice(4)", "[...detailSection.querySelectorAll('thead th')].slice(5)",1)

page=page.replace("1.1A不参与两电两速判定", "1.1A不参与两档电流判定口径",1)

page=page.replace("两电两速筛选时，1.1A不参与判定", "两电两速或两电全速筛选时，1.1A不参与判定",1)

page=page.replace("'两电两速筛选，仅展示0.03A和1.9A；'", "'两档电流口径筛选，仅展示0.03A和1.9A；'",1)

page=page.replace("'点击曲线后在图表下方查看明细；两电两速筛选仅显示0.03A和1.9A，其他筛选显示三档电流。", "'点击曲线后在图表下方查看明细；两档电流口径筛选仅显示0.03A和1.9A，其他筛选显示三档电流。",1)

page=page.replace('<span id="curveFilterCount" class="muted"></span>', '<label class="serial-filter-label">产品序列号 <input id="curveSerialFilter" type="search" placeholder="输入完整或部分编号"></label><span id="curveFilterCount" class="muted"></span><span class="curve-toolbar-actions"><button id="downloadFilteredData" class="download-filtered-button" type="button">下载当前筛选数据</button><button type="button" id="copyCurveGraphic" class="curve-copy-btn">图形复制</button></span>',1)

page=page.replace('<span id="forceDetailCount" class="muted"></span>', '<label class="serial-filter-label">产品序列号 <input id="detailSerialFilter" type="search" placeholder="输入或粘贴序列号，逗号、空格、换行都可以；Excel 连续文本也能查"></label><span id="forceDetailCount" class="muted"></span><button id="downloadDetailFilteredData" class="download-filtered-button" type="button">下载当前筛选数据</button>',1)

page=page.replace("let curveCurrent='1.1A',selectedCurveId=null,curveSoloSelected=false,curveFilter='all',showP50=true;const filteredCurveProducts=()=>prod.filter(p=>", "let curveCurrent='1.1A',selectedCurveId=null,curveSoloSelected=false,curveFilter='all',serialFilter='',showP50=true;window.getCurveFilter=()=>curveFilter;window.getSerialFilter=()=>serialFilter;window.serialAllows=p=>{if(window.__batchSerialIds&&window.__batchSerialIds.size){const key=String(p.damperId||'').toUpperCase().replaceAll(' ','').replaceAll(':','').replaceAll('：','');return window.__batchSerialIds.has(key)}return !serialFilter||p.damperId.toLowerCase().includes(serialFilter)};window.batchKeyOf=id=>{const m=String(id||'').match(/DZN01(\d{6})/);if(!m)return '未知';return m[1].slice(2,4)+'-'+m[1].slice(4,6)};window.batchAllows=p=>{if(!window.batchScope||!window.batchScope.length)return true;return window.batchScope.indexOf(window.batchKeyOf(p.damperId))>=0};const filteredCurveProducts=()=>prod.filter(p=>window.serialAllows(p)&&window.batchAllows(p)&&(window.sideAllows?window.sideAllows(p):true)&&(",1)

page=page.replace("curveFilter==='full-fail'?p.fullCurrentFullSpeedPass===false:true);", "curveFilter==='full-fail'?p.fullCurrentFullSpeedPass===false:true));",1)

page=page.replace("detailProducts=()=>prod.filter(p=>", "detailProducts=()=>prod.filter(p=>window.serialAllows(p)&&(",1)

page=page.replace("detailFilter==='full-fail'?p.fullCurrentFullSpeedPass===false:true),statusBadge", "detailFilter==='full-fail'?p.fullCurrentFullSpeedPass===false:true)),statusBadge",1)

serial_filter_js=(Path(__file__).resolve().parent/'batch_serial_curves.js').read_text(encoding='utf-8')
local_decrypt_js=(Path(__file__).resolve().parents[2]/'static'/'local-decrypt.js').read_text(encoding='utf-8').replace('</script','<\\/script')
# Live single-box typing still updates the overlay; batch import is handled in the injected script.
page=page.replace('</body></html>','<script>'+local_decrypt_js+'</script>'+serial_filter_js+'</body></html>',1)


if DOWNLOAD_XLSX:

    workbook_b64=base64.b64encode(DOWNLOAD_XLSX_BYTES).decode('ascii')

    workbook_name=json.dumps(DOWNLOAD_XLSX.name,ensure_ascii=False)

    download_js=f'''<script>(()=>{{const button=document.getElementById('downloadData');if(!button)return;const name={workbook_name},payload='{workbook_b64}';button.addEventListener('click',()=>{{const binary=atob(payload),bytes=new Uint8Array(binary.length);for(let i=0;i<binary.length;i++)bytes[i]=binary.charCodeAt(i);const blob=new Blob([bytes],{{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}}),url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=name;document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1500);const old=button.textContent;button.textContent='已生成下载';setTimeout(()=>button.textContent=old,1200)}})}})()</script>'''

    page=page.replace('</body></html>',download_js+'</body></html>',1)

page=page.replace('悬停可查看该点规格范围。','各速度的复原/压缩规格区间统一列在标题下方，悬停可查看单点完整信息。')

page=page.replace('两电两速','两电两速').replace('两电全速','两电全速')


two_full_js=r"""<script id="two-full-summary">(()=>{
  const n=D.scope.productCount,s=D.summary.twoCurrentFullSpeed;
  if(!s||!n)return;
  const kpis=document.querySelector('#kpis');
  if(kpis&&!kpis.querySelector('.two-full-kpi')){
    const cards=[...kpis.children];
    const anchor=cards.find(card=>card.querySelector('label')?.textContent.includes('超差测量点'));
    const card=document.createElement('div');
    card.className='kpi two-full-kpi';
    const tx=critText(s,n);card.innerHTML=`<label>两电全速合格</label><strong class="kpi-primary">${tx.primary}</strong><span class="kpi-count">${tx.count}</span>`;
    if(anchor)kpis.insertBefore(card,anchor);else kpis.append(card);
  }
  const svg=document.querySelector('#composition');
  if(svg&&!svg.querySelector('[data-two-full-bar]')){
    const y=246,barH=42,plotX=116,plotW=492,inc=s.incomplete||0,passW=plotW*s.pass/n,failW=plotW*s.fail/n,incW=plotW*inc/n;
    svg.setAttribute('viewBox','0 0 640 320');
    svg.insertAdjacentHTML('beforeend',`<g data-two-full-bar="1"><text x="14" y="${y+barH/2+4}" fill="#31546d" font-size="13" font-weight="700">两电全速</text><rect x="${plotX}" y="${y}" width="${passW}" height="${barH}" fill="#168c8c"/><text x="${plotX+passW/2}" y="${y+26}" text-anchor="middle" fill="white" font-size="${passW<80?10:12}" font-weight="700">合格 ${s.pass}</text><rect x="${plotX+passW}" y="${y}" width="${failW}" height="${barH}" fill="#c55252"/><text x="${plotX+passW+failW/2}" y="${y+26}" text-anchor="middle" fill="white" font-size="${failW<80?10:12}" font-weight="700">不合格 ${s.fail}</text>${inc?`<rect x="${plotX+passW+failW}" y="${y}" width="${incW}" height="${barH}" fill="#8a8f96"/><text x="${plotX+passW+failW+incW/2}" y="${y+26}" text-anchor="middle" fill="white" font-size="${incW<80?10:12}" font-weight="700">数据不完整 ${inc}</text>`:''}</g>`);
  }
  const sumline=document.querySelector('#sumline');
  const fullS=D.summary.fullCurrentFullSpeed, twoS=D.summary.twoCurrentTwoSpeed;
  if(sumline)sumline.textContent=`两电两速合格 ${twoS.pass} 件；两电全速${critText(s,n).html}；全电全速${critText(fullS,n).html}。`;
  const note=document.querySelector('.summary-chart .note');
  if(note){
    const currents=['0.03A','1.1A','1.9A'];
    const incomplete=prod.map(p=>{
      const missing=currents.filter(c=>{
        const cur=p.currents&&p.currents[c];
        if(!cur) return true;
        if(cur.complete===false) return true;
        const results=cur.results||[];
        return results.length&&!results.every(r=>r.result==='pass'||r.result==='below'||r.result==='above');
      });
      return missing.length?{id:p.damperId,missing}:null;
    }).filter(Boolean);
    const head='纳入门槛为两电两速8点齐全。数据不完整不计合格，仍计入样本，也不记入不合格只数。无样本写「-」。';
    if(!incomplete.length){
      note.textContent=head+'本次没有数据不完整的产品。';
    }else{
      const bits=incomplete.map(item=>`${item.id}（${item.missing.join('、')} 不完整，已纳入上述各项统计）`);
      note.textContent=head+`本次数据不完整 ${incomplete.length} 只：`+bits.join('；')+'。';
    }
  };
  const curve=document.querySelector('#curves>.section-summary');
  if(curve)curve.innerHTML=`两电两速合格 <strong>${twoS.pass}/${n}（${pct(twoS.yieldPct)}）</strong>；两电全速 <strong>${critText(s,n).html}</strong>；全电全速 <strong>${critText(fullS,n).html}</strong>。`;
})()</script>"""
page=page.replace('</body></html>',two_full_js+'</body></html>',1)


batch_scope_js=r"""<script id="batch-scope-script">(()=>{window.absForceTone=(v,a,b)=>{if(v==null||v===''||a==null||b==null)return '';const f=Math.abs(Number(v)),hi=Math.max(Math.abs(Number(a)),Math.abs(Number(b))),lo=Math.min(Math.abs(Number(a)),Math.abs(Number(b)));if(f>hi)return 'over-high';if(f<lo)return 'over-low';return '';};
  window.batchKeyOf=window.batchKeyOf||(id=>{const m=String(id||'').match(/DZN01(\d{6})/);if(!m)return '未知';return m[1].slice(2,4)+'-'+m[1].slice(4,6)});
  window.batchAllows=window.batchAllows||(p=>{if(!window.batchScope||!window.batchScope.length)return true;return window.batchScope.indexOf(window.batchKeyOf(p.damperId))>=0});
  window.batchScopedPoints=()=>{
    if(!window.batchScope||!window.batchScope.length||typeof prod==='undefined'||!D||!D.points)return D.points;
    const vis=prod.filter(p=>window.batchAllows(p)&&(window.sideAllows?window.sideAllows(p):true));
    return D.points.map(pt=>{
      let n=0,missing=0,pass=0,below=0,above=0;
      for(const p of vis){
        const rows=((p.currents||{})[pt.current]||{}).results||[];
        const hit=rows.find(x=>x.direction===pt.direction&&Number(x.speed)===Number(pt.speed));
        if(!hit||hit.value==null){missing+=1;continue;}
        n+=1;
        if(hit.result==='below')below+=1;
        else if(hit.result==='above')above+=1;
        else pass+=1;
      }
      return Object.assign({},pt,{n,missing,pass,below,above});
    });
  };
  const wrap=name=>{
    const fn=window[name];
    if(typeof fn!=='function')return;
    if(fn._batchWrapped)return;
    const orig=fn;
    window[name]=function(){
      if((name==='renderHeat'||name==='renderDist')&&D){const saved=D.points,savedFail=D.summary&&D.summary.failedPointResults;D.points=window.batchScopedPoints();if(D.summary)D.summary.failedPointResults=D.points.reduce((s,p)=>s+(p.below+p.above),0);try{return orig.apply(this,arguments);}finally{D.points=saved;if(D.summary)D.summary.failedPointResults=savedFail;}}
      return orig.apply(this,arguments);
    };
    window[name]._batchWrapped=true;
  };
  wrap('renderHeat');wrap('renderDist');wrap('renderProducts');
  const _rp=typeof renderProducts==='function'?renderProducts:null;
  if(_rp&&!_rp._batchVis){
    /* renderProducts uses prod directly; wrap already only works if global */
  }
  window.sideAllows=window.sideAllows||(p=>{if(!window.sideScope)return true;const prefixes=String(window.sideScope).split(',').map(s=>s.trim().toUpperCase()).filter(Boolean);if(!prefixes.length)return true;const id=String(p.damperId||'').toUpperCase().replaceAll(':','').replaceAll('：','');return prefixes.some(pre=>id.startsWith(pre));});
  window.setSideScope=function(prefix){window.sideScope=prefix||'';if(typeof renderHeat==='function')renderHeat();if(typeof renderCurve==='function')renderCurve();if(typeof renderDist==='function')renderDist();if(typeof renderProducts==='function')renderProducts();try{if(window.parent&&window.parent!==window)window.parent.postMessage({type:'damper-fit-iframe'},'*');}catch(error){}};
  window.setBatchScope=function(keys){
    window.batchScope=(!keys||!keys.length)?null:keys.map(String);
    if(typeof renderHeat==='function')renderHeat();
    if(typeof renderCurve==='function')renderCurve();
    if(typeof renderDist==='function')renderDist();
    if(typeof renderProducts==='function')renderProducts();
    try{if(window.parent&&window.parent!==window)window.parent.postMessage({type:'damper-fit-iframe'},'*');}catch(error){}
  };
})()</script>"""
page=page.replace('</body></html>',batch_scope_js+'</body></html>',1)


if IS_FRONT:

    page=page.replace('阻尼力曲线（后减-${c}）', '阻尼力曲线（前减-${c}）')

    (OUT/'前减振器_阻尼力批次分析.html').write_text(page,encoding='utf-8')

else:

    (OUT/'后减振器_阻尼力批次分析.html').write_text(page,encoding='utf-8')

print(json.dumps({'out':str(OUT),'products':len(products),'twoPass':two_pass,'fullPass':full_pass,'partial':partial,'deliveryFail':delivery_fail,'failedPoints':failed_point_total,'missing':snapshot['scope']['missingDampingPoints'],'duplicates':duplicate_audit,'downloadWorkbook':snapshot['downloadWorkbook']},ensure_ascii=False))
