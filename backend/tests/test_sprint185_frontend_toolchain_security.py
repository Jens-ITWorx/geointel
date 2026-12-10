from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]

# Lowest audited vite release. Patch/minor bumps from `npm audit fix` inside the
# same major are expected and must not red the suite; a downgrade below the
# audited floor or a jump to another major must.
VITE_AUDITED_FLOOR = (7, 3, 6)


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.lstrip("^~").split("-", 1)[0].split("."))


def test_frontend_toolchain_stays_on_audited_vite_and_node_versions() -> None:
    package = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "frontend" / "package-lock.json").read_text(encoding="utf-8"))

    assert package["engines"]["node"] == "^20.19.0 || >=22.12.0"
    assert package["devDependencies"]["@vitejs/plugin-react"] == "^5.2.0"

    vite_range = package["devDependencies"]["vite"]
    assert vite_range.startswith("^"), vite_range
    declared = _version(vite_range)
    locked = _version(lock["packages"]["node_modules/vite"]["version"])
    # The declared range and the lockfile stay on the audited major and floor.
    assert declared[0] == VITE_AUDITED_FLOOR[0] and declared >= VITE_AUDITED_FLOOR
    assert locked[0] == VITE_AUDITED_FLOOR[0] and locked >= VITE_AUDITED_FLOOR
    # The lockfile must actually satisfy the caret range in package.json.
    assert locked[0] == declared[0] and locked >= declared

    assert lock["packages"]["node_modules/esbuild"]["version"] == "0.28.1"
