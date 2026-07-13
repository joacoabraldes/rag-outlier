# -*- coding: utf-8 -*-
"""Auth por API key — header ``X-API-Key`` contra la env ``API_KEYS`` (CSV).

Servicio headless consumido por otra app: sin sesiones ni usuarios, una
key compartida por consumidor. Si ``API_KEYS`` está vacía la auth queda
deshabilitada (solo dev) y se loguea un warning al startup.
"""

from __future__ import annotations

import hmac
import logging

from fastapi import Header, HTTPException

from core.config import API_KEYS

log = logging.getLogger("rag.auth")


def warn_if_disabled() -> None:
    if not API_KEYS:
        log.warning(
            "API_KEYS vacía — el servicio corre SIN autenticación. "
            "Configurala antes de exponerlo."
        )


async def require_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    """FastAPI dependency. 401 si falta o no matchea ninguna key válida."""
    if not API_KEYS:
        return  # auth deshabilitada (dev)
    if x_api_key is None:
        raise HTTPException(status_code=401, detail="Falta el header X-API-Key")
    for key in API_KEYS:
        if hmac.compare_digest(x_api_key, key):
            return
    raise HTTPException(status_code=401, detail="API key inválida")
