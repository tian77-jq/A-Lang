import json, pathlib
d = pathlib.Path(r"D:\A-Lang\alang-agent-zoo\reports\zoo")
j = json.loads((d/"qa_citation.json").read_text(encoding="utf-8"))
r = j["rows"][0]
print(json.dumps(r, ensure_ascii=False, indent=1)[:900])
print("scoring:", json.dumps(j["scoring"], ensure_ascii=False)[:300])
