"""Application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

import httpx
from fastapi import FastAPI

from portorium.audit import api as audit_api
from portorium.auth import dev_sign_in
from portorium.auth.keys import PlatformKeys
from portorium.auth.report_keys import load_report_keys
from portorium.auth.tokens import TokenVerifier
from portorium.configuration import api as configuration_api
from portorium.console import config_router, console_router
from portorium.context import AppContext
from portorium.db import create_db_engine, create_session_factory
from portorium.decisions import api as decisions_api
from portorium.decisions import policy_api
from portorium.declarations import api as declarations_api
from portorium.error_handlers import register_error_handlers
from portorium.inspections import api as inspections_api
from portorium.inspections.throttle import PerMinute
from portorium.middleware import BodySizeLimitMiddleware, RequestContextMiddleware
from portorium.outcomes import taxonomy_api
from portorium.plugins import api as plugins_api
from portorium.reports import api as reports_api
from portorium.rules import api as rules_api
from portorium.settings import Settings, get_settings
from portorium.statistics import api as statistics_api
from portorium.system_api import router as system_router

logger = logging.getLogger(__name__)

_ROUTERS = (
    system_router,
    config_router,
    rules_api.router,
    policy_api.router,
    taxonomy_api.router,
    configuration_api.router,
    plugins_api.router,
    decisions_api.router,
    declarations_api.router,
    inspections_api.router,
    reports_api.router,
    statistics_api.router,
    audit_api.router,
)


def create_app(
    settings: Settings | None = None, http_client: httpx.Client | None = None
) -> FastAPI:
    """Build the API.

    ``http_client`` is the client used to reach plugins; tests pass one with
    a mock transport. Without it the app creates and owns its own.
    """
    settings = settings or get_settings()
    engine = create_db_engine(settings.database_url)
    keys = PlatformKeys.load(settings)
    report_keys = load_report_keys(settings, keys)
    http = http_client or httpx.Client(follow_redirects=False)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if http_client is None:
            http.close()
        engine.dispose()

    # The interactive documentation is an unauthenticated route, so it is
    # only served where development sign-in is acceptable too.
    documented = settings.env == "development"
    app = FastAPI(
        title="Portorium",
        version=version("portorium"),
        lifespan=lifespan,
        openapi_url="/openapi.json" if documented else None,
        docs_url="/docs" if documented else None,
        redoc_url="/redoc" if documented else None,
    )
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    app.state.token_verifier = TokenVerifier(settings, keys)
    app.state.context = AppContext(
        settings=settings,
        keys=keys,
        http=http,
        report_keys=report_keys,
        suggest_limit=PerMinute(settings.suggest_per_minute),
    )
    register_error_handlers(app)
    for router in _ROUTERS:
        app.include_router(router)
    if settings.offers_dev_sign_in:
        logger.warning(
            "dev_sign_in_enabled",
            extra={"detail": "POST /v1/dev/sign-in gives any role without a password"},
        )
        app.include_router(dev_sign_in.router)
    if settings.console_dir is not None:
        app.include_router(console_router(settings.console_dir))
    # Added last, so outermost: the request id and the 500 fallback wrap everything.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(RequestContextMiddleware)
    return app
