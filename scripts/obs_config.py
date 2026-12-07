"""Read/write the platform observability config from inside the controller container.

The Controller API listens on ``127.0.0.1:8090`` **inside** the container (not published
to the host), and it authenticates with ``/var/run/agentteams/cli-token``. So this script
is meant to be copied in and executed there:

    docker cp scripts/obs_config.py agentteams-controller:/tmp/obs_config.py
    docker exec agentteams-controller python3 /tmp/obs_config.py get
    docker exec agentteams-controller python3 /tmp/obs_config.py put /tmp/obs_payload.json
    docker exec agentteams-controller python3 /tmp/obs_config.py apply chipdeep-lead chipdeep-repo-analyst
    docker exec agentteams-controller python3 /tmp/obs_config.py traces --limit 5

It never prints secrets: ``get`` redacts ``secretKey``/``collectorHeaders``; ``put`` prints
only the resulting configuration with the same redaction. The payload file for ``put``
contains keys and must stay out of git (use a path under the container's /tmp).

Exit codes: 0 ok, 1 transport/API error, 2 bad usage.
"""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

TOKEN_PATH = "/var/run/agentteams/cli-token"
BASE = "http://127.0.0.1:8090/api/v1"
REDACTED = ("secretKey", "collectorHeaders")


def headers() -> dict[str, str]:
    token = open(TOKEN_PATH, encoding="utf-8").read().strip()
    return {"Authorization": f"Bearer {token}", "Accept": "application/json",
            "Content-Type": "application/json"}


def call(method: str, path: str, body: dict | None = None, timeout: float = 30.0):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers=headers(), method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def redacted(cfg: dict) -> dict:
    out = dict(cfg)
    for key in REDACTED:
        if key in out:
            out[key] = "<configured>" if out[key] else ""
    return out


def cmd_get() -> int:
    status, body = call("GET", "/observability/config")
    print(status)
    print(json.dumps(redacted(json.loads(body)), ensure_ascii=False, indent=2))
    return 0 if status == 200 else 1


def cmd_put(path: str) -> int:
    payload = json.load(open(path, encoding="utf-8-sig"))
    status, body = call("PUT", "/observability/config", payload)
    print("PUT", status)
    if status != 200:
        print(body[:800])
        return 1
    status, body = call("GET", "/observability/config")
    print(json.dumps(redacted(json.loads(body)), ensure_ascii=False, indent=2))
    return 0


def cmd_apply(workers: list[str]) -> int:
    _, body = call("GET", "/observability/config")
    revision = json.loads(body)["revision"]
    status, body = call("POST", "/observability/apply",
                        {"action": "apply", "workers": workers, "revision": revision},
                        timeout=180.0)
    print("revision", revision, "status", status)
    try:
        doc = json.loads(body)
    except json.JSONDecodeError:
        print(body[:800])
        return 1
    for item in doc.get("results", []):
        print(f"  {item.get('name'):<14} success={item.get('success')} {item.get('message')}")
    return 0 if status == 200 else 1


def cmd_traces(limit: int) -> int:
    status, body = call("GET", f"/traces?limit={limit}")
    print(status)
    doc = json.loads(body)
    meta = doc.get("meta", {})
    print(f"traces: {meta.get('totalItems')} (page {meta.get('page')}/{meta.get('totalPages')})")
    for trace in doc.get("data", []):
        print(f"  {trace.get('id')}  {trace.get('name')}  {trace.get('latency')}s  "
              f"{trace.get('sessionId')}")
    return 0 if status == 200 else 1


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd, rest = argv[1], argv[2:]
    if cmd == "get":
        return cmd_get()
    if cmd == "put":
        if not rest:
            print("usage: obs_config.py put <payload.json>")
            return 2
        return cmd_put(rest[0])
    if cmd == "apply":
        return cmd_apply(rest or ["chipdeep-lead", "chipdeep-repo-analyst", "chipdeep-python-dev", "verifier", "chipdeep-code-reviewer"])
    if cmd == "traces":
        limit = 5
        if "--limit" in rest:
            limit = int(rest[rest.index("--limit") + 1])
        return cmd_traces(limit)
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
