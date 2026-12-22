"""Cached, priced and capped calls to the Claude API."""

import hashlib
import json
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import anthropic
from pydantic import BaseModel, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import LlmExtraction

EFFORT = "medium"
MAX_OUTPUT_TOKENS = 16_000
MAX_INPUT_TOKENS = 98_000  # Haiku 5.5 costs five times more above 100,000
WORKERS = 5
INPUT_TOKENS_PER_MINUTE = 400_000  # the account's limit is 500,000


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens. The long rates apply to prompts over 100,000 tokens."""

    input: Decimal
    output: Decimal
    long_input: Decimal
    long_output: Decimal


# From platform.claude.com/docs/en/about-claude/pricing, checked 2026-12-22.
PRICES = {
    "claude-haiku-5-5": Price(Decimal("0.10"), Decimal("0.50"), Decimal("0.50"), Decimal("2.50")),
    "claude-sonnet-5-6": Price(Decimal(2), Decimal(10), Decimal(2), Decimal(10)),
    "claude-opus-5-6": Price(Decimal(4), Decimal(20), Decimal(4), Decimal(20)),
}


class LlmError(Exception):
    """A problem to show the user without a traceback."""


class SpendCapError(LlmError):
    pass


@dataclass(frozen=True)
class Request:
    cik: str
    accession_number: str
    kind: str
    prompt_version: str
    run: int
    prompt: str
    text: str
    schema: type[BaseModel]

    @property
    def input_hash(self) -> str:
        parts = [self.prompt, self.text, self.schema.model_json_schema(), EFFORT]
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def cost(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    if model not in PRICES:
        raise LlmError(f"No price is set for {model}; add it to PRICES in app/llm.py")
    price = PRICES[model]
    is_long = input_tokens > 100_000
    dollars = input_tokens * (price.long_input if is_long else price.input)
    dollars += output_tokens * (price.long_output if is_long else price.output)
    return dollars / 1_000_000


class Budget:
    """Reserves each call's worst-case cost before it starts, so parallel calls cannot overspend."""

    def __init__(self, cap: Decimal, spent: Decimal) -> None:
        self.cap = cap
        self.committed = spent
        self._lock = threading.Lock()

    def reserve(self, amount: Decimal) -> None:
        with self._lock:
            if self.committed + amount > self.cap:
                raise SpendCapError(
                    f"Stopped: ${self.committed:.4f} is spent or reserved, and the next call could "
                    f"cost ${amount:.4f}, which would pass the ${self.cap} cap (LLM_SPEND_CAP_USD)"
                )
            self.committed += amount

    def settle(self, reserved: Decimal, actual: Decimal) -> None:
        with self._lock:
            self.committed += actual - reserved


class Pacer:
    """Spaces out calls so that parallel ones stay under the input tokens per minute limit."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self._next_start = clock()
        self._lock = threading.Lock()

    def wait(self, tokens: int) -> None:
        with self._lock:
            start = max(self._next_start, self._clock())
            self._next_start = start + tokens * 60 / INPUT_TOKENS_PER_MINUTE
        self._sleep(max(0.0, start - self._clock()))


def total_spent(session: Session) -> Decimal:
    return session.scalar(select(func.coalesce(func.sum(LlmExtraction.cost_usd), 0)))


def run_all(
    session: Session,
    client: anthropic.Anthropic,
    model: str,
    cap: Decimal,
    requests: Iterable[Request],
) -> Iterator[tuple[Request, LlmExtraction]]:
    """Yield a stored result per request, calling the API only for those not cached."""
    cost(model, 0, 0)  # fail before any call if the model has no price
    pending = []
    for request in requests:
        if (cached := _find(session, model, request)) is not None:
            yield request, cached
        else:
            pending.append(request)

    budget = Budget(cap, total_spent(session))
    pacer = Pacer()
    stopped: Exception | None = None
    with ThreadPoolExecutor(WORKERS) as pool:
        futures = {pool.submit(_call, client, model, budget, pacer, r): r for r in pending}
        for future in as_completed(futures):
            if future.cancelled():
                continue
            try:
                row = future.result()
            except (LlmError, anthropic.APIError) as error:
                stopped = stopped or error
                for other in futures:
                    other.cancel()
                continue
            # Save at once: a paid result must survive a later failure.
            session.add(row)
            session.commit()
            yield futures[future], row
    if isinstance(stopped, anthropic.APIError):
        raise LlmError(f"Claude API error: {stopped.message}") from stopped
    if stopped:
        raise stopped


def _find(session: Session, model: str, request: Request) -> LlmExtraction | None:
    return session.scalar(
        select(LlmExtraction).where(
            LlmExtraction.cik == request.cik,
            LlmExtraction.accession_number == request.accession_number,
            LlmExtraction.kind == request.kind,
            LlmExtraction.model == model,
            LlmExtraction.prompt_version == request.prompt_version,
            LlmExtraction.input_hash == request.input_hash,
            LlmExtraction.run == request.run,
        )
    )


def _call(
    client: anthropic.Anthropic, model: str, budget: Budget, pacer: Pacer, request: Request
) -> LlmExtraction:
    body: dict[str, Any] = {
        "model": model,
        "system": request.prompt,
        "messages": [{"role": "user", "content": f"<filing_text>\n{request.text}\n</filing_text>"}],
        "output_config": {
            "effort": EFFORT,
            "format": {"type": "json_schema", "schema": request.schema.model_json_schema()},
        },
    }
    input_tokens = client.messages.count_tokens(**body).input_tokens  # free
    if input_tokens > MAX_INPUT_TOKENS:
        raise LlmError(
            f"{request.accession_number} {request.kind} is {input_tokens:,} tokens, "
            f"over the {MAX_INPUT_TOKENS:,} limit"
        )
    worst_case = cost(model, input_tokens, MAX_OUTPUT_TOKENS)
    budget.reserve(worst_case)
    actual = Decimal(0)
    try:
        pacer.wait(input_tokens)
        response = client.messages.create(max_tokens=MAX_OUTPUT_TOKENS, **body)
        usage = response.usage
        actual = cost(model, usage.input_tokens, usage.output_tokens)
    finally:
        budget.settle(worst_case, actual)
    output, error = _read(response, model, request.schema)
    return LlmExtraction(
        cik=request.cik,
        accession_number=request.accession_number,
        kind=request.kind,
        model=model,
        prompt_version=request.prompt_version,
        input_hash=request.input_hash,
        run=request.run,
        output=output,
        error=error,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cost_usd=actual,
    )


def _read(
    response: anthropic.types.Message, model: str, schema: type[BaseModel]
) -> tuple[dict[str, Any] | None, str | None]:
    if response.model != model:
        return None, f"served by {response.model}"
    if response.stop_reason != "end_turn":
        return None, f"stopped early: {response.stop_reason}"
    text = "".join(block.text for block in response.content if block.type == "text")
    try:
        return schema.model_validate_json(text).model_dump(), None
    except ValidationError:
        return None, "output did not match the schema"
