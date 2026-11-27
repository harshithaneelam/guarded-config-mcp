"""MOCK SaaS configuration API as a FastAPI app. Not a real product.

It exists only to exercise the guards in this project. Every create_app() call
builds its own in-memory store, so two apps never share state.
"""

import copy
import threading
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictInt


def default_seed() -> dict:
    """MOCK fixture data: {tenant_id: {key: {"value": ..., "version": int}}}."""
    return {
        "acme": {
            "leave.annual_days": {"value": 24, "version": 1},
            "payroll.cutoff_day": {"value": 25, "version": 1},
            "approvals.chain": {"value": ["manager", "hr"], "version": 1},
        },
        "emptyco": {},
    }


def is_int(value: Any) -> bool:
    """True for ints; False for bools, which Python treats as ints."""
    return isinstance(value, int) and not isinstance(value, bool)


def valid_annual_days(value: Any) -> bool:
    return is_int(value) and 0 <= value <= 60


def valid_cutoff_day(value: Any) -> bool:
    return is_int(value) and 1 <= value <= 28


def valid_approval_chain(value: Any) -> bool:
    return (
        isinstance(value, list)
        and 1 <= len(value) <= 5
        and all(isinstance(item, str) and item.strip() != "" for item in value)
        and len(set(value)) == len(value)
    )


# The only keys the MOCK API accepts, each with its validation function.
VALIDATORS = {
    "leave.annual_days": valid_annual_days,
    "payroll.cutoff_day": valid_cutoff_day,
    "approvals.chain": valid_approval_chain,
}


class PutBody(BaseModel):
    value: Any
    expected_version: StrictInt


def check_caller(tenant_id: str, request: Request) -> None:
    """MOCK caller identity. Runs as a dependency, so before the handler's 404 checks."""
    caller = request.headers.get("X-Mock-Tenant")
    if caller is None:
        raise HTTPException(status_code=401, detail="missing X-Mock-Tenant header")
    if caller != tenant_id:
        raise HTTPException(status_code=403, detail="tenant mismatch")


def create_app(seed: dict | None = None) -> FastAPI:
    # Deep copy so the caller's dict (and any other app given it) is never mutated.
    store = copy.deepcopy(seed if seed is not None else default_seed())
    lock = threading.Lock()
    app = FastAPI(title="MOCK SaaS configuration API")

    @app.middleware("http")
    async def mark_as_mock(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Mock"] = "true"
        return response

    def tenant_settings(tenant_id: str) -> dict:
        if tenant_id not in store:
            raise HTTPException(status_code=404, detail="unknown tenant")
        return store[tenant_id]

    @app.get("/tenants/{tenant_id}/settings", dependencies=[Depends(check_caller)])
    def list_settings(tenant_id: str):
        settings = tenant_settings(tenant_id)
        return [{"key": key, **settings[key]} for key in sorted(settings)]

    @app.get("/tenants/{tenant_id}/settings/{key}", dependencies=[Depends(check_caller)])
    def get_setting(tenant_id: str, key: str):
        settings = tenant_settings(tenant_id)
        if key not in settings:
            raise HTTPException(status_code=404, detail="unknown key")
        return {"key": key, **settings[key]}

    @app.put("/tenants/{tenant_id}/settings/{key}", dependencies=[Depends(check_caller)])
    def put_setting(tenant_id: str, key: str, body: PutBody):
        settings = tenant_settings(tenant_id)
        if key not in VALIDATORS:
            raise HTTPException(status_code=404, detail="unknown key")
        if not VALIDATORS[key](body.value):
            raise HTTPException(status_code=422, detail="invalid value")
        with lock:  # compare-and-set: the version check and the write happen together
            current = settings[key]["version"] if key in settings else 0
            if body.expected_version != current:
                return JSONResponse(
                    status_code=409,
                    content={"detail": "version_conflict", "current_version": current},
                )
            settings[key] = {"value": body.value, "version": current + 1}
            return {"key": key, **settings[key]}

    return app
