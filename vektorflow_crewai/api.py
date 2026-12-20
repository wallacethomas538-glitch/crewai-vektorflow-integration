"""Optional FastAPI jobs API for VektorFlow workflow runs (free OSS)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from .adapter import VektorFlowAdapter
from .errors import AdapterError
from .stores import RunStore


class RunRequest(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)


def create_app(adapter: VektorFlowAdapter, store: RunStore | None = None):
    """Create a FastAPI app exposing workflow listing and background runs.

    Endpoints:
      GET  /health
      GET  /v1/workflows
      POST /v1/workflows/{workflow}/runs  -> 202 {run_id, status, status_url}
      GET  /v1/runs/{run_id}              -> persisted RunRecord
    """
    try:
        from fastapi import FastAPI, HTTPException
    except Exception as exc:  # pragma: no cover - optional dependency
        raise AdapterError(
            "FastAPI jobs API requires the free fastapi + uvicorn packages"
        ) from exc

    if store is not None and store is not adapter.store:
        adapter.store = store
    run_store = adapter.store
    app = FastAPI(title="VektorFlow crewAI adapter", version=adapter.spec.version)
    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vf-run")

    @app.on_event("shutdown")
    def _shutdown() -> None:  # pragma: no cover - server lifecycle
        executor.shutdown(wait=False, cancel_futures=True)

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "workflow": adapter.spec.name}

    @app.get("/v1/workflows")
    def workflows() -> dict[str, Any]:
        return {
            "workflows": [
                {
                    "name": adapter.spec.name,
                    "version": adapter.spec.version,
                    "description": adapter.spec.description,
                    "agents": [a.id for a in adapter.spec.agents],
                    "steps": [s.id for s in adapter.spec.steps],
                }
            ]
        }

    @app.post("/v1/workflows/{workflow}/runs", status_code=202)
    def create_run(
        workflow: str,
        request: RunRequest,
    ) -> dict[str, Any]:
        if workflow != adapter.spec.name:
            raise HTTPException(status_code=404, detail="workflow not found")
        run_id = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:10]}"
        # Persist the queued record through the adapter store before accepting.
        from .stores import RunRecord

        queued = RunRecord(
            run_id=run_id,
            workflow=adapter.spec.name,
            workflow_version=adapter.spec.version,
            status="queued",
            inputs={**adapter.spec.inputs, **request.inputs},
        )
        run_store.save(queued)
        executor.submit(
            adapter.run,
            request.inputs,
            run_id=run_id,
        )
        return {
            "run_id": run_id,
            "status": "queued",
            "status_url": f"/v1/runs/{run_id}",
        }

    @app.get("/v1/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        record = run_store.get(run_id)
        if record is None:
            raise HTTPException(status_code=404, detail="run not found")
        return record.model_dump(mode="json")

    return app
