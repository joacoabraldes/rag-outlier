# -*- coding: utf-8 -*-
"""Pydantic request/response models for the API."""

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    show_sources: bool = True
    history: Optional[List[HistoryMessage]] = Field(default=None, max_length=20)
    # stream=True responde SSE (igual que el chatbot original); stream=False
    # devuelve un JSON único {answer, sources, meta, followups}.
    stream: bool = True
    # Generación de follow-up questions post-respuesta. Default off: el
    # consumidor decide si quiere pagar el LLM call extra.
    followups: bool = False


class SearchRequest(BaseModel):
    """Retrieval puro — sin LLM. Devuelve chunks + metadata + scores."""

    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=8, ge=1, le=50)
    # Filtro estilo Chroma ($and/$or/$in) — misma sintaxis que produce el
    # filter_extractor. Opcional; se traduce a SQL en core/vectorstore.py.
    where: Optional[Dict[str, Any]] = None
    # Re-rankear con el cross-encoder local y quedarse con rerank_top_n.
    rerank: bool = True
    rerank_top_n: Optional[int] = Field(default=None, ge=1, le=50)
    # Extraer filtros de metadata desde la query con el LLM rápido (archivo/
    # fecha/sección/tema). Se ignora si ya se pasó ``where`` explícito.
    auto_filter: bool = False


class ReindexRequest(BaseModel):
    """Opciones de la corrida incremental (POST /reindex)."""

    force: bool = False          # reprocesar todo ignorando el manifest
    skip_tags: bool = False      # sin topic tags (sin LLM calls, más rápido)
    skip_sections: bool = False  # sin clasificación de secciones
