import pytest
from fastapi.testclient import TestClient

from cobsquay.app import create_app
from cobsquay.cut_registry import CUT_HANDLERS, run_cut

#: 刀6 已实防（见 tests/test_cut06_cobs_oob.py），不再返回 pending。
PENDING_CUTS = [i for i in range(1, 16) if i != 6]


@pytest.mark.parametrize("cut_id", PENDING_CUTS)
def test_cut_handler_pending(cut_id):
    assert cut_id in CUT_HANDLERS
    res = run_cut(cut_id, {"probe": True})
    assert res["status"] == "pending"
    assert res["writes_formal"] is False


def test_cut_api():
    client = TestClient(create_app())
    login = client.post("/api/auth/login", json={"username": "quay01", "password": "quay01"})
    headers = {"Authorization": "Bearer " + login.json()["token"]}
    res = client.post("/api/cuts/7/probe", headers=headers, json={})
    assert res.json()["status"] == "pending"
