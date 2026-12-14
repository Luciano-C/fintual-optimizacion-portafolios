from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.optimizer import TRADING_DAYS_PER_YEAR, load_returns

client = TestClient(app)
CSV_BYTES = (Path(__file__).parent.parent / "data" / "returns.csv").read_bytes()


def post(risk_level, max_weight, csv_bytes=CSV_BYTES):
    return client.post(
        "/optimize-portfolio",
        files={"file": ("returns.csv", csv_bytes, "text/csv")},
        data={"risk_level": risk_level, "max_weight": max_weight},
    )


def portfolio_volatility(weights: dict[str, float]) -> float:
    returns = load_returns(CSV_BYTES)
    w = np.array([weights[t] for t in returns.columns])
    return float(np.sqrt(w @ returns.cov().to_numpy() @ w * TRADING_DAYS_PER_YEAR))


def test_root_redirects_to_docs():
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/docs"


def test_example_request_from_the_spec():
    response = post(1.0, 0.15)
    assert response.status_code == 200
    weights = response.json()["optimal_portfolio"]

    assert set(weights) == set(load_returns(CSV_BYTES).columns)
    assert sum(weights.values()) == pytest.approx(1, abs=1e-4)
    assert all(0 <= w <= 0.15 + 1e-4 for w in weights.values())


@pytest.mark.parametrize("risk_level", [0.10, 0.12, 0.15])
def test_volatility_respects_risk_level(risk_level):
    response = post(risk_level, 0.15)
    assert response.status_code == 200
    assert portfolio_volatility(response.json()["optimal_portfolio"]) <= risk_level + 1e-4


def test_more_risk_allowed_means_more_expected_return():
    returns = load_returns(CSV_BYTES)
    mu = returns.mean() * TRADING_DAYS_PER_YEAR

    def expected_return(risk_level):
        weights = post(risk_level, 0.15).json()["optimal_portfolio"]
        return sum(mu[t] * w for t, w in weights.items())

    assert expected_return(0.15) >= expected_return(0.10)


def test_risk_level_too_low_is_rejected():
    response = post(0.01, 0.15)
    assert response.status_code == 422
    assert "lowest achievable" in response.json()["detail"]


def test_max_weight_too_small_is_rejected():
    response = post(1.0, 0.05)  # 12 assets * 0.05 = 0.6 < 1
    assert response.status_code == 422
    assert "max_weight" in response.json()["detail"]


@pytest.mark.parametrize(
    "risk_level, max_weight",
    [(-1, 0.15), (0, 0.15), (1.0, 0), (1.0, 1.5), ("inf", 0.15), ("nan", 0.15), (1e200, 0.15), (1.0, "nan")],
)
def test_out_of_range_parameters_are_rejected(risk_level, max_weight):
    assert post(risk_level, max_weight).status_code == 422


def test_invalid_csv_is_rejected():
    response = post(1.0, 0.15, csv_bytes=b"date,AAA\n2024-01-01,not_a_number\n")
    assert response.status_code == 422


@pytest.mark.parametrize("extreme_value", ["inf", "-inf", "1e200"])
def test_infinite_or_huge_values_in_csv_are_rejected(extreme_value):
    csv_bytes = f"date,AAA,BBB\n2024-01-01,0.01,0.02\n2024-01-02,{extreme_value},0.01\n2024-01-03,0.00,-0.01\n"
    response = post(1.0, 0.5, csv_bytes=csv_bytes.encode())
    assert response.status_code == 422
    assert "infinite or extremely large" in response.json()["detail"]


# pandas would silently rename the second column to "SPY.1". Blank lines before the
# header are skipped by pandas, so the check must look at the same header pandas uses.
@pytest.mark.parametrize("prefix", [b"", b"\n", b"\n\n"])
def test_duplicate_tickers_are_rejected(prefix):
    csv_bytes = prefix + b"date,SPY,SPY\n2024-01-01,,\n2024-01-02,0.01,0.02\n2024-01-03,-0.01,0.00\n"
    response = post(1.0, 0.5, csv_bytes=csv_bytes)
    assert response.status_code == 422
    assert "Duplicate ticker columns: SPY" in response.json()["detail"]


@pytest.mark.parametrize(
    "csv_bytes",
    [
        b"",                                                  # empty file
        b"date," + b"A" * 200_000 + b"\n2024-01-01,0.01\n",   # huge header field
        b"date,AAA,BBB\n2024-01-01,0.01\n2024-01-02,0.01,0.02,0.03\n",  # ragged rows
        "date,AAA\n2024-01-01,0.01\n".encode("utf-16"),       # not UTF-8
    ],
)
def test_malformed_csv_is_rejected_not_crashed(csv_bytes):
    assert post(1.0, 1.0, csv_bytes=csv_bytes).status_code == 422
