# 7个span拿到96分，我为什么不敢信？

给智能体做评测，最怕的不是分数低，而是**评测框架自己在骗你**。

我拿真实 trace 接进 A-Lang：OpenAI Agents SDK 0.29.0 只抓到 7 个 span，LangGraph 1.3.5 抓到 9 个 span，`observe --trace-format auto` 都判 96.0 / A、0 个错误 span。

但给框架补了 54 个离线测试后，发现 4 个比分数更该写的坑👇

1️⃣ 空字典 `{}` 会凭空造出 1 个假 span
旧代码把 `[data]` 当兜底，输入错了不报错，还给你一份“有分数”的报告。现在只有真带 runs/traces/spans 或单条 run 字段才算数。

2️⃣ 坏 JSON / 空文件 / 非对象数组不该崩
实测：坏 JSON → 0 span + warning；空文件 → 0 span + warning；`[1,2,3]` → 跳过非对象；`{"spans":[{}]}` → 1 span、18.5 分，明确暴露信息不足。

3️⃣ 适配器不能改原始输入
同一份 trace 要反复跑 auto 和显式格式，适配前后 `deepcopy` 必须一致，否则“复现”是假的。

4️⃣ 版本漂移会让“按文档安装”变成另一套
真踩过：GitHub Tag 是 v0.19.10，PyPI 还是 0.19.9。现在版本、CITATION、README 徽章、5 份协议副本都进契约测试，一漂移就红。

现在全量 54/54 smoke 通过（约 135 秒），`alang quality --strict` error=0。

⚠️ 边界：只测了 2 个框架版本 × 1 个模型 × 1 道题；96 是可观测性分，不是答案正确率；坏输入是本地合成样例。

一句话：评测框架最该先被评测的，不是能打多少分，而是坏数据、空输入、版本漂移面前，会不会安静地骗你。

仓库：github.com/tian77-jq/A-Lang
欢迎 Star / 丢脏 trace 到 Issue

#智能体评测 #AI评测 #Agent框架 #开源项目 #A_Lang #Python