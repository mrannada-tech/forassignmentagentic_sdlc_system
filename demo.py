#!/usr/bin/env python3
"""
Demo driver.

Usage:
    python demo.py                     # runs all three scenarios, writes artifacts + summaries
    python demo.py --requirement "..." # run a single custom requirement
    python demo.py --manual-approval   # pause for real human approval instead of auto-approving

Run from the project root: `python demo.py`
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.core.llm_client import SimulatedLLMClient
from src.workflow import WorkflowRunner

SCENARIOS = {
    "greenfield_url_shortener": (
        "Build a scalable URL shortener service with APIs, persistence, and analytics."
    ),
    "brownfield_notification_service": (
        "Our existing notification service supports email and SMS. Add a push notification "
        "channel, and fix a bug where failed deliveries are silently dropped instead of retried."
    ),
    "ambiguous_search_feature": (
        "We need better search on the platform."
    ),
}


def auto_approve(task, context) -> bool:
    """Demo approval policy: auto-approve unless a High-severity risk with no
    mitigation text was found (a real driver would prompt a human here)."""
    result = context.get(task.id, {})
    risks = result.get("risks", []) if isinstance(result, dict) else []
    for r in risks:
        if r.severity == "High" and not r.mitigation:
            return False
    return True


def manual_approve(task, context) -> bool:
    result = context.get(task.id, {})
    risks = result.get("risks", []) if isinstance(result, dict) else []
    print(f"\n--- HUMAN APPROVAL REQUIRED: {task.name} ---")
    for r in risks:
        print(f"  [{r.severity}] {r.category}: {r.description}\n     mitigation: {r.mitigation}")
    ans = input("Approve and proceed to documentation? [y/N]: ").strip().lower()
    return ans == "y"


def write_artifacts(summary, base_dir: str) -> None:
    for artifact in summary.artifacts:
        full_path = os.path.join(base_dir, artifact.path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w") as f:
            f.write(artifact.content)


def run_scenario(name: str, requirement_text: str, base_dir: str, manual: bool) -> None:
    print(f"\n{'=' * 70}\nSCENARIO: {name}\nREQUIREMENT: {requirement_text}\n{'=' * 70}")

    approval_cb = manual_approve if manual else auto_approve
    runner = WorkflowRunner(SimulatedLLMClient(), approval_callback=approval_cb)
    summary, orch = runner.run(requirement_text)

    if summary is None:
        print("Workflow paused awaiting human approval (no callback resolved it).")
        return

    write_artifacts(summary, base_dir)

    out_dir = os.path.join(base_dir, "examples", name)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "input.md"), "w") as f:
        f.write(f"# Input Requirement\n\n{requirement_text}\n")
    with open(os.path.join(out_dir, "output_summary.md"), "w") as f:
        f.write(summary.to_markdown())

    print(f"-> {len(summary.artifacts)} artifact(s) written")
    print(f"-> {len(summary.risks)} risk(s) identified")
    print(f"-> summary: {os.path.join(out_dir, 'output_summary.md')}")
    for t in orch.trace():
        print(f"   [{t['status']:>10}] {t['id']:<22} attempts={t['attempts']} duration={t['duration']}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--requirement", type=str, default=None)
    parser.add_argument("--manual-approval", action="store_true")
    args = parser.parse_args()

    base_dir = os.path.dirname(os.path.abspath(__file__))

    if args.requirement:
        run_scenario("custom_requirement", args.requirement, base_dir, args.manual_approval)
        return

    for name, text in SCENARIOS.items():
        run_scenario(name, text, base_dir, args.manual_approval)


if __name__ == "__main__":
    main()
