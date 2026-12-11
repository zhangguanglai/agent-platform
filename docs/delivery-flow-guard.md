# 交付流程的强制执行

[docs/delivery-flow.md](delivery-flow.md) 定义了「Issue → `ai/**` 分支 → 门禁 → PR（`Closes #N`）→ CI 绿 → 人工合并 → 回填」。
本文回答一个问题：**怎么保证它每次都被执行，而不是靠记性。**

分四层，从「写错都难」到「写错必被发现」。

## 第 1 层：工具层（默认路径就合规）

脚本不是「可以生成 PR」，而是**只能**按流程生成：

| 工具 | 强制点 |
|:--|:--|
| `scripts/intake.py --new-issue` | 变更入口先建 issue，拿回编号再继续 |
| `scripts/intake.py --pull --apply` | 只认带 `agent:ready` 的 issue，backlog 记录编号 |
| `scripts/task_to_pr.py` | 任务标题里没有 `#N` 直接 `SystemExit`；开 PR 前再向 GitHub API 校验该 issue 存在且不是 PR |
| `scripts/smoke_task.py --scene` | 只做 smoke，不产出业务 PR |

也就是说：**Agent 自己跑完整条链时，没有「先生成 PR 后补 issue」这种路径可走**。

## 第 2 层：门禁层（红灯即阻断合并）

[.github/workflows/pr-guard.yml](../.github/workflows/pr-guard.yml) 在每次 PR 的 `opened / edited / reopened / synchronize` 上运行
[.github/scripts/check_pr_issue.py](../.github/scripts/check_pr_issue.py)，三条硬规则：

1. head 分支必须是 `ai/<topic>`（`dependabot/*`、`release/*` 与 bot 提交除外）；
2. PR body 必须出现 `Closes #N` / `Fixes #N` / `Refs #N`，且**不能写在反引号或代码块里**——GitHub 解析 closing keyword 时会跳过代码，写成 `` `Closes #88` `` 看着对，合并后 issue 永远不会关；
3. 每个被引用的编号必须是**真实 issue**（不能指向 PR、不能不存在）。

脚本自带 `--selftest`（6 个纯逻辑用例，不联网），CI 里在真正检查前先跑一遍，防止有人改坏正则。

**依赖机器人例外**：`dependabot[bot]` / `renovate[bot]` / `github-actions[bot]` 的分支名与正文都是自动生成的，没有 issue 可关联，因此这两条规则对它们跳过（真正的前置条件是「依赖升级本身能过 CI」）。2026-12-11 之前 guard 对 dependabot PR 报 `PR body has no Closes #N`，三个升级 PR 常红，已按此规则修正。

任何一条不满足 → job 失败，并在 PR 上留 `::error::` 注释说明违反了 delivery-flow 的第几步。

配套的仓库设置（一次性，由管理员开启）：

- Settings → Branches → `main` 保护规则：
  - Require a pull request before merging（至少 1 个 approval）
  - Require status checks to pass：勾选 **`static`** 与 **`pr-guard`**
  - Do not allow bypassing the above settings（含 administrators）
  - 禁止 force push / 分支删除
- Settings → General → 关闭 "Allow auto-merge"（平台约定不自动合并）

## 第 3 层：流程层（人只做不可自动化的部分）

- 合并必须人工点击；CI 只提供证据，不提供决策。
- `Closes #N` 让 issue 随合并自动关闭；未关闭的由回填步骤处理（`intake.py --status`）。
- 业务仓 PR 另外要求：改动只落在 `ai/**` 分支、CI 三项全绿、涉及数据/发布时按 `policies/approval-matrix.yaml` 升级审批。

## 第 4 层：审计层（事后能查出来）

- `python scripts/flow_audit.py --limit 30` 拉最近 30 个 PR，逐条检查「有没有引用 issue、issue 是否真实、关键字是否只在代码里、分支前缀是否合规」，有违规则退出码 1。
- 它还会查**已合并但关联 issue 仍 open** 的 PR —— 这正是 2026-12-11 抓到 #88/#90 的兜底（closing 关键字被反引号包住，合并没有触发关闭）。
- 建议接进每周巡检（与 `token-rotation` 同级），或发布前必跑。
- 违规记录写进 `HANDOFF.md` §6.1：谁、哪个 PR、怎么补的。

## 漏了怎么办（补救流程）

1. 先补 issue（写清背景/目标/范围/验收标准），拿回编号；
2. `PATCH /pulls/<n>` 在 body 末尾追加 `Closes #<issue>`；
3. 在 HANDOFF 里记一条「先 PR 后 issue」的违规与原因；
4. 如果是脚本漏洞导致的，**修脚本并加用例**，不要只补这一次。

2026-12-10 的 PR #75 就是按这个流程补的（issue #76），并把 `pr-guard` 本身也按流程走：issue #77 → 分支 `ai/pr-guard` → PR #78。

## 业务仓接入（一次 10 行）

`pr-guard` 支持 `workflow_call`，业务仓（chip-deep、trading_agents）不要复制脚本，只放一个调用文件：

```yaml
# 业务仓 .github/workflows/pr-guard.yml
name: pr-guard
on:
  pull_request:
    types: [opened, edited, reopened, synchronize]
permissions:
  contents: read
  issues: read
  pull-requests: read
jobs:
  guard:
    uses: zhangguanglai/agent-platform/.github/workflows/pr-guard.yml@main
```

跨仓调用时，`check_pr_issue.py` 从 `agent-platform@main` 下载（业务仓没有这个文件）；同仓 PR 仍运行本 PR 里的脚本，规则改动因此先被自己的 CI 验证。

然后到各仓 Settings → Branches → 保护 `main`：

| 仓库 | required status checks |
|:--|:--|
| chip-deep | `语法编译 + 全部测试（最小依赖）`、`静态检查（致命错误 + 防误提交密钥/数据）`、`镜像构建校验`、`guard / guard` |
| trading_agents | `backend-checks`、`deployment-checks`、`frontend-checks`、`guard / guard` |

> 名字是 `guard / guard`（调用方 job 名 / 被调用 job 名），不是 step 名。

业务仓的 `agent:ready` 标签 + `intake.py` 已经保证「先有 issue」，`pr-guard` 负责兜住「直接开 PR」的口子。

## 验证记录（2026-12-10）

| 仓库 | PR | guard 结果 | 说明 |
|:--|:--|:--|:--|
| chip-deep | #27 | `guard / guard` success | 跨仓调用跑通，body 含 `Closes #26` |
| trading_agents | #47 | `guard / guard` success | 跨仓调用跑通，body 含 `Closes #46` |
| chip-deep | #29（已关） | **failure** | 故意不写 issue 引用：其余三项 CI 全绿，只有 guard 红 |
