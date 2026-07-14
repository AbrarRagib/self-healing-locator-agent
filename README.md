# 04 · Self-Healing Locator Agent

The single biggest source of flaky, high-maintenance UI automation is **locator
drift**: a developer renames an `id` or refactors a class, and dozens of tests go
red overnight even though the app works fine.

This agent fixes that. When a test last passes, it records a **fingerprint** of
each element (id, name, text, `data-testid`, `aria-label`, classes, type). When
the locator later fails, it inspects the current DOM, finds the element that best
matches the fingerprint, and proposes a **repaired locator — ranked by
stability** (prefers `data-testid`, then `id`, then `name`, then text).

```bash
python main.py --old examples/checkout_v1.html --new examples/checkout_v2.html \
               --strategy id --value pay-now
```

```
Original locator : id = pay-now
Status           : BROKEN on new page -> HEALED
Suggested locator: testid = pay-btn
Confidence       : 0.66
Reason           : Matched on testid with score 0.66.
```

The button's `id` changed from `pay-now` to `submit-payment`, but its
`data-testid` stayed — so the agent heals to the more stable locator.

---

## Why it matters (the QA lesson)

- **Not all locators are equal.** `data-testid` and `id` are identity; classes and
  positions are styling and layout that change constantly. A healer that
  understands this hierarchy is worth more than one that just "finds something."
- **Fingerprint, don't guess.** Healing works because we *recorded* what the
  element was when the test passed. This is the same principle as visual baselines
  or snapshot testing: capture the known-good state, compare against drift.
- **Confidence is a feature.** The agent returns a score and refuses to heal below
  a threshold — a wrong "fix" is worse than an honest failure.

---

## How it works

```
old DOM (test passing)                new DOM (locator broken)
      │                                     │
      ▼                                     ▼
 Fingerprint.from_node            parse_dom + score every candidate
 (id, name, text, testid, ...)    against the fingerprint (weighted)
      └──────────────┬──────────────────────┘
                     ▼
        best match ≥ threshold ──► most stable locator for it
```

The DOM is parsed with Python's standard-library `html.parser` — **no browser and
no dependencies required** to see it work. In real use you'd feed it
`driver.page_source`.

## Test it

```bash
pytest
```

Covers the renamed-id heal, the still-valid no-op, and the correct refusal to heal
when nothing matches.

---

## Extend it

- Wire it into a real Selenium run: catch `NoSuchElementException`, call
  `heal(driver.page_source, ...)`, retry with the new locator, and log the fix.
- Persist fingerprints to disk keyed by test + step, so healing survives across
  runs.
- Route ambiguous ties (two near-equal candidates) through the model for a
  judgement call — the `llm_client` hook is already wired in.

Part of the [SQA AI Agents](../README.md) learning collection.
