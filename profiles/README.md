# profiles/

每个子目录 = 一个业务应用的 Agent 小队配置。

```text
profiles/<app>/
  profile.yaml        # 应用元数据：repo、team 名、模型、租户隔离、守卫、迁移来源
  team.yaml           # AgentTeams Team 资源（kind: Team）
  human.yaml          # 人类账号与权限（kind: Human），可选
  workers/*.yaml      # AgentTeams Worker 资源（kind: Worker），一个文件一个人
```

## 规则

1. **应用差异只允许出现在这里**，不得写进 `scripts/`。新增应用 = 新增一个目录 + 在
   `versions/platform.lock.yaml` 的 `verify.expectedContainers` 增加容器（如需）。
2. `profile.yaml` 的 `team` / `runtime` / `model` 必须与本仓版本锁一致，`render.py --check` 会拦。
3. `workers/` 的文件名必须等于 Worker 的 `metadata.name`；`profile.yaml.spec.workers` 必须与目录内容一致。
4. `team.yaml` 必须恰好有一个 `role: team_leader`，且等于 `profile.yaml.spec.leader`。
5. `spec.skills` 里引用的每个技能必须在 `skills/src/<name>/SKILL.md` 存在，否则 render 失败。
6. 不把业务代码、数据、密钥放进 profile；只放"怎么组织和约束 Agent"。

## 迁移来源

`chip-deep` 的原始清单是单文件 `docs/agent-squad/agentteams-dsh-chipdeep.yaml`（5 Worker + Team + Human）。
2026-12-05 由 `scripts/import_legacy_squad.py` 逐字拆分到 `profiles/chip-deep/`，
`identity` / `soul` / `agents` 三段属应用语义，未经 PR 评审不得改写。
