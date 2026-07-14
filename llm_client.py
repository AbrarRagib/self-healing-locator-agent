"""
llm_client.py — a tiny, dependency-light wrapper around the Anthropic Messages API.

Design goals (this file is intentionally identical across every project so each
folder can be lifted out into its own repo):

1. Runs with ZERO setup. If no ANTHROPIC_API_KEY is present, it falls back to a
   deterministic "mock" handler supplied by the caller. That means anyone can
   `git clone` a project and run it immediately, no key, no cost, no network.

2. Upgrades to the real model the moment a key is set. Export ANTHROPIC_API_KEY
   (and optionally ANTHROPIC_MODEL) and the exact same code path calls Claude.

3. Speaks JSON reliably. `complete_json` asks the model for JSON, strips code
   fences, and parses it — with one automatic repair retry.

This is a teaching implementation: short, readable, and honest about its edges.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Callable, Optional

# A mock handler receives (system_prompt, user_prompt) and returns a string that
# stands in for the model's reply. Each project ships its own so mock output is
# realistic for that specific task.
MockHandler = Callable[[str, str], str]

DEFAULT_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")


@dataclass
class LLMResult:
    text: str
    used_mock: bool
    model: str


class LLMClient:
    def __init__(
        self,
        mock_handler: Optional[MockHandler] = None,
        model: str = DEFAULT_MODEL,
        max_tokens: int = 2000,
    ):
        self.model = model
        self.max_tokens = max_tokens
        self._mock_handler = mock_handler
        self._api_key = os.environ.get("ANTHROPIC_API_KEY")
        self._client = None

        if self._api_key:
            try:
                import anthropic  # imported lazily so the mock path needs no deps

                self._client = anthropic.Anthropic(api_key=self._api_key)
            except ImportError:
                # Key set but SDK missing — degrade to mock rather than crash.
                self._client = None

    @property
    def live(self) -> bool:
        """True when a real API call would be made."""
        return self._client is not None

    def complete(self, system: str, user: str) -> LLMResult:
        """Return a plain-text completion."""
        if self._client is None:
            if self._mock_handler is None:
                raise RuntimeError(
                    "No ANTHROPIC_API_KEY and no mock_handler supplied. "
                    "Set a key or pass a mock_handler to LLMClient()."
                )
            return LLMResult(self._mock_handler(system, user), True, "mock")

        message = self._client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        text = "".join(block.text for block in message.content if block.type == "text")
        return LLMResult(text, False, self.model)

    def complete_json(self, system: str, user: str) -> tuple[dict | list, LLMResult]:
        """
        Return parsed JSON. Appends a strict-JSON instruction, strips markdown
        fences, and retries once by feeding the broken output back for repair.
        """
        json_system = system + (
            "\n\nRespond with valid JSON only. No prose, no markdown, no code fences."
        )
        result = self.complete(json_system, user)
        parsed = _try_parse_json(result.text)
        if parsed is not None:
            return parsed, result

        # One repair attempt.
        repair = (
            "The following was supposed to be valid JSON but could not be parsed. "
            "Return only the corrected JSON:\n\n" + result.text
        )
        result2 = self.complete(json_system, repair)
        parsed = _try_parse_json(result2.text)
        if parsed is None:
            raise ValueError(
                "Model did not return parseable JSON after one repair attempt.\n"
                f"Raw output:\n{result2.text[:500]}"
            )
        return parsed, result2


def _try_parse_json(text: str):
    text = text.strip()
    # Strip ```json ... ``` or ``` ... ``` fences if present.
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Last resort: grab the outermost {...} or [...] block.
        match = re.search(r"(\{.*\}|\[.*\])", text, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                return None
    return None
