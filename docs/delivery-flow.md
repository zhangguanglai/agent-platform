# 变更交付流程（标准闭环）

这个仓和它管理的业务仓（chip-deep / tradingagents）走同一套交付形状。差别只在入口：
业务仓的需求经 `scripts/intake.py` 变成 issue 与 backlog，平台仓的变更由人直接开 issue。

```text
Issue → ai/** 分支 → 改动 + 门禁 → Commit → PR（Closes #N）→ CI 绿 → 人工合并 → 回填
```

## 七步

1. **Issue 先行**。每一条变更先有 issue：要解决什么、范围、验收标准、风险与回滚。
   平台仓：`scripts/intake.py --repo zhangguanglai/agent-platform --new-issue <草稿>`；
   业务仓：同一脚本 + `agent:ready` 标签 + `--pull --apply` 进 backlog。
2. **分支**。`ai/<topic>`，从最新 `main` 拉。不在 `main` 上直接提交。
3. **改动 + 门禁**。本地必须跑绿：
   `python scripts/render.py --check`、`python scripts/build_skills.py --check`、
   `python scripts/selftest.py`、`python scripts/smoke.py --offline`。
4. **Commit**。Conventional Commits（`feat(tracing): …` / `fix(worker): …` / `docs: …`），
   正文写清改动与验证方式。
5. **PR**。描述里写：变更、验证证据（命令与结果）、风险；正文首行带 `Closes #<issue>`，
   合并后 issue 自动关闭。
6. **CI 绿 + 人工合并**。`static` 检查必须 success；**不自动合并**、不自动发布。
7. **回填**。合并后：HANDOFF §6.1 记一条（现象 → 根因 → 处置 → 证据），
   业务仓用 `intake.py --status` 把 backlog 状态与平台任务对齐。

## 硬性规则

- 一个 PR 对应一个 issue；跨多个问题就拆 PR。
- PR 不接受“没有证据”的描述：至少一条命令输出或一次实跑记录。
- 不在 PR 里夹带无关改动（格式化、依赖升级单独成 PR）。
- 任何包含 Key/密码/`.env` 的改动一律拒绝；凭据只从环境变量或 `.env` 读取。
- 出现上游缺陷时按 `docs/adr/0002-upstream-defect-handling.md` 分级，
  默认停在 L1 配置绕行。

## 已用这套流程的变更（回溯）

| Issue | PR | 内容 |
|:--|:--|:--|
| #47 | #46 | 两个应用各自的 Langfuse 项目（Collector 分流） |
