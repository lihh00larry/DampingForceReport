<script>(()=>{
  const panel=document.querySelector('#custom-relax');
  if(!panel||document.querySelector('#overband-details'))return;
  const box=document.createElement('div');
  box.id='overband-details';
  box.className='relax-overband';
  box.innerHTML=`<h3>超带宽产品明细</h3>
    <p class="relax-end-banner" id="overbandEndBanner" role="status"></p>
    <div class="controls"><label class="serial-filter-label">产品序列号 <input id="overbandSerialFilter" type="search" placeholder="输入完整或部分编号"></label><div class="download-btn-row"><button id="downloadOverbandData" class="download-filtered-button" type="button">下载超带宽明细</button><button id="downloadNewPassData" class="download-filtered-button" type="button">下载新增合格</button></div></div>
    <p class="section-summary" id="overbandSummary"></p>
    <div class="controls overband-filters"><span>与上方曲线同一套筛选</span>${[['all','全部'],['two-pass','合格（两电两速）'],['two-fail','不合格（两电两速）'],['two-full-pass','合格（两电全速）'],['two-full-fail','不合格（两电全速）'],['full-pass','合格（全电全速）'],['full-fail','不合格（全电全速）'],['new-only','仅显示此次放宽后合格']].map(([v,t])=>`<button type="button" data-over-filter="${v}">${t}</button>`).join('')}</div>
    <div class="table-wrap overband-wrap"><table><thead><tr><th>产品编号</th><th>电流</th><th>方向</th><th>速度</th><th>原标准范围</th><th>放宽后范围</th><th>放宽扭力数值</th><th>实测值</th><th>对比原标准超差</th><th>对放宽标准结果</th><th>当前判定</th></tr></thead><tbody id="overbandBody"></tbody></table></div>`;
  const results=panel.querySelector('#relaxResults');
  const applyRow=panel.querySelector('.relax-apply-row');
  if(results) results.insertAdjacentElement('afterend', box);
  else if(applyRow) applyRow.insertAdjacentElement('afterend', box);
  else panel.appendChild(box);
  if(typeof window.fillRelaxEndBanners==='function') window.fillRelaxEndBanners();

  const fmt1=v=>Number.isFinite(v)?Number(v).toFixed(1).replace(/\.0$/,''):'—';
  const baseInfo=r=>{
    const result=r._origResult??r._baseResult??(r.value==null?'missing':r.value<(r._baseLsl??r.lsl)?'below':r.value>(r._baseUsl??r.usl)?'above':'pass');
    const excess=r._origExcess??r._baseExcess??(result==='below'?(r._baseLsl??r.lsl)-r.value:result==='above'?r.value-(r._baseUsl??r.usl):0);
    return {result,excess};
  };
  const relaxedResult=r=>{
    const rl=r._relaxedLsl??r._baseLsl??r.lsl;
    const ru=r._relaxedUsl??r._baseUsl??r.usl;
    if(r.value==null) return 'missing';
    if(r.value<rl) return 'below';
    if(r.value>ru) return 'above';
    return 'pass';
  };
  const newlyIds=()=>new Set((window.getNewlyQualifiedSerials?.()||[]).map(String));
  const caliberFlag=v=>v===true?'已合格':v===false?'仍不合格':'无法判定';
  const verdictLine=(cls,text,isPass)=>`<span class="${cls}${isPass?' relaxed-pass':''}">${text}</span>`;
  const verdictHtml=(p,pointPass)=>{
    const two=p._relaxedTwo??p.twoCurrentTwoSpeedPass;
    const twoFull=p._relaxedTwoFull??p.twoCurrentFullSpeedPass;
    const full=p._relaxedFull??p.fullCurrentFullSpeedPass;
    const point=pointPass?'该测点放宽后合格':'该测点仍超差';
    return `<td class="verdict-cell">${verdictLine('point',point,!!pointPass)}${verdictLine('calibers','两电两速'+caliberFlag(two),two===true)}${verdictLine('calibers','两电全速'+caliberFlag(twoFull),twoFull===true)}${verdictLine('calibers','全电全速'+caliberFlag(full),full===true)}</td>`;
  };
  const productMatch=(p,f)=>{
    if(f==='new-only') return newlyIds().has(p.damperId);
    const two=p._relaxedTwo??p.twoCurrentTwoSpeedPass;
    const twoFull=p._relaxedTwoFull??p.twoCurrentFullSpeedPass;
    const full=p._relaxedFull??p.fullCurrentFullSpeedPass;
    return f==='two-pass'?two:f==='two-fail'?!two:f==='two-full-pass'?twoFull:f==='two-full-fail'?!twoFull:f==='full-pass'?full:f==='full-fail'?!full:true;
  };
  const modeLabel=()=>{
    const applied=typeof prod!=='undefined'&&prod.some(p=>Object.values(p.currents).some(c=>c.results.some(r=>r._relaxedLsl!=null&&(Math.abs(r._relaxedLsl-(r._baseLsl??r.lsl))>1e-9||Math.abs(r._relaxedUsl-(r._baseUsl??r.usl))>1e-9))));
    return applied?'自定义放宽':'原始公差';
  };
  let overFilter='all';
  let overSerial='';
  function render(){
    if(typeof prod==='undefined'||typeof currs==='undefined')return;
    if(window.__relaxSharedFilter) overFilter=window.__relaxSharedFilter;
    const shown=prod.filter(p=>(!overSerial||p.damperId.toLowerCase().includes(overSerial))&&productMatch(p,overFilter));
    const rows=[];
    const stillIds=new Set();
    let stillPoints=0;
    const allStillIds=new Set();
    let allStillPoints=0;
    const countStill=(p,r,c,intoRows)=>{
      const base=baseInfo(r);
      if(base.result==='pass'||base.result==='missing')return;
      const current=relaxedResult(r);
      if(current==='pass')return;
      const rl=r._relaxedLsl??r._baseLsl??r.lsl;
      const ru=r._relaxedUsl??r._baseUsl??r.usl;
      if(intoRows){
        const lowDelta=Math.abs(rl-(r._baseLsl??r.lsl));
        const highDelta=Math.abs(ru-(r._baseUsl??r.usl));
        const baseBoundary=base.result==='below'?(r._baseLsl??r.lsl):(r._baseUsl??r.usl);
        const basePct=100*base.excess/Math.max(Math.abs(baseBoundary),1);
        const relaxedExcess=current==='below'?rl-r.value:current==='above'?r.value-ru:0;
        stillIds.add(p.damperId);
        stillPoints+=1;
        rows.push(`<tr><td>${p.damperId}</td><td>${c}</td><td>${r.direction==='R'?'复原':'压缩'}</td><td>${r.speed} m/s</td><td><i>[${fmt1(r._baseLsl??r.lsl)}–${fmt1(r._baseUsl??r.usl)}] N</i></td><td>[${fmt1(rl)}–${fmt1(ru)}] N</td><td>低端 ${fmt1(Math.min(lowDelta,highDelta))} / 高端 ${fmt1(Math.max(lowDelta,highDelta))} N</td><td><strong>${fmt1(r.value)} N</strong></td><td class="base-dev">${base.result==='below'?'↓':'↑'}${fmt1(base.excess)} N（${fmt1(basePct)}%）</td><td class="relaxed-fail">仍超差 ${current==='below'?'↓':'↑'}${fmt1(relaxedExcess)} N</td>${verdictHtml(p,false)}</tr>`);
      }else{
        allStillIds.add(p.damperId);
        allStillPoints+=1;
      }
    };
    for(const p of prod) for(const c of currs) for(const r of p.currents[c].results) countStill(p,r,c,false);
    for(const p of shown) for(const c of currs) for(const r of p.currents[c].results) countStill(p,r,c,true);
    const body=document.querySelector('#overbandBody');
    if(body) body.innerHTML=rows.join('')||'<tr><td colspan="11">当前筛选范围内没有仍然超出原标准的测量点。</td></tr>';
    const summary=document.querySelector('#overbandSummary');
    if(summary){
      const filtered=overFilter!=='all'||!!overSerial;
      const same=stillIds.size===allStillIds.size&&stillPoints===allStillPoints;
      if(!filtered||same){
        summary.innerHTML=`按自定义放宽判定后，仍然超出原标准的有 <strong>${allStillIds.size}</strong> 件产品、<strong>${allStillPoints}</strong> 个测量点；原标准范围和红色虚线边界保持不变。`;
      }else{
        summary.innerHTML=`当前筛选范围内，仍然超出原标准的有 <strong>${stillIds.size}</strong> 件产品、<strong>${stillPoints}</strong> 个测量点；整批为 <strong>${allStillIds.size}</strong> 件、<strong>${allStillPoints}</strong> 个测量点。原标准范围和红色虚线边界保持不变。`;
      }
    }
    document.querySelectorAll('[data-over-filter]').forEach(b=>b.classList.toggle('active',b.dataset.overFilter===overFilter));
  }
  document.querySelectorAll('[data-over-filter]').forEach(btn=>btn.addEventListener('click',()=>{
    if(typeof window.applyRelaxSharedFilter==='function'){
      window.applyRelaxSharedFilter(btn.dataset.overFilter);
      return;
    }
    overFilter=btn.dataset.overFilter;
    render();
  }));
  window.addEventListener('relax-filter-changed',e=>{
    overFilter=(e.detail&&e.detail.filter)||'all';
    render();
  });
  document.querySelector('#overbandSerialFilter')?.addEventListener('input',e=>{overSerial=(e.target.value||'').trim().toLowerCase();render();});
  window.addEventListener('custom-relax-applied',render);
  render();
  if(!document.querySelector('#overband-verdict-style')){
    const st=document.createElement('style');
    st.id='overband-verdict-style';
    st.textContent='.relax-overband td.verdict-cell{text-align:left;line-height:1.4;white-space:normal;font-weight:700;color:#31546d;min-width:11em}.relax-overband td.verdict-cell .point,.relax-overband td.verdict-cell .calibers{display:block;white-space:nowrap}';
    document.head.appendChild(st);
  }
  document.querySelector('#downloadOverbandData')?.addEventListener('click',()=>{
    const table=box.querySelector('table');
    const lines=[...table.querySelectorAll('tr')].map(tr=>[...tr.children].map(cell=>'"'+cell.textContent.trim().replaceAll('"','""')+'"').join(','));
    const blob=new Blob(['\ufeff'+lines.join('\r\n')],{type:'text/csv;charset=utf-8'});
    const a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    a.download=`超带宽产品明细_${(modeLabel()||'原始公差').replaceAll(/[\\/:*?"<>|]/g,'_')}.csv`;
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),1200);
  });
})()</script>
