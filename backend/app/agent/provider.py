"""One quota-aware model client for the CLI and streaming API."""
import asyncio
import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from random import uniform

import groq
import httpx2
from langchain_core.exceptions import (
    ContextOverflowError,
    ModelConnectionError,
    ModelError,
    ModelRateLimitError,
    ModelTimeoutError,
)
from langchain_core.language_models import BaseChatModel
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_google_genai.chat_models import ChatGoogleGenerativeAIError, GoogleAPIError
from langchain_groq import ChatGroq
from langgraph.config import get_stream_writer

from app.config import settings

log = logging.getLogger(__name__)
OUTPUT_TOKENS = 1024
MAX_PLANNER_RETRIES = 2
GEMINI_UNAVAILABLE_WAIT_BUDGET = 8


def model_client() -> BaseChatModel:
    if settings.uses_gemini:
        key = settings.gemini_api_key
        if not key or not key.get_secret_value().strip():
            raise RuntimeError("Set GEMINI_API_KEY in backend/.env before starting the agent.")
        # Gemini counts the first attempt toward max_retries. DemoPay handles backoff.
        return ChatGoogleGenerativeAI(
            model=settings.llm_model, api_key=key, vertexai=False, use_interactions_api=False,
            max_tokens=OUTPUT_TOKENS, max_retries=1, timeout=35, disable_streaming=True, thinking_level="low",
        )
    key = settings.groq_api_key
    if not key or not key.get_secret_value().strip():
        raise RuntimeError("Set GROQ_API_KEY in backend/.env before starting the agent.")
    return ChatGroq(model=settings.llm_model, api_key=key.get_secret_value(), temperature=0,
                    max_tokens=OUTPUT_TOKENS, max_retries=0, timeout=35, disable_streaming=True, reasoning_effort="low")


class ModelUnavailable(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        log.warning("planner_unavailable code=%s", code)


def retry_delay(value: str | None, fallback: int) -> int:
    if not value:
        return fallback
    try:
        return max(1, math.ceil(float(value)))
    except (ValueError, OverflowError):
        try:
            return max(1, math.ceil((parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()))
        except (TypeError, ValueError, OverflowError):
            return fallback


@dataclass
class RetryBudget:
    retries: int = 0
    waited: float = 0


def gemini_quota(payload: object) -> tuple[bool, str | None]:
    """Read Google's daily-quota and retry hints without exposing the error body."""
    if not isinstance(payload, dict):
        return False, None
    error = payload.get("error", payload)
    details = error.get("details") if isinstance(error, dict) else None
    if not isinstance(details, list):
        return False, None

    daily, delay = False, None
    for detail in details:
        if not isinstance(detail, dict):
            continue
        if detail.get("@type") == "type.googleapis.com/google.rpc.RetryInfo":
            value = detail.get("retryDelay")
            if isinstance(value, str):
                delay = value.removesuffix("s")
        violations = detail.get("violations")
        if detail.get("@type") == "type.googleapis.com/google.rpc.QuotaFailure" and isinstance(violations, list):
            for violation in violations:
                if isinstance(violation, dict):
                    quota = f"{violation.get('quotaId', '')} {violation.get('quotaMetric', '')}"
                    daily |= "perday" in quota.casefold().replace("_", "")
    return daily, delay


async def _wait_for_retry(delay: int, budget: RetryBudget, cause: Exception) -> None:
    if budget.retries >= MAX_PLANNER_RETRIES or budget.waited + delay > 60:
        raise ModelUnavailable("rate_limit", f"The AI service is busy. Try again in {delay} seconds.") from cause
    writer = get_stream_writer()
    for seconds in range(delay, 0, -1):
        writer({"status": f"AI service busy. Retrying in {seconds}s"})
        await asyncio.sleep(1)
    budget.waited += delay
    budget.retries += 1
    writer({"status": "Retrying your question"})


async def _retry_gemini_unavailable(exc: GoogleAPIError, budget: RetryBudget) -> None:
    headers = getattr(exc.response, "headers", None) or {}
    backoff = 2 ** budget.retries
    delay = max(backoff, retry_delay(headers.get("retry-after"), backoff)) + uniform(0, 0.25)
    if budget.retries >= MAX_PLANNER_RETRIES or budget.waited + delay > GEMINI_UNAVAILABLE_WAIT_BUDGET:
        log.warning("planner_gemini_unavailable status=503 retries=%d", budget.retries)
        raise ModelUnavailable("provider", "The AI service is temporarily unavailable. Try again in this chat.") from exc

    writer = get_stream_writer()
    writer({"status": "AI service temporarily unavailable. Retrying your question shortly."})
    await asyncio.sleep(delay)
    budget.waited += delay
    budget.retries += 1
    writer({"status": "Retrying your question"})


async def request_plan(planner, messages, budget: RetryBudget):
    while True:
        try:
            result = await planner.ainvoke(messages)
        except groq.APIStatusError as exc:
            if exc.status_code == 413 or (exc.status_code == 400 and "context_length" in str(exc)):
                raise ModelUnavailable("context_limit", "This request is too long. Try a shorter question in a new chat.") from exc
            if exc.status_code != 429:
                # Never log the response body: it may include an entire generated plan.
                error = exc.body if isinstance(exc.body, dict) else {}
                if isinstance(error.get("error"), dict):
                    error = error["error"]
                if exc.status_code == 400 and error.get("code") == "json_validate_failed":
                    # The planner already allows one schema repair. Never reuse
                    # the rejected generation or its proposed action.
                    log.warning("planner_provider_rejected_schema")
                    return None
                log.warning("planner_request_failed status=%d", exc.status_code)
                raise ModelUnavailable("provider", "The AI service could not process that question. Please retry.") from exc
            delay = retry_delay(exc.response.headers.get("retry-after"), 2 ** (budget.retries + 1))
            await _wait_for_retry(delay, budget, exc)
            continue
        except ModelRateLimitError as exc:
            cause = exc.__cause__
            daily, hint = gemini_quota(getattr(cause, "details", None))
            if daily:
                raise ModelUnavailable("rate_limit", "The AI service reached its daily limit. Try again after the quota resets.") from exc
            headers = getattr(getattr(cause, "response", None), "headers", None) or {}
            delay = retry_delay(headers.get("retry-after") or hint, 2 ** (budget.retries + 1))
            await _wait_for_retry(delay, budget, exc)
            continue
        except ContextOverflowError as exc:
            raise ModelUnavailable("context_limit", "This request is too long. Try a shorter question in a new chat.") from exc
        except (groq.APITimeoutError, ModelTimeoutError, httpx2.TimeoutException) as exc:
            raise ModelUnavailable("timeout", "The AI took too long to reply. Try again in this chat.") from exc
        except (groq.APIConnectionError, ModelConnectionError, httpx2.NetworkError, httpx2.ProtocolError) as exc:
            raise ModelUnavailable("connection", "The AI service did not respond. Please retry.") from exc
        except (ModelError, ChatGoogleGenerativeAIError) as exc:
            if isinstance(exc, GoogleAPIError) and exc.code == 503:
                await _retry_gemini_unavailable(exc, budget)
                continue
            raise ModelUnavailable("provider", "The AI service could not process that question. Please retry.") from exc
        usage = getattr(result["raw"], "usage_metadata", None)
        if usage:
            log.info("Planner tokens input=%d output=%d", usage["input_tokens"], usage["output_tokens"])
        return result["parsed"]
