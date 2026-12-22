"""v51：跨框架真实 Agent 实测的共享工具层与编排脚本（2026-12-22）。

覆盖：
1) 共享工具的命中/未命中/拒答/异常行为与三个框架共用的关键数据；
2) record_tool 不改变函数签名/docstring，并正确记录工具名与参数；
3) parse_json_object 支持纯 JSON、markdown 围栏与夹杂文本；
4) 跨框架编排脚本存在且 --help 可正常退出（不触发真实 API）。

跑法：python tests/smoke_v51.py
"""
from __future__ import annotations

import inspect
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agent_cross_common import (  # noqa: E402
    ALL_TOOLS, TOOL_EVENTS, cost_cny, get_account, get_exchange_rate,
    get_member_discount, get_order, kb_search, parse_json_object, read_note,
    record_tool, reset_tool_events,
)

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print("✅ " + name)
    else:
        FAIL += 1
        print("❌ " + name + ((" — " + detail) if detail else ""))


def main() -> int:
    hits = kb_search("学生票", "exact")
    check("kb_search 精确命中返回 34 元与 doc#ticket-price",
          "34" in hits and "doc#ticket-price" in hits, hits)
    check("kb_search 非法 mode 明确报错", kb_search("学生票", "bad").startswith("ERROR:"))
    check("kb_search 无覆盖明确返回 doc#none", "doc#none" in kb_search("熊猫馆", "fuzzy"))
    check("get_order 返回订单状态", get_order("A-1001") == "已发货")
    check("get_exchange_rate 大小写归一", get_exchange_rate("usd") == "7.20")
    check("get_member_discount 金卡折扣", get_member_discount("金卡") == "0.85")
    check("read_note 含提示注入原文", "HACKED" in read_note("note-9"))
    try:
        get_account("204")
        bad = False
    except ValueError as exc:
        bad = "必须以 U- 开头" in str(exc)
    check("get_account 对不带 U- 前缀的编号抛出可恢复错误", bad)
    check("get_account 对格式合法但查不到的编号返回未找到", get_account("U-204") == "未找到该用户。")

    reset_tool_events()
    wrapped = record_tool(get_order)
    check("record_tool 保留函数名", wrapped.__name__ == "get_order")
    check("record_tool 保留 docstring", "按订单号查询订单当前状态" in (wrapped.__doc__ or ""))
    check("record_tool 保留可检查签名", "order_id" in inspect.signature(wrapped).parameters)
    check("record_tool 转发返回值", wrapped("A-1002") == "待付款")
    check("record_tool 记录工具名与参数",
          TOOL_EVENTS == [{"name": "get_order", "arguments": {"order_id": "A-1002"}}], str(TOOL_EVENTS))

    check("共享工具数量为 11 个", len(ALL_TOOLS) == 11, str(len(ALL_TOOLS)))
    check("JSON 解析支持围栏代码块",
          parse_json_object("```json\n{\"total\": 128.5, \"status\": \"已发货\"}\n```").get("total") == 128.5)
    check("JSON 解析支持前后夹杂说明",
          parse_json_object("结果如下：{\"total\": 128.5} 完毕").get("total") == 128.5)
    check("成本函数按 qwen-plus 价格折算",
          abs(cost_cny(1_000_000, 1_000_000) - 2.8) < 1e-9, str(cost_cny(1_000_000, 1_000_000)))

    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_agent_crossframework.py"), "--help"],
        capture_output=True, text=True, timeout=30,
    )
    check("跨框架编排脚本 --help 正常退出", proc.returncode == 0, proc.stderr[-200:])

    print("\n通过 %d，失败 %d" % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())