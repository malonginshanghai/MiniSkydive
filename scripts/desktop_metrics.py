"""Aggregate local diagnostics without rendering prompts, screenshots or labels."""
import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import median


def metrics(path, since=""):
    counts, errors, methods = Counter(), Counter(), Counter()
    ttft, verification = [], []
    with Path(path).open() as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except ValueError:
                counts["invalid"] += 1
                continue
            if row.get("ts_str", "") < since:
                continue
            kind = row.get("kind")
            counts[kind] += 1
            if kind == "fast_action":
                if (row.get("ttft_ms") or 0) > 0:
                    ttft.append(row["ttft_ms"])
                for result in row.get("results", []):
                    args = result.get("args", {})
                    if result.get("verb") == "click":
                        counts["click"] += 1
                        counts["named"] += bool(args.get("target_label"))
                    counts["expected"] += bool(args.get("expect_ui"))
                    if result.get("error"):
                        code = result["error"].split(":")[0]
                        errors[code if code in {"target_changed", "target_label_mismatch", "input_unconfirmed",
                                                 "window_changed", "ax_press_unconfirmed", "desktop_reassigned",
                                                 "control_not_unique", "missing_focus_frame"} else "other"] += 1
            elif kind == "desktop_check":
                verification.append(row["check_ms"])
                methods[row["method"]] += 1
                counts["observed"] += row["observed"]
            elif kind == "desktop_usage":
                counts["prompt_tokens"] += row["prompt_tokens"]
                counts["completion_tokens"] += row["completion_tokens"]
            elif kind == "tile_check" and row.get("phase") == "no_pair":
                counts["tile_no_pair"] += 1
    return dict(counts=dict(counts), errors=dict(errors), methods=dict(methods),
                ttft_median_ms=median(ttft) if ttft else None, samples=len(ttft),
                verification_median_ms=median(verification) if verification else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default="runs/desktop/events.jsonl")
    parser.add_argument("--since", default="")
    args = parser.parse_args()
    print(json.dumps(metrics(args.log, args.since), indent=2))
