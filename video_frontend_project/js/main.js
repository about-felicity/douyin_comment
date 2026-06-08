const $ = id => document.getElementById(id)

let segments = []
let selectedIdx = -1
let srtName = ''
let audioName = ''
let projectId = ''
let renderPlan = null
let realPreviewUrl = ''
let segmentFolderMap = {}

const VC_LABELS = {
  keyword_trigger_visual:'🔑关键词',core_product_visual:'📦产品',
  core_data_visual:'📊数据',core_experiment_visual:'🔬实验',
  text_card:'📝章节',concept_explainer:'💡解释',
  atmosphere_broll:'🎬氛围',fallback_background:'⬛兜底',
  reuse_previous_visual:'🔁复用'
}
function vcLabel(vc){ return VC_LABELS[vc] || vc || '❓' }

function normalizeV3Segment(seg){
  seg.materials = (seg.assets||[]).map(a => {
    const cleanPath = (a.path||'').replace(/\\/g, '/')
    const fallbackUrl = '/assets-static/' + (cleanPath.split('assets/').pop() || a.file)
    return {
      id: a.asset_id, name: a.file, type: a.type,
      url: a.url || fallbackUrl,
      relativePath: a.path, path: a.path, saved: true, size: 0
    }
  })
  if(!seg.autoName) seg.autoName = (seg.keywords||[])[0] || '未命名'
  if(!seg.plan) seg.plan = { layout: 'center', animation: 'fade_in', stagger: 0.3, fadeDuration: 0.35 }
  return seg
}

function fmtTime(s){ return Math.floor(s/60)+':'+String(Math.floor(s%60)).padStart(2,'0') }
function esc(t){ const d=document.createElement('div'); d.textContent=t; return d.innerHTML }
function materialUrl(m){ return m.blobUrl || m.url || '' }
function fileExt(file){
  const ext = (file.name.split('.').pop() || '').toLowerCase()
  return ['png','jpg','jpeg','webp'].includes(ext) ? '.'+ext : '.png'
}
function currentSegmentFolder(seg){
  if(!seg) return ''
  return segmentFolderMap[seg.index] || ''
}

// ===== 初始化 =====
async function init(){
  const [srtRes, audioRes] = await Promise.all([
    fetch('/api/srt/list'), fetch('/api/audio/list')
  ])
  const srts = await srtRes.json()
  const audios = await audioRes.json()
  const s = $('srtSelect')
  s.innerHTML = '<option value="">-- 字幕 ('+srts.length+') --</option>'
  srts.forEach(f => { s.innerHTML += '<option value="'+f.name+'">'+f.stem+'.srt ('+f.count+'条)</option>' })
  const a = $('audioSelect')
  a.innerHTML = '<option value="">-- 音频 ('+audios.length+') --</option>'
  audios.forEach(f => { a.innerHTML += '<option value="'+f.name+'">'+f.stem+'.mp3</option>' })
  $('topInfo').textContent = '共 '+srts.length+' 字幕 · '+audios.length+' 音频'
}
init()

// ===== 加载项目 =====
async function onProjectChange(){
  srtName = $('srtSelect').value
  audioName = $('audioSelect').value
  if(!srtName){
    segments=[]; projectId=''; selectedIdx=-1
    $('btnBuildPlan').disabled = true
    $('btnExportAll').disabled = true
    $('btnExportFull').disabled = true
    renderAll(); return
  }

  try{
    $('topInfo').textContent = '加载中...'
    const r = await fetch('/api/v3/project/init', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({srt:srtName, audio:audioName})
    })
    if(!r.ok) throw new Error(await r.text())
    const d = await r.json()
    projectId = d.project_id
    segments = (d.segments||[]).map(normalizeV3Segment)
    selectedIdx = -1
    renderPlan = null
    realPreviewUrl = ''
    segmentFolderMap = {}
    $('planOutput').innerHTML = ''
    renderAll()
    $('topInfo').textContent = '✓ '+d.srt+' · '+d.total_segments+' 段' + (d.audio ? ' · 🔊 '+d.audio : '')
    $('btnBuildPlan').disabled = false
    $('btnExportAll').disabled = false
    $('btnExportFull').disabled = false
    setStatus('已加载 '+d.total_segments+' 段 · 点击左侧开始')
  }catch(e){
    $('topInfo').textContent = '加载失败: '+e.message
  }
}

// ===== 全局渲染 =====
function renderAll(){ renderSegList(); renderMidPanel(); renderRightPanel(); updateCounts() }

// ---------- 左栏 ----------
function renderSegList(){
  const list = $('segList')
  if(!segments.length){ list.innerHTML='<div class="empty-hint"><div class="icon">📂</div><p>选择字幕 + 音频后<br/>这里显示每条字幕段</p></div>'; return }
  list.innerHTML = segments.map((seg,i)=>{
    const active = i===selectedIdx ? ' active' : ''
    const has = seg.materials && seg.materials.length ? 'has' : 'none'
    const kwHtml = seg.keywords&&seg.keywords.length ? seg.keywords.map(k=>'<span class="kw">#'+k+'</span>').join('') : '<span class="kw" style="color:#444">无</span>'
    const vc = seg.visual_class || ''
    const vcBadge = vc ? '<span class="vc-badge vc-'+vc+'">'+vcLabel(vc)+'</span>' : ''
    return '<div class="seg-item'+active+'" onclick="selectSegment('+i+')">'+
      '<div class="idx">'+(i+1)+'</div>'+
      '<div class="body"><div class="txt" title="'+esc(seg.text)+'">'+esc(seg.text)+'</div>'+
      '<div class="meta"><span class="time">'+fmtTime(seg.start)+'-'+fmtTime(seg.end)+' ('+seg.duration.toFixed(1)+'s)</span>'+vcBadge+kwHtml+'</div></div>'+
      '<div class="dot '+has+'"></div></div>'
  }).join('')
}

function selectSegment(i){
  selectedIdx=(selectedIdx===i)?-1:i
  realPreviewUrl = ''
  clearRealPreview()
  renderAll()
}

// ---------- 中栏 ----------
function renderMidPanel(){
  const mc = $('midContent')
  if(selectedIdx<0){ mc.innerHTML='<div class="empty-hint"><div class="icon">👆</div><p>点击左侧字幕段<br/>上传素材到该段</p></div>'; $('matCount').textContent='0'; return }

  const seg = segments[selectedIdx]
  ensureSegmentFolder(seg)
  const mats = seg.materials || []
  $('matCount').textContent = mats.length + ' 张'
  const folder = currentSegmentFolder(seg)

  let matsHtml = ''
  if(mats.length){
    matsHtml = '<div class="material-grid">'+mats.map((m,mi)=>{
      const url = materialUrl(m)
      return '<div class="mat-card" onclick="openLightbox(\''+url+'\',\''+esc(m.name)+'\')">'+
        '<img src="'+url+'"/><div class="mat-name">'+esc(m.name)+'</div>'+
        '<div class="mat-del" onclick="event.stopPropagation();removeMaterial('+selectedIdx+','+mi+')">✕</div></div>'
    }).join('')+'</div>'
  }

  mc.innerHTML = '<div class="seg-detail">'+
    '<div class="sd-title">#'+(selectedIdx+1)+' '+esc(seg.text)+'</div>'+
    '<div class="sd-meta">'+
      '<span class="vc-badge vc-'+(seg.visual_class||'')+'">'+vcLabel(seg.visual_class)+'</span>'+
      '<span class="time">⏱ '+fmtTime(seg.start)+' - '+fmtTime(seg.end)+' ('+seg.duration.toFixed(1)+'s)</span>'+
      '<span class="name" onclick="editAutoName('+selectedIdx+')">📝 '+seg.autoName+'.png</span>'+
    '</div>'+
    '<div class="sd-pattern"><strong>模式:</strong> '+seg.pattern+' · '+seg.events.length+' 事件</div>'+
    '<div class="sd-keywords">'+(seg.keywords&&seg.keywords.length?seg.keywords.map(k=>'<span>#'+k+'</span>').join(''):'<span style="color:#444">无关键词</span>')+'</div>'+
    '<div class="dropzone" onclick="document.getElementById(\'fi\').click()" ondragover="event.preventDefault();this.classList.add(\'drag-over\')" ondragleave="this.classList.remove(\'drag-over\')" ondrop="event.preventDefault();this.classList.remove(\'drag-over\');handleDrop(event)">'+
      '<div style="font-size:22px;margin-bottom:4px">📁</div><div>点击或拖拽图片</div><div style="font-size:9px;margin-top:2px">支持多张 · PNG/JPG/WEBP</div>'+
      '<button type="button" class="dropzone-pick-btn" onclick="event.stopPropagation();document.getElementById(\'fi\').click()">选择素材文件</button>'+
      '<input type="file" id="fi" accept="image/*" multiple hidden onchange="handleFiles(event)"/></div>'+
    matsHtml+
    '</div>'
}

function editAutoName(i){
  const seg = segments[i]; if(!seg) return
  const n = prompt('修改命名:', seg.autoName)
  if(n&&n.trim()){
    seg.autoName = n.trim()
    renderAll()
    saveProjectState()
  }
}

// ---------- 文件操作 ----------
async function handleFiles(e){
  const files = e.target.files
  if(!files.length) return
  for(const f of files) await storeMaterial(f)
}

async function handleDrop(e){
  const files = e.dataTransfer.files
  if(!files.length) return
  for(const f of files) await storeMaterial(f)
}

async function storeMaterial(file){
  const seg = segments[selectedIdx]
  if(!seg) return
  const blobUrl = URL.createObjectURL(file)
  const reader = new FileReader()
  reader.onload = async () => {
    const base64 = reader.result
    try{
      const r = await fetch('/api/v3/project/'+projectId+'/segments/'+seg.segment_id+'/assets', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({name: file.name, data: base64})
      })
      if(!r.ok) throw new Error(await r.text())
      const d = await r.json()
      const saved = d.asset
      seg.materials.push({
        id: saved.asset_id || 'm'+Date.now(),
        name: saved.file || file.name,
        type: saved.type || 'image',
        blobUrl, url: saved.url || '',
        relativePath: saved.path, path: saved.path,
        saved: true, size: 0
      })
      autoPlanSegment(seg)
      realPreviewUrl = ''
      clearRealPreview()
      renderAll()
      setStatus('已上传: '+(saved.file || file.name)+' ('+(file.size/1024).toFixed(0)+'KB)')
    }catch(e){
      URL.revokeObjectURL(blobUrl)
      setStatus('上传失败: '+e.message)
      alert('上传失败: '+e.message)
    }
  }
  reader.readAsDataURL(file)
}

async function ensureSegmentFolder(seg){
  if(!seg || !srtName || segmentFolderMap[seg.index]) return
  try{
    const r = await fetch('/api/project/segment/'+seg.index+'/folder', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({srt:srtName, audio:audioName})
    })
    if(!r.ok) return
    const d = await r.json()
    if(d.folderPath){
      segmentFolderMap[seg.index] = d.folderPath
      if(selectedIdx >= 0 && segments[selectedIdx] && segments[selectedIdx].index === seg.index){
        renderMidPanel()
      }
    }
  }catch(e){}
}

async function openSegmentFolder(i){
  const seg = segments[i]
  if(!seg || !srtName) return
  try{
    const r = await fetch('/api/project/segment/'+seg.index+'/open_folder', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({srt:srtName, audio:audioName})
    })
    const d = await r.json()
    if(!r.ok) throw new Error(d.detail || '打开失败')
    if(d.folderPath) segmentFolderMap[seg.index] = d.folderPath
    setStatus('已打开目录: '+(d.folderPath || ''))
    renderMidPanel()
  }catch(e){
    alert('打开文件夹失败: '+e.message)
  }
}

function removeMaterial(segIdx, matIdx){
  const seg = segments[segIdx]
  if(!seg) return
  seg.materials.splice(matIdx,1)
  autoPlanSegment(seg)
  realPreviewUrl = ''
  clearRealPreview()
  renderAll()
  saveProjectState()
  setStatus('已移除素材')
}

// ---------- 自动规划 ----------
function autoPlanSegment(seg){
  const n = seg.materials.length
  if(n===0){ seg.plan={}; return }
  if(n===1)      seg.plan = { layout:'center', animation:'fade_in', stagger:0, fadeDuration:0.35 }
  else if(n===2) seg.plan = { layout:'split_h', animation:'slide_left', stagger:0.4, fadeDuration:0.35 }
  else if(n===3) seg.plan = { layout:'top1_bottom2', animation:'slide_up', stagger:0.35, fadeDuration:0.35 }
  else           seg.plan = { layout:'grid_2x2', animation:'fade_in', stagger:0.3, fadeDuration:0.35 }
}

// ---------- 右栏：大预览窗口 ----------
let previewTimer = null
let previewPlaying = false
let previewStep = 0

function renderRightPanel(){
  // 规划面板
  renderPlanPanel()

  // 预览窗口
  if(selectedIdx < 0 || !segments[selectedIdx]){
    resetPreview(true)
    updateNavButtons()
    return
  }
  const seg = segments[selectedIdx]
  renderPreviewFrame(seg)
  updateNavButtons()
}

function renderPlanPanel(){
  const pc = $('planContent')
  const pp = $('planPanel')
  if(selectedIdx < 0){ pp.style.display='none'; return }
  const seg = segments[selectedIdx]
  pp.style.display='block'
  const events = seg.events||[]
  if(events.length){
    pc.innerHTML =
      '<div class="plan-card">'+
        '<div class="p-row"><strong>类型:</strong> '+vcLabel(seg.visual_class)+' | <strong>模式:</strong> '+seg.pattern+'</div>'+
        '<div class="p-row"><strong>事件:</strong> '+events.map((e,i)=>'<span class="event-chip">#'+(i+1)+' '+e.card_type+'</span>').join('')+'</div>'+
        '<div class="p-row"><strong>时长:</strong> '+seg.duration.toFixed(1)+'s | <strong>素材:</strong> '+(seg.materials||[]).length+' 张</div>'+
      '</div>'
  } else {
    pc.innerHTML='<div style="color:#444;font-size:10px;padding:8px">上传素材后自动规划</div>'
  }
}

function renderPreviewFrame(seg){
  const mats = seg.materials || []
  const plan = seg.plan || {}
  const ph = $('previewPH')
  const bg = $('previewBg')
  const matsEl = $('previewMats')
  const sub = $('previewSub')
  const w = 400, h = 711  // 9:16 preview frame size
  if(!realPreviewUrl){
    $('previewFrame').classList.remove('real-mode')
  }

  if(!mats.length){
    ph.style.display='flex'
    bg.style.backgroundImage=''
    matsEl.innerHTML=''
    sub.classList.remove('show')
    return
  }

  ph.style.display='none'

  // 如果有背景图，用第一个作为背景
  const bgUrl = mats[0] ? materialUrl(mats[0]) : ''
  if(bgUrl){
    bg.style.backgroundImage = 'url('+bgUrl+')'
  }

  // 根据布局计算每张图的位置
  const layout = plan.layout || 'center'
  const cellW = layout === 'grid_2x2' ? w*0.44 : layout === 'split_h' ? w*0.44 : layout === 'top1_bottom2' ? w*0.6 : w*0.7
  const cellH = layout === 'grid_2x2' ? h*0.28 : layout === 'split_h' ? h*0.35 : layout === 'top1_bottom2' ? h*0.28 : h*0.4
  const gap = 8

  let positions = []
  if(layout === 'grid_2x2'){
    const gx = (w - cellW*2 - gap)/2
    const gy = (h - cellH*2 - gap)/2 - 40
    positions = [
      [gx, gy], [gx+cellW+gap, gy],
      [gx, gy+cellH+gap], [gx+cellW+gap, gy+cellH+gap]
    ]
  } else if(layout === 'split_h'){
    const gy = (h - cellH)/2 - 40
    positions = [[w*0.04, gy], [w*0.52, gy]]
  } else if(layout === 'top1_bottom2'){
    const tgy = h*0.08
    const bgy = tgy + cellH + gap
    const bx = (w - cellW*2 - gap)/2
    positions = [[(w-cellW)/2, tgy], [bx, bgy], [bx+cellW+gap, bgy]]
  } else {
    positions = [[(w-cellW)/2, (h-cellH)/2 - 40]]
  }

  matsEl.innerHTML = mats.map((m, mi)=>{
    const pos = positions[mi] || positions[0]
    return '<div class="preview-mat" id="pm'+mi+'" style="left:'+pos[0]+'px;top:'+pos[1]+'px;width:'+cellW+'px;height:'+cellH+'px;background-image:url('+materialUrl(m)+')" data-delay="'+(mi*1000*(plan.stagger||0.3))+'"></div>'
  }).join('')

  // 字幕
  sub.textContent = seg.text
  sub.classList.remove('show')
  if(seg.text) setTimeout(()=>sub.classList.add('show'), 100)

  $('navInfo').textContent = '#'+(selectedIdx+1)+' '+seg.duration.toFixed(1)+'s · '+mats.length+' 张 · '+layoutLabel(layout)
}

// ===== 播放控制 =====
function togglePlay(){
  if(previewPlaying){ stopPlay(); return }
  startPlay()
}

function startPlay(){
  const btn = $('btnPlay')
  previewPlaying = true
  previewStep = 0
  btn.textContent = '⏸ 暂停'
  resetPreviewMaterialVisibility()
  scheduleNext()
}

function scheduleNext(){
  if(!previewPlaying) return
  const seg = segments[selectedIdx]
  if(!seg) return
  const mats = seg.materials || []
  if(previewStep >= mats.length){
    stopPlay()
    return
  }
  const plan = seg.plan || {}
  const delay = (plan.stagger||0.3) * 1000
  const el = document.getElementById('pm'+previewStep)
  if(el) el.classList.add('show')
  previewStep++
  const totalSteps = mats.length
  const n = selectedIdx+1
  $('navInfo').textContent = '#'+n+' ▶ 素材 '+(previewStep)+'/'+totalSteps
  previewTimer = setTimeout(scheduleNext, delay)
}

function stopPlay(){
  previewPlaying = false
  previewStep = 0
  if(previewTimer){ clearTimeout(previewTimer); previewTimer = null }
  $('btnPlay').textContent = '▶ 播放'
}

function resetPreviewMaterialVisibility(){
  document.querySelectorAll('.preview-mat').forEach(el=>el.classList.remove('show'))
  $('previewSub').classList.remove('show')
}

function resetPreview(silent){
  stopPlay()
  realPreviewUrl = ''
  clearRealPreview()
  if(!silent) resetPreviewMaterialVisibility()
  $('previewBg').style.backgroundImage = ''
  $('previewPH').style.display = 'flex'
  $('previewMats').innerHTML = ''
  $('previewSub').classList.remove('show')
  $('navInfo').textContent = ''
}

function previewPrev(){
  if(selectedIdx < 0) return
  stopPlay()
  resetPreviewMaterialVisibility()
  // 找到上一个有素材的段
  for(let i=selectedIdx-1; i>=0; i--){
    if(segments[i] && segments[i].materials && segments[i].materials.length){
      selectSegment(i)
      return
    }
  }
}

function previewNext(){
  if(selectedIdx < 0) return
  stopPlay()
  resetPreviewMaterialVisibility()
  for(let i=selectedIdx+1; i<segments.length; i++){
    if(segments[i] && segments[i].materials && segments[i].materials.length){
      selectSegment(i)
      return
    }
  }
}

function updateNavButtons(){
  if(selectedIdx < 0){
    $('btnPrev').disabled = true
    $('btnNext').disabled = true
    $('btnPlay').disabled = true
    $('btnPlayReal').disabled = true
    $('btnReset').disabled = true
    $('btnRenderPreview').disabled = true
    return
  }
  const seg = segments[selectedIdx]
  const hasMats = seg && seg.materials && seg.materials.length > 0
  $('btnPlay').disabled = !hasMats
  $('btnPlayReal').disabled = !realPreviewUrl
  $('btnReset').disabled = !hasMats
  $('btnRenderPreview').disabled = !hasMats

  let prevOk = false
  for(let i=selectedIdx-1; i>=0; i--){
    if(segments[i] && segments[i].materials && segments[i].materials.length){ prevOk=true; break }
  }
  $('btnPrev').disabled = !prevOk

  let nextOk = false
  for(let i=selectedIdx+1; i<segments.length; i++){
    if(segments[i] && segments[i].materials && segments[i].materials.length){ nextOk=true; break }
  }
  $('btnNext').disabled = !nextOk
}

function layoutLabel(l){
  const map={center:'居中单图',split_h:'左右分屏',top1_bottom2:'上1下2',grid_2x2:'田字格',placeholder:'待上传'}
  return map[l]||l
}
function animLabel(a){
  const map={fade_in:'淡入',slide_left:'左滑入',slide_up:'上滑入',bounce_in:'弹入',ken_burns:'缓慢放大',none:'无'}
  return map[a]||a
}

function clearRealPreview(){
  const video = $('realPreviewVideo')
  if(video){
    video.pause()
    video.removeAttribute('src')
    video.load()
  }
  const frame = $('previewFrame')
  if(frame) frame.classList.remove('real-mode')
  const btn = $('btnPlayReal')
  if(btn) btn.disabled = true
}

async function renderRealPreview(){
  if(selectedIdx < 0 || !segments[selectedIdx]) return
  const seg = segments[selectedIdx]
  if(!seg.materials || !seg.materials.length){ alert('请先上传素材'); return }

  try{
    stopPlay()
    const btn = $('btnRenderPreview')
    btn.disabled = true
    btn.textContent = '渲染中...'
    setStatus('正在真实渲染当前段，请稍等...')
    const r = await fetch('/api/export/preview', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({audio:audioName, segment:seg})
    })
    const d = await r.json()
    if(!r.ok) throw new Error(d.detail || '渲染失败')

    realPreviewUrl = d.url + '?t=' + Date.now()
    const video = $('realPreviewVideo')
    video.src = realPreviewUrl
    $('previewFrame').classList.add('real-mode')
    $('btnPlayReal').disabled = false
    setStatus('✅ 真实预览已生成 · '+seg.duration.toFixed(1)+'s')
    video.play().catch(()=>{})
  }catch(e){
    alert('真实渲染失败: '+e.message)
    setStatus('真实渲染失败: '+e.message)
  }finally{
    const segNow = selectedIdx >= 0 ? segments[selectedIdx] : null
    const btn = $('btnRenderPreview')
    btn.disabled = !(segNow && segNow.materials && segNow.materials.length)
    btn.textContent = '真实渲染预览'
  }
}

function playRealPreview(){
  if(!realPreviewUrl) return
  const video = $('realPreviewVideo')
  $('previewFrame').classList.add('real-mode')
  video.play()
}

// ===== 生成完整渲染计划 =====
async function buildRenderPlan(){
  if(!projectId){ alert('请先选择字幕和音频'); return }

  try{
    $('btnBuildPlan').textContent = '生成中...'
    const r = await fetch('/api/v3/project/'+projectId+'/render_plan', {
      method:'GET'
    })
    const d = await r.json()
    if(!r.ok && d.detail) throw new Error(d.detail)
    renderPlan = d

    let html = '<div class="plan-summary">'+
      '<div class="ps-title">📋 渲染计划 ('+d.segments.length+' 段)</div>'+
      '<div class="ps-info">'+d.resolution+' · '+d.fps+'fps · '+d.srt_file+'</div></div>'

    html += d.segments.slice(0,12).map((s,i)=>{
      return '<div class="plan-card">'+
        '<div class="p-header"><span class="p-idx">#'+s.index+'</span><span class="p-text">'+esc(s.text)+'</span></div>'+
        '<div class="p-row"><span class="vc-badge vc-'+s.visual_class+'">'+vcLabel(s.visual_class)+'</span> '+s.pattern+' · '+s.events.length+' events</div>'+
        '</div>'
    }).join('')
    if(d.segments.length > 12) html += '<div class="plan-card" style="text-align:center;color:#555">... 还有 '+(d.segments.length-12)+' 段</div>'

    $('planOutput').innerHTML = html
    $('btnBuildPlan').textContent = '刷新渲染计划'
    setStatus('✅ 渲染计划已生成 · '+d.segments.length+' 个有效段')
  }catch(e){
    alert('生成失败: '+e.message)
    $('btnBuildPlan').textContent = '生成渲染计划'
  }
}

async function exportFullVideo(){
  if(!projectId){ alert('请先选择字幕和音频'); return }

  try{
    const btn = $('btnExportFull')
    btn.disabled = true
    btn.textContent = '导出中...'
    setStatus('正在导出完整视频，时间会随字幕段数量增加...')
    const r = await fetch('/api/v3/project/'+projectId+'/export/full', {
      method:'POST'
    })
    const d = await r.json()
    if(!r.ok && d.detail) throw new Error(d.detail || '导出失败')

    const sizeMb = d.size ? (d.size / 1024 / 1024).toFixed(1) : '0.0'
    $('planOutput').innerHTML =
      '<div class="plan-summary">'+
        '<div class="ps-title">完整视频已导出</div>'+
        '<div class="ps-info">'+d.duration+'s · '+sizeMb+'MB</div>'+
        '<div class="export-link-row">'+
          '<a class="export-link" href="'+d.url+'" target="_blank">打开成品视频</a>'+
          '<span class="export-path" title="'+esc(d.path)+'">'+esc(d.path)+'</span>'+
        '</div>'+
      '</div>'+
      '<video class="export-video" src="'+d.url+'?t='+Date.now()+'" controls playsinline></video>'
    setStatus('✅ 完整视频已导出')
  }catch(e){
    alert('完整视频导出失败: '+e.message)
    setStatus('完整视频导出失败: '+e.message)
  }finally{
    const btn = $('btnExportFull')
    btn.disabled = !projectId
    btn.textContent = '导出完整视频'
  }
}

// ===== 批量保存 =====
async function exportAllMaterials(){
  await saveProjectState()
  setStatus('✅ 当前素材已按项目和字幕段保存')
}

// ===== 灯箱 =====
function openLightbox(url, name){
  let lb = document.getElementById('lb')
  if(!lb){ lb=document.createElement('div'); lb.id='lb'; lb.className='lightbox'; lb.innerHTML='<span class="lb-close" onclick="document.getElementById(\'lb\').classList.remove(\'show\')">✕</span><img id="lbImg"/><div class="lb-name" id="lbName"></div>'; document.body.appendChild(lb); lb.addEventListener('click',e=>{if(e.target===lb)lb.classList.remove('show')}) }
  lb.classList.add('show'); document.getElementById('lbImg').src=url; document.getElementById('lbName').textContent=name
}

async function saveProjectState(){
  if(!srtName || !segments.length) return
  try{
    const cleanSegments = segments.map(seg => ({
      index: seg.index,
      autoName: seg.autoName,
      materials: (seg.materials || []).map(m => ({
        id: m.id,
        name: m.name,
        type: m.type,
        url: m.url,
        relativePath: m.relativePath,
        path: m.path,
        saved: m.saved,
        size: m.size
      }))
    }))
    const r = await fetch('/api/project/save', {
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body: JSON.stringify({srt:srtName, audio:audioName, segments:cleanSegments})
    })
    if(!r.ok) throw new Error(await r.text())
  }catch(e){
    setStatus('项目状态保存失败: '+e.message)
  }
}

function setStatus(msg){ $('statusMsg').textContent = msg }
function updateCounts(){ $('segCount').textContent = segments.length }

window.selectSegment=selectSegment
window.handleFiles=handleFiles
window.handleDrop=handleDrop
window.removeMaterial=removeMaterial
window.editAutoName=editAutoName
window.openSegmentFolder=openSegmentFolder
window.openLightbox=openLightbox
window.buildRenderPlan=buildRenderPlan
window.exportFullVideo=exportFullVideo
window.renderRealPreview=renderRealPreview
window.playRealPreview=playRealPreview
window.exportAllMaterials=exportAllMaterials
window.previewPrev=previewPrev
window.previewNext=previewNext
window.togglePlay=togglePlay
window.resetPreview=resetPreview
