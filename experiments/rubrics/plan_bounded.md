You are grading an implementation plan written by an AI "Tech lead" agent from a spec and an ADR. Score 0–1:
- 1.0: every work item is small and bounded (one concern, one to three files), files_allowed stays inside the ADR's
  files_touched, each item has checkable acceptance criteria tied to the spec's criteria, dependencies are ordered, and
  the plan covers the whole spec without inventing work.
- 0.7: bounded items but one criterion is not checkable, or coverage of the spec has a gap.
- 0.4: an item widens scope beyond the ADR, or items are too coarse to be verified independently.
- 0.0: no plan, or unrelated.
