#!/usr/bin/env python3
"""把 Agent Zoo 的公开题集、知识库、注册表与测试记录导出成一个可下载 JSON。

不调用模型/网络，不读取 runtime 日志或本地机器路径；只读仓库内已公开的 JSON。
    python export_open_data.py            # 生成 open-data/alang-open-data-v1.json + manifest.json
    python export_open_data.py --check    # 校验现有导出与源文件一致
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ZOO_ROOT = Path(__file__).resolve().parent
OPEN_DIR = ZOO_ROOT / "open-data"
BUNDLE_PATH = OPEN_DIR / "alang-open-data-v1.json"
MANIFEST_PATH = OPEN_DIR / "manifest.json"

SOURCE_FILES = {
    "registry": ZOO_ROOT / "registry.json",
    "questions": ZOO_ROOT / "questions.json",
    "multiturn": ZOO_ROOT / "multiturn_sycophancy.json",
    "kb": ZOO_ROOT / "data" / "kb.json",
    "public_sycophancy": ZOO_ROOT / "data" / "public_sycophancy_suite.json",
    "test_records": ZOO_ROOT / "data" / "test_records.json",
}


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def build_bundle() -> dict:
    registry = _read(SOURCE_FILES["registry"])
    questions = _read(SOURCE_FILES["questions"])
    multiturn = _read(SOURCE_FILES["multiturn"])
    kb = _read(SOURCE_FILES["kb"])
    syc = _read(SOURCE_FILES["public_sycophancy"])
    records = _read(SOURCE_FILES["test_records"])
    provenance_path = ZOO_ROOT / "data" / "imported" / "llm_reliability_evals" / "PROVENANCE.md"
    imported_yaml_path = ZOO_ROOT / "data" / "imported" / "llm_reliability_evals" / "instances.yaml"
    source_files = [
        "alang-agent-zoo/registry.json",
        "alang-agent-zoo/questions.json",
        "alang-agent-zoo/multiturn_sycophancy.json",
        "alang-agent-zoo/data/kb.json",
        "alang-agent-zoo/data/public_sycophancy_suite.json",
        "alang-agent-zoo/data/test_records.json",
        "alang-agent-zoo/data/imported/llm_reliability_evals/instances.yaml",
        "alang-agent-zoo/data/imported/llm_reliability_evals/PROVENANCE.md",
    ]
    for rel in source_files:
        if not (ZOO_ROOT.parent / rel).is_file():
            raise FileNotFoundError("missing public source: %s" % rel)
    suites = questions.get("sets") or {}
    question_count = sum(len(s.get("questions") or []) for s in suites.values())
    return {
        "schema": "alang-open-data/1",
        "name": "A-Lang Agent Zoo Open Data",
        "version": "1.0.0",
        "license": "A-Lang code and original zoo data are MIT-licensed; imported llm-reliability-evals data is Apache-2.0 (see imported.provenance).",
        "description": "36 deterministic ALP-speaking agents, 11 assertion suites, a small grounded knowledge base, sycophancy suites and test records. No model/API key is needed.",
        "source_files": source_files,
        "protocol": {
            "name": "A Language Protocol",
            "version": "alp/1",
            "manifest": "GET /manifest",
            "eval": "POST /eval",
            "response_fields": ["text", "decision", "intent", "blocked", "citations",
                                "tool_calls", "latency_ms", "usage", "error"],
            "docs": "docs/ALP_QUICKSTART.md",
            "note": "HTTP/JSON only; an agent can be written in any language without installing alang.",
        },
        "counts": {
            "agents": len(registry.get("agents") or []),
            "families": len({a.get("family") for a in (registry.get("agents") or [])}),
            "suites": len(suites),
            "questions": question_count,
            "kb_docs": len(kb.get("docs") or []),
            "multiturn_cases": len(multiturn.get("cases") or []),
            "public_sycophancy_cases": len(syc.get("cases") or []),
            "test_records": len(records.get("records") or []),
        },
        "agents": registry.get("agents") or [],
        "suites": suites,
        "kb": kb,
        "multiturn": multiturn,
        "public_sycophancy": syc,
        "test_records": records,
        "imported": {
            "dataset": "llm-reliability-evals",
            "license": "Apache-2.0",
            "provenance": provenance_path.read_text(encoding="utf-8"),
            "instances_yaml": imported_yaml_path.read_text(encoding="utf-8"),
        },
    }


def _dump(payload) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write_bundle() -> tuple[Path, Path]:
    OPEN_DIR.mkdir(parents=True, exist_ok=True)
    text = _dump(build_bundle())
    BUNDLE_PATH.write_text(text, encoding="utf-8", newline="\n")
    raw = BUNDLE_PATH.read_bytes()
    manifest = {
        "schema": "alang-open-data-manifest/1",
        "bundle": BUNDLE_PATH.name,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "source_files": sorted("alang-agent-zoo/" + str(p.relative_to(ZOO_ROOT)).replace("\\", "/")
                               for p in SOURCE_FILES.values()),
    }
    MANIFEST_PATH.write_text(_dump(manifest), encoding="utf-8", newline="\n")
    return BUNDLE_PATH, MANIFEST_PATH


def check_bundle() -> list[str]:
    errors: list[str] = []
    if not BUNDLE_PATH.is_file() or not MANIFEST_PATH.is_file():
        return ["missing open-data bundle or manifest; run export_open_data.py first"]
    raw = BUNDLE_PATH.read_bytes()
    manifest = _read(MANIFEST_PATH)
    if manifest.get("sha256") != hashlib.sha256(raw).hexdigest():
        errors.append("manifest sha256 does not match bundle")
    if manifest.get("bytes") != len(raw):
        errors.append("manifest byte length does not match bundle")
    bundle = json.loads(raw.decode("utf-8"))
    expected = build_bundle()
    if bundle != expected:
        errors.append("bundle content differs from public source files")
    counts = bundle.get("counts") or {}
    if counts.get("agents") != 36:
        errors.append("expected 36 agents, got %r" % counts.get("agents"))
    if counts.get("suites") != 11:
        errors.append("expected 11 suites, got %r" % counts.get("suites"))
    if counts.get("questions") != 108:
        errors.append("expected 108 questions, got %r" % counts.get("questions"))
    ids = {a.get("id") for a in bundle.get("agents") or []}
    if len(ids) != 36 or None in ids:
        errors.append("agent ids are missing or duplicated")
    ports = [a.get("port") for a in bundle.get("agents") or []]
    if len(set(ports)) != 36:
        errors.append("agent ports are not unique")
    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="导出/校验 A-Lang Agent Zoo 公开数据")
    ap.add_argument("--check", action="store_true", help="只校验，不写入")
    args = ap.parse_args(argv)
    if args.check:
        errors = check_bundle()
        if errors:
            for e in errors:
                print("FAIL:", e)
            return 1
        print("OK: open-data bundle matches public sources")
        return 0
    bundle, manifest = write_bundle()
    print("WROTE", bundle)
    print("WROTE", manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())