"""Local reference API: synthetic data and scripted proposals only."""
from pathlib import Path
from typing import Annotated, Literal
import os
from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from .engine import Engine, IDENTITIES, Principal, RuleError
from .models import Confirmation, Proposal
from .scenarios import SCENARIOS, run_scenario


def create_app(db_path=None, *, clock=None):
    engine = Engine(Path(db_path or os.environ.get("DEMO_DB_PATH", ".demo-data/state.sqlite")), clock=clock)
    app = FastAPI(title="Reliable LLM workflows — offline reference", version="1.0.0")
    app.state.engine = engine

    def identity(token: Annotated[str | None, Header(alias="X-Demo-Token")] = None):
        if token not in IDENTITIES:
            raise RuleError(401, "demo_identity_required")
        return IDENTITIES[token]

    @app.exception_handler(RuleError)
    def rule_error(request: Request, error: RuleError):
        return JSONResponse({"error": error.code}, status_code=error.status)

    @app.get("/api/state")
    def read_state(principal: Annotated[Principal, Depends(identity)]):
        return engine.state(principal)

    @app.post("/api/confirmations", status_code=201)
    def confirm(data: Confirmation, principal: Annotated[Principal, Depends(identity)]):
        return engine.confirm(principal, data)

    @app.post("/api/proposals")
    def propose(proposal: Proposal, principal: Annotated[Principal, Depends(identity)],
                key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=120, pattern=r"^[A-Za-z0-9_-]+$")],
                outcome: Annotated[Literal["success", "uncertain"], Header(alias="X-Demo-Outcome")] = "success"):
        status, body = engine.execute(principal, proposal, key, outcome)
        return JSONResponse(body, status_code=status)

    @app.get("/health")
    def health():
        return {"status": "ok", "mode": "synthetic_reference", "live_model_calls": False}

    @app.get("/api/scenarios")
    def scenarios():
        return SCENARIOS

    @app.post("/api/scenarios/{case_id}/run")
    def run_case(case_id: str):
        return run_scenario(case_id)

    static = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static), name="static")

    @app.get("/", include_in_schema=False)
    def home():
        return FileResponse(static / "index.html")

    return app
