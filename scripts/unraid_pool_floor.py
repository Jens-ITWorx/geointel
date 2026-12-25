"""Print the minimum free space Unraid keeps on the pool behind a share path.

Unraid's user share layer (``/mnt/user/<share>``) refuses new files once the
pool has less free space than its "Minimum free space" setting. A check that
only looks at free bytes then passes while the copy itself fails.

Prints 0 for a path outside ``/mnt/user`` and for a setting that is absent:
there is no floor then. A setting that cannot be read as a size exits
non-zero, because guessing would hide exactly the failure this prevents.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_UNITS = {"": 1024, "KB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4}


def _settings(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    found = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = re.fullmatch(r'\s*(\w+)\s*=\s*"?([^"]*)"?\s*', line)
        if match:
            found[match.group(1)] = match.group(2).strip()
    return found


def size_bytes(value: str) -> int:
    """A size as Unraid stores it: a bare number counts units of 1024 bytes."""

    if not value:
        return 0
    match = re.fullmatch(r"(\d+)\s*(KB|MB|GB|TB)?", value.upper())
    if match is None:
        raise ValueError(f"unreadable minimum free space {value!r}")
    return int(match.group(1)) * _UNITS[match.group(2) or ""]


def pool_floor_bytes(path: Path, config: Path = Path("/boot/config")) -> int:
    parts = path.parts
    if len(parts) < 4 or parts[1:3] != ("mnt", "user"):
        return 0
    share = _settings(config / "shares" / f"{parts[3]}.cfg")
    floors = [size_bytes(share.get("shareFloor", ""))]
    pool = share.get("shareCachePool", "")
    if pool and share.get("shareUseCache", "no") != "no":
        floors.append(size_bytes(_settings(config / "pools" / f"{pool}.cfg").get("diskShareFloor", "")))
    return max(floors)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: unraid_pool_floor.py <path>", file=sys.stderr)
        return 64
    try:
        print(pool_floor_bytes(Path(argv[1])))
    except (OSError, ValueError) as exc:
        print(f"cannot determine the pool floor: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
