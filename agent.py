"""
Self-Healing Locator Agent
==========================
The #1 cause of flaky/broken UI automation is locators that drift when the DOM
changes (an id gets renamed, a class is refactored). This agent remembers a
*fingerprint* of each element when a test last passed, and when the locator later
fails, it inspects the current DOM, finds the element that best matches the
fingerprint, and proposes a repaired locator — ranked by stability.

Everything here runs on an HTML string with the standard-library parser, so you
can see it heal without spinning up a browser.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from html.parser import HTMLParser
from typing import List, Optional

from llm_client import LLMClient


# --- a minimal DOM ------------------------------------------------------------

@dataclass
class Node:
    tag: str
    attrs: dict
    text: str = ""
    index: int = 0  # position among siblings of same tag (for nth-of-type)


class _Collector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.nodes: List[Node] = []
        self._stack: List[Node] = []
        self._counts: dict = {}

    def handle_starttag(self, tag, attrs):
        attr_dict = {k: (v or "") for k, v in attrs}
        node = Node(tag=tag, attrs=attr_dict)
        self.nodes.append(node)
        self._stack.append(node)

    def handle_endtag(self, tag):
        while self._stack and self._stack[-1].tag != tag:
            self._stack.pop()
        if self._stack:
            self._stack.pop()

    def handle_data(self, data):
        if self._stack and data.strip():
            self._stack[-1].text = (self._stack[-1].text + " " + data.strip()).strip()


def parse_dom(html: str) -> List[Node]:
    c = _Collector()
    c.feed(html)
    # assign nth-of-type index
    counts: dict = {}
    for n in c.nodes:
        counts[n.tag] = counts.get(n.tag, 0) + 1
        n.index = counts[n.tag]
    return c.nodes


# --- fingerprint + healing ----------------------------------------------------

@dataclass
class Fingerprint:
    """What we recorded about an element when the test last passed."""
    tag: str
    id: str = ""
    name: str = ""
    text: str = ""
    testid: str = ""
    aria_label: str = ""
    classes: List[str] = field(default_factory=list)
    type_attr: str = ""

    @staticmethod
    def from_node(node: Node) -> "Fingerprint":
        a = node.attrs
        return Fingerprint(
            tag=node.tag, id=a.get("id", ""), name=a.get("name", ""),
            text=node.text, testid=a.get("data-testid", ""),
            aria_label=a.get("aria-label", ""),
            classes=a.get("class", "").split(), type_attr=a.get("type", ""),
        )


@dataclass
class HealResult:
    healed: bool
    new_locator: Optional[tuple] = None      # (strategy, value), e.g. ("id", "submit")
    confidence: float = 0.0
    candidate: Optional[dict] = None
    reason: str = ""


# Weighted signals: stable, identity-bearing attributes score highest.
_WEIGHTS = {"testid": 5.0, "id": 4.0, "name": 3.0, "aria_label": 3.0,
            "text": 2.5, "type_attr": 1.0, "tag": 1.0, "classes": 1.5}


class LocatorHealer:
    def __init__(self, client: LLMClient | None = None, threshold: float = 0.45):
        self.client = client or LLMClient(mock_handler=_mock_handler)
        self.threshold = threshold

    def locate(self, html: str, strategy: str, value: str) -> Optional[Node]:
        """Try the existing locator. Returns the node or None if it no longer matches."""
        for n in parse_dom(html):
            if _matches(n, strategy, value):
                return n
        return None

    def heal(self, html: str, broken: tuple, fp: Fingerprint) -> HealResult:
        strategy, value = broken
        # If the original locator still works, nothing to heal.
        if self.locate(html, strategy, value) is not None:
            return HealResult(True, broken, 1.0, reason="Original locator still valid.")

        nodes = parse_dom(html)
        scored = sorted(
            ((self._score(n, fp), n) for n in nodes if n.tag == fp.tag or not fp.tag),
            key=lambda t: t[0], reverse=True,
        )
        if not scored or scored[0][0] < self.threshold:
            return HealResult(False, reason="No candidate matched the fingerprint confidently.")

        best_score, best = scored[0]
        locator = _best_locator_for(best)
        return HealResult(
            healed=True, new_locator=locator, confidence=round(best_score, 2),
            candidate={"tag": best.tag, "attrs": best.attrs, "text": best.text},
            reason=f"Matched on {locator[0]} with score {best_score:.2f}.",
        )

    def _score(self, node: Node, fp: Fingerprint) -> float:
        # Normalise by the signals we actually recorded in the fingerprint, so a
        # button (no name/type) isn't penalised for lacking fields it never had.
        got, possible = 0.0, 0.0
        a = node.attrs
        if fp.tag:
            possible += _WEIGHTS["tag"]
            if node.tag == fp.tag:
                got += _WEIGHTS["tag"]
        if fp.testid:
            possible += _WEIGHTS["testid"]
            if a.get("data-testid") == fp.testid:
                got += _WEIGHTS["testid"]
        if fp.id:
            possible += _WEIGHTS["id"]
            if a.get("id") == fp.id:
                got += _WEIGHTS["id"]
        if fp.name:
            possible += _WEIGHTS["name"]
            if a.get("name") == fp.name:
                got += _WEIGHTS["name"]
        if fp.aria_label:
            possible += _WEIGHTS["aria_label"]
            if a.get("aria-label") == fp.aria_label:
                got += _WEIGHTS["aria_label"]
        if fp.text:
            possible += _WEIGHTS["text"]
            sim = _text_sim(fp.text, node.text)
            if sim > 0.6:
                got += _WEIGHTS["text"] * sim
        if fp.type_attr:
            possible += _WEIGHTS["type_attr"]
            if a.get("type") == fp.type_attr:
                got += _WEIGHTS["type_attr"]
        if fp.classes:
            possible += _WEIGHTS["classes"]
            overlap = len(set(fp.classes) & set(a.get("class", "").split()))
            if overlap:
                got += _WEIGHTS["classes"] * overlap / len(fp.classes)
        return got / possible if possible else 0.0


def _matches(node: Node, strategy: str, value: str) -> bool:
    a = node.attrs
    if strategy == "id":
        return a.get("id") == value
    if strategy == "name":
        return a.get("name") == value
    if strategy in ("testid", "data-testid"):
        return a.get("data-testid") == value
    if strategy == "css_class":
        return value in a.get("class", "").split()
    if strategy == "text":
        return node.text.strip() == value.strip()
    return False


def _best_locator_for(node: Node) -> tuple:
    """Return the most stable available locator for a node."""
    a = node.attrs
    if a.get("data-testid"):
        return ("testid", a["data-testid"])
    if a.get("id"):
        return ("id", a["id"])
    if a.get("name"):
        return ("name", a["name"])
    if a.get("aria-label"):
        return ("aria-label", a["aria-label"])
    if node.text.strip():
        return ("text", node.text.strip())
    if a.get("class"):
        return ("css_class", a["class"].split()[0])
    return ("xpath", f"//{node.tag}[{node.index}]")


def _text_sim(a: str, b: str) -> float:
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a.lower().strip(), b.lower().strip()).ratio()


# --- offline mock (used only if you route the tie-break through the LLM) ------

def _mock_handler(system: str, user: str) -> str:
    return json.dumps({"choice": 0, "reason": "highest fingerprint overlap"})
