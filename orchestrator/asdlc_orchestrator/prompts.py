"""The messages agents receive. Deterministic; the agents' own system prompts carry the role rules."""

from __future__ import annotations

from .models import TaskSpec
from .registry import PipelineStep

VERDICT_SCHEMA = '{"verdict": "pass" | "fail", "summary": "<one paragraph>", "failures": ["<what is wrong>"], "feedback_for_coder": "<concrete fix instructions>"}'


def implement_text(spec: TaskSpec, feedback: str | None = None) -> str:
    text = f"Project directory: {spec.project}\nTask: {spec.goal}"
    if feedback:
        text += (
            "\n\nYour previous attempt did not pass verification. Feedback from the Testing agent:\n"
            f"{feedback}\n"
            "Fix the issues, run run_pytest on the project again, and only finish when it reports passed=true."
        )
    return text


def verify_text(spec: TaskSpec) -> str:
    return (
        f"Project directory: {spec.project}\n"
        "You are verifying work done by another agent. Do not modify anything.\n"
        f"Acceptance criteria: {spec.goal}\n"
        "Procedure: 1) list_files on the project and read_file the relevant source and test files; "
        "2) run_pytest on the project directory; 3) judge whether the acceptance criteria are met and nothing "
        "outside the task's scope was changed (test files must not have been edited unless the task says so).\n"
        f"Finish with exactly one JSON object as the last thing in your answer: {VERDICT_SCHEMA}"
    )


def text_for(step: PipelineStep, spec: TaskSpec, feedback: str | None) -> str:
    if step.gate == "testing_verdict":
        return verify_text(spec)
    return implement_text(spec, feedback)
