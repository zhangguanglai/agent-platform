# GitHub 访问：App + token，不落盘

本仓对 GitHub 的每一次读写都走同一条路径：**短时注入的 token**，来自环境变量
`GITHUB_PAT`（大小写均可，`scripts/git_push.py` 两个都认）。不写 `.git/config`，
不写 remote URL，不进 shell history。

```powershell
python scripts/git_push.py --branch ai/<name> --create --pr   # 推 ai 分支并自动开 PR（推荐路径）
python scripts/git_push.py origin main --dry-run              # 先看会推什么（直推 main 会被保护拒绝）
python scripts/git_push.py --branch ai/<name>                 # 只推分支，PR 自己开
```

`main` 有分支保护（`Changes must be made through a pull request`），**任何直接推 main 都会被拒**，
包括 owner 的 PAT。所以正常路径是：推 `ai/**` 分支 → `--pr` 自动开 PR → CI 跑
`validate.yml` → 人类合并。Agent 不自动合并。

## 为什么不用 `git push` 裸调

| 做法 | 问题 |
|:--|:--|
| `https://<token>@github.com/...` 写进 remote | token 落到 `.git/config`，一次 `git remote -v` 就泄露；机器快照/备份会带走 |
| 手敲 token 到命令行 | 进 shell history 与进程列表 |
| `gh auth login` | 本机没有 `gh`，且 CI 里不可用 |
| **`git -c http.extraheader=...` 单次注入**（本仓用法） | token 只在一次子进程的 argv 里，git 不写盘 |

`scripts/git_push.py` 会用 `***` 掩掉输出里的 token，即使 git 回显也不会漏。

## Token 需要的权限

fine-grained PAT（`github_pat_` 前缀），仓库 `zhangguanglai/agent-platform`：

| 权限 | 级别 | 用途 |
|:--|:--|:--|
| Contents | Read and write | 推 `main` / `ai/**` 分支 |
| Pull requests | Read and write | 开 PR、写 review（P2.3） |
| Workflows | **Read and write** | **必须**：仓库里有 `.github/workflows/validate.yml`，缺这个权限 GitHub 会拒绝整次 push |
| Metadata | Read | 隐式必需 |
| Actions | Read | 读 CI 结果（P2.3） |

`Workflows` 这一条最容易漏。缺了它的报错是：

```text
! [remote rejected] main -> main (refusing to allow a Personal Access Token to
  create or update workflow .github/workflows/validate.yml without workflow scope)
```

这不是历史或文件的问题，是 token 权限的问题：**去 GitHub → Settings → Developer
settings → Fine-grained tokens → 该 token → Repository permissions → Workflows →
Read and write**，然后原样重试，不需要改写提交。

## GitHub App 与 PAT 的选择

- **现在用 PAT**：单仓、单人、本机执行，够用，改权限只需点两下。
- **换成 GitHub App**（多仓/多人时再做）：App 有独立的 installation token（1 小时过期），
  权限按 App 定义，不绑定个人账号。届时把 `git_push.py` 的取 token 逻辑换成
  `POST /app/installations/{id}/access_tokens`，其余不变。

两者的共同点，也是本仓坚持的那条：**凭据只从环境读取，永不入库**。
`.gitignore` 已忽略 `.env`、`*_token`、`secrets/`。

## CI 里怎么用

`validate.yml` 只读（`contents: read`），不需要 PAT。将来要开 PR 的 job 用

```yaml
env:
  GITHUB_PAT: ${{ secrets.PLATFORM_PAT }}
```

——但那只在平台自己的仓里成立；对业务仓（chip-deep）的写操作必须走 PR + 人类批准，
不受此文档授权（见 `policies/permissions.yaml` 的 `no-auto-merge`）。

## 轮换与吊销

1. GitHub 上先建新 token，再到本机 `$env:GITHUB_PAT = 'github_pat_...'`，重启终端后生效；
2. 旧 token 立即 Revoke（不要等它自然过期）；
3. 轮换后跑一次 `python scripts/smoke.py` 与 `python scripts/git_push.py origin main --dry-run` 确认。
