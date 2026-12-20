import os
import re

import pytest
from fastapi.testclient import TestClient

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db_dir = tmp_path_factory.mktemp("db")
    os.environ["REFERENCE_DB_PATH"] = str(db_dir / "reference.sqlite")
    os.environ["CHECKPOINT_DB_PATH"] = str(db_dir / "checkpoints.sqlite")
    os.environ["LLM_REPLAY_MODE"] = "replay"
    from main import app

    with TestClient(app) as test_client:
        yield test_client


def ingest_item(path, file_type, namespace):
    return {"pre_signed_url": os.path.join(DATA_DIR, path), "file_type": file_type, "namespace_name": namespace}


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_empty_store_has_no_counts_and_no_workflows(client):
    assert client.get("/reference").json()["record_counts"] == {}
    assert client.get("/workflows").json() == []


def test_file_under_wrong_namespace_fails_with_reason_and_stores_nothing(client):
    result = client.post("/ingestion/ingest", json=ingest_item("product_master.csv", "csv", "registrations")).json()
    assert result["status"] == "FAILED"
    assert result["chunk_count"] == 0
    assert "registrations" in result["error_detail"]
    assert client.get("/reference").json()["record_counts"] == {}


def test_file_outside_data_directory_is_refused(client):
    result = client.post(
        "/ingestion/ingest", json={"pre_signed_url": "/etc/hosts", "file_type": "txt", "namespace_name": "source_documents"}
    ).json()
    assert result["status"] == "FAILED"


def test_remote_host_not_allowed_is_refused(client):
    result = client.post(
        "/ingestion/ingest",
        json={"pre_signed_url": "http://169.254.169.254/latest", "file_type": "txt", "namespace_name": "source_documents"},
    ).json()
    assert result["status"] == "FAILED"
    assert "INGESTION_ALLOWED_HOSTS" in result["error_detail"]


def test_empty_and_duplicate_ingestion_requests_are_rejected(client):
    assert client.post("/ingestion/ingest", json=[]).status_code == 422
    item = ingest_item("product_master.csv", "csv", "products")
    assert client.post("/ingestion/ingest", json=[item, item]).status_code == 422


def test_ingesting_records_reports_counts_and_is_idempotent(client):
    batch = [
        ingest_item("product_master.csv", "csv", "products"),
        ingest_item("registration_master.csv", "csv", "registrations"),
        ingest_item("regulatory_events/SYN-1002.json", "json", "events"),
    ]
    first = client.post("/ingestion/ingest", json=batch).json()
    assert [item["status"] for item in first] == ["COMPLETED"] * 3
    counts = client.get("/reference").json()["record_counts"]
    assert counts == {"events": 1, "products": 4, "registrations": 6}
    client.post("/ingestion/ingest", json=batch)
    assert client.get("/reference").json()["record_counts"] == counts


def test_unknown_event_cannot_start_a_workflow(client):
    assert client.post("/workflows", json={"event_id": "SYN-9999"}).status_code == 404


def test_unknown_workflow_is_not_found(client):
    assert client.get("/workflows/not-a-real-id").status_code == 404
    assert client.post("/workflows/not-a-real-id/resume", json={"review_id": "r-1", "reviewer": "Mohit", "response": "Approved"}).status_code == 404


def test_reviewer_rule_served_to_the_console_matches_the_model(client):
    config = client.get("/ui-config").json()
    pattern = re.compile(config["reviewer_pattern"])
    assert pattern.fullmatch("Mohit")
    assert pattern.fullmatch("maria.reg@example.com")
    assert not pattern.fullmatch("<b>Mohit</b>")
    assert not pattern.fullmatch(" leading space")
    assert config["reviewer_rule"]
