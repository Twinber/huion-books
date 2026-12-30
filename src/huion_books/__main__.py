"""Allow running `python -m huion_books`."""
from __future__ import annotations

from huion_books.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
