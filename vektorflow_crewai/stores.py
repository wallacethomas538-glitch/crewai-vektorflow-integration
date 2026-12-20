"""Persistence backends for workflow run records.

``LocalRunStore`` is the default and works entirely offline. ``SupabaseRunStore``
is an optional free-tier Supabase REST adapter implemented with ``httpx``; it
never falls back to a paid service and reads credentials only from the caller
(or environment variables resolved by the application).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from typing import Any, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
import httpx

from .errors import AdapterError


_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,100}$")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RunRecord(BaseModel):
    """Serializable state of one workflow execution."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    workflow: str
    workflow_version: str = "0.1.0"
    status: Literal["queued", "running", "succeeded", "failed"] = "queued"
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    steps: list[dict[str, Any]] = Field(default_factory=list)
    final_output: Any = None
    error: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_s: float | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RunStore(Protocol):
    """Minimal persistence contract used by the adapter and jobs API."""

    def save(self, record: RunRecord) -> None: ...

    def get(self, run_id: str) -> RunRecord | None: ...

    def list_runs(self, limit: int = 50) -> list[RunRecord]: ...


class LocalRunStore:
    """One JSON file per run under ``path`` (atomic rename, thread-safe)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    @staticmethod
    def _validate_run_id(run_id: str) -> str:
        if not _RUN_ID.fullmatch(run_id):
            raise AdapterError(f"invalid run_id: {run_id!r}")
        return run_id

    def _file(self, run_id: str) -> Path:
        return self.path / f"{self._validate_run_id(run_id)}.json"

    def save(self, record: RunRecord) -> None:
        target = self._file(record.run_id)
        tmp = target.with_suffix(f".{uuid4().hex}.tmp")
        payload = record.model_dump(mode="json")
        with self._lock:
            tmp.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            tmp.replace(target)

    def get(self, run_id: str) -> RunRecord | None:
        target = self._file(run_id)
        with self._lock:
            if not target.exists():
                return None
            raw = json.loads(target.read_text(encoding="utf-8"))
        return RunRecord.model_validate(raw)

    def list_runs(self, limit: int = 50) -> list[RunRecord]:
        records: list[RunRecord] = []
        with self._lock:
            files = sorted(
                self.path.glob("*.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for file in files[: max(0, limit)]:
                try:
                    records.append(
                        RunRecord.model_validate_json(file.read_text(encoding="utf-8"))
                    )
                except Exception:
                    continue
        return records


class SupabaseRunStore:
    """Free-tier Supabase REST store for run records.

    Expected table (create in the Supabase SQL editor of a free project):

        create table if not exists workflow_runs (
          run_id text primary key,
          workflow text not null,
          status text not null,
          created_at timestamptz not null,
          data jsonb not null
        );

    Credentials are supplied by the caller (for example from environment
    variables kept out of the repo). This is a thin REST contract; it has only
    been verified against a loopback mock in tests, not a live Supabase project.
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        table: str = "workflow_runs",
        client: httpx.Client | None = None,
        timeout: float = 15.0,
    ) -> None:
        if not base_url or not api_key:
            raise AdapterError("SupabaseRunStore requires base_url and api_key")
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.table = table
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout)
        self._headers = {
            "apikey": api_key,
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Prefer": "resolution=merge-duplicates,return=representation",
        }

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _url(self, suffix: str = "") -> str:
        return f"{self.base_url}/rest/v1/{self.table}{suffix}"

    def save(self, record: RunRecord) -> None:
        payload = {
            "run_id": record.run_id,
            "workflow": record.workflow,
            "status": record.status,
            "created_at": record.created_at.isoformat(),
            "data": record.model_dump(mode="json"),
        }
        response = self._client.post(
            self._url("?on_conflict=run_id"),
            headers=self._headers,
            json=payload,
        )
        if response.status_code >= 400:
            raise AdapterError(
                f"Supabase save failed ({response.status_code}): {response.text[:300]}"
            )

    def get(self, run_id: str) -> RunRecord | None:
        response = self._client.get(
            self._url(f"?run_id=eq.{run_id}&select=data"),
            headers=self._headers,
        )
        if response.status_code >= 400:
            raise AdapterError(
                f"Supabase get failed ({response.status_code}): {response.text[:300]}"
            )
        rows = response.json()
        if not rows:
            return None
        return RunRecord.model_validate(rows[0]["data"])

    def list_runs(self, limit: int = 50) -> list[RunRecord]:
        response = self._client.get(
            self._url(
                f"?select=data&order=created_at.desc&limit={max(0, int(limit))}"
            ),
            headers=self._headers,
        )
        if response.status_code >= 400:
            raise AdapterError(
                f"Supabase list failed ({response.status_code}): "
                f"{response.text[:300]}"
            )
        return [
            RunRecord.model_validate(row["data"])
            for row in response.json()
            if isinstance(row, dict) and "data" in row
        ]
