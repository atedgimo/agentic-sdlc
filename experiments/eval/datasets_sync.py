"""Push experiments/datasets/*.yaml into Langfuse datasets (asdlc/<family>)."""

from __future__ import annotations

import sys

from langfuse import Langfuse

from .datasets import load_all


def main() -> int:
    items = load_all()
    counts = datasets_sync(Langfuse(), items)
    for name, n in counts.items():
        print(f"{name:<16} {n} item(s)")
    return 0


def datasets_sync(lf: Langfuse, items):  # small indirection so tests can pass a fake client
    from .datasets import sync

    return sync(lf, items)


if __name__ == "__main__":
    sys.exit(main())
