"""FundLens API — FastAPI application entry point."""

from contextlib import asynccontextmanager
from typing import AsyncGenerator

import structlog
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.errors import register_error_handlers
from app.logging_config import configure_logging
from app.routers import compare, data, funds, health

configure_logging(settings.log_level)
logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    logger.info("fundlens_api_starting", environment=settings.app_env)
    if settings.app_env == "production" and "*" in settings.cors_origin_list:
        logger.warning("cors_open_to_any_website", hint="set CORS_ORIGINS to your web app address")
    yield
    logger.info("fundlens_api_shutdown")


app = FastAPI(
    title="FundLens API",
    description="Mutual fund evaluation API for Indian investors. All features free, no paywall.",
    version="0.1.0",
    lifespan=lifespan,
)

# The API has no logins or cookies, so credentials are never needed. Browsers also refuse
# credentials together with "*", so leaving them off keeps both settings valid.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)

register_error_handlers(app)

app.include_router(health.router)
app.include_router(funds.router)
app.include_router(compare.router)
app.include_router(data.router)
