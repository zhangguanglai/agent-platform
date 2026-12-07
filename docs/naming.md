# 命名规范（v1，2026-12-07）

一个平台要同时承载多个研发小队（squad）。资源名是**跨小队共享的全局命名空间**
（Worker 尤其如此：`agt apply` 按名字匹配，同名即覆盖），所以名字必须：

1. **可解析** —— 只看名字就能拆出「哪个小队 + 什么角色」；
2. **可排序** —— 列表、日志、MinIO 前缀按名字聚在一起；
3. **全局唯一** —— 不靠人工记忆避让；
4. **只含 ASCII** —— 显示名用中文，资源 id 不用。

规范由 `scripts/render.py` 强制：违反即 `render --check` 失败，进不了 apply。

## 1. 资源名一览

| 对象 | 形状 | 本仓示例 |
|:--|:--|:--|
| **squad id** | `^[a-z][a-z0-9]{2,23}$`（**无连字符**） | `chipdeep`、`tradingagents` |
| Profile 目录 | `profiles/<squad>/` | `profiles/chipdeep/` |
| Team | `<squad>-squad` | `chipdeep-squad`、`tradingagents-squad` |
| Worker | `<squad>-<role>` | `chipdeep-verifier`、`tradingagents-backend-dev` |
| Team Leader | `<squad>-lead` | `chipdeep-lead`、`tradingagents-lead` |
| Human（业务负责人） | `<squad>-owner` | `chipdeep-owner`、`tradingagents-owner` |
| Skill | `<squad>-<capability>` | `chipdeep-guardrails`、`tradingagents-review` |
| Matrix Space / Gateway Consumer / MinIO 前缀 | **等于 Team 名** | `chipdeep-squad`、`tradingagents-squad` |
| 任务 | `TASK-<4 位序号>` | `TASK-0004` |
| 任务分支 | `ai/<task-id 小写>-<slug>` | `ai/task-0004-intraday-degrade` |
| 评测场景 | `S-<3 位序号>`（全局递增） | `S-001`、`S-002` |
| 证据文件 | `<scenario>-<UTC yyyyMMddTHHmmssZ>.json` | `S-001-20261206T144025Z.json` |
| 镜像 tag | `<upstream>-v<semver>-p<n>` | `v1.2.9-p20` |
| 补丁文件 | `NNNN-<area>-<slug>.patch` | `0007-matrix-bridge-clear-foreign-executions.patch` |

## 2. 规则

### 2.1 squad id 不带连字符

`squad` 是名字的最左段，也是唯一的分隔依据：`<squad>-<role>` 在**第一个连字符**处切分。
带连字符的 squad（`chip-deep`）会让 `chip-deep-verifier` 无法判断角色是 `verifier`
还是 `deep-verifier`。所以 squad id 必须是 `[a-z][a-z0-9]{2,23}`，连字符只出现在 role 里。

### 2.2 worker role 白名单

role 是受控词表的一部分（新增 role 要改本表并过 render 校验）：

| role | 职责 |
|:--|:--|
| `lead` | 小队唯一的 Team Leader，派发与收口 |
| `backend-dev` | 后端 / API / 调度 |
| `frontend-dev` | 前端页面与交互 |
| `python-dev` | Python 代码实现与重构 |
| `research-dev` | 研究流水线 / 数据源 |
| `repo-analyst` | 只读侦察（结构、依赖、风险） |
| `verifier` | 独立验证（跑测试、核对产物） |
| `code-reviewer` | 代码评审（diff、契约、边界） |

约束：每个 squad **恰好一个** `<squad>-lead`；worker 名必须以本 squad id 加连字符开头。

### 2.3 全局唯一与前缀不相交

- Worker 名在平台上全局唯一（render 跨 profile 检查）；
- 任意两个 squad id 不得互为前缀（`trading` 与 `tradingagents` 并存会让 `trading-x`
  的归属产生歧义）——render 用 `-` 边界判断。

### 2.4 租户三件套等于 Team 名

`tenancy.matrixSpace`、`gatewayConsumer`、`minioPrefix` 必须等于 `<squad>-squad`
（MinIO 带尾部 `/`）。一个应用 = 一个 Team = 一个 Consumer = 一个 MinIO 前缀 = 一个 Matrix Space；
改名会换命名空间，历史对象留在旧前缀下，**迁移时按 runbook 归档旧前缀**。

### 2.5 显示名

房间名、Team description、Human displayName 用中文写业务语义；资源 id 一律 ASCII。
两者不互相推导——改显示名不需要改 id。

## 3. 迁移影响（改名要付的账）

| 改名对象 | 代价 | 做法 |
|:--|:--|:--|
| squad id / profile 目录 | 渲染清单路径、文档引用 | `git mv` + 更新引用，gates 全跑 |
| Worker | **不可原地改名**：需删除重建，丢该 Worker 的房间历史与会话；在途任务要等结束 | 先建新 + 把 Team 成员切过去 + 删旧；任务历史按旧名留档 |
| Team | 换 Matrix Space / Consumer / MinIO 前缀 | 新建 Team → 迁 Worker → 删旧 Team；旧前缀归档 |
| Human | 新建用户对象 | apply 新建 → 核对可访问 Team → 旧账号禁用（不删历史） |
| Skill | 资产目录与 spec 引用 | 先双写发布，Worker 目录按新名物化后再删旧 |

## 4. 校验

```powershell
python scripts/render.py --check   # 命名规则、唯一性、前缀不相交、role 白名单
python scripts/selftest.py         # 反证：命名违规确实会让门禁失败
```

命名相关的错误码统一以 `naming:` 开头，例如
`naming: worker 'chipdeep-foo' role 'foo' is not in the allowlist`。
