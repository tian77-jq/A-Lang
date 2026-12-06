# v0.19.2 发版说明 —— 工程质量修复（内存 / 切片 / 错误分类 / 打包）

承接 0.19.1 的「评测可信度」修复，这一版修的是**工具自身的可靠性**：外部验收报告指出的 9 条里 7 条成立、2 条更正，另修掉一个更根本的切片偏移缺陷。

## 破坏性变更

无 API 破坏。新增为向后兼容的字段与参数：

- `TraceRecorder(max_spans=10000)`、`stats()`、`reset_trace(clear=False)`
- `metrics.measurement = {verdict, valid, reason, infra_errors, infra_error_rate, exit_code}`
- ALP 响应新增可选 `error_kind`（`bad_request` / `missing_field` / `backend_error`）
- `rag.locate()`、`rag.coverage()`
- `mock_agent(handler)` 在构造期校验签名（原先到运行期才暴露，且被吞成 ERROR）

## 修复清单

### 1. trace 内存泄漏（P0）

- `_spans` 由无上限 `list` 改为 `deque(maxlen=10000)`
- 超出丢弃最旧 span 并累加 `dropped`；`stats()` 可读
- `reset_trace(clear=True)` 清空 span 与计数
- `press` 每批自动重置，结束若截断则在 `notes` 披露

效果：4 万请求内存 29 MB → 7.4 MB；1.6 万请求压测自动披露「丢弃 6001 条」。

### 2. 切片丢字 + 偏移错位（P0）

- `_split_recur` 保留分隔符，`overlap=0` 时 `"".join(块) == 原文`
- 新增 `locate()`：按原文定位每块真实 `start/end`（旧实现用累计长度冒充，`_wrap` 里还有 `if False` 死代码）
- 新增 `coverage()`：`lost / exact / gaps / unaligned / ok`，切片正确性可判定
- `SentenceChunker` 的 `start` 由句序号改为字符偏移；`Semantic`/`Ontology` 不再一律 `start=0`；`ParentChild` 的 `parent_id` 改按序编号
- `overlap>0` 按原文区间截取，避免拼接后 `find` 撞到后文相同片段

效果：6 策略 × 3 长度共 18 组，`lost=0 / exact=True / unaligned=[]`；recursive 不再吞句号。

### 3. sdist 无法构建（P0）

- `build-system.requires`：`setuptools>=68` → `>=77`
- 增加 `license-files = ["LICENSE"]`

效果：`pip install alang_dsl-0.19.2.tar.gz` 在干净 venv 成功；LICENSE 进 sdist。

### 4. 错误不分类（P1）

- ALP：缺 `question`/类型错 → `ERROR + error_kind=missing_field`，**不调用后端**；坏 JSON/非对象 → `bad_request`；后端异常 → `backend_error`
- suite：新增 `measurement.verdict`（ok/degraded/invalid）；invalid 时强制 `thresholds_ok=False`
- CLI 退出码分层：0 达标 / 1 未达标 / 2 降级 / **3 测量无效**

效果：死端点从「rc=0 + 未设门槛」变为「rc=3 + 通过率不可采信」。

### 5. 其余（P1/P2）

- `mock_agent` 构造期签名自省，报错给出可抄签名
- `press` 入参校验抽 `_validate_load()`：None / 非数值 / bool / ≤0 均给可读 `ValueError`
- `Checkpoint`：进程内按路径共享锁、tmp 名唯一、`finally` 清理
- `alp_serve`：`ThreadingMixIn + WSGIServer`，50 并发 2.35 s → 0.59 s
- 延迟偏差判定加绝对差门槛（≥1 ms），修掉「0.08ms vs 0.014ms 被判伪造」的误报

## 测试

- 新增 `tests/smoke_v31.py`（54 项，A–H 八组）
- 全量 31 个 smoke：仅 `smoke_v03` 失败（本机缺 `qrcode`，与本次无关）
- 质量：95.15（A+）/ error 0 / warning 0
- 动物园 24×8、衡鉴 88/100/100 无回归

## 已知边界

- 跨进程断点写无互斥（不损坏，但后写覆盖先写）
- trace 默认只留最近 1 万条，长跑需 `flush()`
- `alp_serve` 是参考实现，非生产服务器
- `ivf`/`pq` 的构建耗时（k-means）未优化，只是「不测就不付费」
- 套件评测仍无 HTML 报告（功能增强，未做）
- 未 commit / 未打 tag / 未上传 PyPI
