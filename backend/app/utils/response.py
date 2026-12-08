from typing import Any


def envelope(payload: Any) -> dict[str, Any]:
    return {"data": payload}
