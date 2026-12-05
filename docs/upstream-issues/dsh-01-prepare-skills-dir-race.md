# Title

`prepare-skills` races on concurrent runs: `refusing to replace unmarked skill directory`

## Labels

`bug` `dsh-adapter` `concurrency` `severity/medium`

## 环境

| 项 | 值 |
|:--|:--|
| 镜像 | `agentteams-harness-deepseek:v1.2.9`（`sha256:1c33512204a6cb6e841a91c4ca1a4b2c60279625d70672f029ed83b0d39f99e9`） |
| 组件 | `teamharness` 插件 → `adapters/deepseek-harness/prepare-skills.js` |
| 触发 | Worker 被唤醒（`agt worker wake`）后，同一 Worker 在同一秒内启动了两个 Harness run |

## 症状

日志（Worker 容器，UTC）：

```json
{"event":"inference.begin", ...}
{"event":"inference.failed","error":"DeepSeek Harness task failed: Error: refusing to replace unmarked skill directory: /root/agentteams-fs/agents/repo-analyst/runtime/dsh-skills"}
{"event":"inference.interrupted","error":"DeepSeek Harness task failed: Error: refusing to replace unmarked skill directory: ..."}
```

两条 `inference.begin` 时间戳完全相同，紧接着失败 —— 是并发，不是权限或内容问题。

## 根因（读镜像内代码得出）

`prepare-skills.js` 的做法是“先删后建”：

```js
const marker = join(outputDir, '.teamharness-dsh-skill-root')
if (outputExists) {
  try { await stat(marker) }
  catch { throw new Error('refusing to replace unmarked skill directory: ' + outputDir) }
  await rm(outputDir, { recursive: true, force: true })
}
// 然后重建 skills + marker
```

两个 run 并发时：A 删除了 `dsh-skills`（连同 marker），B 的 `stat(marker)` 落空 →
B 抛错。marker 内容两侧一致（`Generated TeamHarness role skill root for DeepSeek Harness`），
所以这不是“别人占了我的目录”，而是纯粹的 TOCTOU 竞态。

## 复现

1. 让 Worker 进入 `Sleeping`；
2. 连续两次 `agt worker wake --name <worker>`（或唤醒后立刻派发节点，使初始化与派发并发）；
3. 观察日志里同秒两条 `inference.begin` + `refusing to replace unmarked skill directory`。

## 期望

- 同一 Worker 的技能目录准备**串行化**（文件锁 `dsh-skills.lock` 或进程内 mutex）；
- 目录已存在且 marker 有效时**幂等跳过**，不要每次删除重建；
- 错误信息注明“另一个 run 正在准备”，并让调用方重试，而不是让整个 turn 失败。

## 影响

唤醒后首轮推理直接失败，节点停在 `assigned`；因为叠加了状态不回写（另一 issue），
表现为“唤醒也没用”。目前靠严格串行（wake → `wait-ready` → 再派发）规避。

## 我们目前的绕行

1. Leader 提示词强制“wake → 等 Ready → 再派发”，同一 Worker 上不允许并发派发；
2. `scripts/smoke_task.py --prewake` 先批量唤醒并等全部 `Running` 再发任务；
3. 临时修复脚本：预先创建 `dsh-skills` 目录并写入 marker，空跑一次 `prepare-skills`，
   让后续并发 run 走幂等分支（仅在观察到竞态后使用，不常驻）。
