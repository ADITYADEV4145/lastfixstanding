"""Digest of an application's source. Standard library only: its text also runs in sandboxes.

It equals `sha256sum` over the sorted source files, hashed again, so anyone can repeat it.
Left out: version control, virtual environments, tool caches, bytecode and database files.
Links are refused, because a link's target could change without changing the digest.
"""

import hashlib
import os
import re
import sys

SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"}
SKIP_FILES = re.compile(r"\.pyc$|\.db(-wal|-shm|-journal)?$")


def tree_digest(root: str) -> str:
    names = []

    def fail(error: OSError) -> None:
        raise error

    for folder, dirs, files in os.walk(root, onerror=fail):
        for name in dirs + files:
            path = os.path.join(folder, name)
            if os.path.islink(path) and name not in SKIP_DIRS:
                raise OSError(f"symbolic link at {path}")
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            path = os.path.join(folder, name)
            if not os.path.isfile(path):
                raise OSError(f"{path} is not a regular file")
            if not SKIP_FILES.search(name):
                names.append(os.path.relpath(path, root).replace(os.sep, "/"))
    total = hashlib.sha256()
    for name in sorted(names, key=os.fsencode):
        with open(os.path.join(root, name), "rb") as handle:
            content = hashlib.file_digest(handle, "sha256").hexdigest()
        total.update(f"{content}  ./".encode() + os.fsencode(name) + b"\n")
    return total.hexdigest()


if __name__ == "__main__":
    print(tree_digest(sys.argv[1]))
