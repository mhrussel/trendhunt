"""Web app and JSON API. Run with: trendhunt serve  (or uvicorn trendhunt.web:app)."""

from __future__ import annotations

import asyncio
import secrets
import time
import uuid
from importlib import resources

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from . import __version__
from .agent import ResearchAgent
from .analysis import landed_cost
from .browser import Fetcher
from .config import get_settings
from .tools import Toolbox

app = FastAPI(title="TrendHunt", version=__version__)
settings = get_settings()
JOBS: dict[str, dict] = {}
MAX_JOBS = 200
RESEARCH_SLOTS = asyncio.Semaphore(2)


def require_token(authorization: str = Header(default="")) -> None:
    if not settings.api_token:
        return
    expected = f"Bearer {settings.api_token}"
    if not secrets.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Missing or wrong API token")


class SearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=200)
    sources: list[str] | None = None
    group: str | None = Field(default=None, pattern="^(retail|wholesale)$")
    limit: int = Field(default=15, ge=1, le=30)


class PriceIn(BaseModel):
    url: str = Field(max_length=2000)


class CostIn(BaseModel):
    unit_price: float = Field(gt=0)
    unit_currency: str = "CNY"
    quantity: int = Field(default=100, ge=1)
    shipping_per_kg: float = 0
    weight_kg_per_unit: float = 0
    shipping_total: float = 0
    duty_pct: float = 0
    other_costs: float = 0
    target_margin_pct: float = 30
    platform_fee_pct: float = 0


class ResearchIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    language: str = Field(default="bn", pattern="^(bn|en)$")


async def _toolbox_call(fn):
    async with Fetcher(settings) as fetcher:
        return await fn(Toolbox(settings, fetcher))


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
    return resources.files("trendhunt").joinpath("static/index.html").read_text(encoding="utf-8")


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True, "version": __version__, "browser": settings.browser, "llm": settings.llm_provider}


@app.get("/api/sources", dependencies=[Depends(require_token)])
async def api_sources() -> dict:
    return await _toolbox_call(lambda tb: tb.t_list_sources())


@app.post("/api/search", dependencies=[Depends(require_token)])
async def api_search(body: SearchIn) -> dict:
    return await _toolbox_call(lambda tb: tb.t_search_marketplaces(body.query, body.sources, body.limit, body.group))


@app.post("/api/price", dependencies=[Depends(require_token)])
async def api_price(body: PriceIn) -> dict:
    return await _toolbox_call(lambda tb: tb.run("read_product_page", {"url": body.url}))


@app.get("/api/trends", dependencies=[Depends(require_token)])
async def api_trends(geo: str = "BD") -> dict:
    if len(geo) != 2 or not geo.isalpha():
        raise HTTPException(400, "geo must be a two-letter country code")
    return await _toolbox_call(lambda tb: tb.t_google_trending(geo))


@app.post("/api/cost", dependencies=[Depends(require_token)])
async def api_cost(body: CostIn) -> dict:
    try:
        lc = landed_cost(body.unit_price, body.unit_currency, body.quantity, settings.home_currency,
                         settings.fx_to_usd, shipping_total=body.shipping_total,
                         shipping_per_kg=body.shipping_per_kg, weight_kg_per_unit=body.weight_kg_per_unit,
                         duty_pct=body.duty_pct, other_costs=body.other_costs,
                         target_margin_pct=body.target_margin_pct, platform_fee_pct=body.platform_fee_pct)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return lc.to_dict()


async def _run_job(job_id: str, body: ResearchIn) -> None:
    job = JOBS[job_id]

    def on_step(step: dict) -> None:
        job["steps"].append({"tool": step["tool"], "input": step["input"]})

    async with RESEARCH_SLOTS:
        job["status"] = "running"
        try:
            result = await ResearchAgent(settings, on_step=on_step).run(body.question, body.language)
            job.update(status="done", result=result.to_dict())
        except Exception as e:  # report the failure to the caller instead of losing it
            job.update(status="error", error=f"{type(e).__name__}: {e}"[:500])
        job["finished_at"] = time.time()


@app.post("/api/research", dependencies=[Depends(require_token)])
async def api_research(body: ResearchIn) -> dict:
    if len(JOBS) >= MAX_JOBS:
        for old in sorted(JOBS, key=lambda k: JOBS[k]["created_at"])[: MAX_JOBS // 4]:
            JOBS.pop(old, None)
    job_id = uuid.uuid4().hex
    JOBS[job_id] = {"id": job_id, "status": "queued", "question": body.question, "steps": [],
                    "created_at": time.time()}
    asyncio.create_task(_run_job(job_id, body))
    return {"job_id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_token)])
async def api_job(job_id: str) -> dict:
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "No such job")
    return job
