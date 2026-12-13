<script id="batch-serial-curves">(()=>{
  const SPLIT=/[,;|，；、\s\u00a0\u3000]+/;
  const HEADER=/^(序列号|产品序列号|产品编号|编号|图号|serial|serialno|serial_number|id|damperid)$/i;
  const SERIAL_RE=/[A-Za-z][A-Za-z0-9]*-\d+[:：]?DZN\d+[A-Za-z]\d+/g;
  const normalize=v=>String(v||'').replace(/[\s:：]/g,'').toUpperCase();
  const parseList=text=>{
    const seen=new Set(), out=[];
    const add=item=>{
      const raw=String(item||'').trim().replace(/^['"]|['"]$/g,'');
      if(!raw || HEADER.test(raw)) return;
      const key=normalize(raw);
      if(!key || seen.has(key)) return;
      seen.add(key);
      out.push(raw.replace(/[:：]/g,''));
    };
    const source=String(text||'');
    for(const part of source.split(SPLIT)){
      if(!part.trim()) continue;
      const glued=[...part.matchAll(SERIAL_RE)].map(m=>m[0]);
      if(glued.length>=2) glued.forEach(add);
      else if(glued.length===1 && normalize(part).length>normalize(glued[0]).length+2) add(glued[0]);
      else add(part);
    }
    if(out.length<=1){
      const all=[...source.matchAll(SERIAL_RE)].map(m=>m[0]);
      if(all.length>=2){
        seen.clear(); out.length=0;
        all.forEach(add);
      }
    }
    return out;
  };
  const mergeSerials=(base, extra)=>{
    const seen=new Set(), out=[];
    for(const item of [...(base||[]), ...(extra||[])]){
      const key=normalize(item);
      if(!key || seen.has(key)) continue;
      seen.add(key); out.push(item);
    }
    return out;
  };
  const matchSerials=(queries, ids)=>{
    const index=new Map();
    for(const id of ids){
      const key=normalize(id);
      if(!index.has(key)) index.set(key,[]);
      index.get(key).push(id);
    }
    const found=[], missing=[], ambiguous=[], ordered=[], seen=new Set();
    for(const query of queries){
      const q=normalize(query);
      let hits=index.get(q) ? [...index.get(q)] : [];
      if(!hits.length){
        for(const [key, list] of index.entries()){
          if(key.includes(q) || key.endsWith(q) || q.includes(key)) hits.push(...list);
        }
        const uniq=[]; const u=new Set();
        for(const id of hits){ if(!u.has(id)){ u.add(id); uniq.push(id);} }
        hits=uniq;
      }
      if(!hits.length){ missing.push(query); continue; }
      if(!index.has(q) && hits.length>1) ambiguous.push({query, ids:hits});
      for(const id of hits){
        found.push({query, id});
        if(!seen.has(id)){ seen.add(id); ordered.push(id); }
      }
    }
    return {found, missing, ambiguous, orderedIds:ordered};
  };
  const css=`
  .serial-batch-box{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  .serial-batch-panel{margin:8px 0 0;padding:12px;border:1px solid #d7e3eb;border-radius:12px;background:#fbfcfe;display:grid;gap:8px}
  .serial-batch-panel.hidden,.serial-curve-gallery.hidden,.serial-batch-status.hidden{display:none}
  .serial-batch-panel textarea{width:100%;min-height:92px;border:1px solid #c5d5e0;border-radius:10px;padding:8px 10px;font:13px/1.5 "Microsoft YaHei",Consolas,monospace;resize:vertical}
  .serial-batch-actions{display:flex;gap:8px;flex-wrap:wrap}
  .serial-batch-status{margin:10px 0 0;padding:10px 14px;border-radius:12px;background:#fff6e8;border:1px solid #ead2a8;color:#7a5a16;font-size:13px}
  .serial-batch-status .ok{color:#1c6b4a}
  .serial-batch-status .missing{color:#9e3434}
  .serial-curve-gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(420px,1fr));gap:14px;overflow:visible;margin:14px 0 0;padding:4px 2px 10px;background:#f2f6f9;border-radius:16px}
  .serial-curve-card{background:#fff;border:1px solid #d7e3eb;border-radius:16px;padding:12px 14px 8px;box-shadow:0 1px 2px #18324b0d}
  .serial-curve-card h3{margin:0 0 4px;font-size:14px;color:#174f77;word-break:break-all}
  .serial-curve-card .card-meta{margin:0 0 8px;color:#657786;font-size:12px}
  .serial-curve-card svg{width:100%;height:auto;display:block;background:#fbfcfe;border-radius:10px}
  .serial-filter-label{display:inline-flex;align-items:center;gap:8px;flex-wrap:wrap}
  .serial-filter-label input[type="search"], .serial-filter-label input[type="text"]{min-width:280px;min-height:34px}
  button.serial-search-btn{border:1px solid #174f77;border-radius:999px;padding:7px 16px;background:#174f77;color:#fff;font-weight:700;cursor:pointer}
  button.serial-search-btn:hover{background:#0f3e61}
  .download-filtered-button{margin-left:auto;border:1px solid #174f77;border-radius:999px;padding:7px 14px;background:#174f77;color:#fff;font-weight:700;cursor:pointer}
  .download-filtered-button:hover{background:#0f3e61}
  .curve-filters,.detail-filters{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
  button.serial-batch-btn{border:1px solid #a8bfd0;border-radius:999px;padding:6px 12px;background:#fff;color:#174f77;font-weight:700;cursor:pointer}
  button.serial-batch-btn.primary{background:#174f77;border-color:#174f77;color:#fff}
  button.serial-batch-btn:disabled{opacity:.45;cursor:not-allowed}
  `;
  if(!document.getElementById('batch-serial-style')){
    const style=document.createElement('style');
    style.id='batch-serial-style';
    style.textContent=css;
    document.head.appendChild(style);
  }

  const fmt=typeof window.fmt==='function'?window.fmt:(n=>n==null?'—':Number(n).toLocaleString('zh-CN',{maximumFractionDigits:1}));
  const drawOne=(svg, product, current)=>{
    const W=640,H=360,L=56,R=16,T=28,B=36,speeds=[.052,.131,.262,.393,.524,1.048];
    const results=(product.currents[current]&&product.currents[current].results)||[];
    const CURVE_AXIS_LOCK={'前减':{'0.03A':[-3000,4000],'1.1A':[-4000,6000],'1.9A':[-6000,9000]},'后减':{'0.03A':[-2000,3000],'1.1A':[-3000,5000],'1.9A':[-5000,8000]}};const CURVE_X_MAX=1.1;const curveAxisOf=(side,current)=>{const table=CURVE_AXIS_LOCK[side]||CURVE_AXIS_LOCK['前减'];return table[current]||table['1.9A'];};
    const _axisSide=(typeof D!=='undefined'&&D.scope&&D.scope.product==='前减振器')?'前减':'后减';
    const _axis=curveAxisOf(_axisSide,current);let lo=_axis[0], hi=_axis[1];
    const sx=v=>L+(v-speeds[0])*(W-L-R)/(CURVE_X_MAX-speeds[0]);
    const sy=v=>T+(hi-v)*(H-T-B)/(hi-lo);
    let s=`<text x="${W/2}" y="16" text-anchor="middle" font-size="12" font-weight="700" fill="#31546d">${current} · 力-速度曲线</text>`;
    for(let i=0;i<=6;i++){const y=T+i*(H-T-B)/6,val=hi-i*(hi-lo)/6;s+=`<line x1="${L}" x2="${W-R}" y1="${y}" y2="${y}" stroke="#e1e6ea"/><text x="${L-8}" y="${y+3}" text-anchor="end" font-size="9" fill="#657786">${fmt(val)}</text>`}
    for(const v of speeds){
      s+=`<line x1="${sx(v)}" x2="${sx(v)}" y1="${T}" y2="${H-B}" stroke="#e8ecef"/>`;
      if(v===.131||v===.524) s+=`<rect x="${sx(v)-14}" y="${H-B+4}" width="28" height="14" rx="7" fill="#fff2c9"/>`;
      s+=`<text x="${sx(v)}" y="${H-B+15}" text-anchor="middle" font-size="9" font-weight="${v===.131||v===.524?700:400}" fill="#657786">${v}</text>`;
    }
    s+=`<line x1="${L}" x2="${W-R}" y1="${sy(0)}" y2="${sy(0)}" stroke="#9baab3"/>`;
    for(const dir of ['R','C']){
      const arr=results.filter(r=>r.direction===dir).sort((a,b)=>a.speed-b.speed);
      for(const key of ['usl','lsl']){
        const d=arr.filter(r=>Number.isFinite(r[key])).map((r,i)=>`${i?'L':'M'}${sx(r.speed)} ${sy(r[key])}`).join(' ');
        if(d) s+=`<path d="${d}" fill="none" stroke="#e32626" stroke-width="1.8" stroke-dasharray="6 4"/>`;
      }
      const color=dir==='R'?'#2878b5':'#e17c32';
      let d='', open=false;
      for(const r of arr){
        if(r.value==null){open=false;continue;}
        d+=`${open?'L':'M'}${sx(r.speed)} ${sy(r.value)} `;
        open=true;
      }
      if(d) s+=`<path d="${d}" fill="none" stroke="${color}" stroke-width="2"/>`;
      for(const r of arr.filter(x=>x.value!=null)){
        const fail=r.result==='below'||r.result==='above';
        s+=`<circle cx="${sx(r.speed)}" cy="${sy(r.value)}" r="${fail?3.4:2.4}" fill="${fail?'#c55252':color}" stroke="white" stroke-width=".6"><title>${dir==='R'?'复原':'压缩'} ${r.speed}m/s ${r.value}N</title></circle>`;
      }
    }
    svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
    svg.innerHTML=s;
  };

  function enhance(opts){
    const input=document.querySelector(opts.input);
    if(!input || input.dataset.batchReady) return;
    input.dataset.batchReady='1';
    input.placeholder='输入或粘贴序列号，逗号、空格、换行都可以；Excel 连续文本也能查';
    const host=document.createElement('div');
    host.className='serial-batch-host';
    const box=document.createElement('div');
    box.className='serial-batch-box';
    const wrapTarget=input.closest('label')||input;
    wrapTarget.parentElement.insertBefore(host, wrapTarget);
    host.appendChild(box);
    box.appendChild(wrapTarget);
    const labelOrInput=wrapTarget;
    const searchBtn=document.createElement('button');
    searchBtn.type='button';
    searchBtn.className='serial-search-btn';
    searchBtn.textContent='搜索';
    if(labelOrInput.tagName==='LABEL') labelOrInput.appendChild(searchBtn);
    else box.appendChild(searchBtn);
    const file=document.createElement('input');
    file.type='file'; file.accept='.txt,.csv,.xlsx,.xlsm,text/plain,text/csv'; file.hidden=true;
    const toggle=document.createElement('button'); toggle.type='button'; toggle.className='serial-batch-btn'; toggle.textContent='批量导入';
    const fileBtn=document.createElement('button'); fileBtn.type='button'; fileBtn.className='serial-batch-btn'; fileBtn.textContent='继续从文件导入';
    const clearBtn=document.createElement('button'); clearBtn.type='button'; clearBtn.className='serial-batch-btn'; clearBtn.textContent='清除筛选';
    box.append(toggle, fileBtn, clearBtn, file);
    const panel=document.createElement('div');
    panel.className='serial-batch-panel hidden';
    panel.innerHTML=`<textarea placeholder="粘贴多个产品序列号，可用逗号、分号、空格或换行分隔。原先输入一个仍然有效。"></textarea><div class="serial-batch-actions"><button type="button" class="serial-batch-btn primary" data-apply>按这些序列号展示曲线</button><button type="button" class="serial-batch-btn" data-cancel>取消</button></div>`;
    const status=document.createElement('div'); status.className='serial-batch-status hidden';
    const showGallery=opts.showGallery!==false;
    const gallery=document.createElement('div'); gallery.className='serial-curve-gallery hidden';
    const mount=document.querySelector(opts.mount)||document.querySelector(opts.chartbox)||host.parentElement;
    host.appendChild(panel);
    if(mount){ mount.parentElement.insertBefore(status, mount.nextSibling); if(showGallery) status.after(gallery); }
    else { host.append(status, gallery); }

    let queryList=[];
    const allIds=()=> (opts.products?opts.products(): (typeof prod!=='undefined'?prod:[])).map(p=>p.damperId);
    const currentOf=()=> opts.current?opts.current(): (typeof curveCurrent!=='undefined'?curveCurrent:'1.1A');
    const applyQueries=(queries, sourceText)=>{
      queryList=queries;
      if(sourceText!=null) input.value=queries.length<=3?queries.join('，'):`已导入 ${queries.length} 个序列号`;
      const products=opts.products?opts.products():(typeof prod!=='undefined'?prod:[]);
      const result=matchSerials(queries, products.map(p=>p.damperId));
      opts.setFilter(queries, result);
      const foundN=result.orderedIds.length;
      const bits=[`<span class="ok">已找到 ${foundN} 只</span>`];
      if(result.missing.length) bits.push(`<span class="missing">未找到 ${result.missing.length} 个：${result.missing.map(x=>`<code>${x}</code>`).join('、')}</span>`);
      if(result.ambiguous.length) bits.push(`部分编号对应多只产品，已全部列出。`);
      if(!queries.length){ status.classList.add('hidden'); gallery.classList.add('hidden'); gallery.innerHTML=''; return; }
      status.innerHTML=bits.join('　');
      status.classList.remove('hidden');
      if(showGallery) renderGallery(result.orderedIds.map(id=>products.find(p=>p.damperId===id)).filter(Boolean), currentOf());
      else { gallery.classList.add('hidden'); gallery.innerHTML=''; }
    };
    const renderGallery=(items, current)=>{
      if(!items.length){ gallery.classList.add('hidden'); gallery.innerHTML=''; return; }
      gallery.classList.remove('hidden');
      gallery.innerHTML=items.map(p=>{
        const two=p.twoCurrentTwoSpeedPass, full=p.fullCurrentFullSpeedPass;
        const twoText=two==null?'-':(two?'两电两速合格':'两电两速不合格');
        const fullText=full==null?'-':(full?'全电全速合格':'全电全速不合格');
        return `<article class="serial-curve-card" data-id="${p.damperId}"><h3>${p.damperId}</h3><p class="card-meta">${twoText} · ${fullText}</p><svg role="img" aria-label="${p.damperId} 阻尼力曲线"></svg></article>`;
      }).join('');
      gallery.querySelectorAll('.serial-curve-card').forEach(card=>{
        const p=items.find(x=>x.damperId===card.dataset.id);
        if(p) drawOne(card.querySelector('svg'), p, current);
      });
    };
    const fromInput=()=>{
      const raw=input.value.trim();
      if(!raw || raw.startsWith('已导入 ')){
        if(queryList.length) applyQueries(queryList);
        else { queryList=[]; opts.setFilter([], {orderedIds:[], missing:[], ambiguous:[]}); status.classList.add('hidden'); gallery.classList.add('hidden'); }
        return;
      }
      const queries=parseList(raw);
      if(queries.length<=1){
        // 单个或部分编号仍按包含匹配；多个则精确按清单筛选
        queryList=[];
        opts.setFilter(queries[0]||raw, null);
        status.classList.add('hidden');
        gallery.classList.add('hidden');
        return;
      }
      applyQueries(queries);
    };
    input.addEventListener('input', ()=>{
      const raw=input.value.trim();
      if(raw.startsWith('已导入 ')) return;
      if(!raw || parseList(raw).length<=1) fromInput();
    });
    input.addEventListener('change', fromInput);
    input.addEventListener('keydown', e=>{ if(e.key==='Enter'){ e.preventDefault(); fromInput(); } });
    input.addEventListener('paste', ()=>setTimeout(fromInput, 0));
    searchBtn.addEventListener('click', fromInput);
    window.setSerialFilter=value=>{
      if(Array.isArray(value)) applyQueries(value);
      else { input.value=value||''; queryList=[]; fromInput(); }
    };

    toggle.addEventListener('click', ()=>{
      panel.classList.toggle('hidden');
      if(!panel.classList.contains('hidden')){
        const ta=panel.querySelector('textarea');
        if(!ta.value && queryList.length) ta.value=queryList.join('\n');
        ta.focus();
      }
    });
    panel.querySelector('[data-cancel]').addEventListener('click', ()=>panel.classList.add('hidden'));
    panel.querySelector('[data-apply]').addEventListener('click', ()=>{
      const queries=parseList(panel.querySelector('textarea').value);
      if(!queries.length){ status.innerHTML='<span class="missing">请先粘贴或导入至少一个序列号。</span>'; status.classList.remove('hidden'); return; }
      applyQueries(queries, panel.querySelector('textarea').value);
      panel.classList.add('hidden');
    });
    clearBtn.addEventListener('click', ()=>{
      queryList=[]; input.value=''; panel.querySelector('textarea').value='';
      file.value='';
      opts.setFilter('', null);
      status.classList.add('hidden'); gallery.classList.add('hidden'); gallery.innerHTML='';
    });
    const ingestFile=async f=>{
      if(!f) return;
      const name=f.name.toLowerCase();
      let queries=[];
      if(name.endsWith('.xlsx')||name.endsWith('.xlsm')){
        try{
          const plain=window.LocalFileDecrypt?await window.LocalFileDecrypt.ensurePlain(f):f;
          const fd=new FormData(); fd.append('file', plain, f.name);
          const r=await fetch('/batch_portable/api/parse-serials',{method:'POST', body:fd});
          const d=await r.json();
          if(!r.ok) throw new Error(d.error||'未能识别 Excel 中的序列号');
          queries=d.serials||[];
        }catch(err){
          status.innerHTML=`<span class="missing">无法从 Excel 读取：${err.message}。也可另存为 TXT / CSV 后再导入，或直接粘贴。</span>`;
          status.classList.remove('hidden');
          return;
        }
      }else{
        const text=await f.text();
        queries=parseList(text);
      }
      if(!queries.length){ status.innerHTML='<span class="missing">文件里没有识别到序列号（请把序列号放在第一列，可带表头）。</span>'; status.classList.remove('hidden'); return; }
      const merged=mergeSerials(queryList, queries);
      panel.querySelector('textarea').value=merged.join('\n');
      applyQueries(merged);
    };
    fileBtn.addEventListener('click', ()=>file.click());
    file.addEventListener('change', ()=>{ ingestFile(file.files[0]); file.value=''; });
    window.addEventListener('report-filter-change', ()=>{
      if(!queryList.length) return;
      const products=opts.products?opts.products():(typeof prod!=='undefined'?prod:[]);
      const result=matchSerials(queryList, products.map(p=>p.damperId));
      renderGallery(result.orderedIds.map(id=>products.find(p=>p.damperId===id)).filter(Boolean), currentOf());
    });
    return {parseList, matchSerials, applyQueries};
  }

  const hookMain=()=>{
    const input=document.querySelector('#curveSerialFilter');
    if(!input) return;
    enhance({
      input:'#curveSerialFilter',
      chartbox:'#curveBox',
      mount:'#curveBox',
      showGallery:false,
      current:()=>typeof curveCurrent!=='undefined'?curveCurrent:'1.1A',
      products:()=>typeof prod!=='undefined'?prod:[],
      setFilter:(value, result)=>{
        if(result && result.orderedIds){
          serialFilter='';
          window.__batchSerialIds=new Set(result.orderedIds.map(normalize));
        }else{
          window.__batchSerialIds=null;
          serialFilter=typeof value==='string'?value.trim().toLowerCase():'';
        }
        selectedCurveId=null;
        const detailInput=document.querySelector('#detailSerialFilter');
        if(detailInput && detailInput!==input) detailInput.value=input.value;
        renderCurve();
        window.refreshForceDetails?.();
        window.dispatchEvent(new CustomEvent('report-filter-change'));
      }
    });
    const original=typeof filteredCurveProducts==='function'?filteredCurveProducts:null;
    // Wrap membership: when a batch is active, restrict to those IDs in addition to other filters.
    // filteredCurveProducts already includes serialFilter substring; we keep that for single input.
    if(original && !window.__batchSerialWrapped){
      window.__batchSerialWrapped=true;
      // serialFilter path stays; batch IDs applied here by patching after definition is hard.
    }
  };

  const RESULT_PRED={
    all:()=>true,
    'two-pass':p=>p.twoCurrentTwoSpeedPass,
    'two-fail':p=>!p.twoCurrentTwoSpeedPass,
    'two-full-pass':p=>p.twoCurrentFullSpeedPass,
    'two-full-fail':p=>p.twoCurrentFullSpeedPass===false,
    'full-pass':p=>p.fullCurrentFullSpeedPass,
    'full-fail':p=>p.fullCurrentFullSpeedPass===false
  };
  const filteredBy=filterName=>{
    const pred=RESULT_PRED[filterName]||RESULT_PRED.all;
    const list=typeof prod!=='undefined'?prod:[];
    return list.filter(p=>(typeof window.serialAllows==='function'?window.serialAllows(p):true)&&pred(p));
  };
  const csvCell=v=>{
    const s=v==null?'':String(v);
    return /[",\n\r]/.test(s)?'"'+s.replaceAll('"','""')+'"':s;
  };
  const downloadRows=(rows, namePart)=>{
    if(!rows.length){
      alert('当前筛选条件下没有产品，未生成文件。');
      return;
    }
    const speeds=[.052,.131,.262,.393,.524,1.048];
    const currents=['0.03A','1.1A','1.9A'];
    const headers=['产品序列号','两电两速','两电全速','全电全速'];
    for(const cur of currents){
      for(const sp of speeds){
        headers.push(`${cur} 复原 ${sp}`, `${cur} 压缩 ${sp}`);
      }
    }
    const passText=v=>v==null?'数据不完整':(v?'合格':'不合格');
    const lines=[headers.join(',')];
    for(const p of rows){
      const cells=[p.damperId, passText(p.twoCurrentTwoSpeedPass), passText(p.twoCurrentFullSpeedPass), passText(p.fullCurrentFullSpeedPass)];
      for(const cur of currents){
        const results=(p.currents[cur]&&p.currents[cur].results)||[];
        for(const sp of speeds){
          for(const dir of ['R','C']){
            const r=results.find(x=>x.direction===dir&&Number(x.speed)===sp);
            cells.push(r==null||r.value==null?'':r.value);
          }
        }
      }
      lines.push(cells.map(csvCell).join(','));
    }
    const unit=(typeof D!=='undefined'&&D.scope&&D.scope.product==='前减振器')?'前减':'后减';
    const blob=new Blob(['\uFEFF'+lines.join('\r\n')],{type:'text/csv;charset=utf-8'});
    const a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    a.download=`${unit}_${namePart}_${rows.length}只.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(()=>URL.revokeObjectURL(a.href),1500);
  };
  const hookDownloadButton=(id, getFilter, namePart)=>{
    const btn=document.getElementById(id);
    if(!btn || btn.dataset.localReady) return;
    btn.dataset.localReady='1';
    btn.addEventListener('click', ev=>{
      ev.preventDefault();
      ev.stopImmediatePropagation();
      downloadRows(filteredBy(getFilter()), namePart);
    }, true);
  };

  const ensureDetailSearch=()=>{
    const section=document.getElementById('force-details');
    if(!section) return;
    const count=section.querySelector('#forceDetailCount');
    if(!count) return;
    let input=document.getElementById('detailSerialFilter');
    if(!input){
      const label=document.createElement('label');
      label.className='serial-filter-label';
      label.append('产品序列号 ');
      input=document.createElement('input');
      input.id='detailSerialFilter';
      input.type='search';
      label.appendChild(input);
      count.parentElement.insertBefore(label, count);
    }
    if(!document.getElementById('downloadDetailFilteredData')){
      const dl=document.createElement('button');
      dl.id='downloadDetailFilteredData';
      dl.type='button';
      dl.className='download-filtered-button';
      dl.textContent='下载当前筛选数据';
      count.after(dl);
    }
    if(input.dataset.batchReady) return;
    input.dataset.batchReady='1';
    input.placeholder='输入或粘贴序列号，逗号、空格、换行都可以；Excel 连续文本也能查';
    let searchBtn=input.parentElement && input.parentElement.tagName==='LABEL'
      ? [...input.parentElement.querySelectorAll('button.serial-search-btn')].find(Boolean)
      : null;
    if(!searchBtn){
      searchBtn=document.createElement('button');
      searchBtn.type='button';
      searchBtn.className='serial-search-btn';
      searchBtn.textContent='搜索';
      if(input.parentElement && input.parentElement.tagName==='LABEL') input.parentElement.appendChild(searchBtn);
      else input.after(searchBtn);
    }
    const run=()=>{
      const raw=input.value.trim();
      if(typeof window.setSerialFilter==='function') window.setSerialFilter(raw);
      else{
        const curve=document.querySelector('#curveSerialFilter');
        if(curve) curve.value=raw;
        if(typeof serialFilter!=='undefined') serialFilter=raw.toLowerCase();
        window.__batchSerialIds=null;
        if(typeof renderCurve==='function') renderCurve();
        window.refreshForceDetails?.();
      }
    };
    searchBtn.addEventListener('click', run);
    input.addEventListener('keydown', e=>{ if(e.key==='Enter'){ e.preventDefault(); run(); } });
    input.addEventListener('paste', ()=>setTimeout(run, 0));
    const curve=document.querySelector('#curveSerialFilter');
    if(curve && curve.value && !input.value) input.value=curve.value;
  };

  hookMain();
  ensureDetailSearch();
  hookDownloadButton('downloadFilteredData', ()=>window.getCurveFilter?.()||'all', '曲线筛选');
  hookDownloadButton('downloadDetailFilteredData', ()=>window.getDetailFilter?.()||document.querySelector('[data-detail-filter].active')?.dataset.detailFilter||'all', '明细筛选');
  window.DamperSerialBatch={parseList, matchSerials, enhance, normalize, downloadRows};
})()</script>
