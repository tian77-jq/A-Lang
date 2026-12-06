import json, pathlib
d = pathlib.Path(r"D:\A-Lang\alang-agent-zoo\reports\zoo")
rows = []
for f in sorted(d.glob("*.json")):
    j = json.loads(f.read_text(encoding="utf-8"))
    su = j.get("suite") or {}
    ags = j.get("leaderboard") or j.get("rows") or []
    print("==", f.name, "keys:", list(j.keys()))
    print("   suite id:", su.get("id"), "pass_cap:", su.get("pass_cap"), "quality_claimed:", j.get("quality_claimed"))
    print("   n agents:", len(ags), "top:", [(a.get("agent"), a.get("score"), a.get("pass_rate")) for a in ags[:3]])
    print("   bottom:", [(a.get("agent"), a.get("score"), a.get("pass_rate")) for a in ags[-3:]])
