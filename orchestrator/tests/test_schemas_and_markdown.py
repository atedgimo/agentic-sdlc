import pytest
from pydantic import ValidationError

from asdlc_orchestrator import gates
from asdlc_orchestrator.markdown import parse_feature_markdown
from asdlc_orchestrator.models import TaskSpec
from asdlc_orchestrator.schemas import ADR, Plan, Spec, schema_text
from tests.fakes import ADR as ADR_DOC, PLAN, SPEC


def test_schemas_accept_the_fixtures_and_reject_missing_fields():
    assert Spec.model_validate(SPEC).acceptance_criteria[0].id == "AC-1"
    assert ADR.model_validate(ADR_DOC).interfaces[0].name == "power"
    assert Plan.model_validate(PLAN).tasks[1].depends_on == ["T1"]
    with pytest.raises(ValidationError):
        Spec.model_validate({**SPEC, "acceptance_criteria": []})
    with pytest.raises(ValidationError):
        ADR.model_validate({**ADR_DOC, "options": [ADR_DOC["options"][0]]})  # need ≥ 2 options
    with pytest.raises(ValidationError):
        Plan.model_validate({"tasks": PLAN["tasks"] * 2})  # max 3
    with pytest.raises(ValidationError):
        Plan.model_validate({"tasks": [{**PLAN["tasks"][0], "files_allowed": []}]})
    assert '"acceptance_criteria"' in schema_text("spec") and len(schema_text("plan")) < 6000


def test_parse_last_json_with_required_key():
    text = 'prose {"tasks": 1} more {"verdict": "pass"} end'
    assert gates.parse_last_json(text, "verdict") == {"verdict": "pass"}
    assert gates.parse_last_json(text, "tasks") == {"tasks": 1}
    assert gates.parse_last_json(text, "nope") is None


def test_feature_markdown_front_matter_and_heading_fallback():
    md = """---
title: Add power and sqrt
project: sample-project
constraints:
  - no new dependencies
out_of_scope: [a CLI]
acceptance_hints: |
  power(2, 10) == 1024
  sqrt(-1) raises ValueError
---
The calculator needs **power** and **sqrt** with validation.
"""
    fr = parse_feature_markdown(md, source_ref="requests/x.md")
    assert fr.title == "Add power and sqrt" and fr.project == "sample-project" and fr.source == "file"
    assert fr.constraints == ["no new dependencies"] and fr.out_of_scope == ["a CLI"]
    assert fr.acceptance_hints == ["power(2, 10) == 1024", "sqrt(-1) raises ValueError"]
    assert fr.description.startswith("The calculator needs")
    fr2 = parse_feature_markdown("# Only a heading\n\nSome body text that is long enough.")
    assert fr2.title == "Only a heading" and fr2.description == "Some body text that is long enough."
    with pytest.raises(ValidationError):
        parse_feature_markdown("no title, too short")


def test_taskspec_derivation():
    s = TaskSpec(request=parse_feature_markdown("# A feature title\n\nA description long enough for the model."))
    assert s.goal == "A feature title" and s.pipeline == "feature"
    assert TaskSpec(goal="x").pipeline == "code"
    with pytest.raises(ValidationError):
        TaskSpec()
