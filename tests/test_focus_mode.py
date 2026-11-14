import math
from types import SimpleNamespace

import pytest

from core.focus_mode import FocusModeController
from core.proactive_engine import ProactiveEngine


def test_focus_mode_restores_the_original_pause_deadline():
    clock = SimpleNamespace(value=100.0)
    engine = ProactiveEngine(
        context=None,
        dispatch=lambda _event: True,
        clock=lambda: clock.value,
    )
    engine.pause(10)
    controller = FocusModeController(engine)

    active = controller.activate(consent=True)
    assert active["active"] is True
    assert math.isinf(engine.pause_deadline())

    clock.value = 105.0
    inactive = controller.deactivate()

    assert inactive["active"] is False
    assert engine.pause_deadline() == 110.0
    assert engine.is_paused() is True
    clock.value = 110.0
    assert engine.is_paused() is False


def test_focus_mode_preserves_an_existing_indefinite_pause():
    engine = ProactiveEngine(
        context=None,
        dispatch=lambda _event: True,
        clock=lambda: 1.0,
    )
    engine.pause()
    controller = FocusModeController(engine)

    controller.activate(consent=True)
    controller.deactivate()

    assert math.isinf(engine.pause_deadline())
    assert engine.is_paused() is True


def test_focus_mode_requires_consent_and_can_be_turned_off_idempotently():
    engine = ProactiveEngine(context=None, dispatch=lambda _event: True)
    controller = FocusModeController(engine)

    with pytest.raises(PermissionError, match="consenso"):
        controller.activate(consent=False)
    assert controller.is_active() is False
    assert controller.deactivate()["already_inactive"] is True
