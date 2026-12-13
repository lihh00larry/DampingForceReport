(() => {
  const $ = selector => document.querySelector(selector);
  let records = [], rejected = [];
  window.buildOfflineReport = ({front,rear,records,selected,start,end}, key) => {
    const data = key === 'rear' ? rear : front;
    const source = DAMPER_TEMPLATES[key];
    if (!source || !source.includes('__OFFLINE_DATA__')) throw new Error('报告模板不可用');
    const retests=DamperOfflineAnalysis.retests(records.filter(r=>r.position===key)).filter(r=>r.complete);
    const rows=[['two','两电两速'],['twoFull','两电全速'],['full','全电全速']].map(([field,label])=>{
      const before=retests.filter(r=>r.before[field]).length,after=retests.filter(r=>r.result[field]).length;
      const improved=retests.filter(r=>!r.before[field]&&r.result[field]).length,regressed=retests.filter(r=>r.before[field]&&!r.result[field]).length;
      return `<tr><td>${label}</td><td>${retests.length}</td><td>${before}</td><td>${after}</td><td>${improved}</td><td>${regressed}</td></tr>`;
    }).join('');
    const devices=[...new Set(selected.filter(r=>r.position===key).map(r=>r.sourceDevice))];
    const escape=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const deviceRows=devices.map(device=>{
      const subset=selected.filter(r=>r.position===key&&r.sourceDevice===device),products=DamperOfflineAnalysis.products(subset),n=products.length;
      const metric=field=>{const pass=products.filter(p=>p[field]).length;return n?`${pass}/${n}（${(100*pass/n).toFixed(2)}%）`:`${pass}/${n}（-）`;};
      return `<tr><td>${escape(device)}</td><td>${n}</td><td>${metric('two')}</td><td>${metric('twoFull')}</td><td>${metric('full')}</td></tr>`;
    }).join('');
    const section=`<section class="section" id="device-comparison"><h2>设备合格率对比</h2><p>根据本次采用的数据按设备分别统计；同一产品分属多台设备时，各设备仅按其提供的测点判定。</p><div class="table-wrap"><table><thead><tr><th>设备</th><th>产品数</th><th>两电两速</th><th>两电全速</th><th>全电全速</th></tr></thead><tbody>${deviceRows}</tbody></table></div></section><section class="section" id="retest-comparison"><h2>复测效果对比</h2><p>相同序列号及电流的测量值发生变化时计为复测；未复测电流沿用初测，完全重复不计入。</p><div class="table-wrap"><table><thead><tr><th>判定口径</th><th>复测产品</th><th>初测合格</th><th>复测后合格</th><th>转合格</th><th>转不合格</th></tr></thead><tbody>${rows}</tbody></table></div></section>`;
    const period=start||end ? `${start ? start.replace('T',' ') : '最早'} 至 ${end ? end.replace('T',' ') : '最新'}` : '全部时间';
    const unknown=records.some(r=>!r.measured) ? '（含未记录时间数据）' : '';
    const title=`${period}批次产品阻尼力分析（${key==='front'?'前减':'后减'}${data.scope.productCount}只）${unknown}`;
    return source.replace('__OFFLINE_DATA__', JSON.stringify(data).replaceAll('</','<\\/')).replace(/<title>[^<]*<\/title>/,`<title>${title}</title>`).replace('<section class="section" id="source">',section+'<section class="section" id="source">');
  };
  const error = message => { $('#message').textContent = message; $('#message').className = 'error'; };
  const ALLOWED=/\.(xlsx|xlsm|txt)$/i;
  const escapeHtml=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const normalizeRel=p=>String(p||'').replace(/\\/g,'/').replace(/^\/+/, '');
  const hasDir=rel=>normalizeRel(rel).includes('/');
  let accumulated=[];
  function guessDevice(rel,name){
    const text=`${rel||''} ${name||''}`;
    if(/左侧|左工位|产线左/.test(text)) return '产线左';
    if(/右侧|右工位|产线右/.test(text)) return '产线右';
    if(/产线示工机/.test(text)||(/产线/.test(text)&&/示工/.test(text))||/产线设备/.test(text)) return '产线';
    const m=text.match(/([123])\s*号机/);
    if(m) return m[1]+'号机';
    const parts=normalizeRel(rel).split('/').filter(Boolean);
    if(parts.length>1){
      const parent=parts[parts.length-2];
      if(!/^(uploads|source|data|原始数据|阻尼力数据)$/i.test(parent)) return parent;
    }
    return '';
  }
  function formatSize(n){ n=Number(n)||0; if(n<1024) return n+' B'; if(n<1024*1024) return (n/1024).toFixed(n<10*1024?1:0)+' KB'; return (n/1024/1024).toFixed(1)+' MB'; }
  function findAccumulatedIndex(entry){
    const name=(entry.name||'').toLowerCase();
    const rel=normalizeRel(entry.relativePath).toLowerCase();
    const size=entry.size||0;
    const incDir=rel.includes('/');
    if(incDir){
      const i=accumulated.findIndex(x=>normalizeRel(x.relativePath).toLowerCase()===rel);
      if(i>=0) return i;
    }
    for(let i=0;i<accumulated.length;i++){
      const item=accumulated[i], itemRel=normalizeRel(item.relativePath).toLowerCase();
      if((item.name||'').toLowerCase()===name && (item.size||0)===size){
        if(incDir && itemRel.includes('/') && itemRel!==rel) continue;
        return i;
      }
    }
    if(!incDir){
      const i=accumulated.findIndex(x=>!hasDir(x.relativePath) && (x.name||'').toLowerCase()===name);
      if(i>=0) return i;
    }
    return -1;
  }
  function renderFileList(){
    const host=$('#fileList'), hint=$('#fileCountHint'), clearBtn=$('#clearFiles');
    if(!host) return;
    const addBtn=$('#addFilesLabel');
    if(addBtn) addBtn.textContent=accumulated.length?'继续添加文件':'添加文件';
    if(!accumulated.length){
      host.innerHTML='';
      if(hint) hint.textContent='尚未添加文件。点「添加文件」或把文件拖到此处即可；后添加的会追加，不会覆盖。重新开始请点「清空全部」。';
      if(clearBtn) clearBtn.disabled=true;
      return;
    }
    if(clearBtn) clearBtn.disabled=false;
    if(hint) hint.textContent=`已累计 ${accumulated.length} 个文件，可继续点「继续添加文件」或拖入追加。重新开始请点「清空全部」。`;
    host.innerHTML=accumulated.map((entry,index)=>{
      const source=entry.device || (hasDir(entry.relativePath)?normalizeRel(entry.relativePath).split('/').slice(0,-1).join('/'):'单独选择的文件');
      const pathNote=hasDir(entry.relativePath)?escapeHtml(normalizeRel(entry.relativePath)):'';
      return `<div class="file-row"><div><div class="file-name">${escapeHtml(entry.name)}</div><p class="file-meta">${pathNote?pathNote+' · ':''}${formatSize(entry.size)}</p></div><div>${escapeHtml(source)}</div><button type="button" class="file-remove" data-remove="${index}">删除</button></div>`;
    }).join('');
    host.querySelectorAll('[data-remove]').forEach(btn=>btn.onclick=()=>{ accumulated.splice(Number(btn.dataset.remove),1); renderFileList(); });
  }
  function addFiles(fileList){
    const files=[...fileList].filter(f=>ALLOWED.test(f.name));
    for(const file of files){
      const relative=file.webkitRelativePath||file.name;
      const entry={file,name:file.name,relativePath:relative,size:file.size,device:guessDevice(relative,file.name)};
      const index=findAccumulatedIndex(entry);
      if(index<0) accumulated.push(entry);
      else if((accumulated[index].size||0)!==entry.size) accumulated[index]=entry;
    }
    renderFileList();
  }
  const fileInput=$('#files');
  if(fileInput){
    fileInput.addEventListener('change',()=>{ if(fileInput.files&&fileInput.files.length) addFiles(fileInput.files); fileInput.value=''; });
  }
  const clearBtn=$('#clearFiles');
  if(clearBtn) clearBtn.onclick=()=>{ accumulated=[]; renderFileList(); };
  const dropzone=$('#dropzone');
  if(dropzone){
    ['dragenter','dragover'].forEach(type=>dropzone.addEventListener(type,e=>{e.preventDefault();dropzone.classList.add('is-dragover');}));
    ['dragleave','drop'].forEach(type=>dropzone.addEventListener(type,e=>{e.preventDefault();dropzone.classList.remove('is-dragover');}));
    dropzone.addEventListener('drop',e=>{ e.preventDefault(); if(e.dataTransfer&&e.dataTransfer.files) addFiles(e.dataTransfer.files); });
  }
  renderFileList();
  $('#read').onclick = async () => {
    const files = accumulated.map(e=>e.file);
    if (!files.length) return error('请先添加 Excel 或 TXT 文件。');
    $('#read').disabled = true; $('#message').className = ''; $('#message').textContent = '正在读取数据…';
    try {
      records = []; rejected = []; let sequence = 0;
      for (const file of files) {
        const sheets = await DamperOfflineReader.read(file);
        const result = DamperOfflineReader.normalize(sheets, file, DAMPER_SPECS, sequence);
        records.push(...result.records); rejected.push(...result.rejected); sequence = result.sequence;
      }
      if (!records.length) throw new Error('未识别到可用的产品数据，请检查文件格式。');
      const front = new Set(records.filter(r=>r.position==='front').map(r=>r.serial)).size;
      const rear = new Set(records.filter(r=>r.position==='rear').map(r=>r.serial)).size;
      $('#stats').innerHTML = `<span>读取 ${records.length} 条记录</span><span>前减 ${front} 只</span><span>后减 ${rear} 只</span><span>未识别 ${rejected.length} 条</span>`;
      $('#message').textContent = ''; $('#options').classList.remove('hidden');
    } catch (e) { error(e.message); } finally { $('#read').disabled = false; }
  };
  $('#generate').onclick = () => {
    try {
      const rows = DamperOfflineAnalysis.filterTime(records, $('#start').value, $('#end').value);
      if (!rows.length) throw new Error('所选时间范围内没有数据。');
      const selected = DamperOfflineAnalysis.select(rows, $('#rule').value);
      const front = DamperOfflineAnalysis.snapshot(selected.selected, 'front');
      const rear = DamperOfflineAnalysis.snapshot(selected.selected, 'rear');
      if (typeof window.buildOfflineReport !== 'function') throw new Error('报告页面还未完成接入，请使用后续完整版本。');
      const input={front,rear,records:rows,selected:selected.selected,audit:selected.audit,start:$('#start').value,end:$('#end').value};
      const links=$('#report-links'); links.replaceChildren();
      const summary=document.createElement('div'); summary.className='stats';
      const all=[...front.products,...rear.products], pct=(p,n)=>n?`${p}/${n}（${(100*p/n).toFixed(2)}%）`:'-';
      const narrowVisible=(label,list,frontCount,rearCount)=>label.includes('未识别')?list.length>0:label.startsWith('前')?frontCount>0:label.startsWith('后')?rearCount>0:true;
      for(const [label,list] of [['前减',front.products],['前左',front.products.filter(p=>p.side==='left')],['前右',front.products.filter(p=>p.side==='right')],['前减左右未识别',front.products.filter(p=>p.side==='unknown')],['后减',rear.products],['后左',rear.products.filter(p=>p.side==='left')],['后右',rear.products.filter(p=>p.side==='right')],['后减左右未识别',rear.products.filter(p=>p.side==='unknown')],['合计',all]]){
        if(!narrowVisible(label,list,front.products.length,rear.products.length))continue;
        const n=list.length,two=list.filter(p=>p.twoCurrentTwoSpeedPass).length,twoFull=list.filter(p=>p.twoCurrentFullSpeedPass).length,full=list.filter(p=>p.fullCurrentFullSpeedPass).length;
        const span=document.createElement('span');span.textContent=`${label} ${n}只 · 两电两速 ${pct(two,n)} · 两电全速 ${pct(twoFull,n)} · 全电全速 ${pct(full,n)}`;summary.append(span);
      }
      links.append(summary);
      let currentReport='';
      for(const [position,label] of [['front','前减'],['rear','后减']]){
        if(!input[position].scope.productCount)continue;
        const button=document.createElement('button');button.textContent=`下载${label}报告采用数据 Excel`;button.onclick=async()=>{try{const blob=await exportDamperWorkbook(input.selected,position),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`${label}_${input[position].scope.productCount}只_报告采用数据.xlsx`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(e){error(e.message)}};
        summary.append(button);
      }
      const save=document.createElement('button');save.textContent='下载当前报告 HTML';save.onclick=()=>{if(!currentReport)return;const url=URL.createObjectURL(new Blob([currentReport],{type:'text/html;charset=utf-8'})),a=document.createElement('a');a.href=url;a.download='阻尼力批次产品分析报告.html';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)};
      for(const [key,label] of [['front','前减'],['rear','后减']]) {
        if(!input[key].scope.productCount) continue;
        const button=document.createElement('button'); button.textContent=label; button.onclick=()=>{
          currentReport=window.buildOfflineReport(input,key);$('#report').srcdoc=currentReport;
          links.querySelectorAll('button').forEach(b=>b.classList.toggle('primary',b===button));
        }; links.append(button);
      }
      for(const [key,side,label] of [['front','left','前左'],['front','right','前右'],['rear','left','后左'],['rear','right','后右']]){
        if(!input[key].products.some(p=>p.side===side))continue;
        const button=document.createElement('button');button.textContent=label;button.onclick=()=>{
          const subset=input.selected.filter(r=>r.position===key&&r.side===side);
          const sideInput={...input,[key]:DamperOfflineAnalysis.snapshot(subset,key),selected:subset,records:input.records.filter(r=>r.position===key&&r.side===side)};
          currentReport=window.buildOfflineReport(sideInput,key);$('#report').srcdoc=currentReport;
          links.querySelectorAll('button').forEach(b=>b.classList.toggle('primary',b===button));
        };links.append(button);
      }
      [...links.children].find(el=>el.tagName==='BUTTON')?.click();links.append(save); $('#report-section').classList.remove('hidden');
    } catch (e) { error(e.message); }
  };
})();
