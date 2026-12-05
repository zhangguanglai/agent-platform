# TASK-<xxxx> 验收标准

> 规则：每条 AC 必须「可执行、可证伪、有命令」。没有命令的 AC 不成立；
> 没有命令输出的验收视为未验收（见 `policies/approval-matrix.md` §3）。

## AC-1 <一句话结论>

- 命令：`<完整命令，含 -v 等参数>`
- 预期：`<通过的判据，如 Ran 9 tests ... OK>`
- 证据位置：`<test-report.md §AC-1 或 progress/<date>.md>`
- 结果：pending | pass | fail | skip(<理由>)

## AC-2 <一句话结论>

- 命令：`<...>`
- 预期：`<...>`
- 证据位置：`<...>`
- 结果：pending

## AC-3 <负向/边界场景，防止只测 happy path>

- 命令：`<...>`
- 预期：`<失败路径也要有断言>`
- 证据位置：`<...>`
- 结果：pending

## 非功能验收

- [ ] 无新增依赖（或已在 spec 中获批）
- [ ] 未触碰 `data/`、`.env`、`*.db`、生产配置
- [ ] diff ≤400 行、模块数 ≤3（超出已在 plan 中说明并获批）
- [ ] 失败路径有测试，且不是靠 mock 掉验证逻辑

## 判定

- G4 通过条件：所有 AC 为 pass 或经 verifier 同意的 skip。
- 任一条 fail → 退回 G3，在 `progress/` 写清失败命令与原因。
