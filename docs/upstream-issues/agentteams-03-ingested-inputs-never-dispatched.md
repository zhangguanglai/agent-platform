# AgentTeams: ingested Matrix inputs are retained forever and never dispatched, with no trace event on any skip branch

| item | value |
|:--|:--|
| Component | AgentTeams control plane (controller `runtime/matrix` state) + `agentteams-worker-dev-lead` / `scripts/matrix_bridge.py` |
| Version | controller `v1.2.9` (embedded, `sha256:d21b3cb2…3d3e`), worker image `agentteams-harness-deepseek:v1.2.9` (`sha256:1c335122…99e9`) |
| Runtime profile | `deepseek-harness`, team `chipdeep-squad`, worker `dev-lead` |
| Environment | Docker 29.9.3, matrix-local.agentteams.io:18080 |
| Severity | blocks team dispatch: the Manager can create a main task, the Leader never answers |

## Summary

When the Manager talks to the Leader in the Leader's personal room, the message **is**
received, **is** accepted by the sender policy, and **is** stored in the controller as a
pending `runtime/matrix` input. It is never claimed by the native adapter, and nothing is
logged. The input stays in `state.pending` indefinitely (we observed 8 such rows, the oldest
~4.5 h old). The Worker looks healthy: `/healthz` returns ok, `runtime.ready` was emitted,
and the sync cursor keeps advancing for *new* traffic while the backlog is never consumed.

## Reproduction

1. A fresh `deepseek-harness` worker boots, reaches `runtime.ready`
   (`evidence: matrix_sync_and_task_scan`).
2. The Manager (or any allow-listed human) sends an ordinary `m.room.message` to the
   worker's personal room. No mention syntax, no coordination envelope.
3. Wait. The worker never starts a turn: no `inference.begin`, no `message.received`,
   nothing in `docker logs`.

## Evidence

`GET runtime/matrix` (worker identity) after the repro, trimmed:

```json
{
  "runtime": "deepseek-harness",
  "state": {
    "consumers": {"…": {"account": "@dev-lead:…:18080", "device": "3VHiLsr4ye", "format": "matrix-raw/sync-v3", "token": "32274"}},
    "pending": [ "…8 claimed…", "…8 unclaimed…" ]
  }
}
```

The eight unclaimed rows all look like this (one per manager message):

```json
{
  "room_id": "!9gA0L4XM8qxXqDCOpS:matrix-local.agentteams.io:18080",
  "event_id": "$Jkze1aZwc_HjHwCkBuNxuN_jXkAM1UYPIMK_-jiYBYU",
  "sender": "@manager:matrix-local.agentteams.io:18080",
  "intent": "message",
  "native_commit": null,
  "execution": null,
  "input": {"type": "m.room.message", "content": {"msgtype": "m.text", "body": "ping: platform diagnostic 12:41, reply pong only"}}
}
```

Re-running the bridge's *own* policy function on those stored rows returns a dispatchable
verdict, so sender/room policy is not the cause:

```text
$ python scripts/dispatch_probe.py --worker dev-lead
worker dev-lead: runtime=deepseek-harness process=8:1796473565843846420:f4c536cf220b44…
  consumer @dev-lead:…:18080 device=3VHiLsr4ye token=32274
  pending inputs: 16  claimed: 8
  [stuck] 8 input(s) ingested but never claimed:
    $Jkze1aZwc_HjHwCkBuNxuN_jXkAM1UYPIMK_-jiYBYU room=!9gA0L4XM8qxXqDCOpS:… intent=message sender=@manager:… ts=1796474033686 gaps=False room_type=personal dispatch_verdict=['message', null]
```

`native_commit: null` is decisive: `recover_message()` calls `matrix.message_claim(key)` as
its *first* statement, so a null commit means `recover_message()` never ran for that row.

## Where the input is lost

`matrix_bridge.py` (`run_managed_worker`) computes candidates and dispatches them:

```python
snapshot, failures = receiver.poll(1000)
sources = pending_sources(snapshot)
…
for source in sources:
    if source["intent"] == "message" and room not in running:
        start_room(room, run_message, source)
```

`pending_sources()` is the filter and **every rejection is a bare `continue`**:

```python
for row in matrix.pending(snapshot):
    if (room not in joined or (snapshot["state"]["rooms"].get(room, {}).get("gaps")
            and requires_room_history(row, own))):
        continue                                    # (1) silent
    if row["event_id"] in reconciled_controls:
        continue                                    # (2) silent
    receiver.require_room(room)                     # (3) may raise RecoveryConflict
    parsed = managed_matrix_event(row, rooms, own, agents, transport)
    if parsed is None:
        … if row["intent"] != "message" or cp.get("delivery") != "pending": continue   # (4) silent
    …
    if intent != row["intent"] and not retained_coordination:
        continue                                    # (5) silent
    if intent == "task_notification" and …:
        continue                                    # (6) silent
    sources.append(…)
```

and `run_message`'s admission has no logging either:

```python
recover_message(…, admit=lambda room, raw: classify(room, raw) == ("message", None), …)
```

`recover_message()` has an early `return` for `mode != "resume"` (i.e. `deliver`), also
without a trace event.

So: the input is dropped between "stored" and "claimed", by a branch that cannot be
distinguished from "nothing to do" in the logs, and the operator has no way to tell a
healthy idle worker from a worker that is silently ignoring work.

## Additional signals observed

- Thread count of the bridge process stays at 2 (main + health server) while the backlog
  exists, so no room thread is alive-and-stuck: the dispatch call was never made.
- The health endpoint is served by a separate thread, so `GET :8088/healthz` →
  `{"ok":true}` proves nothing about the loop.
- Restarting the worker (`agt worker sleep` / `wake`) re-ingests nothing and does not
  consume the backlog: the same rows stay `native_commit: null` after `runtime.ready`.
- New traffic keeps being ingested (pending 14 → 15 → 16 after three manual messages), so
  the sync loop is alive while dispatch is not.

## What we need from upstream

1. A trace event on each skip branch (`matrix.input.skipped` with `room_id`, `event_id`,
   `reason`), emitted at most once per event. Without it this class of bug is undiagnosable.
2. Decide whether a stored `intent=message` input may be skipped indefinitely, or should
   be retried/expired by the controller (today it lives forever, and `pending` grows).
3. Suggested diagnostic we already ship in our repo (read-only, uses the platform's own
   modules): `scripts/dispatch_probe.py` — prints pending rows with claim state and the
   `managed_matrix_event` verdict so the skip reason can be reproduced without patching.

## Workaround we use

None that is safe. Restarting the worker does not drain the backlog; re-sending the message
creates a second retained row that is also never claimed. Our current mitigation is
detection only (`scripts/closure_watch.py` flags undelivered handoffs; `dispatch_probe.py`
flags unclaimed inputs), plus referring work through the task/handoff path when it happens
to be delivered.
