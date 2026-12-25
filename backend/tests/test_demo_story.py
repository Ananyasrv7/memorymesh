"""Runs the Acme demo story end to end and checks every decision and the resulting state."""
import json
from pathlib import Path

DEMO = json.loads((Path(__file__).resolve().parent.parent / "data" / "demo_acme.json").read_text())


def by_obj(client, subject, obj):
    mems = client.get("/api/memories", params={"subject": subject}).json()
    return next(m for m in mems if m["object"] == obj)


def test_each_step_makes_expected_decision(client):
    for ev in DEMO["events"]:
        if ev.get("requires_llm"):
            continue
        res = client.post("/api/demo/step")
        assert res.status_code == 200, res.text
        action = res.json()[0]["decision"]["action"]
        assert action == ev["expect"], f"step {ev['step']} ({ev['title']}): got {action}, expected {ev['expect']}"


def test_final_state(client):
    client.post("/api/demo/run")

    v310 = by_obj(client, "api-prod", "3.10")
    v312 = by_obj(client, "api-prod", "3.12")
    v39 = by_obj(client, "api-prod", "3.9")
    v27 = by_obj(client, "api-prod", "2.7")

    # REPLACE closed 3.10 at the upgrade date; 3.12 is current
    assert v310["status"] == "historical" and v310["valid_to"].startswith("2026-11-18")
    assert v312["status"] == "active" and v312["valid_to"] is None
    # corroborated by Slack -> confidence above the wiki's base trust
    assert v310["confidence"] > 0.9 and len(v310["corroborating_source_ids"]) == 1
    # late-arriving 2024 record placed in history, ending where 3.10 began
    assert v39["status"] == "historical" and v39["valid_to"].startswith("2026-06-01")
    # intern note rejected
    assert v27["status"] == "rejected"

    # cascade: payments-service certification flagged
    cert = client.get("/api/memories", params={"subject": "payments-service"}).json()[0]
    assert cert["needs_review"] is True and cert["confidence"] < 0.9

    # dispute -> both region claims in the review inbox
    review = client.get("/api/review").json()
    assert {m["object"] for m in review["disputed"]} == {"ap-south-1", "us-east-1"}
    assert [m["subject"] for m in review["needs_review"]] == ["payments-service"]

    # MODIFY: new schedule active, old one historical
    assert by_obj(client, "postgres-main", "daily at 02:00 and 14:00")["status"] == "active"
    assert by_obj(client, "postgres-main", "daily at 02:00")["status"] == "historical"


def test_time_travel(client):
    client.post("/api/demo/run")
    now = client.get("/api/memories", params={"subject": "api-prod", "include_all": False}).json()
    assert "3.12" in {m["object"] for m in now if m["predicate"] == "python_version"}

    nov1 = client.get("/api/memories", params={"subject": "api-prod", "as_of": "2026-11-01T00:00:00Z", "include_all": False}).json()
    assert {m["object"] for m in nov1 if m["predicate"] == "python_version"} == {"3.10"}

    y2024 = client.get("/api/memories", params={"subject": "api-prod", "as_of": "2025-01-01T00:00:00Z", "include_all": False}).json()
    assert {m["object"] for m in y2024 if m["predicate"] == "python_version"} == {"3.9"}

    # Transaction time: on 21 Nov we had not received the 2024 runbook yet, so 2025 looked empty
    before_runbook = client.get("/api/memories", params={
        "subject": "api-prod", "as_of": "2025-01-01T00:00:00Z", "known_at": "2026-11-21T00:00:00Z", "include_all": False}).json()
    assert not [m for m in before_runbook if m["predicate"] == "python_version"]

    # And on 1 Nov we still believed 3.10 was current
    believed = client.get("/api/memories", params={"subject": "api-prod", "known_at": "2026-11-01T00:00:00Z", "include_all": False}).json()
    assert {m["object"] for m in believed if m["predicate"] == "python_version"} == {"3.10"}


def test_query_modes(client):
    client.post("/api/demo/run")
    mm = client.post("/api/query", json={"question": "What Python version does api-prod run?"}).json()
    objs = [m["object"] for m in mm["memories"] if m["predicate"] == "python_version"]
    assert objs == ["3.12"]  # only the currently valid version is retrieved
    assert "3.12" in mm["answer"]

    naive = client.post("/api/query", json={"question": "What Python version does api-prod run?", "mode": "naive", "top_k": 8}).json()
    naive_objs = {m["object"] for m in naive["memories"] if m["predicate"] == "python_version"}
    assert len(naive_objs) >= 3  # stale and rejected versions leak into naive RAG

    ctx = client.post("/api/query", json={"question": "Who is on call?", "context": {"system": "database"}}).json()
    assert [m["object"] for m in ctx["memories"] if m["predicate"] == "on_call"] == ["priya"]


def test_review_resolution(client):
    client.post("/api/demo/run")
    review = client.get("/api/review").json()
    ap = next(m for m in review["disputed"] if m["object"] == "ap-south-1")
    res = client.post(f"/api/review/{ap['id']}", json={"action": "accept"})
    assert res.status_code == 200, res.text
    assert by_obj(client, "api-prod", "ap-south-1")["status"] == "active"
    assert by_obj(client, "api-prod", "us-east-1")["status"] == "rejected"

    cert = client.get("/api/review").json()["needs_review"][0]
    res = client.post(f"/api/review/{cert['id']}", json={"action": "confirm"})
    assert res.status_code == 200
    assert res.json()["decision"]["target_ids"] == [by_obj(client, "api-prod", "3.12")["id"]]
    assert client.get("/api/review").json()["needs_review"] == []


def test_same_time_higher_trust_overrides(client):
    base = {"subject": "db-1", "predicate": "owner", "valid_from": "2026-11-01T00:00:00Z", "observed_at": "2026-11-01T00:00:00Z"}
    client.post("/api/ingest/fact", json={**base, "object": "alice", "source": "Slack", "source_kind": "chat"})
    r = client.post("/api/ingest/fact", json={**base, "object": "bob", "source": "CMDB", "source_kind": "system"}).json()
    assert r["decision"]["action"] == "REPLACE"
    assert by_obj(client, "db-1", "alice")["status"] == "rejected"


def test_benchmark_structured():
    from app.benchmark import run

    res = run(per_category=3, progress=lambda *_: None)
    mm = res["overall"]["memorymesh"]
    assert mm["decision"] == 100.0 and mm["current"] == 100.0 and mm["time_travel"] == 100.0
    assert res["overall"]["append_only"]["current"] < 50
