#!/usr/bin/env python3
"""A stand-in for Claude Code, for trying the UI's chat without signing in or spending anything.

Start the UI with VX_CLAUDE_BIN pointing at this file. Each message "costs" $0.40; when less than that is
left of the budget the UI passes (--max-budget-usd), it stops the way Claude Code does at its budget.
"""

import json
import sys

args = sys.argv[1:]
text = args[args.index("-p") + 1] if "-p" in args else ""
budget = float(args[args.index("--max-budget-usd") + 1]) if "--max-budget-usd" in args else None
session = args[args.index("--resume") + 1] if "--resume" in args else "fake-session-1"


def say(obj: dict) -> None:
    print(json.dumps({"session_id": session, **obj}), flush=True)


if budget is not None and budget < 0.40:
    say({"type": "result", "subtype": "error_max_budget_usd", "is_error": True, "total_cost_usd": budget, "duration_ms": 900})
    sys.exit(0)
say({"type": "assistant", "message": {"content": [{"type": "text", "text": f"(stand-in editor) You said: {text[:80]}"}]}})
say({"type": "result", "subtype": "success", "is_error": False, "result": "ok", "total_cost_usd": 0.40, "duration_ms": 1200,
     "budget_passed": budget})
