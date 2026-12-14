"""REST API exposing the portfolio optimizer."""

from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import RedirectResponse

from app.optimizer import OptimizationError, load_returns, optimize_portfolio

app = FastAPI(title="Portfolio Optimizer")


# Send visitors of the base URL to the interactive docs instead of a 404.
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs")


# A plain `def` (not `async def`) makes FastAPI run this in a worker thread,
# so the CPU-heavy optimization doesn't block other requests.
@app.post("/optimize-portfolio")
def optimize(
    file: Annotated[UploadFile, File(description="CSV of daily returns: date column + one column per ticker")],
    # The upper bound (1000% volatility, far beyond any real portfolio) also rejects
    # "inf"/"nan" and absurd values like 1e200 that would overflow when squared.
    risk_level: Annotated[float, Form(gt=0, le=10, description="Max annualized volatility, e.g. 0.15 = 15%")],
    max_weight: Annotated[float, Form(gt=0, le=1, description="Max weight per asset, e.g. 0.15 = 15%")],
) -> dict[str, dict[str, float]]:
    try:
        returns = load_returns(file.file.read())
        weights = optimize_portfolio(returns, risk_level, max_weight)
    except OptimizationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"optimal_portfolio": weights}
