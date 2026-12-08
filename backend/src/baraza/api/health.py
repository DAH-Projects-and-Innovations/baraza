import asyncio

import httpx
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy import text

from baraza import __version__
from baraza.config import get_settings
from baraza.db.session import DatabaseDep

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str | bool]:
    settings = get_settings()
    return {
        "status": "ok",
        "version": __version__,
        "llm_is_external": settings.llm_is_external,
    }


@router.get("/ready")
async def ready(database: DatabaseDep) -> JSONResponse:
    settings = get_settings()

    async def postgres() -> str:
        try:
            async with asyncio.timeout(2), database.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            return "ok"
        except Exception:
            return "unavailable"

    async def redis() -> str:
        try:
            async with asyncio.timeout(2), Redis.from_url(settings.redis_url) as client:
                await client.ping()
            return "ok"
        except Exception:
            return "unavailable"

    async def llm() -> str:
        try:
            async with asyncio.timeout(2), httpx.AsyncClient() as client:
                response = await client.get(
                    settings.llm_base_url.rstrip("/") + "/models",
                    headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                )
                response.raise_for_status()
            return "ok"
        except Exception:
            return "unavailable"

    probes = {"database": postgres(), "redis": redis()}
    if settings.readiness_check_llm:
        probes["llm"] = llm()
    checks = dict(zip(probes, await asyncio.gather(*probes.values()), strict=True))
    healthy = all(value == "ok" for value in checks.values())
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ready" if healthy else "unavailable", "checks": checks},
    )
