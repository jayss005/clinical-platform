"""Bad inputs and unsafe queries, run on small made-up data."""
import duckdb
import pytest
from fastapi.testclient import TestClient

from api import create_app
from pipeline.ingest import load
from pipeline.normalize import normalize
from pipeline.privacy import load_key, save_private
from pipeline.research import count_patients

PATIENTS = 40


def write(folder, name, header, rows):
    (folder / f"{name}.csv").write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")


def make_data(folder):
    """40 adults with diabetes on metformin, plus deliberately bad rows."""
    ids = range(PATIENTS)
    write(folder, "patients", "Id,BIRTHDATE,DEATHDATE,SSN,DRIVERS,PASSPORT,FIRST,LAST,ADDRESS",
          [f"real{i},1980-01-01,,999-00-{i},DRV{i},,Firstname{i},Lastname{i},Street {i}"
           for i in ids])
    write(folder, "conditions", "START,STOP,PATIENT,CODE,DESCRIPTION",
          [f"2000-01-01,,real{i},44054006,Diabetes" for i in ids])
    write(folder, "medications", "START,STOP,PATIENT,CODE,DESCRIPTION",
          [f"2018-03-01T10:00:00Z,,real{i},860975,Metformin" for i in ids])
    # 34 patients above 7.0 and 6 more between 6.5 and 7.0.
    good = [f"2018-04-01T00:00:00Z,real{i},4548-4,HbA1c,{7.2 if i < 34 else 6.7},%,numeric"
            for i in ids]
    bad = [
        "2018-05-01T00:00:00Z,real1,4548-4,HbA1c,9.9,mg/dL,numeric",      # wrong unit
        "2018-02-30T00:00:00Z,real2,4548-4,HbA1c,9.9,%,numeric",          # impossible date
        "2018-05-01T00:00:00Z,nobody,4548-4,HbA1c,9.9,%,numeric",         # unknown patient
    ]
    write(folder, "observations", "DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS,TYPE", good + bad)


def build(folder, shift_dates=True):
    make_data(folder)
    db = duckdb.connect()
    load(db, folder)
    normalize(db)
    target = folder / "clinical.duckdb"
    save_private(db, target, load_key(folder / "test.key"), shift_dates)
    return db, target


@pytest.fixture
def built(tmp_path):
    return build(tmp_path)


@pytest.fixture
def client(built, tmp_path):
    return TestClient(create_app(built[1], tmp_path / "history.json"))


@pytest.mark.parametrize("reason", ["wrong or missing unit", "impossible date",
                                    "unknown or rejected patient"])
def test_bad_row_is_rejected_and_logged(built, reason):
    found = built[0].execute(
        "SELECT count(*) FROM issues WHERE reason = ?", [reason]).fetchone()[0]
    assert found == 1


def test_no_identifiers_in_saved_data(built):
    with duckdb.connect(str(built[1]), read_only=True) as db:
        text = "".join(str(db.execute(f"SELECT * FROM {table}").fetchall())
                       for table in ["patients", "conditions", "medications", "observations"])
    for secret in ["real1", "999-00-", "DRV1", "Firstname", "Lastname", "Street"]:
        assert secret not in text


@pytest.mark.parametrize("shift_dates", [True, False])
def test_date_shifting_keeps_the_answer(tmp_path, shift_dates):
    _, target = build(tmp_path, shift_dates)
    with duckdb.connect(str(target), read_only=True) as db:
        assert count_patients(db) == PATIENTS


def test_research_answer(client):
    assert client.get("/research").json() == {"count": PATIENTS}


def test_query_for_a_tiny_group_is_refused(client):
    response = client.get("/count/lab", params={"code": "4548-4", "above": 9})
    assert response.status_code == 403


def test_subtraction_attack_is_refused(client):
    first = client.get("/count/lab", params={"code": "4548-4", "above": 6.5})
    second = client.get("/count/lab", params={"code": "4548-4", "above": 7.0})
    assert first.json() == {"count": PATIENTS}
    assert second.status_code == 403  # 34 patients: 6 fewer than the first answer


@pytest.mark.parametrize("url", [
    "/count/lab?code=4548-4&above=6.9",
    "/count/lab?code=4548-4&above=nan",
    "/count/diagnosis?code=1%20OR%201=1",
    "/count/drug?name=a",
])
def test_bad_parameters_are_rejected(client, url):
    assert client.get(url).status_code == 422


def test_messy_but_valid_values_are_still_read(tmp_path):
    """Another folder may use spaces in timestamps, other capitals or padding."""
    make_data(tmp_path)
    ids = range(PATIENTS)
    write(tmp_path, "conditions", "START,STOP,PATIENT,CODE,DESCRIPTION",
          [f"2000-01-01,,real{i}, 44054006 ,Diabetes" for i in ids])
    write(tmp_path, "medications", "START,STOP,PATIENT,CODE,DESCRIPTION",
          [f'2018-03-01 10:00:00,,real{i},111,"METFORMIN, new brand"' for i in ids])
    write(tmp_path, "observations", "DATE,PATIENT,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
          [f"2018-04-01T00:00:00+05:30,real{i},4548-4,HbA1c, 6.5 ,%,Numeric" for i in ids])
    db = duckdb.connect()
    load(db, tmp_path)
    normalize(db)
    target = tmp_path / "clinical.duckdb"
    save_private(db, target, load_key(tmp_path / "test.key"))
    with duckdb.connect(str(target), read_only=True) as safe:
        assert count_patients(safe) == PATIENTS


def test_home_page_loads(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Clinical counts" in response.text


def test_options_returns_supported_entries_without_identifiers(client):
    response = client.get("/options")
    assert response.status_code == 200
    data = response.json()
    assert data["diagnoses"] == [{"code": "44054006", "label": "Type 2 Diabetes"}]
    assert data["medications"] == [{"value": "metformin", "label": "Metformin"}]
    assert data["labs"] == [
        {"code": "4548-4", "label": "HbA1c (Hemoglobin A1c)", "unit": "%"}
    ]
    text = response.text
    for secret in ["real1", "P_", "999-00-", "Firstname"]:
        assert secret not in text
