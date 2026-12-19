## 改动说明

<!-- 这个 PR 解决什么问题？为什么这样改？ -->

## 改动类型

- [ ] Bug 修复
- [ ] 新功能
- [ ] 文档 / 示例
- [ ] 重构 / 代码质量
- [ ] 测试补充

## 验证方式

<!-- 跑过哪些命令？结果如何？如果是评测/报告类改动，附关键输出或截图 -->

```bash
python -m compileall -q alang
python tests/smoke_vXX.py
python -m alang quality --strict
```

## 检查清单

- [ ] 已补测试（功能新增 / 修复均有回归断言）
- [ ] 公开接口变化已同步文档与 `CHANGELOG.md`
- [ ] 文本文件为 LF 行尾
- [ ] 没有提交密钥、个人数据或业务敏感数据