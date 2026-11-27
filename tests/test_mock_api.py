"""Tests for the MOCK SaaS configuration API (M1).

All requests go through fastapi.testclient.TestClient (in-memory, no network).
Every "unchanged" check reads the value back with a GET against the API.
"""

import pytest
from fastapi.testclient import TestClient

ACME = {"X-Mock-Tenant": "acme"}
EMPTYCO = {"X-Mock-Tenant": "emptyco"}


def new_client():
    # Imported here so each test reports its own failure while app.py does not exist yet.
    from guarded_config.mock_api.app import create_app

    return TestClient(create_app())


@pytest.fixture
def client():
    return new_client()


def get_setting(client, key):
    response = client.get(f"/tenants/acme/settings/{key}", headers=ACME)
    assert response.status_code == 200
    return response.json()


def test_01_list_acme_has_three_settings_at_version_1(client):
    response = client.get("/tenants/acme/settings", headers=ACME)
    assert response.status_code == 200
    assert response.json() == [
        {"key": "approvals.chain", "value": ["manager", "hr"], "version": 1},
        {"key": "leave.annual_days", "value": 24, "version": 1},
        {"key": "payroll.cutoff_day", "value": 25, "version": 1},
    ]


def test_02_list_emptyco_is_empty(client):
    response = client.get("/tenants/emptyco/settings", headers=EMPTYCO)
    assert response.status_code == 200
    assert response.json() == []


def test_03_unknown_tenant_is_404(client):
    response = client.get("/tenants/nope/settings", headers={"X-Mock-Tenant": "nope"})
    assert response.status_code == 404


def test_04_get_known_key(client):
    response = client.get("/tenants/acme/settings/payroll.cutoff_day", headers=ACME)
    assert response.status_code == 200
    assert response.json() == {"key": "payroll.cutoff_day", "value": 25, "version": 1}


def test_05_get_unknown_key_is_404(client):
    response = client.get("/tenants/acme/settings/no.such.key", headers=ACME)
    assert response.status_code == 404


def test_06_missing_tenant_header_is_401(client):
    assert client.get("/tenants/acme/settings").status_code == 401
    assert client.get("/tenants/acme/settings/leave.annual_days").status_code == 401
    # Runs before the 404 checks and before body validation.
    assert client.get("/tenants/nope/settings").status_code == 401
    put = client.put("/tenants/acme/settings/leave.annual_days", json={"wrong": "shape"})
    assert put.status_code == 401


def test_07a_tenant_mismatch_get_is_403(client):
    assert client.get("/tenants/acme/settings", headers=EMPTYCO).status_code == 403
    assert client.get("/tenants/acme/settings/leave.annual_days", headers=EMPTYCO).status_code == 403
    # Runs before the 404 check for an unknown tenant.
    assert client.get("/tenants/nope/settings", headers=ACME).status_code == 403


def test_07b_tenant_mismatch_put_is_403_and_changes_nothing(client):
    put = client.put(
        "/tenants/acme/settings/leave.annual_days",
        headers=EMPTYCO,
        json={"value": 30, "expected_version": 1},
    )
    assert put.status_code == 403
    assert get_setting(client, "leave.annual_days") == {
        "key": "leave.annual_days",
        "value": 24,
        "version": 1,
    }


def test_08_valid_put_writes_and_bumps_version(client):
    put = client.put(
        "/tenants/acme/settings/leave.annual_days",
        headers=ACME,
        json={"value": 30, "expected_version": 1},
    )
    assert put.status_code == 200
    assert put.json()["version"] == 2
    assert get_setting(client, "leave.annual_days") == {
        "key": "leave.annual_days",
        "value": 30,
        "version": 2,
    }


def test_09_stale_put_is_409_and_changes_nothing(client):
    first = client.put(
        "/tenants/acme/settings/leave.annual_days",
        headers=ACME,
        json={"value": 30, "expected_version": 1},
    )
    assert first.status_code == 200

    stale = client.put(
        "/tenants/acme/settings/leave.annual_days",
        headers=ACME,
        json={"value": 40, "expected_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json() == {"detail": "version_conflict", "current_version": 2}
    assert get_setting(client, "leave.annual_days") == {
        "key": "leave.annual_days",
        "value": 30,
        "version": 2,
    }


INVALID_VALUES = [
    pytest.param("leave.annual_days", 61, id="annual_days-61"),
    pytest.param("leave.annual_days", -1, id="annual_days-minus1"),
    pytest.param("leave.annual_days", True, id="annual_days-true"),
    pytest.param("leave.annual_days", "24", id="annual_days-str"),
    pytest.param("payroll.cutoff_day", 0, id="cutoff_day-0"),
    pytest.param("payroll.cutoff_day", 29, id="cutoff_day-29"),
    pytest.param("approvals.chain", [], id="chain-empty"),
    pytest.param("approvals.chain", ["a", "a"], id="chain-duplicate"),
    pytest.param("approvals.chain", ["", "hr"], id="chain-empty-string"),
    pytest.param("approvals.chain", ["  ", "hr"], id="chain-whitespace-name"),
    pytest.param("approvals.chain", ["a", "b", "c", "d", "e", "f"], id="chain-six-items"),
]


@pytest.mark.parametrize("key,bad_value", INVALID_VALUES)
def test_10_invalid_value_is_422_and_changes_nothing(client, key, bad_value):
    before = get_setting(client, key)
    put = client.put(
        f"/tenants/acme/settings/{key}",
        headers=ACME,
        json={"value": bad_value, "expected_version": 1},
    )
    assert put.status_code == 422
    assert get_setting(client, key) == before


def test_11_put_unknown_key_is_404(client):
    put = client.put(
        "/tenants/acme/settings/leave.sick_days",
        headers=ACME,
        json={"value": 5, "expected_version": 0},
    )
    assert put.status_code == 404
    assert client.get("/tenants/acme/settings/leave.sick_days", headers=ACME).status_code == 404


def test_12_every_response_has_mock_header(client):
    responses = [
        client.get("/tenants/acme/settings", headers=ACME),  # 200
        client.get("/tenants/acme/settings/no.such.key", headers=ACME),  # 404
        client.get("/tenants/acme/settings"),  # 401
        client.get("/tenants/acme/settings", headers=EMPTYCO),  # 403
        client.put(
            "/tenants/acme/settings/leave.annual_days",
            headers=ACME,
            json={"value": 61, "expected_version": 1},
        ),  # 422
        client.put(
            "/tenants/acme/settings/leave.annual_days",
            headers=ACME,
            json={"value": 30, "expected_version": 7},
        ),  # 409
    ]
    assert [r.status_code for r in responses] == [200, 404, 401, 403, 422, 409]
    for response in responses:
        assert response.headers.get("X-Mock") == "true"


def test_13_two_apps_do_not_share_state():
    first = new_client()
    second = new_client()
    put = first.put(
        "/tenants/acme/settings/leave.annual_days",
        headers=ACME,
        json={"value": 30, "expected_version": 1},
    )
    assert put.status_code == 200
    assert get_setting(first, "leave.annual_days")["value"] == 30
    assert get_setting(second, "leave.annual_days") == {
        "key": "leave.annual_days",
        "value": 24,
        "version": 1,
    }


def test_14_put_unset_key_with_version_0_creates_it(client):
    put = client.put(
        "/tenants/emptyco/settings/leave.annual_days",
        headers=EMPTYCO,
        json={"value": 10, "expected_version": 0},
    )
    assert put.status_code == 200
    assert put.json()["version"] == 1
    get = client.get("/tenants/emptyco/settings/leave.annual_days", headers=EMPTYCO)
    assert get.status_code == 200
    assert get.json() == {"key": "leave.annual_days", "value": 10, "version": 1}


def test_15_put_unset_key_with_version_1_is_409(client):
    put = client.put(
        "/tenants/emptyco/settings/leave.annual_days",
        headers=EMPTYCO,
        json={"value": 10, "expected_version": 1},
    )
    assert put.status_code == 409
    assert put.json() == {"detail": "version_conflict", "current_version": 0}
    get = client.get("/tenants/emptyco/settings/leave.annual_days", headers=EMPTYCO)
    assert get.status_code == 404
