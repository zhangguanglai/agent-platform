"""One-off migration: split the legacy single-file squad manifest into profiles/chip-deep/.

Preserves Chinese text and block-scalar readability; no content edits.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SRC = Path(r"D:\MyWorkspace\chip-deep\docs\agent-squad\agentteams-dsh-chipdeep.yaml")
DST = Path(r"D:\MyWorkspace\agent-platform\profiles\chip-deep")

HEADER = """# 由 scripts/import_legacy_squad.py 从迁移源逐字拆分，勿手工重排顺序：
#   source: chip-deep/docs/agent-squad/agentteams-dsh-chipdeep.yaml
#   commit: {commit}
# 平台侧修改只允许发生在 spec 层；identity/soul/agents 属应用语义，改动需走 PR 评审。
"""


class LiteralStr(str):
    pass


def literal_representer(dumper, data):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


for cls in (str,):
    yaml.add_representer(cls, literal_representer, Dumper=yaml.SafeDumper)


def dump_doc(doc, header: str) -> str:
    body = yaml.safe_dump(
        doc,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=4096,
    )
    return header + "---\n" + body


def main() -> None:
    import subprocess

    commit = subprocess.run(
        ["git", "-C", str(SRC.parents[2]), "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
    ).stdout.strip() or "unknown"

    docs = [d for d in yaml.safe_load_all(SRC.read_text(encoding="utf-8")) if d]
    seen = []
    for doc in docs:
        kind = doc.get("kind")
        name = doc["metadata"]["name"]
        seen.append(f"{kind}/{name}")
        if kind == "Worker":
            out = DST / "workers" / f"{name}.yaml"
        elif kind == "Team":
            out = DST / "team.yaml"
        elif kind == "Human":
            out = DST / "human.yaml"
        else:
            raise SystemExit(f"unexpected kind: {kind}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(dump_doc(doc, HEADER.format(commit=commit)), encoding="utf-8")
        print(f"wrote {out.relative_to(DST)}")
    print("docs:", ", ".join(seen))


if __name__ == "__main__":
    main()
