"""Concurrency tests for the guards (M5, decision 0003).

Tests 1-3 are real races: many OS threads hit the same guard at the same moment, released
together by a threading.Barrier (tests 1-2) or by the MOCK app's threadpool (test 3).
Each runs ROUNDS times so a lucky pass is unlikely. Every store call opens its own SQLite
connection, so each thread has its own.

Test 4 is an end-to-end outcome check across several MCP servers; see its docstring for
why it is not a real race.
"""

import asyncio
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import AsyncExitStack

import httpx
import pytest
from mcp import Client

from guarded_config.mcp_server import store
from guarded_config.mock_api.app import create_app

pytestmark = pytest.mark.anyio

ROUNDS = 20
THREADS = 16
BASE_URL = "http://mock-api"
KEY = "leave.annual_days"  # acme starts at value 24, version 1 (MOCK default seed)
ACME = {"X-Mock-Tenant": "acme"}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "proposals.db"
    store.init_db(path)
    return path


def run_together(calls):
    """Run each zero-argument callable in its own thread, all released by one Barrier.
    Returns their results in order; any exception in a thread fails the test."""
    barrier = threading.Barrier(len(calls), timeout=10)

    def worker(call):
        barrier.wait()
        return call()

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures = [pool.submit(worker, call) for call in calls]
        return [future.result(timeout=30) for future in futures]


def db_row(db_path, change_id):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM proposals WHERE change_id = ?", (change_id,)).fetchone())
    finally:
        conn.close()


def new_proposal(db_path, old_value=24, base_version=1, new_value=30, approve=False):
    change_id = store.create_proposal(db_path, "acme", KEY, old_value, base_version, new_value)["change_id"]
    if approve:
        assert store.decide(db_path, "acme", change_id, "approved", "hr-lead")
    return change_id


def test_01_only_one_thread_claims_an_approved_proposal(db_path):
    for round_ in range(ROUNDS):
        change_id = new_proposal(db_path, approve=True)
        results = run_together([lambda: store.claim_for_apply(db_path, "acme", change_id)] * THREADS)
        assert results.count(True) == 1, f"round {round_}: {results.count(True)} winners"
        assert db_row(db_path, change_id)["status"] == "applying"


def test_02_only_one_decision_wins(db_path):
    for round_ in range(ROUNDS):
        change_id = new_proposal(db_path)
        calls = []
        for i in range(THREADS // 2):
            calls.append(lambda i=i: ("approved", f"approver-{i}", store.decide(db_path, "acme", change_id, "approved", f"approver-{i}")))
            calls.append(lambda i=i: ("rejected", f"rejecter-{i}", store.decide(db_path, "acme", change_id, "rejected", f"rejecter-{i}")))
        results = run_together(calls)
        winners = [(decision, name) for decision, name, won in results if won]
        assert len(winners) == 1, f"round {round_}: {len(winners)} winners"
        row = db_row(db_path, change_id)
        assert (row["status"], row["decided_by"]) == winners[0]


async def test_03_mock_compare_and_set_lets_one_put_win():
    for round_ in range(ROUNDS):
        mock_app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=mock_app), base_url=BASE_URL) as http:
            # The MOCK's PUT handler is a sync FastAPI function, so each request runs on its own
            # threadpool thread: these PUTs really do overlap inside the MOCK app.
            responses = await asyncio.gather(
                *[
                    http.put(f"/tenants/acme/settings/{KEY}", headers=ACME, json={"value": 30 + i, "expected_version": 1})
                    for i in range(THREADS)
                ]
            )
            statuses = sorted(response.status_code for response in responses)
            setting = (await http.get(f"/tenants/acme/settings/{KEY}", headers=ACME)).json()
        assert statuses.count(200) == 1, f"round {round_}: {statuses.count(200)} winners"
        assert statuses.count(409) == THREADS - 1
        assert setting["version"] == 2


async def test_04_several_agents_apply_once(db_path):
    """Eight separate MCP servers (separate agents) share one DB file and one MOCK app.

    Not a real race: every server runs in this one event loop, and claim_for_apply is a
    synchronous call with no await inside it, so the claims run one after another. This
    checks the end-to-end outcome (one applied result, one PUT); tests 1-3 are the races.
    """
    from guarded_config.mcp_server.server import build_server

    agents = 8
    mock_app = create_app()
    requests = []

    async def record(request):
        requests.append(request.method)

    async with AsyncExitStack() as stack:
        clients = []
        for _ in range(agents):
            http = await stack.enter_async_context(
                httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=mock_app), base_url=BASE_URL, event_hooks={"request": [record]}
                )
            )
            clients.append(await stack.enter_async_context(Client(build_server(http, "acme", db_path))))

        for round_ in range(ROUNDS):
            version = round_ + 1  # the MOCK's current version before this round
            current = 24 if round_ == 0 else 30 + round_ - 1
            change_id = new_proposal(db_path, current, version, 30 + round_, approve=True)
            requests.clear()

            results = await asyncio.gather(*[c.call_tool("apply_change", {"change_id": change_id}) for c in clients])

            applied = [r for r in results if not r.is_error and r.structured_content["status"] == "applied"]
            assert len(applied) == 1, f"round {round_}: {len(applied)} applied"
            assert requests.count("PUT") == 1, f"round {round_}: {requests.count('PUT')} PUTs"
            setting = (await clients[0].call_tool("get_setting", {"key": KEY})).structured_content
            assert (setting["value"], setting["version"]) == (30 + round_, version + 1)
            assert db_row(db_path, change_id)["status"] == "applied"
