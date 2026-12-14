"""Portfolio optimization logic (Markowitz mean-variance).

The problem we solve:

    maximize    expected portfolio return
    subject to  portfolio volatility <= risk_level   (annualized)
                0 <= weight_i <= max_weight           (long-only, capped)
                sum(weights) == 1                     (fully invested)
"""

import io

import cvxpy as cp
import numpy as np
import pandas as pd

TRADING_DAYS_PER_YEAR = 252


class OptimizationError(ValueError):
    """Raised when the input data or parameters don't allow a valid portfolio."""


def load_returns(csv_bytes: bytes) -> pd.DataFrame:
    """Read a CSV of daily returns: first column = date, one column per ticker."""
    # header=None keeps the header row as plain data. Otherwise pandas silently renames
    # duplicate tickers (SPY, SPY -> SPY, SPY.1), inventing a ticker and letting one
    # asset exceed max_weight. (Parsing and decoding errors are all ValueErrors.)
    try:
        raw = pd.read_csv(io.BytesIO(csv_bytes), header=None, dtype=str, encoding="utf-8-sig")
    except ValueError as exc:
        raise OptimizationError(f"Could not read the CSV: {exc}") from exc

    tickers = raw.iloc[0, 1:].tolist()  # first row = header, first column = date
    if any(pd.isna(t) for t in tickers):
        raise OptimizationError("Every ticker column needs a name in the header.")
    duplicates = sorted({t for t in tickers if tickers.count(t) > 1})
    if duplicates:
        raise OptimizationError(f"Duplicate ticker columns: {', '.join(duplicates)}")

    returns = raw.iloc[1:].set_index(0)
    returns.columns = tickers
    try:
        returns = returns.astype(float)
    except ValueError as exc:
        raise OptimizationError(f"All returns must be numbers: {exc}") from exc

    # The first day has no return (empty row), so drop empty rows. Then keep only
    # days where every asset has a value, so all assets are compared on the same days.
    returns = returns.dropna(how="all").dropna()

    if returns.shape[1] < 1:
        raise OptimizationError("The CSV must contain at least one ticker column.")
    if returns.shape[0] < 2:
        raise OptimizationError("The CSV must contain at least two days of complete returns.")
    return returns


def optimize_portfolio(returns: pd.DataFrame, risk_level: float, max_weight: float) -> dict[str, float]:
    """Return the weights of the max-return portfolio whose volatility is <= risk_level."""
    tickers = list(returns.columns)
    n_assets = len(tickers)

    # Annualize: average daily return * 252, daily covariance * 252.
    # (errstate silences numpy's overflow warnings; we check the result right after.)
    with np.errstate(over="ignore", invalid="ignore"):
        expected_returns = returns.mean().to_numpy() * TRADING_DAYS_PER_YEAR
        covariance = returns.cov().to_numpy() * TRADING_DAYS_PER_YEAR

    # "inf" or absurdly large returns (e.g. 1e200) make these statistics infinite.
    if not (np.isfinite(expected_returns).all() and np.isfinite(covariance).all()):
        raise OptimizationError("The returns contain infinite or extremely large values.")

    if max_weight * n_assets < 1:
        raise OptimizationError(
            f"max_weight={max_weight} is too small: with {n_assets} assets the weights "
            f"can add up to at most {max_weight * n_assets:.2f}, but they must add up to 1."
        )

    weights = cp.Variable(n_assets)
    # Portfolio variance = w' * Covariance * w. psd_wrap tells cvxpy the covariance
    # matrix is positive semidefinite (true by construction), avoiding numerical false alarms.
    variance = cp.quad_form(weights, cp.psd_wrap(covariance))
    constraints = [
        cp.sum(weights) == 1,
        weights >= 0,
        weights <= max_weight,
        variance <= risk_level**2,  # volatility <= risk_level  <=>  variance <= risk_level^2
    ]
    problem = cp.Problem(cp.Maximize(expected_returns @ weights), constraints)
    _solve(problem)

    if problem.status in (cp.INFEASIBLE, cp.INFEASIBLE_INACCURATE):
        min_vol = _minimum_volatility(covariance, max_weight)
        raise OptimizationError(
            f"No portfolio satisfies risk_level={risk_level} with max_weight={max_weight}. "
            f"The lowest achievable annualized volatility is {min_vol:.4f}."
        )
    if problem.status not in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE) or weights.value is None:
        raise OptimizationError(f"The optimizer could not find a solution (status: {problem.status}).")

    # Clean up solver noise (e.g. -1e-12 -> 0) and round for a readable response.
    clean = np.clip(weights.value, 0, None).round(6)
    return {ticker: float(w) for ticker, w in zip(tickers, clean)}


def _minimum_volatility(covariance: np.ndarray, max_weight: float) -> float:
    """Lowest volatility reachable under the weight constraints (used for error messages)."""
    weights = cp.Variable(covariance.shape[0])
    problem = cp.Problem(
        cp.Minimize(cp.quad_form(weights, cp.psd_wrap(covariance))),
        [cp.sum(weights) == 1, weights >= 0, weights <= max_weight],
    )
    _solve(problem)
    return float(np.sqrt(problem.value))


def _solve(problem: cp.Problem) -> None:
    """Run the solver, turning a numerical crash into a clear error instead of an HTTP 500."""
    try:
        problem.solve()
    except cp.SolverError as exc:
        raise OptimizationError(f"The optimizer failed numerically: {exc}") from exc
