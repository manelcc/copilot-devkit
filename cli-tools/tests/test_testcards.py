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


def test_nfc_does_not_force_physical_and_any_device_is_valid():
    steps = card()["steps"] + [NFC_STEP]
    for device in ("any", "emulator", "physical"):
        assert testcards.validate_cards([card(automation="assisted", steps=steps, requires=["nfc"], device=device)], AC) == []


def test_unit_layer_is_not_a_card():
    assert any("unitarios" in p for p in testcards.validate_cards([card(layer="unit", device="none")], AC))


def test_user_action_needs_timeout_and_signal():
    bad = {"kind": "user_action", "instruction": "Pulsa", "timeout_s": 0}
    problems = testcards.validate_cards([card(automation="assisted", steps=card()["steps"] + [bad])], AC)
    assert any("timeout_s" in p for p in problems) and any("signal" in p for p in problems)


def test_policy_requires_qa_for_automated_and_human_cards():
    assisted = card(id="TC-2", automation="assisted", device="physical", steps=card()["steps"] + [NFC_STEP])
    assert testcards.qa_policy({"test_cards": [card(), assisted]})["required"] is True
    assert testcards.qa_policy({"test_cards": [assisted]})["required"] is True
    assert testcards.qa_policy({})["cards"] == 0


def test_summary_and_detailed_test_plan():
    steps = [{"kind": "action", "do": "tap", "args": [10, 20], "description": "Pulsar Entrar"},
             {"kind": "assert", "check": "layout_contains", "expect": "Home", "description": "Se ve la home"}, NFC_STEP]
    assisted = card(id="TC-2", automation="assisted", device="any", steps=steps, preconditions=["Sesión cerrada"])
    summary = testcards.render_markdown({"test_cards": [assisted]})
    assert "test-plan.md" in summary and "NfcTagDiscovered" not in summary
    detail = testcards.render_test_plan({"test_cards": [assisted]}, {"id": "US-1"})
    assert "1. Pulsar Entrar (`tap 10 20`)" in detail and "2. Se ve la home" in detail
    assert "Acerca la tarjeta NFC" in detail and "NfcTagDiscovered" in detail and "Sesión cerrada" in detail
    assert testcards.render_markdown({}) == "" and testcards.render_test_plan({}) == ""


def test_test_plan_summarizes_declared_tests_when_cards_are_absent():
    plan = {
        "tests": [
            {"id": "T1", "title": "Login correcto", "type": "unit", "covers": ["AC-1"]},
            {"id": "T2", "title": "Rechazo", "type": "integration", "covers": ["AC-2"]},
        ],
        "smoke": ["T2"],
    }
    document = testcards.render_test_plan(plan, {"id": "US-1"})
    assert "No hay fichas QA detalladas" in document
    assert "`T1` — Login correcto (unit)" in document and "`T2` — Rechazo (integration)" in document
    assert "AC-1" in document and "AC-2" in document
    smoke = document.split("## Smoke crítico", 1)[1]
    assert "`T2` — Rechazo" in smoke and "`T1`" not in smoke
    assert not testcards.qa_policy(plan)["required"]
