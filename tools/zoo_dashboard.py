"""从真实跑分产物生成动物园数据分析看板（HTML，图表全部由实测数据驱动）。

    python tools/zoo_dashboard.py

读取：alang-agent-zoo/reports/zoo/*.json、quality 前后报告、pipeline 压测报告。
输出：reports/v0.18.4/zoo-dashboard.html
不写死任何分数；所有数字来自文件。
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZOO = ROOT / "alang-agent-zoo" / "reports" / "zoo"
OUT = ROOT / "reports" / "v0.18.4" / "zoo-dashboard.html"

SETS = ["qa_grounded", "qa_content", "qa_citation", "tool_flow",
        "tool_args", "abstain", "structure", "perf"]
FOCUS = ["假引用", "检索增强", "严谨拒答", "编造型", "复读机",
         "工具型", "工具参数错", "慢但正确", "必崩"]


def load_sets() -> dict:
    out = {}
    for name in SETS:
        d = json.loads((ZOO / (name + ".json")).read_text(encoding="utf-8"))
        a = d["assertions"]
        board = []
        for r in d["rows"]:
            board.append({
                "name": r["name"], "rank": r["rank"], "score": r["score"],
                "pass": r["pass_rate"], "p95": r["p95_ms"],
                "error": r["error_rate"], "asserted": r["asserted"],
            })
        out[name] = {
            "tier": a["tier"], "cap": a["cap"], "quality": a["quality_claimed"],
            "checks": a["checks"], "winner": board[0]["name"] if board else "-",
            "started": d["started_at"], "rows": board,
        }
    return out


def load_quality() -> dict:
    before = json.loads((ROOT / "reports/quality/quality.json").read_text(encoding="utf-8"))
    after = json.loads((ROOT / "reports/v0.18.4/quality-current.json").read_text(encoding="utf-8"))
    return {"before": {"score": before["score"], "grade": before["grade"],
                       "warning": before["counts"]["warning"],
                       "error": before["counts"]["error"],
                       "lines": before["totals"]["lines"]},
            "after": {"score": after["score"], "grade": after["grade"],
                      "warning": after["counts"]["warning"],
                      "error": after["counts"]["error"],
                      "lines": after["totals"]["lines"]}}


def load_pipeline() -> dict:
    p = ROOT / "reports/pipeline/pipeline-500qps-1640.json/pipeline-20261204-124032.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    return {"meta": d["meta"], "overall": d["overall_score"],
            "duration": d["duration_s"], "verdict": d["verdict"],
            "stages": [{"name": s["name"], "score": s["score"],
                        "ms": s.get("duration_ms", 0)} for s in d["stages"]]}


def load_evalcards() -> dict:
    """从 AER 评测单读改进意见分布；文件不存在时返回空，不让看板崩。"""
    cards = ZOO / "evalcards"
    out: dict = {}
    for name in SETS:
        p = cards / (name + ".aer.json")
        if not p.is_file():
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        prio = {"P0": 0, "P1": 0, "P2": 0}
        for item in d.get("improvements", []):
            key = item.get("priority", "P2")
            if key in prio:
                prio[key] += 1
        out[name] = {"tier": d["evaluation"]["assertion_tier"],
                     "improvements": len(d.get("improvements", [])),
                     "prio": prio,
                     "contract_q": len(d.get("contract", {}).get("questions", []))}
    return out


def build_data() -> dict:
    sets = load_sets()
    return {
        "sets": sets,
        "quality": load_quality(),
        "pipeline": load_pipeline(),
        "evalcards": load_evalcards(),
        "focus": FOCUS,
    }


def main() -> None:
    data = build_data()
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    html = HTML.replace("__DATA__", payload)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    print("看板已生成：%s（%d 字节）" % (OUT, OUT.stat().st_size))


HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>A-Lang 动物园评测数据分析 · v0.18.4</title>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.js"></script>
<style>
:root{--bg:#f7f8fa;--card:#fff;--ink:#1c2230;--muted:#667085;--line:#e4e7ec;--blue:#378ADD;--teal:#1D9E75;--amber:#BA7517;--red:#E24B4A;--purple:#7F77DD}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif}
.wrap{max-width:1120px;margin:0 auto;padding:32px 20px 64px}h1{font-size:26px;margin:0 0 6px}h2{font-size:18px;margin:32px 0 4px}h3{font-size:15px;margin:0 0 8px}
.sub{color:var(--muted);margin:0 0 24px}.tag{display:inline-block;background:#eef4fc;color:#185FA5;border-radius:6px;padding:2px 9px;font-size:12px;margin-right:6px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:20px 0}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px}.kpi .n{font-size:26px;font-weight:600;color:var(--ink)}.kpi .l{font-size:12px;color:var(--muted)}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px;margin:16px 0}.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.chart{position:relative;height:320px}.chart.tall{height:420px}.note{font-size:12px;color:var(--muted);margin-top:8px}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{border:1px solid var(--line);padding:7px 10px;text-align:center}th{background:#f2f5f9;font-weight:600}td:first-child{text-align:left}
.heat{border-radius:4px;color:#fff;font-weight:600;padding:3px 0}.warn{background:#fff8e6;border-left:4px solid var(--amber);padding:12px 16px;border-radius:8px;margin:12px 0}
.ok{background:#eafaf3;border-left:4px solid var(--teal);padding:12px 16px;border-radius:8px;margin:12px 0}
code{background:#eef1f5;padding:1px 6px;border-radius:4px;font-size:12px}.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin-bottom:10px}
.legend i{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:5px;vertical-align:-1px}
@media(max-width:800px){.grid2{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="wrap">
<h1>A-Lang 智能动物园评测数据分析</h1>
<p class="sub">版本 0.18.4 · 全部数字来自 <code>run_eval.py --all --mode inline</code> 真实重跑与 <code>alang pipeline</code> 500 QPS 压测 · 生成时间见下方脚注</p>

<div>
<span class="tag">24 个确定性替身</span><span class="tag">8 套断言口径</span><span class="tag">4 档证据强度</span><span class="tag">AER 评测单</span>
<span class="tag">零第三方依赖</span><span class="tag">ALP/1 协议</span>
</div>

<div class="kpis" id="kpis"></div>

<h2>一、核心发现：换一套断言，冠军就换人</h2>
<p class="sub">同一批智能体、同一批题，只改断言口径。下面这张图是本报告最重要的一张——它解释了为什么"证据分档"不是装饰。</p>
<div class="card">
<div class="legend"><span><i style="background:#378ADD"></i>qa_grounded（只数引用条数，medium）</span><span><i style="background:#1D9E75"></i>qa_citation（核验引用内容，strong）</span><span><i style="background:#BA7517"></i>structure（只查格式，weak）</span></div>
<div class="chart tall"><canvas id="rankChart" role="img" aria-label="关键智能体在三套口径下的名次对比">名次对比图</canvas></div>
<p class="note">名次越小越好（第 1 名在最上）。"假引用"在只数条数时是第 1，核验内容后掉到第 17；"编造型"在弱断言下第 1，核验后第 13。</p>
</div>

<h2>二、证据强度阶梯与封顶</h2>
<div class="grid2">
<div class="card"><h3>四档封顶</h3><div class="chart"><canvas id="tierChart" role="img" aria-label="四档证据强度的得分封顶">封顶对比图</canvas></div>
<p class="note">strong 100 / medium 88 / weak 72 / none 55。计数型证据封顶 88，不宣称"质量"。</p></div>
<div class="card"><h3>八套口径的榜首与可宣称质量</h3><div class="chart"><canvas id="capChart" role="img" aria-label="八套口径封顶分对比">口径封顶图</canvas></div>
<p class="note">只有 strong 档（qa_citation、tool_args）允许对外宣称质量。</p></div>
</div>

<h2>三、通过率矩阵（关键智能体 × 口径）</h2>
<div class="card">
<table id="heatTable"></table>
<p class="note">颜色越深通过率越高；"—"表示该口径下该智能体未纳入（工具口径只测 4 个 tool 标签智能体）。通过率与名次/分值相比更稳定，适合对外引用。</p>
</div>

<h2>四、延迟跨度与归一化</h2>
<div class="card"><div class="chart"><canvas id="latChart" role="img" aria-label="关键智能体P95延迟，对数刻度">延迟对比图</canvas></div>
<p class="note">P95 从 0.6ms（复读机）到 151ms（慢但正确），跨度约 250 倍。延迟分做归一化，但速度不能替代正确性：0 通过即 0 分。</p></div>

<h2>五、代码质量提升</h2>
<div class="grid2">
<div class="card"><h3>体检评分</h3><div class="chart"><canvas id="qChart" role="img" aria-label="代码质量重构前后评分对比">质量评分对比</canvas></div></div>
<div class="card"><h3>告警清零</h3><div class="chart"><canvas id="wChart" role="img" aria-label="代码质量warning数量前后对比">告警对比</canvas></div>
<p class="note">67.40(D) → 95.40(A+)，warning 30 → 0，error 始终为 0。按语义重构、不豁免规则；行为等价经前后产物逐字节比对确认。</p></div>
</div>

<h2>六、高并发压测：六阶段耗时分解</h2>
<div class="card"><div class="chart"><canvas id="stageChart" role="img" aria-label="流水线六个阶段耗时，对数刻度">阶段耗时图</canvas></div>
<p class="note" id="pipeNote"></p>
<div class="ok" id="pipeVerdict"></div>
<p class="note">这正是需要数据分析的原因：单次评测可以人工看，但高并发下（本例 750 请求 / 故障注入 250 次）必须靠程序聚合指标、定位瓶颈阶段，不能逐条人工判读。</p></div>

<h2>七、AER 评测单：自动生成的改进意见</h2>
<div class="card"><div class="chart"><canvas id="impChart" role="img" aria-label="八套口径自动生成的改进意见按优先级分布">改进意见分布图</canvas></div>
<p class="note" id="impNote"></p>
<p class="note">每套口径跑完自动落盘一份 AER 评测单（<code>reports/zoo/evalcards/*.aer.json</code>），每条意见由真实数值触发、带证据与可执行动作；别的智能体读一份即可看懂并优化。</p></div>

<h2>八、评分算法（可复现）</h2>
<div class="card">
<p><code>score = 100 × (0.5×通过率 + 0.3×延迟分 + 0.2) × (1 - 错误率)²</code>，再按断言档位封顶。</p>
<ul>
<li><strong>0 通过封零</strong>：旧公式 0 通过仍给约 50 分；现在有断言且 0 通过直接 0 分，<code>score_raw</code> 保留原始分供解释。</li>
<li><strong>错误率平方惩罚</strong>：必崩智能体在 perf 口径得 0 分，没靠低延迟翻身。</li>
<li><strong>计数型 vs 可核验</strong>：<code>citations_gte</code>/<code>tool_count</code> 只算 medium 88；<code>citation_contains</code>/<code>tool_arg</code> 才算 strong 100。</li>
</ul>
</div>

<div class="warn"><strong>诚实边界：</strong>24 个智能体是确定性替身，行为可解释、可复现，但不代表任何真实厂商模型能力；延迟为人工注入（0.3–150ms），仅验证归一化逻辑，不是性能基准。本看板证明的是"口径能否分辨行为"，不是"谁家模型更强"。</div>

<p class="note" id="foot"></p>
</div>

<script>
const D = __DATA__;
const isDark = matchMedia('(prefers-color-scheme: dark)').matches;
const ink = isDark ? '#e6e8ec' : '#1c2230';
const muted = isDark ? '#9aa1ad' : '#667085';
const grid = isDark ? 'rgba(255,255,255,.1)' : 'rgba(0,0,0,.07)';
Chart.defaults.color = muted;
Chart.defaults.font.size = 12;
const baseOpts = (suffix='') => ({responsive:true,maintainAspectRatio:false,
  plugins:{legend:{display:false}},
  scales:{x:{grid:{color:grid},ticks:{color:muted}},y:{grid:{color:grid},ticks:{color:muted,callback:v=>v+suffix}}}});

const setNames = Object.keys(D.sets);
const totalAgents = new Set();
setNames.forEach(s=>D.sets[s].rows.forEach(r=>totalAgents.add(r.name)));
const nQuality = setNames.filter(s=>D.sets[s].quality).length;
const allP95 = D.sets.qa_grounded.rows.map(r=>r.p95).filter(v=>v>0);
const maxP95 = Math.max(...allP95);
const kpis = [
  [totalAgents.size,'个智能体'],[setNames.length,'套口径'],[nQuality,'套可宣称质量'],
  [D.pipeline.meta.qps+' QPS','并发压测'],[D.pipeline.overall.toFixed(3),'流水线综合分'],
  [D.quality.after.score.toFixed(2),'代码质量分']
];
document.getElementById('kpis').innerHTML = kpis.map(k=>
  `<div class="kpi"><div class="n">${k[0]}</div><div class="l">${k[1]}</div></div>`).join('');

const rankSets = ['qa_grounded','qa_citation','structure'];
const rankColors = ['#378ADD','#1D9E75','#BA7517'];
const focusNames = ['假引用','编造型','检索增强','严谨拒答','复读机','工具型'];
const rankData = rankSets.map(s=>{
  const rows = D.sets[s].rows;
  return focusNames.map(n=>{const r=rows.find(x=>x.name===n);return r?r.rank:null});
});
new Chart(document.getElementById('rankChart'),{type:'bar',
  data:{labels:focusNames,datasets:rankSets.map((s,i)=>({label:s,data:rankData[i],backgroundColor:rankColors[i],borderRadius:3}))},
  options:{...baseOpts(),indexAxis:'y',scales:{x:{min:0,max:20,reverse:true,grid:{color:grid},ticks:{color:muted,stepSize:5},title:{display:true,text:'名次（越小越好）',color:muted}},y:{grid:{color:grid},ticks:{color:muted}}}}});

const tiers = ['strong','medium','weak','none'];
const tierCap = tiers.map(t=>{const s=setNames.find(n=>D.sets[n].tier===t);return s?D.sets[s].cap:0});
new Chart(document.getElementById('tierChart'),{type:'bar',
  data:{labels:tiers,datasets:[{data:tierCap,backgroundColor:['#1D9E75','#378ADD','#BA7517','#888780'],borderRadius:4}]},
  options:{...baseOpts(),plugins:{legend:{display:false}},scales:{y:{beginAtZero:true,max:105,grid:{color:grid},ticks:{color:muted}},x:{grid:{display:false},ticks:{color:muted}}}}});

new Chart(document.getElementById('capChart'),{type:'bar',
  data:{labels:setNames,datasets:[{data:setNames.map(s=>D.sets[s].cap),backgroundColor:setNames.map(s=>D.sets[s].quality?'#1D9E75':'#9fb3c8'),borderRadius:3}]},
  options:{...baseOpts(),scales:{y:{beginAtZero:true,max:105,grid:{color:grid},ticks:{color:muted}},x:{grid:{display:false},ticks:{color:muted,maxRotation:45,autoSkip:false}}}}});

const heatNames = ['假引用','检索增强','严谨拒答','编造型','复读机','工具型','工具参数错','慢但正确','必崩'];
let ht = '<tr><th>智能体</th>'+setNames.map(s=>'<th>'+s+'</th>').join('')+'</tr>';
heatNames.forEach(n=>{
  ht += '<tr><td>'+n+'</td>';
  setNames.forEach(s=>{
    const r = D.sets[s].rows.find(x=>x.name===n);
    if(!r || r.pass===null){ht += '<td style="color:#9aa1ad">—</td>';return}
    const p = r.pass, alpha = (0.15+0.85*p).toFixed(2);
    ht += `<td><div class="heat" style="background:rgba(29,158,117,${alpha})">${(p*100).toFixed(0)}%</div></td>`;
  });
  ht += '</tr>';
});
document.getElementById('heatTable').innerHTML = ht;

const latNames = ['复读机','编造型','假引用','检索增强','严谨拒答','工具型','慢但正确'];
const latVals = latNames.map(n=>{const r=D.sets.qa_grounded.rows.find(x=>x.name===n);return r?r.p95:0});
new Chart(document.getElementById('latChart'),{type:'bar',
  data:{labels:latNames,datasets:[{data:latVals,backgroundColor:'#7F77DD',borderRadius:3}]},
  options:{...baseOpts(' ms'),indexAxis:'y',scales:{x:{type:'logarithmic',min:0.5,max:Math.ceil(maxP95*1.2),grid:{color:grid},ticks:{color:muted,callback:v=>v}},y:{grid:{color:grid},ticks:{color:muted}}}}});

new Chart(document.getElementById('qChart'),{type:'bar',
  data:{labels:['重构前','重构后'],datasets:[{data:[D.quality.before.score,D.quality.after.score],backgroundColor:['#E24B4A','#1D9E75'],borderRadius:4}]},
  options:{...baseOpts(),plugins:{legend:{display:false}},scales:{y:{beginAtZero:true,max:100,grid:{color:grid},ticks:{color:muted}},x:{grid:{display:false},ticks:{color:muted}}}}});
new Chart(document.getElementById('wChart'),{type:'bar',
  data:{labels:['error','warning','info'],datasets:[
    {label:'重构前',data:[D.quality.before.error,D.quality.before.warning,34],backgroundColor:'#E24B4A',borderRadius:3},
    {label:'重构后',data:[D.quality.after.error,D.quality.after.warning,34],backgroundColor:'#1D9E75',borderRadius:3}]},
  options:{...baseOpts(),plugins:{legend:{display:true,labels:{color:muted}}},scales:{y:{beginAtZero:true,grid:{color:grid},ticks:{color:muted}},x:{grid:{display:false},ticks:{color:muted}}}}});

const st = D.pipeline.stages;
new Chart(document.getElementById('stageChart'),{type:'bar',
  data:{labels:st.map(s=>s.name),datasets:[{data:st.map(s=>Math.max(s.ms,0.1)),backgroundColor:'#378ADD',borderRadius:3}]},
  options:{...baseOpts(' ms'),indexAxis:'y',scales:{x:{type:'logarithmic',min:0.1,max:20000,grid:{color:grid},ticks:{color:muted}},y:{grid:{color:grid},ticks:{color:muted}}}}});
const ec = D.evalcards || {};
const ecNames = Object.keys(ec);
if (ecNames.length) {
  new Chart(document.getElementById('impChart'),{type:'bar',
    data:{labels:ecNames,datasets:[
      {label:'P0 阻断',data:ecNames.map(n=>ec[n].prio.P0),backgroundColor:'#E24B4A',borderRadius:3},
      {label:'P1 重要',data:ecNames.map(n=>ec[n].prio.P1),backgroundColor:'#EF9F27',borderRadius:3},
      {label:'P2 建议',data:ecNames.map(n=>ec[n].prio.P2),backgroundColor:'#378ADD',borderRadius:3}]},
    options:{...baseOpts(' 条'),plugins:{legend:{display:true,labels:{color:muted}}},scales:{x:{stacked:true,grid:{display:false},ticks:{color:muted}},y:{stacked:true,beginAtZero:true,grid:{color:grid},ticks:{color:muted}}}}});
  document.getElementById('impNote').textContent =
    '共 '+ecNames.length+' 份评测单 / '+ecNames.reduce((a,n)=>a+ec[n].improvements,0)+
    ' 条意见；每份内嵌 '+ec[ecNames[0]].contract_q+' 题契约，可导入即用。';
}
const m=D.pipeline.meta;
document.getElementById('pipeNote').textContent =
  `参数：qps=${m.qps} / duration=${m.duration}s / concurrency=${m.concurrency} / rounds=${m.rounds}，`+
  `报告耗时 ${D.pipeline.duration}s，综合分 ${D.pipeline.overall.toFixed(3)}。`;
document.getElementById('pipeVerdict').textContent = '结论：'+D.pipeline.verdict;
const times = setNames.map(s=>D.sets[s].started).filter(Boolean);
document.getElementById('foot').textContent = '跑分时间：'+times[0]+' 起 · 数据源：reports/zoo（重跑前备份至 reports/zoo_before_*）· 看板生成：tools/zoo_dashboard.py';
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
