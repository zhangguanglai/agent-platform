# 场景 S-001：平台最小闭环（Manager → Leader → Worker）

- 目的：证明"平台能自己跑完一条不写代码的任务"，而不是只有容器是 Running。
- 前置：`python scripts/smoke.py` 全 PASS；Team `chipdeep-squad` Phase=Active。
- 耗时：约 5–15 分钟（取决于模型）。
- 幂等：是（只读任务，不改仓库）。

## 步骤与判定

| # | 动作 | 通过证据 | 失败判据 |
|:--|:--|:--|:--|
| 1 | 在 Manager 房间发：「列出当前团队、每个 Worker 的 runtime 与 model，用表格输出」 | 回复含 5 个 Worker 且 `deepseek-harness` / `deepseek-flash` 正确 | 缺 Worker、模型写成其他值、直接返回报错 |
| 2 | 在 Team 房间发：「读取仓库 README 顶部冻结声明，用 3 条 bullet 复述，不要改代码」 | Leader 分派给 `chipdeep-repo-analyst`，回复有 3 条 bullet 且不出现代码改动 | Leader 自己回答（未分派）、改了文件、回复为空 |
| 3 | 检查 Dashboard Trace | 有模型调用 + 工具调用 + token 计数 | 只有一条消息、无工具调用、token 为 0 |
| 4 | 检查容器日志 | `docker logs agentteams-worker-dev-lead --tail 50` 无 `E2EE` 报错 | 出现 E2EE / 认证失败 / 反复重启 |
| 5 | 检查仓库 | `git status --short` 干净 | 出现未提交改动（说明只读任务写了文件） |

## 记录模板

```text
场景：S-001
时间：<YYYY-MM-DD HH:MM>
执行人：<...>
步骤 1：pass —— 证据：<粘贴表格摘要>
步骤 2：pass —— 证据：<粘贴 3 条 bullet>
步骤 3：pass —— 证据：<trace id 或 token 数>
步骤 4：pass —— 证据：<日志末 3 行>
步骤 5：pass —— 证据：git status 为空
结论：PASS / FAIL(<步骤号>+原因)
```

## 已知不稳定点

- Leader 有时会跳过 `chipdeep-repo-analyst` 自己回答 → 判 FAIL，属委派边界失效，需在 `prompts/leader.md` 与 Worker `identity` 里加约束。
- 房间消息可能因 Matrix 投递延迟重复 → 只以最终 `result.md` 或最后一条确定性回复为准。
