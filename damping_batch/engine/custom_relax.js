
<script>(()=>{
  const SPEEDS=[.052,.131,.262,.393,.524,1.048];
  const CURRS=['0.03A','1.1A','1.9A'];
  const LIMITS=[
    {key:'R_usl', dir:'R', edge:'usl', label:'复原上限'},
    {key:'R_lsl', dir:'R', edge:'lsl', label:'复原下限'},
    {key:'C_usl', dir:'C', edge:'usl', label:'压缩上限'},
    {key:'C_lsl', dir:'C', edge:'lsl', label:'压缩下限'},
  ];
  const TWO=new Set([.131,.524]);
  const palette=['#4472c4','#ed7d31','#70ad47','#ffc000','#5b9bd5','#c00000','#7030a0','#00b0f0','#548235','#bf9000','#2f5597','#c55a11','#a5a5a5','#00a6a6','#e83e8c','#7f6000'];
  const sideLabel=id=>{
    const p=id.split('-')[0].toUpperCase();
    if(p.endsWith('2E')&&p.startsWith('EQ'))return '前左';
    if(p.endsWith('1E')&&p.startsWith('EQ'))return '前右';
    if(p.endsWith('2E')&&p.startsWith('AQ'))return '后左';
    if(p.endsWith('1E')&&p.startsWith('AQ'))return '后右';
    return D.scope.product==='前减振器'?'前减':'后减';
  };
  const endLabel=()=>D.scope.product==='前减振器'?'前减':'后减';
  const otherEndLabel=()=>endLabel()==='前减'?'后减':'前减';
  const fillRelaxEndBanners=()=>{
    const unit=endLabel(), other=otherEndLabel(), n=prod.length;
    const applyEl=document.querySelector('#relaxEndBanner');
    if(applyEl) applyEl.innerHTML='当前调整对象：<strong>整批'+unit+'</strong>（共 '+n+' 只）。点击「点击生效」后，只对这一端的全部产品生效，'+other+'不受影响。';
    const resEl=document.querySelector('#relaxResultBanner');
    if(resEl) resEl.innerHTML='以下放宽结果仅针对<strong>整批'+unit+'</strong>（共 '+n+' 只）。';
    const heading=document.querySelector('#relaxResultHeading');
    if(heading) heading.textContent='生效结果（整批'+unit+'）';
    const overH=document.querySelector('#overband-details h3');
    if(overH) overH.textContent='超带宽产品明细（整批'+unit+'）';
    const overB=document.querySelector('#overbandEndBanner');
    if(overB) overB.innerHTML='以下明细仅针对<strong>整批'+unit+'</strong>。';
  };
  window.fillRelaxEndBanners=fillRelaxEndBanners;
  const fmt=n=>n==null?'—':Number(n).toLocaleString('zh-CN',{maximumFractionDigits:1});
  const pct=n=>Number(n).toFixed(2)+'%';

  for(const p of prod) for(const c of CURRS) for(const r of p.currents[c].results){
    if(r._baseLsl==null){r._baseLsl=r.lsl; r._baseUsl=r.usl;}
    if(r._origResult==null){
      r._origResult=r.value==null?'missing':r.value<r._baseLsl?'below':r.value>r._baseUsl?'above':'pass';
      r._origExcess=r._origResult==='below'?r._baseLsl-r.value:r._origResult==='above'?r.value-r._baseUsl:0;
    }
  }

  const cfg={};
  for(const c of CURRS){
    cfg[c]={};
    for(const s of SPEEDS){
      cfg[c][s]={};
      for(const lim of LIMITS) cfg[c][s][lim.key]={mode:'abs', value:0};
    }
  }

  document.querySelector('.tolerance-toolbar')?.remove();
  document.querySelector('#relax-impact')?.remove();
  document.querySelector('a[href="#relax-impact"]')?.remove();

  const host=document.querySelector('#summary')||document.querySelector('.page');
  const panel=document.createElement('section');
  panel.className='section custom-relax-panel';
  panel.id='custom-relax';
  panel.innerHTML=`
    <p class="virtual-kicker">模拟预测 · 非正式判定</p>
    <h2>虚拟预测与调整</h2>
    <p class="panel-note">以下内容不是实测结论，也不会改写上文的合格率、曲线和判定。这里通过按速度点放大阻尼力上限（也可单独放宽下限），模拟预计可能增加的合格产品数量。每个电流的每个速度点可单独设定复原/压缩的上限与下限。默认采用绝对值输入且数值为 0；修改后点击「点击生效」才重算。百分比与绝对值都向外扩展带宽（压缩负值同样放宽，不会越放越严）。0.131 / 0.524 为两电两速点。</p>
    <div class="relax-current-tabs" role="group">${CURRS.map((c,i)=>`<button type="button" data-relax-current="${c}" class="${i===2?'active':''}">${c}</button>`).join('')}</div>
    <p class="panel-note" id="relaxCurrentHint">当前显示 1.9A · 6 个速度点</p>
    <div class="relax-table-wrap"><table class="relax-table"><thead><tr><th>速度 m/s</th>${LIMITS.map(l=>`<th>${l.label}</th>`).join('')}</tr></thead><tbody id="relaxBody"></tbody></table></div>
    <p class="relax-end-banner" id="relaxEndBanner" role="status"></p>
    <div class="relax-apply-row"><button type="button" id="relaxApply">点击生效</button><span class="hint">生效后重算：各速度点新增合格件数、合格率变化，以及复原+压缩同图曲线。</span></div>
    <div class="relax-apply-confirm" id="relaxApplyConfirm" hidden>
      <p class="relax-apply-confirm-kicker">生效提醒</p>
      <h3 id="relaxApplyConfirmTitle">本次将对整批前减生效</h3>
      <p id="relaxApplyConfirmBody">只作用于当前这一端的全部产品，后减不受影响。</p>
      <div class="relax-apply-confirm-actions"><button type="button" id="relaxApplyConfirmCancel">取消</button><button type="button" id="relaxApplyConfirmOk">确定生效</button></div>
    </div>
    <p class="panel-note" id="relaxApplyExplain"><strong>结果关系：</strong>「超带宽产品」是按当前输入重新检查后仍超出虚拟带宽的产品；「新增合格产品 · 力-速度曲线」只绘制原判不合格、经当前虚拟带宽后转为合格的产品。两处都使用同一组已生效参数和同一产品口径，因此数量与曲线可按产品编号统一核对，但含义不相同。</p>
    <div class="relax-results hidden" id="relaxResults">
      <p class="relax-end-banner relax-result-banner" id="relaxResultBanner" role="status"></p>
      <h3 id="relaxResultHeading">生效结果</h3>
      <div class="relax-kpi-pair" id="relaxKpis"></div>
      <div class="relax-new-summary" id="relaxNewSummary"></div>
      <div class="chart-row">
        <div class="chart-card"><svg id="relaxPassCompare" viewBox="0 0 640 280" role="img" aria-label="分位置两电两速合格率对照"></svg></div>
        <div class="chart-card"><svg id="relaxSpeedBars" viewBox="0 0 640 220" role="img" aria-label="按速度点新增合格件数"></svg></div>
      </div>
      <h3>新增合格产品 · 力-速度曲线</h3>
      <p class="panel-note">展示新增合格产品在所选电流下的复原、压缩力值曲线。画法、颜色、坐标和交互与上文「阻尼力曲线」相同：红色虚线为各速度原规格上下限，公差区间不填充底色；图内 P50 位置和 P10–P90 带宽占比先按六个速度分别归一，再取六速度中位数汇总。点击任一产品曲线或测点，可查看产品明细。</p>
      <div class="curve-stage" id="relaxCurveStage">
      <div class="controls curve-filters" role="group" aria-label="新增合格产品筛选">
        ${[['all','全部'],['two-pass','OK（两电两速）'],['two-fail','NG（两电两速）'],['two-full-pass','OK（两电全速）'],['two-full-fail','NG（两电全速）'],['full-pass','OK（全电全速）'],['full-fail','NG（全电全速）'],['new-only','仅显示此次放宽后合格']].map(([v,t],i)=>`<button type="button" data-relax-curve-filter="${v}" class="${i===0?'active':''}" aria-pressed="${i===0?'true':'false'}">${t}</button>`).join('')}
        <label class="serial-filter-label">产品序列号 <input id="relaxCurveSerialFilter" type="search" placeholder="输入完整或部分编号"></label>
        <span id="relaxCurveFilterCount" class="muted"></span>
      </div>
      <div class="chartbox" id="relaxCurveBox"><div class="curve-fs-bar"><span class="curve-fs-title" id="relaxChartTitle">阻尼力曲线</span><div class="curve-tabs-row"><div class="curve-current-tabs" role="group" aria-label="新增合格曲线电流选择" id="relaxCurveCurrentTabs">${CURRS.map((c,i)=>`<button type="button" data-relax-curve-current="${c}" class="${i===2?'active':''}" aria-pressed="${i===2?'true':'false'}">${c}</button>`).join('')}</div><span class="curve-side-badge" id="relaxSideBadge" role="status"></span></div><div class="curve-fs-tools"><div class="relax-inframe-controls"><button id="relaxToggleP50" class="p50-toggle active" type="button" aria-pressed="true">隐藏 P50</button><button id="relaxToggleSoloSelected" class="solo-selected-toggle" type="button" aria-pressed="false" disabled>仅看当前选定件</button><span id="relaxCurvePicked" class="muted">点击曲线查看产品明细</span></div><div class="curve-zoom-tools" id="relaxZoomTools"><button type="button" id="relaxZoomOut">缩小</button><button type="button" id="relaxZoomIn">放大</button><button type="button" id="relaxZoomReset">还原</button><button type="button" id="relaxPanHand" aria-pressed="false">小手</button></div>
        <button id="relaxExpandCurve" class="curve-expand-toggle" type="button">放大曲线并横向查看</button></div></div><button type="button" class="curve-exit-full" id="relaxExitCurveFull" hidden>退出全屏</button>
        <svg id="relaxNewCurve" viewBox="0 0 1100 760" role="img" aria-label="新增合格产品的复原与压缩阻尼力曲线"></svg>
        <div class="curve-detail-panel">
          <div class="curve-detail-heading">
            <strong>所选产品测量明细</strong>
            <span class="muted" id="relaxCurveDetailIntro">点击曲线后显示；先列复原，再列压缩，速度点横向排列。</span>
            <span class="curve-tone-legend" aria-label="颜色示意"><span class="tone-swatch over-high">↑ 超上限</span><span class="tone-swatch over-low">↓ 超下限</span></span>
          </div>
          <div class="curve-detail-wrap">
            <table class="curve-details">
              <thead><tr><th>电流 / 方向</th><th>0.052 m/s</th><th>0.131 m/s</th><th>0.262 m/s</th><th>0.393 m/s</th><th>0.524 m/s</th><th>1.048 m/s</th></tr></thead>
              <tbody id="relaxCurveDetail"></tbody>
            </table>
          </div>
        </div>
      </div></div><!--relax-stage-end-->
    </div>`;
  const pageEl=document.querySelector('.page');
  if(pageEl) pageEl.appendChild(panel);
  else (host||document.body).appendChild(panel);
  fillRelaxEndBanners();

  let activeCurrent='1.9A';
  const renderTable=()=>{
    document.querySelector('#relaxCurrentHint').textContent=`当前显示 ${activeCurrent} · 6 个速度点`;
    document.querySelectorAll('[data-relax-current]').forEach(b=>b.classList.toggle('active',b.dataset.relaxCurrent===activeCurrent));
    const body=document.querySelector('#relaxBody');
    body.innerHTML=SPEEDS.map(speed=>{
      const two=TWO.has(speed);
      const cells=LIMITS.map(lim=>{
        const st=cfg[activeCurrent][speed][lim.key];
        return `<td><div class="limit-cell">
          <select data-c="${activeCurrent}" data-s="${speed}" data-k="${lim.key}" data-field="mode">
            <option value="none"${st.mode==='none'?' selected':''}>不放宽</option>
            <option value="pct"${st.mode==='pct'?' selected':''}>百分比</option>
            <option value="abs"${st.mode==='abs'?' selected':''}>绝对值</option>
          </select>
          <input type="number" step="any" min="0" value="${st.value}" data-c="${activeCurrent}" data-s="${speed}" data-k="${lim.key}" data-field="value" ${st.mode==='none'?'disabled':''}>
        </div></td>`;
      }).join('');
      return `<tr class="${two?'two-speed-row':''}"><th>${speed}${two?' <small>两电两速点</small>':''}</th>${cells}</tr>`;
    }).join('');
  };
  renderTable();
  document.querySelectorAll('[data-relax-current]').forEach(btn=>btn.addEventListener('click',()=>{activeCurrent=btn.dataset.relaxCurrent;renderTable();if(typeof drawNewCurve==='function'&&relaxCurveProducts.length) drawNewCurve(relaxCurveProducts, activeCurrent);}));
  panel.addEventListener('change',e=>{
    const el=e.target.closest('[data-field]'); if(!el)return;
    const {c,s,k,field}=el.dataset; const speed=+s;
    if(field==='mode'){cfg[c][speed][k].mode=el.value; renderTable();}
    else cfg[c][speed][k].value=Number(el.value)||0;
  });
  panel.addEventListener('input',e=>{
    const el=e.target.closest('input[data-field="value"]'); if(!el)return;
    const {c,s,k}=el.dataset; cfg[c][+s][k].value=Number(el.value)||0;
  });

  const relaxedFor=(r, current)=>{
    const speed=r.speed, dir=r.direction;
    const uslKey=dir+'_usl', lslKey=dir+'_lsl';
    const u=cfg[current][speed][uslKey], l=cfg[current][speed][lslKey];
    let usl=r._baseUsl, lsl=r._baseLsl;
    if(u.mode==='pct') usl=r._baseUsl + Math.abs(r._baseUsl)*u.value/100;
    else if(u.mode==='abs') usl=r._baseUsl + u.value;
    if(l.mode==='pct') lsl=r._baseLsl - Math.abs(r._baseLsl)*l.value/100;
    else if(l.mode==='abs') lsl=r._baseLsl - l.value;
    return {lsl, usl};
  };

  const classify=(r,current)=>{
    const b=relaxedFor(r,current);
    r._relaxedLsl=b.lsl; r._relaxedUsl=b.usl;
    r.lsl=r._baseLsl; r.usl=r._baseUsl;
    if(r.value==null){r.result='missing';r.excess=null;r.excessPct=null;return}
    if(r.value<b.lsl){r.result='below';r.excess=b.lsl-r.value;r.excessPct=r.excess/Math.max(Math.abs(b.lsl),1)*100}
    else if(r.value>b.usl){r.result='above';r.excess=r.value-b.usl;r.excessPct=r.excess/Math.max(Math.abs(b.usl),1)*100}
    else {r.result='pass';r.excess=0;r.excessPct=0}
  };

  const criterionComplete=results=>Array.isArray(results)&&results.length&&results.every(r=>r&&r.result!=='missing'&&r.result!=='no-limit');
  const criterionPass=results=>criterionComplete(results)&&results.every(r=>r.result==='pass');
  const criterionState=results=>criterionComplete(results)?results.every(r=>r.result==='pass'):null;

  const origTwoPass=p=>{
    for(const c of ['0.03A','1.9A']) for(const d of ['R','C']) for(const s of [.131,.524]){
      const r=p.currents[c].results.find(x=>x.direction===d&&x.speed===s);
      if(!r||r._origResult!=='pass')return false;
    }
    return true;
  };
  const origFullPass=p=>CURRS.every(c=>(p.currents[c]&&p.currents[c].results||[]).every(r=>r._origResult==='pass'||(r._origResult==='missing'&&p.deemedPassMissingPoints>0)));

  const recompute=()=>{
    for(const p of prod){
      let failed=0,missing=0;
      for(const c of CURRS){
        const results=p.currents[c].results;
        results.forEach(r=>classify(r,c));
        failed+=results.filter(r=>r.result==='below'||r.result==='above').length;
        missing+=results.filter(r=>r.result==='missing').length;
        p.currents[c].pass=criterionPass(results)||p.currents[c].deemedPassMissingPoints>0;
      }
      const two=[];
      for(const c of ['0.03A','1.9A']) for(const d of ['R','C']) for(const s of [.131,.524]) two.push(p.currents[c].results.find(r=>r.direction===d&&r.speed===s));
      p.twoCurrentTwoSpeedPass=criterionPass(two);
      p.twoCurrentFullSpeedPass=criterionState(['0.03A','1.9A'].flatMap(c=>(p.currents[c]||{results:[]}).results));
      p.fullCurrentFullSpeedPass=criterionState(CURRS.flatMap(c=>(p.currents[c]||{results:[]}).results));
      p.fullFailedPoints=failed; p.missingPoints=missing;
      p._origTwo=origTwoPass(p); p._origFull=origFullPass(p);
    }
    const q=(values,ratio)=>{const sorted=values.filter(Number.isFinite).sort((a,b)=>a-b);if(!sorted.length)return null;const pos=(sorted.length-1)*ratio,lo=Math.floor(pos),hi=Math.ceil(pos);return lo===hi?sorted[lo]:sorted[lo]+(sorted[hi]-sorted[lo])*(pos-lo)};
    for(const point of pts){
      const results=prod.map(p=>p.currents[point.current].results.find(r=>r.direction===point.direction&&r.speed===point.speed));
      const values=results.filter(r=>r?.value!=null).map(r=>r.value);
      point.n=values.length; point.missing=results.filter(r=>r?.result==='missing').length;
      point.pass=results.filter(r=>r?.result==='pass').length;
      point.below=results.filter(r=>r?.result==='below').length;
      point.above=results.filter(r=>r?.result==='above').length;
      const first=results.find(Boolean); if(first){point.lsl=first._baseLsl; point.usl=first._baseUsl;}
      point.p10=q(values,.1);point.q1=q(values,.25);point.p50=q(values,.5);point.q3=q(values,.75);point.p90=q(values,.9);
    }
    const n=prod.length;
    const twoPass=prod.filter(p=>p.twoCurrentTwoSpeedPass).length;
    const twoFullPass=prod.filter(p=>p.twoCurrentFullSpeedPass===true).length;
    const twoFullFail=prod.filter(p=>p.twoCurrentFullSpeedPass===false).length;
    const twoFullInc=prod.filter(p=>p.twoCurrentFullSpeedPass==null).length;
    const fullPassN=prod.filter(p=>p.fullCurrentFullSpeedPass===true).length;
    const fullFailN=prod.filter(p=>p.fullCurrentFullSpeedPass===false).length;
    const fullInc=prod.filter(p=>p.fullCurrentFullSpeedPass==null).length;
    D.summary.twoCurrentTwoSpeed={pass:twoPass,fail:n-twoPass,incomplete:0,yieldPct:n?100*twoPass/n:null};
    D.summary.fullCurrentFullSpeed={pass:fullPassN,fail:fullFailN,incomplete:fullInc,yieldPct:n?100*fullPassN/n:null};
    D.summary.twoCurrentFullSpeed={pass:twoFullPass,fail:twoFullFail,incomplete:twoFullInc,yieldPct:n?100*twoFullPass/n:null};
    D.summary.groups={fullPass:fullPassN, partial:prod.filter(p=>p.twoCurrentTwoSpeedPass&&p.fullCurrentFullSpeedPass===false).length, deliveryFail:n-twoPass};
    D.summary.failedPointResults=pts.reduce((s,p)=>s+p.below+p.above,0);
    D.summary.aboveUSLPoints=pts.reduce((s,p)=>s+p.above,0);
    D.summary.belowLSLPoints=pts.reduce((s,p)=>s+p.below,0);
  };

  const findInclusionReason=p=>{
    const reasons=[];
    for(const c of CURRS) for(const r of p.currents[c].results){
      if(r._origResult!=='pass'&&r._origResult!=='missing'&&r.result==='pass'){
        reasons.push({current:c, direction:r.direction, speed:r.speed, orig:r._origResult, excess:r._origExcess});
      }
    }
    reasons.sort((a,b)=>{
      const aTwo=(a.current==='0.03A'||a.current==='1.9A')&&TWO.has(a.speed)?0:1;
      const bTwo=(b.current==='0.03A'||b.current==='1.9A')&&TWO.has(b.speed)?0:1;
      return aTwo-bTwo || a.speed-b.speed;
    });
    return reasons;
  };

  let relaxShowP50=true, relaxSelectedId=null, relaxSoloSelected=false, relaxCurveFilter='all', relaxCurveSerial='', relaxCurveProducts=[];
  let relaxShowNewOnly=false, relaxNewlyTwo=[], relaxNewlyFull=[], relaxUnionList=[];

  const matchRelaxFilter=(p,f)=>{
    const two=p._relaxedTwo??p.twoCurrentTwoSpeedPass;
    const twoFull=p._relaxedTwoFull??p.twoCurrentFullSpeedPass;
    const full=p._relaxedFull??p.fullCurrentFullSpeedPass;
    return f==='two-pass'?two:f==='two-fail'?!two:f==='two-full-pass'?twoFull:f==='two-full-fail'?!twoFull:f==='full-pass'?full:f==='full-fail'?!full:true;
  };

  const drawNewCurve=(products, current)=>{
    const svg=document.querySelector('#relaxNewCurve');
    if(!svg) return;
    const W=1100,H=760,L=78,R=24,T=30,B=48;
    const speeds=SPEEDS;
    const c=current;
    const rows=D.points.filter(p=>p.current===c);
    const relaxAllows=p=>{if(window.__relaxBatchIds&&window.__relaxBatchIds.size){const key=String(p.damperId||'').toUpperCase().replaceAll(' ','').replaceAll(':','').replaceAll('：','');return window.__relaxBatchIds.has(key)}return !relaxCurveSerial||p.damperId.toLowerCase().includes(relaxCurveSerial)}; const filteredProd=(products||[]).filter(p=>relaxAllows(p)&&matchRelaxFilter(p,relaxCurveFilter));
    relaxCurveProducts=products||[];
    const signedVal=(dir,v)=>v==null||!Number.isFinite(Number(v))?v:(dir==='C'?-Math.abs(Number(v)):Number(v));
    const CURVE_AXIS_LOCK={'前减':{'0.03A':[-3000,4000],'1.1A':[-4000,6000],'1.9A':[-6000,9000]},'后减':{'0.03A':[-2000,3000],'1.1A':[-3000,5000],'1.9A':[-5000,8000]}};const CURVE_X_MAX=1.1;const curveAxisOf=(side,current)=>{const table=CURVE_AXIS_LOCK[side]||CURVE_AXIS_LOCK['前减'];return table[current]||table['1.9A'];};
    const _axisSide=(D.scope.product==='前减振器'?'前减':'后减'),_axis=curveAxisOf(_axisSide,c);let lo=_axis[0],hi=_axis[1];
    const countEl=document.querySelector('#relaxCurveFilterCount');
    if(countEl) countEl.textContent=`显示 ${filteredProd.length} / ${(products||[]).length} 件`;
    if(relaxSelectedId&&!filteredProd.some(p=>p.damperId===relaxSelectedId)){relaxSelectedId=null;relaxSoloSelected=false;}
    const visibleProd=(relaxSoloSelected&&relaxSelectedId)?filteredProd.filter(p=>p.damperId===relaxSelectedId):filteredProd;
    const sx=v=>L+(v-speeds[0])*(W-L-R)/(CURVE_X_MAX-speeds[0]);
    const sy=v=>T+(hi-v)*(H-T-B)/(hi-lo);
    const quantile=(arr,q)=>{const s=arr.filter(Number.isFinite).sort((a,b)=>a-b),n=s.length;if(!n)return null;const pos=(n-1)*q,lo=Math.floor(pos),hi=Math.ceil(pos);return lo===hi?s[lo]:s[lo]+(s[hi]-s[lo])*(pos-lo)};
    const unit=D.scope.product==='前减振器'?'前减':'后减';
    const _fsTitle=document.querySelector('#relaxChartTitle');if(_fsTitle)_fsTitle.textContent='阻尼力曲线';
    const _sideBadge=document.querySelector('#relaxSideBadge');if(_sideBadge)_sideBadge.textContent=unit;
    let out=`<text class="curve-svg-title" x="${W/2}" y="18" text-anchor="middle" font-size="16" font-weight="700" fill="#31546d">阻尼力曲线</text>`;
    for(let i=0;i<=8;i++){const y=T+i*(H-T-B)/8,val=hi-i*(hi-lo)/8;out+=`<line x1="${L}" x2="${W-R}" y1="${y}" y2="${y}" stroke="#e6ebee"/><text x="${L-10}" y="${y+4}" text-anchor="end" font-size="11" fill="#657786">${fmt(val)}</text>`;}
    for(const v of speeds){
      out+=`<line x1="${sx(v)}" x2="${sx(v)}" y1="${T}" y2="${H-B}" stroke="#eef1f3"/>`;
      if(v===.131||v===.524) out+=`<rect x="${sx(v)-17}" y="${sy(0)+8}" width="34" height="20" rx="10" fill="#fff2c9"/>`;
      out+=`<text x="${sx(v)}" y="${sy(0)+22}" text-anchor="middle" font-size="11" font-weight="${v===.131||v===.524?700:400}" fill="#657786">${v}</text>`;
    }
    out+=`<line x1="${L}" x2="${W-R}" y1="${sy(0)}" y2="${sy(0)}" stroke="#9baab3" stroke-width="1.4"/><line x1="${L}" x2="${L}" y1="${T}" y2="${H-B}" stroke="#9baab3"/>`;
    out+=`<text x="${L+8}" y="${T+14}" font-size="12" font-weight="700" fill="#435b6d">复原</text><text x="${L+8}" y="${H-B-10}" font-size="12" font-weight="700" fill="#435b6d">压缩</text>`;
    out+=`<text x="16" y="${(T+H-B)/2}" transform="rotate(-90 16 ${(T+H-B)/2})" text-anchor="middle" font-size="12" fill="#52697a">力值 N</text>`;
    out+=`<text x="${W/2}" y="${H-6}" text-anchor="middle" font-size="12" fill="#52697a">速度 m/s</text>`;
    out+=`<defs><clipPath id="relaxPlotClip"><rect x="${L}" y="${T}" width="${W-L-R}" height="${H-T-B}"/></clipPath></defs><g clip-path="url(#relaxPlotClip)">`;
    const boundaryPaths=[];
    for(const dir of ['R','C']){
      const arr=rows.filter(p=>p.direction===dir).sort((a,b)=>a.speed-b.speed);
      for(const key of ['usl','lsl']){boundaryPaths.push(arr.map((p,i)=>`${i?'L':'M'}${sx(p.speed)} ${sy(signedVal(dir,p[key]))}`).join(' '));}
    }
    for(const [pi,p] of [...visibleProd].sort((a,b)=>(a.damperId===relaxSelectedId)-(b.damperId===relaxSelectedId)).entries()){
      const color=palette[pi%palette.length];
      for(const dir of ['R','C']){
        const arr=p.currents[c].results.filter(r=>r.direction===dir).sort((a,b)=>a.speed-b.speed),points=arr.filter(r=>r.value!=null);
        if(!points.length) continue;
        let d='',open=false;
        for(const r of arr){if(r.value==null){open=false;continue}d+=`${open?'L':'M'}${sx(r.speed)} ${sy(signedVal(dir,r.value))} `;open=true}
        const selected=p.damperId===relaxSelectedId;
        out+=`<path d="${d}" fill="none" stroke="transparent" stroke-width="12" pointer-events="stroke" data-relax-product="${p.damperId}" style="cursor:pointer"></path>`;
        out+=`<path d="${d}" fill="none" stroke="${color}" stroke-width="${selected?2.6:1.55}" opacity="${selected?1:0.84}" data-relax-product="${p.damperId}" style="cursor:pointer"><title>${p.damperId} · ${dir==='R'?'复原':'压缩'}（点击查看明细）</title></path>`;
        for(const r of points) out+=`<circle cx="${sx(r.speed)}" cy="${sy(signedVal(dir,r.value))}" r="${selected?3.8:2.2}" fill="${color}" opacity="${selected?1:0.86}" stroke="white" stroke-width="${selected?'.7':'.3'}" data-relax-product="${p.damperId}" style="cursor:pointer"><title>${p.damperId} · ${dir==='R'?'复原':'压缩'} · ${r.speed}m/s · ${r.value}N</title></circle>`;
      }
    }
    for(const d of boundaryPaths){
      out+=`<path d="${d}" fill="none" stroke="#fff" stroke-width="3.2" stroke-dasharray="6 5" stroke-linecap="round" pointer-events="none"></path>`;
      out+=`<path d="${d}" fill="none" stroke="#d63b34" stroke-width="1.35" stroke-dasharray="6 5" stroke-linecap="round" pointer-events="none"></path>`;
    }
    const curveStats={};
    for(const dir of ['R','C']){
      const perSpeed=speeds.map(speed=>{
        const spec=rows.find(r=>r.direction===dir&&r.speed===speed);
        const vals=filteredProd.map(p=>p.currents[c].results.find(r=>r.direction===dir&&r.speed===speed)?.value).filter(Number.isFinite);
        if(!spec||!vals.length||spec.usl===spec.lsl) return null;
        const q10=quantile(vals,.1),q50=quantile(vals,.5),q90=quantile(vals,.9);
        const toPosition=value=>dir==='C'?(Math.abs(value)-Math.min(Math.abs(spec.lsl),Math.abs(spec.usl)))/(Math.max(Math.abs(spec.lsl),Math.abs(spec.usl))-Math.min(Math.abs(spec.lsl),Math.abs(spec.usl)))*100:(value-spec.lsl)/(spec.usl-spec.lsl)*100;
        return {speed,p50:q50,p50Position:toPosition(q50),bandShare:Math.abs(toPosition(q90)-toPosition(q10))};
      }).filter(Boolean);
      const p50pos=quantile(perSpeed.map(x=>x.p50Position),.5),share=quantile(perSpeed.map(x=>x.bandShare),.5),outside=perSpeed.filter(x=>x.p50Position<0||x.p50Position>100).length;
      curveStats[dir]={perSpeed,p50pos,share,outside,abnormal:p50pos!=null&&(p50pos<0||p50pos>100)};
    }
    const positionDescription=value=>value==null?'—':value<0?'低于下限':value<20?'靠近下限':value<40?'公差带偏下区域':value<=60?'公差带中部':value<=80?'公差带偏上区域':value<=100?'靠近上限':'高于上限';
    const consistencyDescription=value=>value==null?'—':value<=25?'一致性优秀':value<=40?'一致性较好':value<=60?'一致性一般':'一致性较差';
    for(const [dir,y] of [['R',T+38],['C',H-B-48]]){
      const stat=curveStats[dir],p50pos=stat.p50pos,share=stat.share,x=L+56;
      const p50Text=p50pos==null?'—':`${p50pos.toFixed(1)}%（${positionDescription(p50pos)}）`;
      const shareText=share==null?'—':`${share.toFixed(1)}%（${consistencyDescription(share)}）`;
      const halo='paint-order:stroke;stroke:#fff;stroke-width:3px;stroke-linejoin:round';
      out+=`<g pointer-events="none"><text x="${x}" y="${y}" font-size="12" font-weight="700" fill="#52697a" style="${halo}">P50公差带位置 <tspan fill="#0d8584">${p50Text}</tspan></text><text x="${x}" y="${y+21}" font-size="12" font-weight="700" fill="#52697a" style="${halo}">P10–P90 带宽占比 <tspan fill="#347fae">${shareText}</tspan></text></g>`;
    }
    if(relaxShowP50&&filteredProd.length){
      for(const dir of ['R','C']){
        const points=curveStats[dir].perSpeed.map(x=>({speed:x.speed,value:signedVal(dir,x.p50),position:x.p50Position}));
        if(!points.length) continue;
        const d=points.map((p,i)=>`${i?'L':'M'}${sx(p.speed)} ${sy(p.value)}`).join(' ');
        out+=`<path d="${d}" fill="none" stroke="#fff" stroke-width="3.4" stroke-linejoin="round" stroke-linecap="round" pointer-events="none"></path>`;
        out+=`<path d="${d}" fill="none" stroke="#0d8584" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" pointer-events="none"><title>P50 · ${dir==='R'?'复原':'压缩'}${curveStats[dir].outside?` · ${curveStats[dir].outside}/6速度超公差带`:''}</title></path>`;
        for(const p of points) out+=`<circle cx="${sx(p.speed)}" cy="${sy(p.value)}" r="3.6" fill="#0d8584" stroke="white" stroke-width=".9" pointer-events="none"><title>P50 · ${dir==='R'?'复原':'压缩'} · ${p.speed}m/s · ${fmt(p.value)}N · 公差带位置${p.position.toFixed(1)}%</title></circle>`;
      }
    }
    if(!visibleProd.length) out+=`<text x="${W/2}" y="${H/2}" text-anchor="middle" font-size="14" fill="#617487">当前没有新增合格产品可绘</text>`;
    out+=`</g>`;
    svg.innerHTML=out;
    svg.querySelectorAll('[data-relax-product]').forEach(el=>el.addEventListener('click',()=>{relaxSelectedId=el.getAttribute('data-relax-product');drawNewCurve(relaxCurveProducts, activeCurrent);}));
    const p50Button=document.querySelector('#relaxToggleP50');
    if(p50Button){p50Button.textContent=relaxShowP50?'隐藏 P50':'显示 P50';p50Button.classList.toggle('active',relaxShowP50);p50Button.setAttribute('aria-pressed',String(relaxShowP50));}
    const soloButton=document.querySelector('#relaxToggleSoloSelected');
    if(soloButton){
      const canSolo=!!relaxSelectedId;
      soloButton.disabled=!canSolo;
      soloButton.classList.toggle('active',!!relaxSoloSelected);
      soloButton.setAttribute('aria-pressed',String(!!relaxSoloSelected));
    }
    document.querySelectorAll('[data-relax-curve-current]').forEach(b=>{
      const on=b.dataset.relaxCurveCurrent===c;
      b.classList.toggle('active',on);b.setAttribute('aria-pressed',String(on));
    });
    document.querySelectorAll('[data-relax-curve-filter]').forEach(b=>{
      const on=b.dataset.relaxCurveFilter===relaxCurveFilter;
      b.classList.toggle('active',on);b.setAttribute('aria-pressed',String(on));
    });
    const picked=document.querySelector('#relaxCurvePicked');
    const intro=document.querySelector('#relaxCurveDetailIntro');
    const detail=document.querySelector('#relaxCurveDetail');
    if(relaxSelectedId){
      const p=prod.find(x=>x.damperId===relaxSelectedId);
      const detailCurrents=relaxCurveFilter.startsWith('two-')?['0.03A','1.9A']:['0.03A','1.1A','1.9A'];
      const detailRows=['R','C'].flatMap(dir=>detailCurrents.map(cur=>({cur,dir})));
      if(picked) picked.textContent=`已选产品：${relaxSelectedId} · ${c}`;
      if(intro) intro.textContent=`${relaxSelectedId}：${detailRows.length}行，先复原后压缩；规格为黑色斜体，实测值加粗。`;
      if(detail&&p){
        detail.innerHTML=detailRows.map(({cur,dir})=>`<tr><th><div class="detail-row-label"><strong>${cur}</strong><span>${dir==='R'?'复原':'压缩'}</span></div></th>${speeds.map(speed=>{
          const r=p.currents[cur].results.find(x=>x.direction===dir&&x.speed===speed);
          const origin=r._origResult??r.result;
          const excess=r._origExcess??r.excess;
          const lsl=r._baseLsl??r.lsl, usl=r._baseUsl??r.usl;
          const tone=(window.absForceTone&&window.absForceTone(r.value,lsl,usl))||'';
          const dev=tone==='over-low'?`↓${fmt(excess)}`:tone==='over-high'?`↑${fmt(excess)}`:'';
          const value=r.value==null?(p.deemedPassMissingPoints?'视同合格':'缺测'):fmt(r.value);
          const tip=r.value==null?`${cur} ${dir==='R'?'复原':'压缩'} ${speed}m/s：${value}`:`${cur} ${dir==='R'?'复原':'压缩'} ${speed}m/s：实测${fmt(r.value)}N，规格${lsl}–${usl}N${dev?`，${tone==='over-low'?'低于下限':'高于上限'}${fmt(excess)}N`:''}`;
          return `<td><div class="force-line ${r.value==null?'missing':(((window.absForceTone&&window.absForceTone(r.value,lsl,usl))||''))}" title="${tip}"><span class="force-standard">[${fmt(lsl)}–${fmt(usl)}]</span><span class="force-separator">/</span><span class="force-value">${value}</span>${dev?`<span class="force-deviation">${dev}</span>`:''}</div></td>`;
        }).join('')}</tr>`).join('');
      }
    } else {
      if(picked) picked.textContent='点击曲线查看产品明细';
      if(intro) intro.textContent='点击曲线后在图表下方查看明细；先列复原，再列压缩，速度点横向排列。';
      if(detail) detail.innerHTML='';
    }
  };

  const caliberOf=p=>{
    const tags=[];
    if(relaxNewlyTwo.some(x=>x.damperId===p.damperId)) tags.push('两电两速');
    if(relaxNewlyFull.some(x=>x.damperId===p.damperId)) tags.push('全电全速');
    return tags.join('、')||'—';
  };
  const renderNewPassList=list=>{
    const box=document.querySelector('#relaxNewRoster');
    if(!box) return;
    const rows=(list||[]).map(p=>`<li><span class="sn">${p.damperId}</span><span class="caliber">${caliberOf(p)}</span></li>`).join('');
    box.innerHTML=`<p class="list-head">此次放宽后新合格产品（并集，${(list||[]).length} 只）</p>`+(rows?`<ul class="roster">${rows}</ul>`:`<p class="empty">此次放宽后没有新合格产品。</p>`);
  };
  const syncSharedFilterButtons=()=>{
    document.querySelectorAll('[data-relax-curve-filter]').forEach(b=>{
      const on=b.dataset.relaxCurveFilter===relaxCurveFilter;
      b.classList.toggle('active',on);
      b.setAttribute('aria-pressed',on?'true':'false');
    });
    document.querySelectorAll('[data-over-filter]').forEach(b=>{
      const on=b.dataset.overFilter===relaxCurveFilter;
      b.classList.toggle('active',on);
      b.setAttribute('aria-pressed',on?'true':'false');
    });
  };
  const applyRelaxSharedFilter=(next)=>{
    if(next==='new-only'&&relaxCurveFilter==='new-only') next='all';
    relaxCurveFilter=next||'all';
    relaxShowNewOnly=relaxCurveFilter==='new-only';
    window.__relaxSharedFilter=relaxCurveFilter;
    if(relaxShowNewOnly){
      window.__relaxBatchIds=null;
      relaxCurveSerial='';
      const serial=document.querySelector('#relaxCurveSerialFilter');
      if(serial) serial.value='';
      relaxSelectedId=null;
      relaxSoloSelected=false;
    }
    syncSharedFilterButtons();
    const roster=document.querySelector('#relaxNewRoster');
    if(roster){
      roster.hidden=true;
      roster.innerHTML='';
    }
    if(relaxUnionList.length||relaxCurveProducts.length) drawNewCurve(relaxUnionList, activeCurrent);
    else syncSharedFilterButtons();
    window.dispatchEvent(new CustomEvent('relax-filter-changed',{detail:{filter:relaxCurveFilter}}));
  };
  window.applyRelaxSharedFilter=applyRelaxSharedFilter;
  const drawResults=()=>{
    const box=document.querySelector('#relaxResults'); box.classList.remove('hidden');
    fillRelaxEndBanners();
    const newlyTwo=prod.filter(p=>!p._origTwo&&p.twoCurrentTwoSpeedPass);
    const newlyFull=prod.filter(p=>!p._origFull&&p.fullCurrentFullSpeedPass);
    const n=prod.length;
    const origTwo=prod.filter(p=>p._origTwo).length;
    const nowTwo=prod.filter(p=>p.twoCurrentTwoSpeedPass).length;
    const origFull=prod.filter(p=>p._origFull).length;
    const nowFull=prod.filter(p=>p.fullCurrentFullSpeedPass).length;
    const rateText=pass=>n?pct(100*pass/n):'-';
    const uniq=ids=>[...new Set(ids)];
    window.getNewlyQualifiedSerials=()=>uniq([...newlyTwo,...newlyFull].map(p=>p.damperId).filter(Boolean));
    window.getRelaxYieldChange=()=>({
      n,
      two:{sample:n,passBefore:origTwo,passAfter:nowTwo,failBefore:n-origTwo,failAfter:n-nowTwo,incomplete:0},
      full:{sample:n,passBefore:origFull,passAfter:nowFull,failBefore:prod.filter(p=>p._origFull===false).length,failAfter:prod.filter(p=>p.fullCurrentFullSpeedPass===false).length,incomplete:prod.filter(p=>p.fullCurrentFullSpeedPass==null).length}
    });
    const twoIds=new Set(newlyTwo.map(p=>p.damperId));
    const fullIds=new Set(newlyFull.map(p=>p.damperId));
    const bothCount=[...twoIds].filter(id=>fullIds.has(id)).length;
    const unionList=[...newlyTwo,...newlyFull].filter((p,i,arr)=>arr.findIndex(x=>x.damperId===p.damperId)===i);
    relaxNewlyTwo=newlyTwo;
    relaxNewlyFull=newlyFull;
    relaxUnionList=unionList;
    document.querySelector('#relaxKpis').innerHTML=`
      <div class="relax-kpi-block">
        <div class="block-title">两电两速</div>
        <dl class="change">
          <dt>合格只数</dt>
          <dd>${origTwo} → ${nowTwo} <span class="den">/ ${n}</span></dd>
          <dt>新增合格</dt>
          <dd class="add">${newlyTwo.length} 只</dd>
          <dt>合格率</dt>
          <dd>${rateText(origTwo)} → ${rateText(nowTwo)}</dd>
        </dl>
      </div>
      <div class="relax-kpi-block">
        <div class="block-title">全电全速</div>
        <dl class="change">
          <dt>合格只数</dt>
          <dd>${origFull} → ${nowFull} <span class="den">/ ${n}</span></dd>
          <dt>新增合格</dt>
          <dd class="add">${newlyFull.length} 只</dd>
          <dt>合格率</dt>
          <dd>${rateText(origFull)} → ${rateText(nowFull)}</dd>
        </dl>
      </div>`;
    const summary=document.querySelector('#relaxNewSummary');
    if(summary) summary.innerHTML=`
      <h3>新增合格</h3>
      <ul class="nums">
        <li>并集（同一只不重复）<strong>${unionList.length}</strong> 只</li>
        <li>两电两速新增<strong>${newlyTwo.length}</strong> 只</li>
        <li>全电全速新增<strong>${newlyFull.length}</strong> 只</li>
      </ul>
      <p class="note">其中 ${bothCount} 只两个口径都新合格，所以 ${newlyTwo.length} + ${newlyFull.length} 去重后是 ${unionList.length} 只。完整名单用「下载新增合格」，同一只只出择优后用于判定的那一次。</p>`;

    const groups=[
      {label:D.scope.product==='前减振器'?'前左':'后左', pred:p=>p.damperId.split('-')[0].toUpperCase().endsWith('2E')},
      {label:D.scope.product==='前减振器'?'前右':'后右', pred:p=>p.damperId.split('-')[0].toUpperCase().endsWith('1E')},
    ];
    const compare=groups.map(g=>{
      const items=prod.filter(g.pred); const nn=items.length;
      return {label:g.label, n:nn,
        orig:nn?100*items.filter(p=>p._origTwo).length/nn:null,
        now:nn?100*items.filter(p=>p.twoCurrentTwoSpeedPass).length/nn:null};
    }).filter(x=>x.n);
    const svg=document.querySelector('#relaxPassCompare');
    const W=640,H=280,L=50,R=20,T=64,B=44,plotW=W-L-R,plotH=H-T-B,gw=compare.length?plotW/compare.length:plotW,bw=Math.min(28,gw*0.22);
    const sideTitle=compare.length?`${compare.map(r=>r.label).join(' / ')} · 两电两速合格率`:'两电两速合格率';
    let s=`<text x="${W/2}" y="20" text-anchor="middle" font-size="13" font-weight="700" fill="#31546d">${sideTitle}</text>`;
    const legendX=(W-200)/2;
    s+=`<rect x="${legendX}" y="32" width="10" height="10" fill="#9aa8b5"/><text x="${legendX+14}" y="41" font-size="11" fill="#52697a">原公差</text>`;
    s+=`<rect x="${legendX+78}" y="32" width="10" height="10" fill="#2878b5"/><text x="${legendX+92}" y="41" font-size="11" fill="#52697a">自定义放宽后</text>`;
    for(let i=0;i<=4;i++){const y=T+plotH*i/4,v=100-i*25;s+=`<line x1="${L}" x2="${W-R}" y1="${y}" y2="${y}" stroke="#e6ebee"/><text x="${L-6}" y="${y+4}" text-anchor="end" font-size="10" fill="#657786">${v}%</text>`;}
    compare.forEach((row,i)=>{
      const cx=L+gw*(i+0.5);
      const h1=plotH*row.orig/100, h2=plotH*row.now/100;
      s+=`<rect x="${cx-bw-2}" y="${T+plotH-h1}" width="${bw}" height="${h1}" rx="3" fill="#9aa8b5"/>`;
      s+=`<rect x="${cx+2}" y="${T+plotH-h2}" width="${bw}" height="${h2}" rx="3" fill="#2878b5"/>`;
      s+=`<text x="${cx}" y="${H-20}" text-anchor="middle" font-size="12" font-weight="700" fill="#274c68">${row.label}</text>`;
      s+=`<text x="${cx-bw/2-2}" y="${T+plotH-h1-4}" text-anchor="middle" font-size="11" font-weight="700" fill="#274c68">${row.orig.toFixed(1)}%</text>`;
      s+=`<text x="${cx+bw/2+2}" y="${T+plotH-h2-4}" text-anchor="middle" font-size="11" font-weight="700" fill="#274c68">${row.now.toFixed(1)}%</text>`;
    });
    svg.innerHTML=s;

    const speedCounts=Object.fromEntries(SPEEDS.map(v=>[v,0]));
    for(const p of unionList){
      const reasons=findInclusionReason(p);
      const speeds=new Set(reasons.map(r=>r.speed));
      for(const sp of speeds) if(sp in speedCounts) speedCounts[sp]+=1;
    }
    const sb=document.querySelector('#relaxSpeedBars');
    const maxC=Math.max(1,...Object.values(speedCounts));
    let sbS=`<text x="320" y="22" text-anchor="middle" font-size="13" font-weight="700" fill="#31546d">按速度点 · 各速度点相关新增合格件数</text>`;
    SPEEDS.forEach((sp,i)=>{
      const v=speedCounts[sp], x=40+i*100, h=140*v/maxC;
      if(v>0) sbS+=`<rect x="${x}" y="${180-h}" width="48" height="${h}" rx="4" fill="${TWO.has(sp)?'#e17c32':'#2878b5'}"/>`;
      sbS+=`<text x="${x+24}" y="${v>0?176-h:176}" text-anchor="middle" font-size="12" font-weight="700" fill="#274c68">${v}</text>`;
      sbS+=`<text x="${x+24}" y="200" text-anchor="middle" font-size="11" fill="#52697a">${sp}</text>`;
    });
    sb.innerHTML=sbS;
    applyRelaxSharedFilter('all');
  };

  document.querySelectorAll('[data-relax-curve-current]').forEach(btn=>btn.addEventListener('click',()=>{
    activeCurrent=btn.dataset.relaxCurveCurrent;
    document.querySelectorAll('[data-relax-current]').forEach(b=>b.classList.toggle('active',b.dataset.relaxCurrent===activeCurrent));
    renderTable();
    if(relaxCurveProducts.length) drawNewCurve(relaxCurveProducts, activeCurrent);
  }));
  document.querySelector('#relaxToggleP50')?.addEventListener('click',()=>{relaxShowP50=!relaxShowP50;if(relaxCurveProducts.length||document.querySelector('#relaxNewCurve')) drawNewCurve(relaxCurveProducts, activeCurrent);});
  document.querySelector('#relaxToggleSoloSelected')?.addEventListener('click',()=>{if(!relaxSelectedId)return;relaxSoloSelected=!relaxSoloSelected;if(relaxCurveProducts.length||document.querySelector('#relaxNewCurve')) drawNewCurve(relaxCurveProducts, activeCurrent);});
  document.querySelectorAll('[data-relax-curve-filter]').forEach(btn=>btn.addEventListener('click',()=>{applyRelaxSharedFilter(btn.dataset.relaxCurveFilter);}));
  if(window.DamperSerialBatch && document.querySelector('#relaxCurveSerialFilter')){
    window.DamperSerialBatch.enhance({
      input:'#relaxCurveSerialFilter',
      chartbox:'#relaxCurveBox',
      mount:'#relaxCurveBox',
      current:()=>activeCurrent,
      products:()=>relaxCurveProducts,
      setFilter:(value, result)=>{
        if(result && result.orderedIds){
          relaxCurveSerial='';
          window.__relaxBatchIds=new Set(result.orderedIds.map(window.DamperSerialBatch.normalize));
        }else{
          window.__relaxBatchIds=null;
          relaxCurveSerial=typeof value==='string'?value.trim().toLowerCase():'';
        }
        relaxSelectedId=null;
        relaxSoloSelected=false;
        if(relaxCurveProducts.length) drawNewCurve(relaxCurveProducts, activeCurrent);
      }
    });
  }else{
    document.querySelector('#relaxCurveSerialFilter')?.addEventListener('input',e=>{relaxCurveSerial=(e.target.value||'').trim().toLowerCase();relaxSelectedId=null;relaxSoloSelected=false;drawNewCurve(relaxCurveProducts, activeCurrent);});
  }

  const relaxViewport=(typeof window.bindCurveViewport==='function')?window.bindCurveViewport('#relaxCurveBox','#relaxNewCurve','#relaxZoomIn','#relaxZoomOut','#relaxPanHand','#relaxZoomReset'):null;
  const applyRelaxExpanded=(open)=>{
    const stage=document.querySelector('#relaxCurveStage')||document.querySelector('#relaxCurveBox');
    if(!stage)return;
    stage.classList.toggle('curve-expanded',!!open);
    const btn=document.querySelector('#relaxExpandCurve');
    if(btn)btn.textContent=open?'退出全屏':'放大曲线并横向查看';
    document.body.classList.toggle('curve-is-full',!!open);
    if(open&&relaxViewport&&relaxViewport.setHand)relaxViewport.setHand(true);
    if(!open&&relaxViewport)relaxViewport.reset();
    try{if(window.parent&&window.parent!==window)window.parent.postMessage({type:'damper-expand-curve',open:!!open},'*');}catch(error){}
  };
  window.exitCurveFullScreen=()=>applyRelaxExpanded(false);
  document.querySelector('#relaxExpandCurve')?.addEventListener('click',()=>{
    const stage=document.querySelector('#relaxCurveStage')||document.querySelector('#relaxCurveBox');
    applyRelaxExpanded(!(stage&&stage.classList.contains('curve-expanded')));
  });
  const relaxExit=document.querySelector('#relaxExitCurveFull');
  if(relaxExit)relaxExit.addEventListener('click',()=>applyRelaxExpanded(false));
  document.addEventListener('keydown',ev=>{
    if(ev.key==='Escape'&&document.body.classList.contains('curve-is-full'))applyRelaxExpanded(false);
  });
  const runRelaxApply=()=>{
    panel.querySelectorAll('[data-field]').forEach(el=>{
      const {c,s,k,field}=el.dataset; const speed=+s;
      if(field==='mode') cfg[c][speed][k].mode=el.value;
      else cfg[c][speed][k].value=Number(el.value)||0;
    });
    const snapProd=prod.map(p=>({two:p.twoCurrentTwoSpeedPass,twoFull:p.twoCurrentFullSpeedPass,full:p.fullCurrentFullSpeedPass,failed:p.fullFailedPoints,missing:p.missingPoints,curr:CURRS.map(c=>({pass:p.currents[c].pass,rs:p.currents[c].results.map(r=>({result:r.result,excess:r.excess,excessPct:r.excessPct,lsl:r.lsl,usl:r.usl}))}))}));
    const snapSum=JSON.parse(JSON.stringify(D.summary));
    const snapPts=pts.map(pt=>({n:pt.n,missing:pt.missing,pass:pt.pass,below:pt.below,above:pt.above,lsl:pt.lsl,usl:pt.usl,p10:pt.p10,q1:pt.q1,p50:pt.p50,q3:pt.q3,p90:pt.p90}));
    recompute();
    drawResults();
    prod.forEach(p=>{p._relaxedTwo=p.twoCurrentTwoSpeedPass;p._relaxedTwoFull=p.twoCurrentFullSpeedPass;p._relaxedFull=p.fullCurrentFullSpeedPass;});
    prod.forEach((p,i)=>{const s=snapProd[i];p.twoCurrentTwoSpeedPass=s.two;p.twoCurrentFullSpeedPass=s.twoFull;p.fullCurrentFullSpeedPass=s.full;p.fullFailedPoints=s.failed;p.missingPoints=s.missing;CURRS.forEach((c,ci)=>{p.currents[c].pass=s.curr[ci].pass;p.currents[c].results.forEach((r,j)=>Object.assign(r,s.curr[ci].rs[j]));});});
    Object.assign(D.summary,snapSum);
    pts.forEach((pt,i)=>Object.assign(pt,snapPts[i]));
    window.dispatchEvent(new CustomEvent('custom-relax-applied'));
    if(window.parent&&window.parent!==window){
      try{window.parent.postMessage({type:'damper-tune-applied'},'*')}catch(error){}
    }
  };
  const showRelaxApplyConfirm=()=>{
    const box=document.querySelector('#relaxApplyConfirm');
    const title=document.querySelector('#relaxApplyConfirmTitle');
    const body=document.querySelector('#relaxApplyConfirmBody');
    if(title) title.textContent='本次将对整批'+endLabel()+'生效';
    if(body) body.textContent='只作用于当前这一端的全部产品，'+otherEndLabel()+'不受影响。';
    if(box){ box.hidden=false; try{box.scrollIntoView({block:'center',behavior:'smooth'});}catch(error){} }
  };
  document.querySelector('#relaxApply').addEventListener('click',showRelaxApplyConfirm);
  document.querySelector('#relaxApplyConfirmOk').addEventListener('click',()=>{
    const box=document.querySelector('#relaxApplyConfirm');
    if(box) box.hidden=true;
    runRelaxApply();
  });
  document.querySelector('#relaxApplyConfirmCancel').addEventListener('click',()=>{
    const box=document.querySelector('#relaxApplyConfirm');
    if(box) box.hidden=true;
  });

  window.__customRelax={cfg, relaxedFor, recompute, apply:()=>document.querySelector('#relaxApply').click()};
})()</script>
