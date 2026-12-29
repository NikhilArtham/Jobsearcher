from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .config import REPO_ROOT


class SeenJobsStore:
    """Tracks previously alerted/processed job IDs with rolling TTL pruning."""

    def __init__(self, path: str | Path = "data/seen_jobs.json", retention_days: int = 30) -> None:
        p = Path(path)
        self.path = p if p.is_absolute() else REPO_ROOT / p
        self.retention_days = retention_days
        self.entries: dict[str, dict[str, Any]] = {}

    def load(self) -> None:
        if not self.path.exists():
            self.entries = {}
            return
        with self.path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            self.entries = data
        else:
            self.entries = {}
        self.prune()

    def prune(self, now: datetime | None = None) -> int:
        cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=self.retention_days)
        removed = 0
        kept: dict[str, dict[str, Any]] = {}
        for job_id, meta in self.entries.items():
            seen_at_raw = meta.get("seen_at") if isinstance(meta, dict) else None
            if not seen_at_raw:
                kept[job_id] = meta
                continue
            try:
                seen_dt = datetime.fromisoformat(seen_at_raw.replace("Z", "+00:00"))
                if seen_dt >= cutoff:
                    kept[job_id] = meta
                else:
                    removed += 1
            except ValueError:
                kept[job_id] = meta
        self.entries = kept
        return removed

    def has(self, job_id: str) -> bool:
        return str(job_id) in self.entries

    def mark(
        self,
        job_id: str,
        *,
        status: str,
        title: str = "",
        company: str = "",
        apply_type: str = "",
        score: float = 0.0,
        now: datetime | None = None,
    ) -> None:
        ts = (now or datetime.now(timezone.utc)).isoformat()
        self.entries[str(job_id)] = {
            "seen_at": ts,
            "status": status,
            "title": title,
            "company": company,
            "apply_type": apply_type,
            "score": score,
        }

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(self.entries, handle, indent=2, sort_keys=True)
            handle.write("\n")
