# -*- coding: utf-8 -*-
"""Shared retry decorator for non-streaming OpenAI calls.

The streaming path (`stream_chat`) does NOT use this — retrying mid-SSE
would resend a partial response to the client and break the UX. Use this
only for short, idempotent LLM calls (router, filter_extractor, rewriter,
followups, topic extraction).
"""

from __future__ import annotations

import logging

from openai import (
    APIConnectionError,
    APITimeoutError,
    InternalServerError,
    RateLimitError,
)
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

log = logging.getLogger("rag.retries")

_RETRYABLE = (
    RateLimitError,
    APITimeoutError,
    APIConnectionError,
    InternalServerError,
)


def openai_retry(stop_attempts: int = 3):
    """Return a tenacity decorator configured for OpenAI transient errors.

    Works on both sync and async callables. Backoff starts at 0.5s and
    grows exponentially with jitter, capped at 8s.
    """
    return retry(
        stop=stop_after_attempt(stop_attempts),
        wait=wait_exponential_jitter(initial=0.5, max=8),
        retry=retry_if_exception_type(_RETRYABLE),
        before_sleep=before_sleep_log(log, logging.WARNING),
        reraise=True,
    )
