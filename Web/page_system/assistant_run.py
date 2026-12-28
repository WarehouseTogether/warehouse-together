"""Token limit for one page designer run.

A run is everything one Generate draft starts: lookups, repairs and the final
review. Counts are kept in the rate-limit storage, so they are shared between
web workers whenever that storage is.
"""

from contextlib import contextmanager
import contextvars
import logging
import re

DEFAULT_LIMIT = 1_000_000
SETTING = "ai_run_token_limit"
RUN_SECONDS = 6 * 60 * 60
CHARS_PER_TOKEN = 3
# No single call may plan to use more than this share of what the run has left.
CALL_SHARE = 0.1
# Below this the model is told to stop looking things up and finish.
FINISH_TOKENS = 75_000
FINISH_SHARE = 0.15

_RUN = contextvars.ContextVar("page_assistant_run", default=None)


class RunLimitReached(Exception):
    pass


def parse_limit(value):
    """The configured limit, or the default when the setting is missing or not a positive whole number."""
    cleaned = re.sub(r"[,_\s]", "", str(value or ""))
    if cleaned.isdecimal() and int(cleaned) > 0:
        return int(cleaned)
    if cleaned:
        logging.getLogger(__name__).warning("%s must be a positive whole number. Using %d.", SETTING, DEFAULT_LIMIT)
    return DEFAULT_LIMIT


class Run:
    def __init__(self, storage, user_id, run_id, limit=DEFAULT_LIMIT):
        if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9-]{16,64}", run_id):
            raise ValueError("Unknown designer run.")
        self.storage, self.limit = storage, limit
        self.key = f"page-designer-run:{user_id}:{run_id}"

    @property
    def used(self):
        return max(0, int(self.storage.get(self.key) or 0))

    @property
    def remaining(self):
        return max(0, self.limit - self.used)

    @property
    def finishing(self):
        return self.remaining < min(FINISH_TOKENS, self.limit * FINISH_SHARE)

    def _add(self, tokens):
        return self.storage.incr(self.key, RUN_SECONDS, amount=int(tokens))

    def reserve(self, tokens):
        """Claim tokens before a call, so parallel requests cannot pass the limit together."""
        if self._add(tokens) > self.limit:
            self._add(-tokens)
            raise RunLimitReached(
                f"This run reached its limit of {self.limit:,} tokens. Your last saved draft is intact. "
                f"Ask for a smaller change, or raise {SETTING} on the Parameters page."
            )

    def settle(self, reserved, actual):
        """Replace the claim with what the provider says it used."""
        if actual != reserved:
            self._add(actual - reserved)

    def note(self, what):
        """Remember that something has happened in this run."""
        self.storage.incr(f"{self.key}:{what}", RUN_SECONDS)

    def noted(self, what):
        return int(self.storage.get(f"{self.key}:{what}") or 0)

    def summary(self):
        return {"used": self.used, "limit": self.limit}


def current():
    return _RUN.get()


@contextmanager
def use(run):
    token = _RUN.set(run)
    try:
        yield run
    finally:
        _RUN.reset(token)


def working_chars(window, floor):
    """How much context to aim for in the next call. Shrinks as the run is spent, so older lookups are compacted."""
    run = current()
    if run is None:
        return window
    return min(window, max(floor, int(run.remaining * CALL_SHARE * CHARS_PER_TOKEN)))


def tokens_used(result):
    """Total tokens from any supported provider's response, or None when it does not say."""
    usage = result.get("usage") or result.get("usageMetadata") if isinstance(result, dict) else None
    if not isinstance(usage, dict):
        return None
    total = usage.get("total_tokens", usage.get("totalTokenCount"))
    return total if type(total) is int and total >= 0 else None
