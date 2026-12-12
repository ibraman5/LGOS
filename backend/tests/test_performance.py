"""Basic response-time budgets on the demo dataset (≈5k requests, 25 units). Catches accidental N+1 regressions."""

import time

import pytest

BUDGETS_MS = {
    "/api/dashboard/executive": 1500,
    "/api/ops/layers/requests": 1000,
    "/api/ops/districts": 600,
    "/api/org/units": 500,
    "/api/memory/search?q=road": 400,
}


@pytest.mark.parametrize("path,budget", BUDGETS_MS.items())
def test_response_time(as_user, path, budget):
    s = as_user("governor")
    s.get(path)  # warm-up
    t = time.perf_counter()
    r = s.get(path)
    ms = (time.perf_counter() - t) * 1000
    assert r.status_code == 200
    assert ms < budget, f"{path} took {ms:.0f} ms (budget {budget} ms)"


def test_simulation_time(as_user):
    s = as_user("governor")
    t = time.perf_counter()
    assert s.post("/api/simulator/run", json={"kind": "budget_cut", "inputs": {"pct": 0.1}}).status_code == 200
    assert (time.perf_counter() - t) < 1.5
