---
title: Add power and sqrt to the calculator
project: sample-project
constraints:
  - no new third-party dependencies (the standard library is fine)
  - keep the existing functions and their behaviour unchanged
out_of_scope:
  - a command-line interface
  - complex numbers
acceptance_hints:
  - power(2, 10) == 1024 and power(2, -1) == 0.5
  - sqrt(9) == 3.0; sqrt(-1) raises ValueError
  - every new function has tests in its own test file
---
The calculator module (`calc.py`) currently offers add, subtract, multiply and divide.
Users also need **exponentiation** and **square roots**.

`power(base, exponent)` should accept ints and floats, including negative and fractional
exponents. `sqrt(x)` should return a float and refuse negative input with a clear
`ValueError`, consistent with how `divide` refuses division by zero today.
