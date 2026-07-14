import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agent import LocatorHealer, Fingerprint

EX = os.path.join(os.path.dirname(__file__), "..", "examples")
OLD = open(os.path.join(EX, "checkout_v1.html")).read()
NEW = open(os.path.join(EX, "checkout_v2.html")).read()


def _fp(strategy, value):
    node = LocatorHealer().locate(OLD, strategy, value)
    assert node is not None
    return Fingerprint.from_node(node)


def test_heals_renamed_id_via_testid():
    # id changed pay-now -> submit-payment, but data-testid stayed 'pay-btn'
    r = LocatorHealer().heal(NEW, ("id", "pay-now"), _fp("id", "pay-now"))
    assert r.healed
    assert r.new_locator == ("testid", "pay-btn")


def test_heals_renamed_id_via_name():
    # id changed email -> email-field, name 'email' stayed
    r = LocatorHealer().heal(NEW, ("id", "email"), _fp("id", "email"))
    assert r.healed
    assert r.new_locator[0] in ("name", "aria-label", "testid", "id")


def test_no_change_when_locator_still_valid():
    r = LocatorHealer().heal(OLD, ("id", "pay-now"), _fp("id", "pay-now"))
    assert r.healed and r.confidence == 1.0


def test_unhealable_returns_false():
    fp = Fingerprint(tag="button", id="ghost", text="Nonexistent XYZ", testid="none")
    r = LocatorHealer(threshold=0.9).heal(NEW, ("id", "ghost"), fp)
    assert r.healed is False
