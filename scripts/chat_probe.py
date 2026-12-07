"""Send one message to a worker's personal room and wait for its reply.

Usage: python .tmp/chat_probe.py <worker> "<text>" <wait_seconds>
"""
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:18080"
HOST = "matrix-local.agentteams.io:18080"


def manager_env():
    raw = subprocess.run(
        ["docker", "inspect", "agentteams-manager", "--format", "{{json .Config.Env}}"],
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout
    env = {}
    for item in json.loads(raw):
        if "=" in item:
            key, value = item.split("=", 1)
            env[key] = value
    return env


def http(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json", "Host": HOST}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read() or b"{}")


def login(env):
    result = http("POST", "/_matrix/client/v3/login", {
        "type": "m.login.password",
        "identifier": {"type": "m.id.user", "user": env["AGENTTEAMS_ADMIN_USER"]},
        "password": env["AGENTTEAMS_ADMIN_PASSWORD"],
    })
    return result["access_token"]


def worker(worker_name):
    raw = subprocess.run(
        ["docker", "exec", "agentteams-controller", "agt", "get", "workers", "-o", "json"],
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout
    for row in json.loads(raw)["workers"]:
        if row["name"] == worker_name:
            return row
    raise SystemExit("worker not found: " + worker_name)


def send(token, room, text):
    txn = "probe%d" % int(time.time())
    quoted = urllib.parse.quote(room, safe="")
    result = http(
        "PUT",
        "/_matrix/client/v3/rooms/%s/send/m.room.message/%s" % (quoted, txn),
        {"msgtype": "m.text", "body": text},
        token,
    )
    return result["event_id"]


def tail(token, room, limit=12):
    quoted = urllib.parse.quote(room, safe="")
    result = http("GET", "/_matrix/client/v3/rooms/%s/messages?dir=b&limit=%d" % (quoted, limit), None, token)
    out = []
    for event in result.get("chunk", []):
        if event.get("type") != "m.room.message":
            continue
        content = event.get("content") or {}
        out.append((event["sender"], str(content.get("body", ""))[:200]))
    return out


def main():
    worker_name = sys.argv[1] if len(sys.argv) > 1 else "chipdeep-lead"
    text = sys.argv[2] if len(sys.argv) > 2 else "probe: reply pong only"
    wait = int(sys.argv[3]) if len(sys.argv) > 3 else 150
    env = manager_env()
    token = login(env)
    row = worker(worker_name)
    room = row["roomID"]
    prefix = "@" + worker_name
    print("room", room, "phase", row["phase"])
    print("sent", send(token, room, text))
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(10)
        for sender, body in tail(token, room, 8):
            if sender.startswith(prefix):
                print("reply at %s from %s: %s" % (time.strftime("%H:%M:%S"), sender, body))
                return 0
        print("  waiting %.0fs" % max(0, deadline - time.time()))
    print("NO REPLY within %ss" % wait)
    for sender, body in tail(token, room, 8):
        print("  ", sender, body)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
