from app import build_merged_fig, _to_html, parse_dpd, decode_text, _clean_raw_group
import pathlib
p = pathlib.Path(r'c:\Users\89315\Documents\GOLD\MI\Damping Force\DampingForceRawdata\JC251010045-001~008\SG-8#-1.9A.dpd')
d = parse_dpd(decode_text(p.read_bytes()), p.stem)
raw = d['rawdata']
print('rawdata shape:', raw.shape)
print('Speed dtype:', raw['Speed'].dtype, ' sample:', raw['Speed'].unique()[:3].tolist())
grp = raw[raw['Speed']=='0.052']
g = _clean_raw_group(grp, 's')
print('clean group shape:', g.shape, '  s head:', g['s'].head(3).tolist())
fig = build_merged_fig([d], 'sdf', 320)
print('traces:', len(fig.data))
html = _to_html(fig, 'main-sdf')
print('html len:', len(html))
print('--- first 600 chars ---')
print(html[:600])
