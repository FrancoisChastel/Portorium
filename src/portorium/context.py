"""Process-wide collaborators that request handlers need."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, Request

from portorium.auth.keys import PlatformKeys
from portorium.settings import Settings


@dataclass(frozen=True, slots=True)
class AppContext:
    settings: Settings
    keys: PlatformKeys
    http: httpx.Client


def get_context(request: Request) -> AppContext:
    context: AppContext = request.app.state.context
    return context


ContextDep = Annotated[AppContext, Depends(get_context)]
