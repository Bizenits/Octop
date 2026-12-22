"""What the company's content check did to calls from this computer, for the page to show.

Kept in memory only. The full list, with appeals, is on the company server.
"""

from __future__ import annotations

import json
import time
from collections import deque
from typing import Any

DLP_HEADER = "X-Mindpool-Dlp"


class DlpNotices:
    def __init__(self) -> None:
        self._items: deque[dict[str, Any]] = deque(maxlen=50)
        self._seq = 0

    def add(self, header: str) -> None:
        """Take the gateway's header; an unreadable one is no reason to fail the call."""
        try:
            found = json.loads(header) if header else []
            items = [
                {"level": str(i["level"]), "rule": str(i["rule"]), "hits": int(i["hits"])}
                for i in found
            ]
        except (ValueError, TypeError, KeyError):
            return
        for item in items:
            if item["level"] == "block":
                continue  # the refused call says so in the conversation
            self._seq += 1
            self._items.append({"seq": self._seq, "ts": int(time.time()), **item})

    def after(self, seq: int) -> dict[str, Any]:
        # A page that is ahead of us was loaded before this instance restarted.
        seq = 0 if seq > self._seq else seq
        return {"last": self._seq, "items": [i for i in self._items if i["seq"] > seq]}
