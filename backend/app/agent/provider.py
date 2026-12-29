"""One quota-aware model client for the CLI and streaming API."""
import asyncio
import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import groq
from langchain_groq import ChatGroq
from langgraph.config import get_stream_writer

from app.config import settings

log = logging.getLogger(__name__)
OUTPUT_TOKENS = 1024


def model_client() -> ChatGroq:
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
    waited: int = 0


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
            if budget.retries >= 2 or budget.waited + delay > 60:
                raise ModelUnavailable("rate_limit", f"The AI service is busy. Try again in {delay} seconds.") from exc
            writer = get_stream_writer()
            for seconds in range(delay, 0, -1):
                writer({"status": f"AI service busy. Retrying in {seconds}s"})
                await asyncio.sleep(1)
            budget.waited += delay
            budget.retries += 1
            writer({"status": "Retrying your question"})
            continue
        except groq.APITimeoutError as exc:
            raise ModelUnavailable("timeout", "The AI took too long to reply. Try again in this chat.") from exc
        except groq.APIConnectionError as exc:
            raise ModelUnavailable("connection", "The AI service did not respond. Please retry.") from exc
        usage = getattr(result["raw"], "usage_metadata", None)
        if usage:
            log.info("Planner tokens input=%d output=%d", usage["input_tokens"], usage["output_tokens"])
        return result["parsed"]
