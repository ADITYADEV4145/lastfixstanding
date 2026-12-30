"""Change the product's name where people read it: scripts/rename_product.py OLD NEW [--dry-run]

Identifiers stay as they are: the package, the commands, the variables, the names of sandboxes and
everything else that contains the old name in another spelling or as part of a longer word.
docs/agents/harden.md lists them.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# The owner's text, and three files that need the old name to explain or test this command.
LEFT_ALONE = frozenset(
    {
        "docs/FORKCAST_SPEC.md",
        "docs/agents/harden.md",
        "scripts/rename_product.py",
        "tests/unit/test_rename_product.py",
    }
)
MAX_BYTES = 2_000_000


def pattern(old: str) -> re.Pattern[str]:
    """The name as a word of its own, not as part of an address, a file or an identifier."""
    return re.compile(rf"(?<![\w/@-]){re.escape(old)}(?![\w/@-]|\.\w)")


def tracked(root: Path) -> list[Path]:
    listed = subprocess.run(  # noqa: S603
        ["git", "-C", str(root), "ls-files", "-z"],  # noqa: S607
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout
    return [root / name for name in listed.decode().split("\0") if name]


def rename(root: Path, old: str, new: str, *, write: bool) -> dict[str, int]:
    """How often the name was found, by file. A name that appears nowhere changes nothing."""
    wanted, found = pattern(old), {}
    for path in tracked(root):
        name = path.relative_to(root).as_posix()
        if name in LEFT_ALONE or path.is_symlink() or not path.is_file():
            continue
        raw = path.read_bytes()
        if len(raw) > MAX_BYTES or b"\0" in raw:
            continue
        try:
            text, count = wanted.subn(lambda _: new, raw.decode())
        except UnicodeDecodeError:
            continue
        if count:
            found[name] = count
            if write:
                path.write_bytes(text.encode())
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scripts/rename_product.py")
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("--dry-run", action="store_true", help="list the places and change nothing")
    args = parser.parse_args(argv)
    # Quotes, brackets and the like would break the code around some of these places.
    if not re.fullmatch(r"\w[\w .-]{0,38}\w", args.new) or not args.old.strip():
        print("The new name may hold letters, digits, spaces, dots and dashes.", file=sys.stderr)
        return 2
    found = rename(ROOT, args.old, args.new, write=not args.dry_run)
    for name, count in found.items():
        print(f"{count:4} {name}")
    done = "would change" if args.dry_run else "changed"
    print(f"{done} {sum(found.values())} places in {len(found)} files")
    if found and not args.dry_run:
        print("Now run the checks, look at pages and pictures, and build the pages again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
