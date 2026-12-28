"""Dataset API endpoints: upload (the bytes to the store), list, show, remove, column metadata, a page of rows
and a column's statistics. The routes for operations, the action log, versions and restore are gone (#363)."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.operations.init import init_project
from latris.server.app import create_app


def _build_project(base: Path) -> Path:
    root = base / "demo"
    init_project(root, statement="Test Q?")
    return root


@pytest.fixture
def project(built_once) -> Path:
    root = built_once(_build_project)
    return root


@pytest.fixture
def client(project: Path) -> TestClient:
    app = create_app(project_root=project)
    return TestClient(app)


def _csv_bytes(rows: list[list[str]]) -> bytes:
    """Build a CSV file as bytes from a list of rows."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerows(rows)
    return buf.getvalue().encode()


@pytest.fixture
def sample_csv() -> bytes:
    return _csv_bytes(
        [
            ["name", "price", "quantity"],
            ["Widget", "9.99", "100"],
            ["Gadget", "19.99", "50"],
            ["Doohickey", "4.99", "200"],
        ]
    )


@pytest.fixture
def uploaded_dataset(client: TestClient, sample_csv: bytes) -> dict:
    """Upload a dataset and return its info."""
    resp = client.post(
        "/api/datasets/upload",
        files={"file": ("test.csv", sample_csv, "text/csv")},
        data={"name": "Test Dataset", "description": "For testing"},
    )
    assert resp.status_code == 201
    return resp.json()["result"]


# ── Upload ────────────────────────────────────────────────────────────


def test_upload_dataset(client: TestClient, sample_csv: bytes) -> None:
    resp = client.post(
        "/api/datasets/upload",
        files={"file": ("sales.csv", sample_csv, "text/csv")},
        data={"name": "Sales Data"},
    )
    assert resp.status_code == 201
    data = resp.json()
    assert "result" in data
    assert "commit_sha" in data
    assert len(data["commit_sha"]) == 40
    # The result should have an id and columns
    assert "id" in data["result"]
    assert "columns" in data["result"]


def test_upload_without_name_uses_filename(client: TestClient, sample_csv: bytes) -> None:
    resp = client.post(
        "/api/datasets/upload",
        files={"file": ("inventory.csv", sample_csv, "text/csv")},
    )
    assert resp.status_code == 201
    result = resp.json()["result"]
    # Name should be derived from filename or be non-empty
    assert result["name"]


# ── List ──────────────────────────────────────────────────────────────


def test_list_datasets_empty(client: TestClient) -> None:
    resp = client.get("/api/datasets")
    assert resp.status_code == 200
    assert resp.json() == []


def test_list_datasets_after_upload(client: TestClient, uploaded_dataset: dict) -> None:
    resp = client.get("/api/datasets")
    assert resp.status_code == 200
    datasets = resp.json()
    assert len(datasets) == 1
    assert datasets[0]["id"] == uploaded_dataset["id"]


# ── Get single ────────────────────────────────────────────────────────


def test_get_dataset_by_id(client: TestClient, uploaded_dataset: dict) -> None:
    ds_id = uploaded_dataset["id"]
    resp = client.get(f"/api/datasets/{ds_id}")
    assert resp.status_code == 200
    assert resp.json()["id"] == ds_id


def test_get_dataset_not_found(client: TestClient) -> None:
    resp = client.get("/api/datasets/nonexistent-id")
    assert resp.status_code in (404, 422, 500)


# ── Delete ────────────────────────────────────────────────────────────


def test_delete_dataset(client: TestClient, uploaded_dataset: dict) -> None:
    ds_id = uploaded_dataset["id"]
    resp = client.delete(f"/api/datasets/{ds_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert "commit_sha" in data

    # Should no longer appear in list
    listing = client.get("/api/datasets").json()
    assert all(d["id"] != ds_id for d in listing)


# ── Preview ───────────────────────────────────────────────────────────


def test_preview_data(client: TestClient, uploaded_dataset: dict) -> None:
    ds_id = uploaded_dataset["id"]
    resp = client.get(f"/api/datasets/{ds_id}/preview")
    assert resp.status_code == 200
    data = resp.json()
    assert "columns" in data
    assert "rows" in data
    assert "total_rows" in data
    assert data["total_rows"] == 3
    assert "name" in data["columns"]


def test_preview_with_offset_and_limit(client: TestClient, uploaded_dataset: dict) -> None:
    ds_id = uploaded_dataset["id"]
    resp = client.get(f"/api/datasets/{ds_id}/preview", params={"offset": 1, "limit": 1})
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["rows"]) == 1


# ── Operations ────────────────────────────────────────────────────────


def test_update_column_metadata(client: TestClient, uploaded_dataset: dict) -> None:
    ds_id = uploaded_dataset["id"]
    resp = client.patch(
        f"/api/datasets/{ds_id}/columns/price",
        json={"role": "measure", "description": "Unit price in dollars"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "result" in data
    assert "commit_sha" in data


def test_update_one_column_field_leaves_the_other(client: TestClient, uploaded_dataset: dict) -> None:
    """The app changes one thing at a time (just the role); the description stays."""
    ds_id = uploaded_dataset["id"]
    client.patch(f"/api/datasets/{ds_id}/columns/price", json={"role": "feature", "description": "Unit price"})
    resp = client.patch(f"/api/datasets/{ds_id}/columns/price", json={"role": "target"})
    assert resp.status_code == 200, resp.text
    col = next(c for c in resp.json()["result"]["columns"] if c["name"] == "price")
    assert col["role"] == "target" and col["description"] == "Unit price"


# ── Actions ───────────────────────────────────────────────────────────


def test_upload_records_where_it_came_from_and_its_fingerprint(client: TestClient, sample_csv: bytes) -> None:
    import hashlib

    result = client.post("/api/datasets/upload", files={"file": ("sales.csv", sample_csv, "text/csv")},
                         data={"name": "Sales"}).json()["result"]
    assert result["location"] == "sales.csv"
    assert result["fingerprint"] == "sha256:" + hashlib.sha256(sample_csv).hexdigest()
    again = client.post("/api/datasets/upload", files={"file": ("sales.csv", sample_csv, "text/csv")},
                        data={"name": "Sales"})
    assert again.status_code == 201 and again.json()["commit_sha"] is None  # the same bytes: nothing changes


@pytest.mark.parametrize(("method", "path"), [
    ("post", "/operations"), ("get", "/actions"), ("post", "/versions"), ("get", "/versions"),
    ("post", "/versions/data-version_x/restore"),
])
def test_the_old_data_routes_are_gone(client: TestClient, uploaded_dataset: dict, method: str, path: str) -> None:
    resp = getattr(client, method)(f"/api/datasets/{uploaded_dataset['id']}{path}")
    assert resp.status_code in (404, 405)


# ── Stats ─────────────────────────────────────────────────────────────


def test_column_stats(client: TestClient, uploaded_dataset: dict) -> None:
    ds_id = uploaded_dataset["id"]
    resp = client.get(f"/api/datasets/{ds_id}/stats/price")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, dict)


# ── Shapes (#371) ─────────────────────────────────────────────────────


def test_uploaded_shapes_are_registered_as_shapes_and_are_not_a_table(client: TestClient) -> None:
    pytest.importorskip("geopandas")
    pytest.importorskip("pyogrio")
    geojson = (b'{"type": "FeatureCollection", "features": ['
               b'{"type": "Feature", "properties": {"id": "a", "people": 3}, '
               b'"geometry": {"type": "Point", "coordinates": [151.2, -33.9]}}, '
               b'{"type": "Feature", "properties": {"id": "b", "people": 5}, '
               b'"geometry": {"type": "Point", "coordinates": [144.9, -37.8]}}]}')
    resp = client.post("/api/datasets/upload", files={"file": ("sites.geojson", geojson, "application/geo+json")})
    assert resp.status_code == 201, resp.text
    dataset = resp.json()["result"]
    assert (dataset["name"], dataset["kind"], dataset["format"]) == ("sites", "shapes", "geojson")
    assert (dataset["rows"], dataset["columns"]) == (None, [])  # a table's: shapes say theirs under "shapes"
    info = dataset["shapes"]
    assert info["features"] == 2 and [c["name"] for c in info["columns"]] == ["id", "people"]
    assert info["geometry_types"] == {"Point": 2} and info["coordinate_system"] == "EPSG:4326"
    assert info["extent"] == [144.9, -37.8, 151.2, -33.9] and info["fingerprint"].startswith("sha256:")
    # A page of rows and a column's statistics read a table: shapes are refused in words, as a grid is.
    page = client.get(f"/api/datasets/{dataset['id']}/preview")
    assert page.status_code == 422 and "is shapes" in page.json()["detail"]
    # What is nearly shapes is refused saying what to give, and nothing is registered.
    part = client.post("/api/datasets/upload", files={"file": ("sites.shp", b"\x00\x00\x27\x0a", "application/octet-stream")})
    assert part.status_code == 422 and "put them in one .zip" in part.json()["detail"]
    assert [d["name"] for d in client.get("/api/datasets").json()] == ["sites"]


def _nested_parquet() -> bytes:
    pa = pytest.importorskip("pyarrow")
    pq = pytest.importorskip("pyarrow.parquet")
    out = io.BytesIO()
    pq.write_table(pa.table({"site": ["a", "b"], "readings": [[1.0, 2.0], [3.0]]}), out)
    return out.getvalue()


def _refusal(client: TestClient, filename: str, content: bytes) -> str:
    resp = client.post("/api/datasets/upload", files={"file": (filename, content, "application/octet-stream")})
    assert resp.status_code == 422, resp.text
    return str(resp.json()["detail"])


def test_a_refused_upload_names_the_file_that_was_chosen_not_the_temporary_copy(client: TestClient) -> None:
    """#541: the route registers a copy of the upload; a refusal of what it holds names the chosen file."""
    detail = _refusal(client, "nested.parquet", _nested_parquet())
    assert "nested.parquet" in detail and "tmp" not in detail.lower()


@pytest.mark.parametrize(("filename", "needs"), [("bad.nc", "xarray"), ("bad.geojson", "geopandas"),
                                                 ("bad.gpkg", "geopandas")])
def test_a_refused_grid_or_shapes_upload_names_the_chosen_file_too(client: TestClient, filename: str,
                                                                    needs: str) -> None:
    pytest.importorskip(needs)
    detail = _refusal(client, filename, b"this is not a " + filename.encode())
    assert filename in detail
    assert "tmp" not in detail.lower()


def test_a_chosen_name_with_a_folder_keeps_only_the_name(client: TestClient, sample_csv: bytes) -> None:
    resp = client.post("/api/datasets/upload", files={"file": ("C:\\Users\\me\\sales.csv", sample_csv, "text/csv")})
    assert resp.status_code == 201, resp.text
    assert (resp.json()["result"]["name"], resp.json()["result"]["location"]) == ("sales", "sales.csv")
