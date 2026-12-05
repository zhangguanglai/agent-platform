# 评测与冒烟

本目录区分三类验证，**不要混用**：

| 类别 | 目的 | 运行方式 | 通过标准 |
|:--|:--|:--|:--|
| 静态门禁 | 配置与锁一致性 | `python scripts/smoke.py --offline` | 0 error |
| 平台冒烟 | 8 容器 + 5 Worker + Team + Dashboard | `python scripts/smoke.py` | 0 error（Manager `ready=false` 为已知 WARN） |
| 场景回归 | 一条任务闭环能否跑通 | 人工按 `scenarios/*.md` 执行 | 每步证据齐全 |

## 目录

```text
evals/smoke/       平台级最小闭环（Manager → Leader → Worker）
evals/scenarios/   真实任务复演（回归用，含预期证据）
```

## 写场景的规矩

- 每个场景只验证**一个**可观测结论，写清"看到什么算过、看到什么算失败"。
- 必须写清前置条件（容器状态、分支基线、是否有数据）。
- 禁止把"Agent 说它做完了"当作通过证据；只认命令输出与仓库状态。
- 场景失败时记录：失败步骤、原始输出、怀疑原因，然后开任务修，不要就地改场景迁就现状。
