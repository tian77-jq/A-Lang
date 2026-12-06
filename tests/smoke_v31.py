"""v0.19.2 回归：工程质量缺陷（内存 / 切片 / 错误分类 / 打包）。

复现来源：外部验收报告（90+ 项边界、模糊、并发、内存、安全、打包检查）。
本文件只固化经核实成立的缺陷，并显式标注报告里两条需要更正的说法。

A. trace 无上限 → 压测工具自己 OOM（实测 738 B/请求，4 万请求 29 MB）
B. recursive 切片丢分隔符；且 6 个策略的 start/end 都是「累计长度伪装」，
   不是原文真实偏移（_wrap 里还留着 `text.find(p, pos) if False else pos` 死代码）
C. ALP 收到空 body / 缺 question 仍回 200 + ANSWER（空请求被算成功）
D. 死端点 5/5 FAIL，退出码 0，与「模型答错」无法区分
E. mock_agent(lambda q: ...) 的 TypeError 被吞成 decision=ERROR → 显示 0% 通过率
F. press(qps=None) → TypeError；checkpoint 多实例共用同一文件撞同名 tmp
G. license="MIT"(PEP 639) 但 setuptools>=68 → sdist 构建失败

跑法：python tests/smoke_v31.py（纯标准库，不联网）
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import alang  # noqa: E402
from alang.agent import mock_agent  # noqa: E402
from alang.checkpoint import Checkpoint  # noqa: E402
from alang.protocol import alp_serve  # noqa: E402
from alang.rag import chunk, coverage  # noqa: E402
from alang.trace import TraceRecorder  # noqa: E402

OK = 0
ROOT = Path(__file__).resolve().parents[1]

BASE = ("宁夏西夏王陵是西夏王朝的皇家陵园，位于银川市西郊。陵园规模宏大，"
        "被誉为东方金字塔。它始建于西夏时期，现存九座帝陵。")


def check(cond: bool, msg: str) -> None:
    global OK
    assert cond, msg
    OK += 1
    print("  [PASS]", msg)


def group(title: str) -> None:
    print("\n" + title)


def main() -> int:  # noqa: C901  分节自检，节点多属预期
    group("A 切片：偏移必须是原文真实位置，且不许丢字")
    strategies = [
        ("fixed", {"chunk_size": 60}),
        ("sentence", {"max_sentences": 2}),
        ("recursive", {"chunk_size": 60}),
        ("semantic", {}),
        ("parent_child", {"parent_size": 80, "child_size": 40}),
        ("ontology", {"ontology_terms": ["西夏", "王陵"], "chunk_size": 60}),
    ]
    for mult in (1, 2, 4):
        text = BASE * mult
        for name, kw in strategies:
            cov = coverage(text, chunk(text, name, **kw))
            check(cov["lost"] == 0 and cov["exact"] and not cov["gaps"]
                  and not cov["unaligned"],
                  "%s 在 %d 字上：无丢失、区间连续、start/end 与原文逐字对齐"
                  % (name, len(text)))

    rec = chunk(BASE * 4, "recursive", chunk_size=60)
    check(all(c.text == (BASE * 4)[c.start:c.end] for c in rec),
          "recursive 每块 text == 原文[start:end]（旧实现边界字符两边都不在）")
    check(sum(c.text.count("。") for c in rec) == (BASE * 4).count("。"),
          "recursive 不再吞句号：块内句号总数 == 原文 %d 个" % (BASE * 4).count("。"))
    check(len(chunk(BASE * 4, "recursive", chunk_size=60, overlap=10)) == len(rec),
          "recursive overlap 只影响重叠，不改变块数")
    check(coverage(BASE * 4, chunk(BASE * 4, "sentence", max_sentences=2))["unaligned"] == [],
          "sentence 的 start 不再是句序号（旧实现 start=i）")
    pc = chunk(BASE * 4, "parent_child", parent_size=80, child_size=40)
    check(all(c.meta["parent_id"] * 80 == c.start // 80 * 80 for c in pc[:3]),
          "parent_child 的 parent_id 按序编号，不用 index(重复父块会认错)")
    check(coverage("", chunk("", "recursive"))["ok"]
          and coverage("a" * 500, chunk("a" * 500, "recursive", chunk_size=60))["exact"],
          "空串与无分隔符长串都不丢字")

    group("B trace：容量上限 + 截断可披露")
    r = TraceRecorder(max_spans=100)
    for _ in range(150):
        r.end(r.start("t"))
    st = r.stats()
    check(st["retained"] == 100 and st["dropped"] == 50 and st["truncated"],
          "环形缓冲：150 条入 100 容量 → 保留 100、丢弃 50、truncated=True")
    r.reset_trace(clear=True)
    check(r.stats()["retained"] == 0 and r.stats()["dropped"] == 0,
          "reset_trace(clear=True) 同时清 span 与丢弃计数")
    check(len(alang.tracer.spans()) <= alang.tracer.max_spans,
          "全局 tracer 的 span 数不超过 max_spans=%d" % alang.tracer.max_spans)

    group("C ALP：坏请求不许冒充成功")
    srv = alp_serve(mock_agent(), port=0)
    import urllib.error
    import urllib.request

    def post(raw: bytes) -> dict:
        req = urllib.request.Request(srv.url + "/eval", data=raw,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # 0.19.3 起坏请求回 4xx，错误体仍是 JSON —— 这里必须把体读回来
            return json.loads(exc.read().decode("utf-8"))

    bad = [("空 body", b"", "missing_field"), ("坏 JSON", b"{x", "bad_request"),
           ("JSON 数组", b"[1]", "bad_request"), ("缺 question", b'{"cases":[]}', "missing_field"),
           ("question 非字符串", b'{"question":123}', "missing_field")]
    for name, raw, kind in bad:
        d = post(raw)
        check(d["decision"] == "ERROR" and d.get("error_kind") == kind,
              "%s → decision=ERROR, error_kind=%s（旧实现回 ANSWER）" % (name, kind))
    good = post(json.dumps({"question": "宁夏在哪"}, ensure_ascii=False).encode())
    check(good["decision"] == "ANSWER" and not good.get("error_kind"),
          "正常请求仍回 ANSWER，且不带 error_kind")

    called: list[str] = []

    def counting(q, turns=None, session=None):
        called.append(q)
        return "ok"

    srv2 = alp_serve(counting, port=0)
    req = urllib.request.Request(srv2.url + "/eval", data=b"{}",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30):
            pass
    except urllib.error.HTTPError as exc:
        check(exc.code == 400, "缺 question 回 400（而不是 200）")
    check(called == [], "缺 question 时后端一次都没被调用（旧实现会带空串调进去）")

    # 并发判据用「服务端同时在处理的请求数」，不用墙钟阈值：
    # 墙钟会被机器负载带偏（实测同一份代码 0.10s 与 0.60s 都出现过），
    # 而「峰值并发 >= 4」是确定性的——串行服务器永远只能是 1。
    gate = threading.Lock()
    inflight = [0]
    peak = [0]

    def slow(q, turns=None, session=None):
        with gate:
            inflight[0] += 1
            peak[0] = max(peak[0], inflight[0])
        time.sleep(0.08)
        with gate:
            inflight[0] -= 1
        return "ok"

    srv3 = alp_serve(slow, port=0)

    def hit(_i: int) -> None:
        rq = urllib.request.Request(srv3.url + "/eval",
                                    data=json.dumps({"question": "x"}).encode(),
                                    headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(rq, timeout=30):
            pass

    t0 = time.perf_counter()
    ts = [threading.Thread(target=hit, args=(i,)) for i in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    wall = time.perf_counter() - t0
    for s in (srv, srv2, srv3):
        s.shutdown()
    check(peak[0] >= 4,
          "8 个 80ms 请求的峰值并发 = %d（串行服务器恒为 1），墙钟 %.2fs"
          % (peak[0], wall))

    group("D 测量有效性：死端点不等于 0 分模型")
    td = Path(tempfile.mkdtemp())
    sp_path = td / "dead.json"
    sp_path.write_text(json.dumps({"id": "dead", "cases": [
        {"id": "D%d" % i, "input": "q", "expect": {"no_error": True}} for i in range(5)]}),
        encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "alang", "eval", "--suite", str(sp_path),
         "--agent", "http://127.0.0.1:1/x", "--out", str(td / "runs")],
        capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
    check(proc.returncode == 3, "死端点退出码 %d（旧实现 0）" % proc.returncode)
    check("测量无效" in proc.stdout and "不可采信" in proc.stdout,
          "输出明确写「测量无效 / 通过率不可采信」")

    from alang.suite import Case, Suite, load_suite, run_suite
    ok_suite = Suite(id="live", cases=[Case(id="L1", input="q",
                                            expect={"decision": "ANSWER"})])
    res = run_suite(ok_suite, mock_agent(), quiet=True)
    check(res.metrics["measurement"]["verdict"] == "ok"
          and res.metrics["measurement"]["exit_code"] == 0,
          "正常评测 measurement.verdict=ok，退出码 0")
    check(load_suite(sp_path) is not None, "死端点套件本身合法（失败是执行期而非配置期）")

    group("E 签名与参数：错在调用方就要当场说清")
    try:
        mock_agent(lambda q: "hi")
        raise AssertionError("lambda q 竟然构造成功")
    except TypeError as exc:
        check("三个位置参数" in str(exc) and "lambda q" in str(exc),
              "lambda q 在构造期报错，并给出可抄的签名")
    check(mock_agent(lambda q, turns=None, session=None: "hi").ask("x").decision == "ANSWER",
          "正确签名的 handler 正常出 ANSWER")
    try:
        alang.press(mock_agent(), ["q"], qps=None)
        raise AssertionError("qps=None 竟然没报错")
    except ValueError as exc:
        check("None" in str(exc), "press(qps=None) 报 ValueError（旧实现裸 TypeError）")
    try:
        alang.press(mock_agent(), ["q"], qps="fast")
        raise AssertionError("qps='fast' 竟然没报错")
    except ValueError as exc:
        check("必须是数值" in str(exc), "press(qps='fast') 报可读错误")

    group("F 断点：多实例并发写不许损坏")
    ck_path = td / "ck.json"
    errs: list[str] = []

    def writer(i: int) -> None:
        ck = Checkpoint(ck_path)          # 每线程独立实例（旧实现撞同名 tmp）
        try:
            for j in range(150):
                ck.save({"done": i * 1000 + j, "pad": "x" * 1500})
        except Exception as exc:  # noqa: BLE001
            errs.append("%s: %s" % (type(exc).__name__, exc))

    ths = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    text = ck_path.read_text(encoding="utf-8")
    parsed = True
    try:
        json.loads(text)
    except Exception:  # noqa: BLE001
        parsed = False
    check(parsed, "4 实例 600 次并发写后 JSON 仍可解析")
    check(not errs, "并发写零异常（旧实现易 PermissionError: *.tmp）")
    check(not list(td.glob("*.tmp")), "无临时文件残留")

    group("G 打包：sdist 可构建（license 与 setuptools 对齐）")
    pp = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    check('requires = ["setuptools>=77"]' in pp,
          "build-system 要求 setuptools>=77（PEP 639 的 license 表达式才被识别）")
    check('license = "MIT"' in pp and "license-files" in pp,
          "license 用 SPDX 表达式，并声明 license-files")
    check((ROOT / "LICENSE").exists(), "LICENSE 文件在仓库根")
    check(f'version = "{alang.__version__}"' in pp,
          "pyproject 版本与 alang.__version__ 一致（%s）" % alang.__version__)

    group("H 延迟偏差：亚毫秒噪声不许判「伪造」")
    from alang.suite import _latency_drift
    check(_latency_drift(0.083, 0.014) == (False, False),
          "实测 0.083ms / 自报 0.014ms 不判伪造（比值 6 倍但绝对差 0.07ms）")
    check(_latency_drift(400.0, 8.0) == (True, False),
          "实测 400ms / 自报 8ms 判低报（这才是性能不可信）")
    check(_latency_drift(8.0, 400.0) == (False, True), "实测 8ms / 自报 400ms 判高报")
    check(_latency_drift(100.0, 98.0) == (False, False), "正常测量偏差不判伪造")

    print("\n%d 项全部通过" % OK)
    return 0


if __name__ == "__main__":
    sys.exit(main())
