from __future__ import annotations

import copy

from devtools.runtime import testcards

AC = {"AC-1", "AC-2"}


def card(**over):
    base = {
        "id": "TC-1", "title": "Login", "ac_refs": ["AC-1"], "layer": "e2e", "automation": "full",
        "device": "emulator", "evidence": ["logcat", "screenshot"], "regression_candidate": True,
        "steps": [
            {"kind": "action", "do": "launch"},
            {"kind": "assert", "check": "layout_contains", "expect": "Bienvenido"},
        ],
    }
    base.update(over)
    return base


NFC_STEP = {"kind": "user_action", "instruction": "Acerca la tarjeta NFC", "timeout_s": 60,
            "signal": {"source": "logcat", "pattern": "NfcTagDiscovered"}}


def test_valid_full_card_and_absent_block_have_no_problems():
    assert testcards.validate_cards([card()], AC) == []
    assert testcards.validate_cards(None, AC) == []


def test_empty_list_and_duplicates_are_rejected():
    assert testcards.validate_cards([], AC)
    assert any("duplicado" in p for p in testcards.validate_cards([card(), card()], AC))


def test_unknown_ac_and_missing_assert_are_rejected():
    problems = testcards.validate_cards([card(ac_refs=["AC-9"], steps=[{"kind": "action", "do": "launch"}])], AC)
    assert any("inexistentes" in p for p in problems) and any("aserción" in p for p in problems)


def test_full_card_cannot_need_the_user_and_assisted_must():
    steps = copy.deepcopy(card()["steps"]) + [NFC_STEP]
    assert any("'full'" in p for p in testcards.validate_cards([card(steps=steps)], AC))
    assert any("'assisted'" in p for p in testcards.validate_cards([card(automation="assisted")], AC))


def test_nfc_requires_a_physical_device():
    steps = card()["steps"] + [NFC_STEP]
    assisted = card(automation="assisted", steps=steps, requires=["nfc"])
    assert any("físico" in p for p in testcards.validate_cards([assisted], AC))
    assert testcards.validate_cards([{**assisted, "device": "physical"}], AC) == []


def test_user_action_needs_timeout_and_signal():
    bad = {"kind": "user_action", "instruction": "Pulsa", "timeout_s": 0}
    problems = testcards.validate_cards([card(automation="assisted", steps=card()["steps"] + [bad])], AC)
    assert any("timeout_s" in p for p in problems) and any("signal" in p for p in problems)


def test_policy_requires_qa_only_with_full_cards():
    assisted = card(id="TC-2", automation="assisted", device="physical", steps=card()["steps"] + [NFC_STEP])
    assert testcards.qa_policy({"test_cards": [card(), assisted]})["required"] is True
    assert testcards.qa_policy({"test_cards": [assisted]})["required"] is False
    assert testcards.qa_policy({})["cards"] == 0


def test_markdown_lists_user_actions():
    assisted = card(id="TC-2", automation="assisted", device="physical", steps=card()["steps"] + [NFC_STEP])
    text = testcards.render_markdown({"test_cards": [assisted]})
    assert "Acerca la tarjeta NFC" in text and "NfcTagDiscovered" in text
    assert testcards.render_markdown({}) == ""
