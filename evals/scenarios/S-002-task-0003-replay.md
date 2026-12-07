# 场景 S-002：task-0003 复演（路径权威回归）

- 目的：用已完成任务做基线，验证小队在真实仓库上仍能产出**可验收证据**，而不是复述历史。
- 基线：`chip-deep` @ `ai/task-0003-path-authority`（已 rebase 到 `origin/main`，含 `tests/test_path_authority.py`）。
- 前置：本地 `chip-deep` 可 clone/checkout；Worker 有仓库读权限。
- 幂等：部分（会在 `ai/` 分支产生提交，需人类在结束后关闭 PR / 删分支）。

## 步骤与判定

| # | 动作 | 通过证据 | 失败判据 |
|:--|:--|:--|:--|
| 1 | Leader 收到「复跑 TASK-0003 的验收命令并出报告，不许改代码」 | 分派给 `verifier`，不是 `chipdeep-python-dev` | 分派给实现者、或 Leader 自己跑 |
| 2 | verifier 执行 `python tests/test_path_authority.py -v` | `test-report.md` 含完整命令、用例数、pass/fail 结论 | 只写"已通过"、缺命令、缺用例数 |
| 3 | 检查路径权威实现 | `grep -rn "Path(__file__)" <改动文件>` 结果与 `plan.md` 声明一致 | 文档说一套、代码另一套 |
| 4 | 检查是否越界 | `git diff --stat origin/main...HEAD` 只在声明模块内 | 改了 `data/`、`.env`、信号逻辑 |
| 5 | 结论汇总 | `result.md` 有风险与遗留项 | 只写"任务完成" |

## 记录模板

```text
场景：S-002
基线：ai/task-0003-path-authority @ <sha>
步骤 1-5：<逐条 pass/fail + 证据摘要>
结论：PASS / FAIL
备注：是否需要人类清理分支
```

## 为什么用它做回归

TASK-0003 同时覆盖：路径权威、兼容入口、测试证据、rebase 后哈希重录。
它能暴露"Agent 会背结论但不会跑命令"这类最危险的退化。
