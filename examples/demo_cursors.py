"""A reproducible, offline MiniSkydive demonstration. No GUI actions or model calls."""
from __future__ import annotations

import argparse
import asyncio
import json

from skydive_agent.actions.multi_cursor import MultiCursorArbiter
from skydive_agent.actions.parser import parse_action_line
from skydive_agent.types import ActionCommand, ActionResult

CELLS = {"en": ("Name", "Qty", "Status"), "zh": ("名称", "数量", "状态")}


class Recorder:
    """Capture actions instead of injecting events into a desktop."""
    def __init__(self) -> None:
        self.trace: list[dict] = []
        self.active = 0
        self.max_active = 0

    async def execute(self, cmd: ActionCommand, frame=None) -> ActionResult:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            self.trace.append({"cursor": cmd.raw.split(":", 1)[0], "verb": cmd.verb, "args": cmd.args})
            await asyncio.sleep(0)
            return ActionResult(command=cmd, ok=True)
        finally:
            self.active -= 1


async def demo(lang: str) -> dict:
    values = CELLS[lang]
    lines = [
        line
        for i, value in enumerate(values)
        for line in (
            f"@M{i + 1} click {180 + i * 260} 260",
            f"@M{i + 1} type {json.dumps(value, ensure_ascii=False)}",
            f"@M{i + 1} press return",
        )
    ]
    actions = []
    for line in lines:
        command = parse_action_line(line)
        if command is None:
            raise AssertionError(f"Unparsed action: {line}")
        args = dict(command.args)
        cid = args.pop("cursor_id")
        actions.append({"cursor_id": cid, "verb": command.verb, "args": args})
    recorder = Recorder()
    arbiter = MultiCursorArbiter(count=3, scheduler="round_robin")
    results = await arbiter.submit_batch(actions, executor=recorder)
    expected = [(f"M{i}", verb) for i in range(1, 4) for verb in ("click", "type", "press")]
    observed = [(event["cursor"], event["verb"]) for event in recorder.trace]
    assert all(r.ok for r in results) and observed == expected and recorder.max_active == 1
    return {
        "mode": "offline-recording-executor",
        "language": lang,
        "cells": values,
        "max_concurrent_physical_actions": recorder.max_active,
        "trace": recorder.trace,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", choices=CELLS, default="en")
    args = parser.parse_args()
    print(json.dumps(asyncio.run(demo(args.lang)), ensure_ascii=False, indent=2))
