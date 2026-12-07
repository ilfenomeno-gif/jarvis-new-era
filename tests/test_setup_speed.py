"""Setup and reconnect speed: Connecting... -> Connected. must be <= 3 s."""

from __future__ import annotations

from latency_data import SETUP_MAX, load_setup


def test_setup_within_budget():
    setup = load_setup()
    assert setup["t_setup_s"] is not None, "no Connecting/Connected pair in the log"
    assert setup["t_setup_s"] <= SETUP_MAX, setup
