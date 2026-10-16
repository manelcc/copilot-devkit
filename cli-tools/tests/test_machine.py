from __future__ import annotations

from devtools.runtime import machine


def test_linear_order_inside_area():
    assert machine.allowed_next("INIT.DISCOVER", "passed") == ("INIT.STACK_DETECT",)
    assert machine.allowed_next("DEV.GATES", "passed") == ("DEV.READY",)


def test_area_boundaries_chain_the_workflow():
    assert machine.allowed_next("INIT.READY", "passed") == ("DEV.PREPARE",)
    assert machine.allowed_next("DEV.READY", "passed") == ("QA.PLAN", "INT.COMMIT", "LEARN.HARVEST")
    assert machine.allowed_next("QA.READY", "passed") == ("INT.COMMIT", "LEARN.HARVEST")
    assert machine.allowed_next("LEARN.READY", "passed") == ("INT.COMMIT",)
    assert machine.allowed_next("INT.READY", "passed") == (machine.COMPLETED,)


def test_qa_skip_hash_differs_from_the_normal_dev_to_qa_jump():
    normal = machine.area_transition_hash("r", "DEV.READY")
    skip = machine.area_transition_hash("r", "DEV.READY", machine.QA_SKIP_TARGET)
    assert normal != skip
    assert machine.is_qa_skip("DEV.READY", "INT.COMMIT") and not machine.is_qa_skip("DEV.READY", "QA.PLAN")


def test_adopting_int_skips_the_qa_steps():
    assert not any(step.startswith("QA.") for step in machine.states_before("INT.COMMIT"))


def test_ci_loop_overrides():
    assert machine.allowed_next("INT.MR", "passed") == ("INT.CI_MONITOR",)
    assert machine.allowed_next("INT.CI_MONITOR", "passed") == ("INT.MERGE",)
    assert machine.allowed_next("INT.CI_MONITOR", "failed") == ("INT.CI_REPAIR",)
    assert machine.allowed_next("INT.CI_REPAIR", "passed") == ("INT.CI_MONITOR",)
    assert machine.allowed_next("INT.MERGE", "passed") == ("INT.READY",)


def test_failed_has_no_transition_by_default():
    assert machine.allowed_next("DEV.GATES", "failed") == ()


def test_unknown_and_terminal_states_have_no_transitions():
    assert machine.allowed_next("NOPE.STEP", "passed") == ()
    assert machine.allowed_next(machine.COMPLETED, "passed") == ()


def test_every_state_is_reachable_from_the_first_one():
    seen = {machine.FIRST_STATE}
    frontier = [machine.FIRST_STATE]
    while frontier:
        current = frontier.pop()
        for outcome in ("passed", "failed"):
            for nxt in machine.allowed_next(current, outcome):
                if nxt not in seen:
                    seen.add(nxt)
                    frontier.append(nxt)
    assert seen == set(machine.ALL_STATES)


def test_requirements_refer_to_real_states():
    assert set(machine.DEFAULT_REQUIREMENTS) <= set(machine.ALL_STATES)


def test_contractual_gates_cannot_be_removed_from_persisted_requirements():
    configured = {"DEV.GATES": ["build", "custom_gate"]}
    assert machine.required_gates("DEV.GATES", configured) == (
        "build", "static_analysis", "unit_tests", "secrets_scan", "clean_code", "architecture", "custom_gate",
    )


def test_initialization_context_requires_documentation_review():
    assert set(machine.DEFAULT_REQUIREMENTS["INIT.CONTEXT"]) == {
        "project_context", "documentation_context",
    }


def test_area_and_step_helpers():
    assert machine.area_of("DEV.GATES") == "DEV"
    assert machine.step_of("DEV.GATES") == "GATES"
    assert machine.area_of(machine.COMPLETED) is None
