# TASK-<xxxx> 独立验证报告

- 验证者：`verifier`（不得是本任务实现者）
- 基线：`<commit sha>`，分支 `ai/task-<xxxx>-<slug>`
- 环境：<OS / Python / 依赖版本>
- 结论：**PASS | FAIL**（一句话）

## 环境准备（复现起点）

```text
命令：git rev-parse HEAD
输出：<sha>
命令：git status --short
输出：<干净 或 列出改动>
```

## AC 逐条判定

### AC-1

```text
命令：<...>
输出：<摘要，保留 pass/fail 行>
判定：pass
```

### AC-2

```text
命令：<...>
输出：<...>
判定：fail —— 期望 X，实际 Y
```

## 回归检查

- [ ] 全量单测：`<命令>` → `<n passed / n failed>`
- [ ] lint：`<命令>` → `<0 error>`
- [ ] 数据安全：`grep -r "data/" <改动文件>` 无新增硬编码路径
- [ ] 未修改测试来迁就实现（diff 中测试断言的语义变化需逐条说明）

## 结论与退回

- FAIL 的原因（逐条）：
- 建议退回节点：G3
- 是否需要人类介入：<否 / 是（原因）>
