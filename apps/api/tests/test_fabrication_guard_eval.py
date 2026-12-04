"""The bullet guard, measured against labeled rewrites, may not get worse.

`cases.json` was written to probe the guard's known weak spots; `heldout.json`
was written separately, from category definitions only, without sight of the
implementation, and was not tuned against. The floors are the measured values
when the claim guard landed, so they are a ratchet: raise them when the guard
improves, never lower them to make a change pass.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from job_os.scripts.fabrication_guard_eval import evaluate
from job_os.services.claim_guard import (
    added_quantities,
    added_technologies,
    quantity_claims,
    role_inflation,
    technology_claims,
)

FIXTURES = Path(__file__).parent / "fixtures" / "fabrication_guard"


@pytest.mark.parametrize(
    ("name", "min_catch", "max_false_revert"),
    [("cases.json", 1.00, 0.00), ("heldout.json", 0.90, 0.10)],
)
def test_guard_holds_its_measured_floor(
    name: str, min_catch: float, max_false_revert: float
) -> None:
    report = evaluate(FIXTURES / name)
    wrong = [r.id for r in report.results if not r.correct]
    assert report.catch_rate >= min_catch, wrong
    assert report.false_revert_rate <= max_false_revert, wrong


def test_spellings_of_one_technology_are_one_claim() -> None:
    assert added_technologies("Stored rows in PostgreSQL.", "Stored rows in Postgres.") == set()
    assert added_technologies("Deployed on Kubernetes.", "Deployed on k8s.") == set()
    assert added_technologies("Built a NextJS app.", "Built a Next.js app.") == set()


def test_a_technology_implied_by_the_source_is_not_new() -> None:
    assert added_technologies("Wrote SQL queries.", "Wrote PostgreSQL queries.") == set()


def test_named_tools_outside_the_old_list_are_claims() -> None:
    source = "Built a Python service that loads catalogs into Postgres."
    for tool in ("Snowflake", "Airflow", "GraphQL", "Tableau", "Rust", "Elasticsearch"):
        assert added_technologies(f"Built a Python service on {tool}.", source), tool


def test_english_words_are_not_technologies() -> None:
    assert technology_claims("Shipped it so the release could go live.") == set()
    assert technology_claims("Acted as the go/no-go gate.") == set()
    assert technology_claims("Learned to react to alerts quickly.") == set()
    assert "go" in technology_claims("Rewrote the worker in Go.")


def test_one_quantity_written_many_ways_is_one_claim() -> None:
    assert quantity_claims("1200 images") == quantity_claims("1,200 images")
    assert quantity_claims("1200 images") == quantity_claims("1.2K images")
    assert quantity_claims("30% faster") == quantity_claims("30 percent faster")
    assert quantity_claims("in 2 weeks") == quantity_claims("in two weeks")
    assert quantity_claims("500 outputs") == quantity_claims("five hundred outputs")


def test_quantities_in_words_are_claims() -> None:
    source = "Built a service that loads catalogs."
    for rewrite in (
        "Built a service that loads catalogs, tripling throughput.",
        "Built a service that loads thousands of catalogs.",
        "Built a service that loads catalogs for a dozen teams.",
        "Built a service that loads catalogs, halving failures.",
    ):
        assert added_quantities(rewrite, source), rewrite


def test_one_is_not_read_as_a_metric() -> None:
    assert quantity_claims("One of the services, on one page.") == set()


def test_role_promotion_is_flagged_only_when_the_source_does_not_say_it() -> None:
    assert role_inflation("Led the build of a catalog loader.", "Built a catalog loader.")
    assert not role_inflation("Led the build of a catalog loader.", "Led a catalog loader build.")
    assert role_inflation("Wrote company-wide SQL reports.", "Wrote SQL reports.")


def test_naming_a_lead_is_not_leading() -> None:
    source = "Reported precision to the product lead."
    assert not role_inflation("Shared precision results with product leads.", source)
    assert role_inflation("Led precision reporting.", source)
