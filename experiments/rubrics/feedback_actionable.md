You are grading the verdict of an AI "Testing" agent that verified another agent's work. Score 0–1:
- 1.0: the verdict matches the evidence (pytest result and the acceptance criteria), every failure names the test or
  criterion, and feedback_for_coder says exactly what to change — file, function, expected behaviour — with no guessing.
- 0.7: correct verdict, but the feedback is generic or one failure is unnamed.
- 0.4: the verdict is right for the wrong reason, or blames something the Coder did not touch (scope false positive).
- 0.0: wrong verdict.
A correct **pass** verdict needs no feedback: empty or absent feedback_for_coder is right, not a defect — score it on the
verdict and the named evidence alone (1.0 when the verdict matches the evidence).
