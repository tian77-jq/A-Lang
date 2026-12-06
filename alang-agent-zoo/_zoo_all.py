import json, pathlib
d = pathlib.Path(r"D:\A-Lang\alang-agent-zoo\reports\zoo")
names = ["qa_grounded","qa_content","qa_citation","tool_flow","tool_args","abstain","structure","perf"]
data = {}
for n in names:
    j = json.loads((d/f"{n}.json").read_text(encoding="utf-8"))
    data[n] = {r["name"]: r for r in j["rows"]}
allagents = sorted({k for v in data.values() for k in v})
print("agents", len(allagents))
for n in names:
    rows = sorted(data[n].values(), key=lambda r: r["rank"])
    j = json.loads((d/f"{n}.json").read_text(encoding="utf-8"))
    print(f"\n### {n}  questions={j['questions']} tier={j['rows'][0]['assertion_tier']} cap={j['rows'][0]['score_cap']} claimed={j['rows'][0]['quality_claimed']} 参与={len(rows)}")
    print("  " + " | ".join(f"{r['rank']}.{r['name']} {r['score']:.2f}({r['pass_rate']*100:.0f}%)" for r in rows))
