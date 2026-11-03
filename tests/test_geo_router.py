from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.geo_router import classify_and_route
from core.intent_router import classify_geo_history_intent


def test_geographic_query_extracts_place():
    decision = classify_and_route("Dov'è Roma?")

    assert decision["intent"] == "geo"
    assert decision["location"] == "Roma"
    assert decision["confidence"] >= 0.7


@pytest.mark.parametrize(
    ("query", "expected_location"),
    [
        ("Portami a Roma", "Roma"),
        ("Vai a Roma", "Roma"),
        ("Fammi vedere Roma", "Roma"),
        ("Mostrami Roma", "Roma"),
        ("Visualizza la mappa di Roma", "Roma"),
        ("Raggiungi l'Italia", "Italia"),
    ],
)
def test_explicit_destination_requests_route_to_gev(query, expected_location):
    decision = classify_and_route(query)

    assert decision["intent"] == "geo"
    assert decision["location"] == expected_location
    assert decision["confidence"] >= 0.7


def test_gev_destination_discards_view_and_layer_instructions():
    decision = classify_and_route(
        "Mostra Roma in Gods Eye View e lascia invariati i layer."
    )

    assert decision["intent"] == "geo"
    assert decision["location"] == "Roma"


def test_geographic_query_strips_article_and_year_from_place():
    decision = classify_and_route("Dov'è l'Italia nel 1944?")

    assert decision["intent"] == "geo"
    assert decision["location"] == "Italia"
    assert decision["epoch"] == "1944"


def test_historical_query_extracts_event_location():
    decision = classify_and_route("La battaglia di Waterloo")

    assert decision["intent"] == "history"
    assert decision["location"] == "Waterloo"
    assert decision["confidence"] >= 0.7


def test_unrelated_query_does_not_route():
    decision = classify_and_route("Come stai?")

    assert decision["intent"] == "none"
    assert decision["location"] == ""
    assert classify_geo_history_intent("Come stai?") == "none"
    assert classify_and_route("Mostrami la foto di Iris")["intent"] == "none"


def test_ambiguous_geographic_query_does_not_route():
    decision = classify_and_route("Dove?")

    assert decision["intent"] == "none"
    assert decision["confidence"] < 0.7
    assert decision["location"] == ""


def test_historical_query_extracts_explicit_year():
    decision = classify_and_route("La battaglia di Waterloo nel 1815")

    assert decision["location"] == "Waterloo"
    assert decision["epoch"] == "1815"
    assert decision["theme"]
