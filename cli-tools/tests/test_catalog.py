from __future__ import annotations

import pytest

from devtools.runtime import catalog, testcards

AC = {"AC-1", "AC-4"}
LOGIN = {"id": "login", "title": "Login", "params": ["user", "password"], "steps": [
    {"kind": "action", "do": "launch"},
    {"kind": "action", "do": "tap", "args": [100, 200], "description": "Pulsar campo usuario"},
    {"kind": "action", "do": "text", "args": ["{{user}}"], "description": "Escribir usuario"},
    {"kind": "action", "do": "text", "args": ["{{password}}"], "description": "Escribir contraseña"},
    {"kind": "assert", "check": "layout_contains", "expect": "Home"}]}
FLOWS = {"login": LOGIN}


def card(**over):
    base = {"id": "TC4", "title": "Reserva", "ac_refs": ["AC-4"], "layer": "e2e", "automation": "assisted",
            "device": "any", "steps": [
                {"kind": "use", "flow": "login", "params": {"user": "qa", "password": "env:QA_PASS"}},
                {"kind": "user_action", "instruction": "Acerca la tarjeta", "timeout_s": 30,
                 "signal": {"source": "logcat", "pattern": "validation_success"}},
                {"kind": "assert", "check": "logcat_absent", "expect": "NDEF_DISCOVERED"}]}
    base.update(over)
    return base


def test_use_step_resolves_and_expands_with_params():
    assert testcards.validate_cards([card()], AC, FLOWS) == []
    steps = testcards.expand_cards([card()], FLOWS)[0]["steps"]
    assert steps[0]["flow"] == "login" and steps[2]["args"] == ["qa"] and steps[3]["args"] == ["env:QA_PASS"]
    assert steps[-1]["kind"] == "assert"


def test_unknown_flow_and_missing_params_are_rejected():
    assert any("no existe" in p for p in testcards.validate_cards([card()], AC, {}))
    bad = card(steps=[{"kind": "use", "flow": "login", "params": {"user": "qa"}}] + card()["steps"][1:])
    assert any("password" in p for p in testcards.validate_cards([bad], AC, FLOWS))


def test_user_action_inside_a_flow_counts_for_the_card_mode():
    nfc = {"id": "nfc", "title": "NFC", "steps": [
        {"kind": "user_action", "instruction": "Tap", "timeout_s": 5, "signal": {"source": "logcat", "pattern": "ok"}}]}
    full = card(automation="full", steps=[{"kind": "use", "flow": "nfc"}, {"kind": "assert", "check": "logcat_contains", "expect": "ok"}])
    assert any("user_action" in p for p in testcards.validate_cards([full], AC, {"nfc": nfc}))


def test_recursive_flow_is_rejected():
    loop = {"id": "a", "title": "A", "steps": [{"kind": "use", "flow": "a"}]}
    with pytest.raises(ValueError):
        testcards.expand_cards([card(steps=[{"kind": "use", "flow": "a"}])], {"a": loop})


def test_input_actions_require_args_and_description():
    bad = card(steps=[{"kind": "action", "do": "tap"}, {"kind": "assert", "check": "logcat_contains", "expect": "x"}])
    problems = testcards.validate_cards([bad], AC)
    assert any("args" in p for p in problems)
    no_desc = card(steps=[{"kind": "action", "do": "tap", "args": [1, 2]}, {"kind": "assert", "check": "logcat_contains", "expect": "x"}])
    assert any("description" in p for p in testcards.validate_cards([no_desc], AC))


def test_test_plan_shows_flow_and_its_steps():
    text = testcards.render_test_plan({"test_cards": [card()]}, {"id": "US-1"}, FLOWS)
    assert "Flujo reutilizable `login` (user=qa, password=env:QA_PASS)" in text
    assert "Pulsar campo usuario" in text


def test_catalog_roundtrip_and_promotion(tmp_path):
    catalog.add_flow(tmp_path, LOGIN)
    assert set(catalog.load_flows(tmp_path)) == {"login"}
    with pytest.raises(catalog.CatalogError):
        catalog.add_flow(tmp_path, LOGIN)
    path = catalog.promote_card(tmp_path, card(), "REG-reserva")
    saved = catalog.load_cards(tmp_path)["REG-reserva"]
    assert path.name == "REG-reserva.json" and saved["regression_candidate"] and saved["steps"][0]["kind"] == "use"
    with pytest.raises(catalog.CatalogError):
        catalog.promote_card(tmp_path, card(steps=[{"kind": "use", "flow": "missing"}]), "REG-x")
    with pytest.raises(catalog.CatalogError):
        catalog.add_flow(tmp_path, {**LOGIN, "id": "../x"})
