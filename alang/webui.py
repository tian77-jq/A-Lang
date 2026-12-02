"""A-Lang Studio 工作台前端（单页，纯 vanilla JS，零依赖）。

作为模块级常量 INDEX_HTML 内嵌，由 alang/server.py 静态托管。
设计面向「非计算机专业也能看懂」：点选式、每个算法带应用型介绍。
"""

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>A-Lang Studio · 智能体评测工作台</title>
<style>
  :root { --bg:#f7f8fa; --card:#ffffff; --line:#e5e7eb; --txt:#1f2329; --mut:#6b7280;
          --acc:#534ab7; --acc2:#0f6e56; --ok:#0f6e56; --err:#a32d2d; --warn:#854f0b; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
         background:var(--bg); color:var(--txt); line-height:1.6; }
  header { display:flex; align-items:center; gap:12px; padding:14px 22px;
           background:var(--card); border-bottom:1px solid var(--line); }
  header h1 { font-size:18px; font-weight:600; margin:0; }
  .badge { font-size:12px; color:var(--mut); }
  .dot { width:8px; height:8px; border-radius:50%; display:inline-block; }
  .dot.ok { background:var(--ok); } .dot.err { background:var(--err); }
  main { max-width:1080px; margin:18px auto; padding:0 18px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:12px;
          padding:16px 18px; margin-bottom:16px; }
  .card h2 { font-size:15px; margin:0 0 12px; font-weight:600; }
  .row { display:flex; flex-wrap:wrap; gap:10px; align-items:flex-end; }
  label { display:flex; flex-direction:column; font-size:12px; color:var(--mut); gap:4px; }
  input, select, textarea { font-size:13px; padding:7px 9px; border:1px solid var(--line);
          border-radius:8px; background:#fff; color:var(--txt); }
  textarea { width:100%; min-height:88px; font-family:ui-monospace,Menlo,monospace; resize:vertical; }
  button { font-size:13px; padding:8px 16px; border:none; border-radius:8px;
           background:var(--acc); color:#fff; cursor:pointer; font-weight:500; }
  button.ghost { background:#fff; color:var(--acc); border:1px solid var(--acc); }
  button:hover { opacity:.9; }
  nav { display:flex; gap:6px; flex-wrap:wrap; margin-bottom:16px; }
  nav button { background:#fff; color:var(--txt); border:1px solid var(--line); }
  nav button.active { background:var(--acc); color:#fff; border-color:var(--acc); }
  .panel { display:none; } .panel.active { display:block; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(150px,1fr)); gap:10px; }
  .metric { border:1px solid var(--line); border-radius:10px; padding:10px 12px; background:#fbfbfd; }
  .metric .k { font-size:12px; color:var(--mut); }
  .metric .v { font-size:20px; font-weight:600; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { text-align:left; padding:7px 10px; border-bottom:1px solid var(--line); }
  th { color:var(--mut); font-weight:500; background:#fafafa; }
  .win { background:#e1f5ee; font-weight:600; }
  pre { background:#1f2329; color:#e5e7eb; padding:14px; border-radius:10px;
        overflow:auto; font-size:12.5px; }
  .errbox { border:1px solid var(--err); background:#fcebeb; color:var(--err);
            padding:10px 14px; border-radius:10px; }
  .okbox { border:1px solid var(--ok); background:#e1f5ee; color:var(--ok);
           padding:8px 12px; border-radius:8px; font-size:12px; }
  .algo { border:1px solid var(--line); border-radius:10px; padding:12px 14px; margin-bottom:10px; }
  .algo h3 { margin:0 0 4px; font-size:14px; }
  .algo .tag { font-size:11px; color:var(--acc2); border:1px solid var(--acc2);
               border-radius:6px; padding:1px 6px; margin-right:4px; }
  .algo p { margin:3px 0; font-size:13px; }
  .algo .benefit { color:var(--acc2); }
  .muted { color:var(--mut); font-size:12px; }
  .spinner { display:none; margin-left:8px; }
</style>
</head>
<body>
<header>
  <h1>A-Lang Studio</h1>
  <span class="badge" id="ver">v—</span>
  <span class="dot" id="health-dot"></span>
  <span class="badge" id="health-txt">连接中…</span>
</header>

<main>
  <section class="card">
    <h2>① 模型配置（配置你自己的大模型 API：DeepSeek / 千问 / OpenAI …）</h2>
    <div class="row">
      <label>提供商
        <select id="provider">
          <option value="deepseek">DeepSeek</option>
          <option value="openai">OpenAI</option>
          <option value="moonshot">Moonshot (Kimi)</option>
        </select>
      </label>
      <label style="flex:1;min-width:200px">base_url
        <input id="base_url" placeholder="https://api.deepseek.com">
      </label>
      <label style="flex:1;min-width:160px">模型
        <input id="model" placeholder="deepseek-chat">
      </label>
      <label style="flex:1;min-width:220px">API Key
        <input id="api_key" type="password" placeholder="sk-...（只存本机）">
      </label>
      <button id="save-config">保存配置</button>
      <span id="config-status" class="muted"></span>
    </div>
  </section>

  <nav id="tabs">
    <button data-tab="press" class="active">并发压测</button>
    <button data-tab="compare">框架对比</button>
    <button data-tab="chunking">切片评测</button>
    <button data-tab="kb">知识库评测</button>
    <button data-tab="benchmark">检索加速</button>
    <button data-tab="intent">意图识别</button>
    <button data-tab="leaderboard">排行榜</button>
    <button data-tab="diagnose">排错诊断</button>
    <button data-tab="algorithms">算法库</button>
  </nav>

  <section id="panel-press" class="panel active">
    <div class="card">
      <h2>② 并发压测 —— 对智能体施加目标 QPS + 故障注入</h2>
      <div class="row">
        <label>后端
          <select id="press-agent"><option value="mock">mock（演示）</option>
            <option value="api">我的 API 模型</option></select>
        </label>
        <label>QPS <input id="press-qps" type="number" value="20" style="width:90px"></label>
        <label>并发 <input id="press-conc" type="number" value="4" style="width:80px"></label>
        <label>时长(秒,留空=跑完所有题) <input id="press-dur" type="number" style="width:120px"></label>
        <label>故障率(0~1) <input id="press-fault" type="number" step="0.05" value="0" style="width:80px"></label>
      </div>
      <p class="muted">问题（每行一条）</p>
      <textarea id="press-questions">宁夏三日游怎么安排？
银川有哪些必去景点？
贺兰山岩画值得看吗？</textarea>
      <p><button id="run-press">运行压测</button><span class="spinner" id="spin-press">运行中…</span></p>
    </div>
  </section>

  <section id="panel-compare" class="panel">
    <div class="card">
      <h2>② 框架对比 —— 同一套题横向对比多个后端</h2>
      <div class="row">
        <label>后端 A
          <select id="cmp-a"><option value="mock">mock A</option>
            <option value="api">我的 API 模型</option></select>
        </label>
        <label>后端 B
          <select id="cmp-b"><option value="mock">mock B</option>
            <option value="api">我的 API 模型</option></select>
        </label>
        <label>模式
          <select id="cmp-mode"><option value="serial">串行(公平延迟)</option>
            <option value="press">并发(压测对比)</option></select>
        </label>
        <label>QPS <input id="cmp-qps" type="number" value="20" style="width:80px"></label>
      </div>
      <p class="muted">问题（每行一条）</p>
      <textarea id="cmp-questions">宁夏三日游怎么安排？
银川有哪些必去景点？</textarea>
      <p><button id="run-cmp">运行对比</button><span class="spinner" id="spin-cmp">运行中…</span></p>
    </div>
  </section>

  <section id="panel-chunking" class="panel">
    <div class="card">
      <h2>② 切片评测 —— 不同切片策略的检索质量（recall / precision / MRR）</h2>
      <p class="muted">文档正文</p>
      <textarea id="chk-docs">银川是宁夏回族自治区的首府，位于贺兰山东麓，是历史文化名城。贺兰山岩画是中国重点文物保护单位，记录了古代游牧民族的生活。宁夏特产枸杞，以中宁枸杞最为著名。</textarea>
      <p class="muted">查询（每行：查询 | 标准答案片段）</p>
      <textarea id="chk-queries">银川是首府吗 | 银川是宁夏回族自治区的首府
贺兰山有什么 | 贺兰山岩画</textarea>
      <div class="row">
        <label>策略(逗号分隔)
          <input id="chk-strategies" value="fixed,sentence,semantic" style="width:200px"></label>
        <label>k <input id="chk-k" type="number" value="3" style="width:70px"></label>
      </div>
      <p><button id="run-chk">运行切片评测</button><span class="spinner" id="spin-chk">运行中…</span></p>
    </div>
  </section>

  <section id="panel-kb" class="panel">
    <div class="card">
      <h2>② 知识库评测 —— 本体论 / 索引召回 / 图谱 / 垂直领域</h2>
      <p class="muted">知识库文档（每行一篇，或用正文）</p>
      <textarea id="kb-docs">银川是宁夏首府，位于贺兰山东麓。贺兰山岩画是重点文物。</textarea>
      <div class="row">
        <label style="flex:1">本体论术语(逗号分隔)
          <input id="kb-ontology" value="银川,贺兰山,岩画,枸杞"></label>
        <label>垂直领域 <input id="kb-domain" value="文旅" style="width:120px"></label>
      </div>
      <p><button id="run-kb">运行知识库评测</button><span class="spinner" id="spin-kb">运行中…</span></p>
    </div>
  </section>

  <section id="panel-benchmark" class="panel">
    <div class="card">
      <h2>② 检索加速 —— 降维 + IVF/PQ 到底快多少</h2>
      <p class="muted">文档列表（每行一篇，用于构造向量）</p>
      <textarea id="bm-docs">银川是宁夏首府，位于贺兰山东麓。
贺兰山岩画是重点文物保护单位。
中宁枸杞是宁夏特产。
西夏王陵是西夏王朝的皇家陵墓。
沙坡头是宁夏的沙漠景区。
水洞沟遗址是旧石器时代遗址。
宁夏有黄河穿境而过。
贺兰山东麓是葡萄酒产区。
银川有西夏博物馆。
镇北堡西部影城是影视基地。</textarea>
      <div class="row">
        <label>向量维度 <input id="bm-dim" type="number" value="128" style="width:80px"></label>
        <label>降维到(留空=不降) <input id="bm-reduce" type="number" style="width:90px"></label>
        <label>降维方法
          <select id="bm-method"><option value="rp">rp(随机投影,快)</option>
            <option value="pca">pca(主成分,准)</option></select>
        </label>
        <label>nprobe <input id="bm-nprobe" type="number" value="2" style="width:70px"></label>
        <label>k <input id="bm-k" type="number" value="3" style="width:70px"></label>
      </div>
      <p><button id="run-bm">运行加速基准</button><span class="spinner" id="spin-bm">运行中…</span></p>
    </div>
  </section>

  <section id="panel-intent" class="panel">
    <div class="card">
      <h2>② 意图识别 —— 自然语言 → 7 类评测动作（可接本地微调小模型）</h2>
      <p class="muted">输入一句评测指令，识别为 compare / press / chunk / kb_eval / eval / diagnose / list。</p>
      <textarea id="it-text" style="min-height:64px">帮我比较 langgraph 和 llamaindex 谁更快</textarea>
      <div class="row">
        <label>本地基座路径(留空=启发式/云) <input id="it-model" style="width:280px" placeholder="D:/llm-finetune/models/Qwen3-0.6B"></label>
        <label>LoRA 适配器(可选) <input id="it-adapter" style="width:280px" placeholder="D:/llm-finetune/out/alang-intent-0.6b-v1"></label>
      </div>
      <p class="muted">留空基座路径时走「云 API（若已配置）→ 启发式」；填了路径则优先用本地微调小模型。结果会如实标注后端来源。</p>
      <p><button id="run-it">识别意图</button><span class="spinner" id="spin-it">运行中…</span></p>
    </div>
  </section>

  <section id="panel-leaderboard" class="panel">
    <div class="card">
      <h2>② 排行榜 —— 多个智能体同题跑分，出一张可发布的榜</h2>
      <p class="muted">参赛者（逗号分隔）：填名字表示用内置 mock 演示后端并自定义名称；填 http(s) 地址则接入第三方 ALP 服务。</p>
      <div class="row">
        <label style="flex:1;min-width:260px">参赛者
          <input id="lb-agents" value="mock-A, mock-B"></label>
        <label>QPS <input id="lb-qps" type="number" value="20" style="width:90px"></label>
        <label>时长(秒,留空=每问一次) <input id="lb-dur" type="number" style="width:120px"></label>
      </div>
      <p class="muted">问题（每行一条，留空用内置 5 题）</p>
      <textarea id="lb-questions">宁夏三日游怎么安排？
银川有哪些必去景点？
贺兰山岩画值得看吗？</textarea>
      <p><button id="run-lb">运行排行榜</button><span class="spinner" id="spin-lb">运行中…</span></p>
    </div>
  </section>

  <section id="panel-diagnose" class="panel">
    <div class="card">
      <h2>② 排错诊断 —— trace → 故障类别 / 根因 / 最小修复建议</h2>
      <p class="muted">留空则诊断当前工作台进程已积累的 trace（通常为空，会给出「未发现 ERROR span」的提示）；也可把 span JSON 数组粘贴到下面的输入框，例如 [{"name":"tool.call","status":{"code":"ERROR","message":"timeout"}}]。诊断按 6 域分类：TOOL / CTX / ORCH / IO / SAFE / PERF。</p>
      <p class="muted">span JSON（数组，或含 spans 数组的对象；可留空）</p>
      <textarea id="dg-spans" placeholder='[{"name":"tool.call","status":{"code":"ERROR","message":"timeout"}}]'></textarea>
      <p><button id="run-dg">诊断当前 trace</button><span class="spinner" id="spin-dg">运行中…</span></p>
    </div>
  </section>

  <section id="panel-algorithms" class="panel">
    <div class="card">
      <h2>② 算法库 —— 每个算法「解决什么问题 / 带来什么提升」</h2>
      <div id="algo-list" class="muted">加载中…</div>
    </div>
  </section>

  <section id="result"></section>
</main>

<script>
function q(id){ return document.getElementById(id); }
async function jget(url){ const r=await fetch(url); return r.json(); }
async function jpost(url,body){ const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}); return r.json(); }

function esc(s){ return String(s==null?'':s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])); }

function renderTable(arr){
  if(!arr || !arr.length) return '<p class="muted">无结果</p>';
  const cols = Object.keys(arr[0]);
  let h = '<table><thead><tr>'+cols.map(c=>'<th>'+esc(c)+'</th>').join('')+'</tr></thead><tbody>';
  h += arr.map(r=>'<tr>'+cols.map(c=>{
    let v = r[c];
    if(typeof v==='number') v = (Math.round(v*1000)/1000);
    return '<td>'+esc(v)+'</td>'; }).join('')+'</tr>').join('');
  return h+'</tbody></table>';
}
function renderDict(d){
  return '<dl>'+Object.entries(d).map(([k,v])=>{
    let s = (v && typeof v==='object')? JSON.stringify(v) : v;
    return '<div class="metric"><div class="k">'+esc(k)+'</div><div class="v">'+esc(s)+'</div></div>';
  }).join('')+'</dl>';
}
function renderMetrics(d){
  return '<div class="grid">'+Object.entries(d).map(([k,v])=>{
    let s = (typeof v==='number')? (Math.round(v*1000)/1000) : v;
    return '<div class="metric"><div class="k">'+esc(k)+'</div><div class="v">'+esc(s)+'</div></div>';
  }).join('')+'</div>';
}

function showResult(paradigm, data){
  const el = q('result');
  if(data.error || data.ok===false){
    el.innerHTML = '<div class="errbox">出错：'+esc(data.error||data)+'</div>';
    return;
  }
  let html = '';
  if(paradigm==='benchmark'){
    html += '<div class="card"><h2>结果 · 检索加速</h2>'+renderTable(data.report);
    if(data.meta) html += '<p class="muted">向量数 '+data.meta.n_vectors+' · 维度 '+data.meta.dim+'</p>';
    html += '</div>';
  } else if(paradigm==='chunking'){
    html += '<div class="card"><h2>结果 · 切片评测</h2>'+renderTable(data.report)+'</div>';
  } else if(paradigm==='compare'){
    const rows = data.report.rows.map(r=>{
      const isWin = data.report.winner && r.name===data.report.winner.name;
      return {后端:r.name, 版本:r.version, 通过率:(r.pass_rate*100).toFixed(1)+'%', 平均延迟:r.mean_ms, P95:r.p95_ms, 错误率:(r.error_rate*100).toFixed(1)+'%', token:r.total_tokens, QPS:r.actual_qps, _win:isWin};
    });
    html += '<div class="card"><h2>结果 · 框架对比（'+esc(data.report.mode)+'）</h2>';
    html += '<table><thead><tr>'+Object.keys(rows[0]).filter(c=>c!=='_win').map(c=>'<th>'+esc(c)+'</th>').join('')+'</tr></thead><tbody>';
    html += rows.map(r=>'<tr class="'+(r._win?'win':'')+'">'+Object.keys(r).filter(c=>c!=='_win').map(c=>'<td>'+esc(r[c])+'</td>').join('')+'</tr>').join('');
    html += '</tbody></table>';
    if(data.report.winner) html += '<p class="okbox">胜出：'+esc(data.report.winner.name)+'</p>';
    html += '</div>';
  } else if(paradigm==='press'){
    html += '<div class="card"><h2>结果 · 并发压测</h2>'+renderMetrics(data.report)+'</div>';
  } else if(paradigm==='kb'){
    html += '<div class="card"><h2>结果 · 知识库评测</h2>'+renderMetrics(data.report)+'</div>';
  } else if(paradigm==='intent'){
    const r = data.report;
    html += '<div class="card"><h2>结果 · 意图识别</h2>';
    html += '<p>输入：<b>'+esc(r.text)+'</b></p>';
    html += '<p>识别动作：<span class="tag">'+esc(r.action)+'</span></p>';
    html += '<p class="muted">目标：'+esc((r.targets||[]).join(', ')||'（无）')+' · 后端来源：<b>'+esc(r.source)+'</b></p>';
    html += '</div>';
  } else if(paradigm==='leaderboard'){
    const rows = (data.report.rows||[]).map(r=>({
      名次:r.rank, 名称:r.name, 得分:r.score,
      通过率:(r.pass_rate==null?'—':(r.pass_rate*100).toFixed(1)+'%'),
      平均延迟:r.mean_ms, P95:r.p95_ms, 错误率:(r.error_rate*100).toFixed(1)+'%',
      QPS:r.actual_qps, _win:!!data.report.winner && r.name===data.report.winner.name
    }));
    html += '<div class="card"><h2>结果 · 排行榜</h2>';
    if(rows.length){
      html += '<table><thead><tr>'+Object.keys(rows[0]).filter(c=>c!=='_win').map(c=>'<th>'+esc(c)+'</th>').join('')+'</tr></thead><tbody>';
      html += rows.map(r=>'<tr class="'+(r._win?'win':'')+'">'+Object.keys(r).filter(c=>c!=='_win').map(c=>'<td>'+esc(r[c])+'</td>').join('')+'</tr>').join('');
      html += '</tbody></table>';
      if(data.report.winner) html += '<p class="okbox">🏆 榜首：'+esc(data.report.winner.name)+'（得分 '+esc(data.report.winner.score)+'）</p>';
    } else { html += '<p class="muted">无成绩</p>'; }
    html += '<p class="muted">共 '+esc(data.report.questions.length)+' 题 · 目标 '+esc(data.report.qps)+' QPS · 得分 = 100×(0.5×通过率 + 0.3×延迟分 + 0.2)×(1−错误率)²</p>';
    html += '</div>';
  } else if(paradigm==='diagnose'){
    const r = data.report;
    html += '<div class="card"><h2>结果 · 排错诊断</h2>';
    html += '<div class="grid">'+[
      ['故障类别', r.category+'（'+(r.taxonomy||'—')+'）'],
      ['定位 span', r.span_id||'—'],
      ['置信度', r.confidence],
      ['影响 span 数', r.affected],
      ['诊断来源', r.source]
    ].map(([k,v])=>'<div class="metric"><div class="k">'+esc(k)+'</div><div class="v">'+esc(v)+'</div></div>').join('')+'</div>';
    html += '<p><b>根因：</b>'+esc(r.root_cause)+'</p>';
    html += '<p><b>修复建议：</b>'+esc(r.fix)+'</p>';
    html += '</div>';
  }
  if(data.markdown){ html += '<div class="card"><h2>报告（markdown）</h2><pre>'+esc(data.markdown)+'</pre></div>'; }
  el.innerHTML = html;
}

function spin(id, on){ q(id).style.display = on?'inline':'none'; }

async function run(paradigm, params, spinId){
  spin(spinId, true);
  try {
    const data = await jpost('/api/run', {paradigm:paradigm, params:params});
    showResult(paradigm, data);
  } catch(e){ q('result').innerHTML = '<div class="errbox">请求失败：'+esc(e)+'</div>'; }
  spin(spinId, false);
}

function lines(id){ return q(id).value.split('\n').map(s=>s.trim()).filter(Boolean); }
function queryPairs(id){ return lines(id).map(l=>{ const i=l.indexOf('|'); return i<0?[l,'']:[l.slice(0,i).trim(), l.slice(i+1).trim()]; }); }

q('run-press').onclick = ()=> run('press',{
  agent: q('press-agent').value,
  questions: lines('press-questions'),
  qps: +q('press-qps').value||10, concurrency: +q('press-conc').value||1,
  duration: q('press-dur').value? +q('press-dur').value : null,
  fault_rate: +q('press-fault').value||0 }, 'spin-press');

q('run-cmp').onclick = ()=> run('compare',{
  agents:[q('cmp-a').value, q('cmp-b').value],
  questions: lines('cmp-questions'),
  mode: q('cmp-mode').value, qps: +q('cmp-qps').value||10 }, 'spin-cmp');

q('run-chk').onclick = ()=> run('chunking',{
  docs: q('chk-docs').value,
  queries: queryPairs('chk-queries'),
  chunkers: q('chk-strategies').value.split(',').map(s=>s.trim()).filter(Boolean),
  k: +q('chk-k').value||3 }, 'spin-chk');

q('run-kb').onclick = ()=> run('kb',{
  docs: [q('kb-docs').value],
  ontology: q('kb-ontology').value.split(',').map(s=>s.trim()).filter(Boolean),
  domain: q('kb-domain').value||'文旅' }, 'spin-kb');

q('run-bm').onclick = ()=> run('benchmark',{
  docs: lines('bm-docs'),
  embed_dim: +q('bm-dim').value||128,
  reduce_dim: q('bm-reduce').value? +q('bm-reduce').value : null,
  reduce_method: q('bm-method').value,
  nprobe: +q('bm-nprobe').value||2, k: +q('bm-k').value||3 }, 'spin-bm');

q('run-it').onclick = ()=> run('intent',{
  text: q('it-text').value.trim(),
  local_model: q('it-model').value.trim(),
  local_adapter: q('it-adapter').value.trim() }, 'spin-it');

function runLeaderboard(){
  const specs = q('lb-agents').value.split(',').map(s=>s.trim()).filter(Boolean)
    .map(s=>/^https?:\/\//i.test(s) ? s : {type:'mock', name:s});
  run('leaderboard', {
    questions: lines('lb-questions'),
    agents: specs,
    qps: +q('lb-qps').value||20,
    duration: q('lb-dur').value? +q('lb-dur').value : null }, 'spin-lb');
}
q('run-lb').onclick = runLeaderboard;

function runDiagnose(){
  run('diagnose', { spans_json: q('dg-spans').value }, 'spin-dg');
}
q('run-dg').onclick = runDiagnose;

q('save-config').onclick = async ()=>{
  const body = { provider:q('provider').value, base_url:q('base_url').value,
                 model:q('model').value, api_key:q('api_key').value };
  const d = await jpost('/api/config', body);
  if(d.saved){ q('config-status').textContent = '已保存 '+d.model+'（key: '+d.api_key_masked+'）'; }
  else { q('config-status').textContent = '保存失败'; }
};

q('tabs').addEventListener('click', e=>{
  const btn = e.target.closest('button'); if(!btn) return;
  document.querySelectorAll('nav button').forEach(b=>b.classList.remove('active'));
  document.querySelectorAll('.panel').forEach(p=>p.classList.remove('active'));
  btn.classList.add('active');
  q('panel-'+btn.dataset.tab).classList.add('active');
  if(btn.dataset.tab==='algorithms') loadAlgos();
});

async function loadAlgos(){
  const d = await jget('/api/algorithms');
  if(!d.algorithms) return;
  q('algo-list').innerHTML = d.algorithms.map(a=>
    '<div class="algo"><h3>'+esc(a.title)+' <span class="tag">'+esc(a.category)+'</span></h3>'+
    '<p><b>解决什么问题：</b>'+esc(a.problem)+'</p>'+
    '<p class="benefit"><b>能带来什么提升：</b>'+esc(a.benefit)+'</p>'+
    '<p class="muted"><b>一句话原理：</b>'+esc(a.how)+'</p>'+
    '<p class="muted">复杂度 '+esc(a.complexity)+' · 标签 '+esc(a.tags)+'</p></div>'
  ).join('');
}

async function boot(){
  try {
    const h = await jget('/api/health');
    q('ver').textContent = 'v'+h.version;
    q('health-dot').className = 'dot ok'; q('health-txt').textContent = '运行中';
    const c = await jget('/api/config');
    q('base_url').value = c.base_url||''; q('model').value = c.model||'';
    if(c.has_key) q('config-status').textContent = '已配置（key: '+c.api_key_masked+'）';
  } catch(e){
    q('health-dot').className = 'dot err'; q('health-txt').textContent = '未连接';
  }
}
boot();
</script>
</body>
</html>
"""
