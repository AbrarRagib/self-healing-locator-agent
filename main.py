"""CLI demo for the Self-Healing Locator agent.

It records a fingerprint from an OLD page where the locator worked, then heals it
against a NEW page where the DOM has drifted.

Usage:
    python main.py --old examples/checkout_v1.html --new examples/checkout_v2.html \
                   --strategy id --value pay-now
"""
import argparse
from agent import LocatorHealer, Fingerprint

def main():
    p = argparse.ArgumentParser(description="Heal a broken UI locator against a changed DOM.")
    p.add_argument("--old", required=True, help="HTML file where the locator still worked")
    p.add_argument("--new", required=True, help="HTML file with the drifted DOM")
    p.add_argument("--strategy", required=True, help="Original locator strategy (id/name/testid/text/css_class)")
    p.add_argument("--value", required=True, help="Original locator value")
    args = p.parse_args()

    old_html = open(args.old, encoding="utf-8").read()
    new_html = open(args.new, encoding="utf-8").read()

    healer = LocatorHealer()
    original = healer.locate(old_html, args.strategy, args.value)
    if original is None:
        raise SystemExit(f"Locator ({args.strategy}={args.value}) didn't match the OLD page either.")
    fp = Fingerprint.from_node(original)

    result = healer.heal(new_html, (args.strategy, args.value), fp)
    print(f"Original locator : {args.strategy} = {args.value}")
    if result.healed and result.new_locator != (args.strategy, args.value):
        print(f"Status           : BROKEN on new page -> HEALED")
        print(f"Suggested locator: {result.new_locator[0]} = {result.new_locator[1]}")
        print(f"Confidence       : {result.confidence}")
        print(f"Reason           : {result.reason}")
    elif result.healed:
        print("Status           : still valid, no healing needed")
    else:
        print(f"Status           : could not heal — {result.reason}")

if __name__ == "__main__":
    main()
