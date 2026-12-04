#!/usr/bin/env python3
from __future__ import annotations

import importlib.metadata
import logging

import numpy as np
import pandas as pd
from emhass.forecast import Forecast
from emhass.retrieve_hass import RetrieveHass
from zoneinfo import ZoneInfo


ENTITY_ID = "sensor.emhass_house_load_sample_w"
HORIZON = 32
GAP_START = 10
GAP_END_EXCLUSIVE = 16


def resample(
    missing_bins: set[int],
    *,
    step_min: int = 30,
    horizon: int = HORIZON,
) -> tuple[pd.DataFrame, np.ndarray]:
    bin_values = np.linspace(100.0, 720.0, horizon)
    index = pd.date_range(
        "2026-07-29T00:00:00Z",
        periods=horizon * step_min,
        freq="1min",
    )
    raw = pd.DataFrame(
        {ENTITY_ID: np.repeat(bin_values, step_min)},
        index=index,
    )
    missing_mask = np.zeros(len(raw), dtype=bool)
    for bin_index in missing_bins:
        missing_mask[bin_index * step_min : (bin_index + 1) * step_min] = True
    raw = raw.loc[~missing_mask]
    resampled = Forecast.resample_data(
        raw,
        pd.Timedelta(f"{step_min}min"),
        pd.Timedelta("1min"),
    )
    return resampled, bin_values


def prepare(resampled: pd.DataFrame) -> pd.Series:
    retrieve = object.__new__(RetrieveHass)
    retrieve.df_final = resampled
    retrieve.var_list = [ENTITY_ID]
    retrieve.logger = logging.getLogger("emhass-load-gap-contract")
    retrieve.time_zone = ZoneInfo("UTC")
    prepared = retrieve.prepare_data(
        ENTITY_ID,
        load_negative=False,
        set_zero_min=False,
        var_replace_zero=[],
        var_interp=[ENTITY_ID],
    )
    if prepared is not True:
        raise AssertionError("RetrieveHass.prepare_data returned non-success")
    return retrieve.df_final[f"{ENTITY_ID}_positive"]


def native_naive(
    prepared: pd.Series,
    *,
    step_min: int = 30,
    horizon: int = HORIZON,
) -> pd.Series:
    freq = f"{step_min}min"
    forecast = object.__new__(Forecast)
    forecast.forecast_dates = pd.date_range(
        "2026-07-30T00:00:00Z",
        periods=horizon,
        freq=freq,
    )
    forecast.freq = pd.Timedelta(freq)
    forecast.logger = logging.getLogger("emhass-load-gap-contract")
    result = forecast._get_load_forecast_naive(prepared.to_frame())
    if list(result.columns) != ["yhat"]:
        raise AssertionError(f"unexpected forecast columns: {list(result.columns)}")
    return result["yhat"]


def assert_output(
    output: pd.Series,
    expected: np.ndarray,
    *,
    horizon: int = HORIZON,
) -> None:
    if len(output) != horizon:
        raise AssertionError(f"forecast length {len(output)} != {horizon}")
    if not np.isfinite(output.to_numpy()).all():
        raise AssertionError("forecast contains a non-finite value")
    np.testing.assert_allclose(output.to_numpy(), expected)


def assert_case(
    missing_bins: set[int],
    *,
    step_min: int = 30,
    horizon: int = HORIZON,
) -> tuple[np.ndarray, np.ndarray]:
    resampled, bin_values = resample(
        missing_bins, step_min=step_min, horizon=horizon
    )
    expected = (
        pd.Series(resampled[ENTITY_ID].to_numpy())
        .interpolate(method="linear", limit=None)
        .to_numpy()
    )
    prepared = prepare(resampled)
    np.testing.assert_allclose(prepared.to_numpy(), expected)
    output = native_naive(prepared, step_min=step_min, horizon=horizon)
    assert_output(output, expected, horizon=horizon)
    return bin_values, expected


def verify_contract(
    *,
    step_min: int,
    horizon: int,
    gap_start: int,
    gap_end_exclusive: int,
) -> str:
    complete_values, complete_expected = assert_case(
        set(), step_min=step_min, horizon=horizon
    )
    np.testing.assert_allclose(complete_expected, complete_values)

    missing_bins = set(range(gap_start, gap_end_exclusive))
    bin_values, expected = assert_case(
        missing_bins, step_min=step_min, horizon=horizon
    )
    interpolated = expected[gap_start:gap_end_exclusive]
    lower = bin_values[gap_start - 1]
    upper = bin_values[gap_end_exclusive]
    if not ((interpolated > lower) & (interpolated < upper)).all():
        raise AssertionError("interpolated values escaped their nonzero brackets")
    if (interpolated == 0).any():
        raise AssertionError("generic NaN-to-zero fill reached the load gap")

    incompatible = expected.copy()
    incompatible[gap_start:gap_end_exclusive] = 0.0
    try:
        assert_output(pd.Series(incompatible), expected, horizon=horizon)
    except AssertionError:
        return "pass"
    raise AssertionError(
        "negative control did not reject zero-filled interpolation"
    )


def main() -> int:
    contracts = (
        (30, HORIZON, GAP_START, GAP_END_EXCLUSIVE),
        (15, 48, 12, 24),
    )
    version = importlib.metadata.version("emhass")
    for step_min, horizon, gap_start, gap_end_exclusive in contracts:
        negative_control = verify_contract(
            step_min=step_min,
            horizon=horizon,
            gap_start=gap_start,
            gap_end_exclusive=gap_end_exclusive,
        )
        print(
            "EMHASS_LOAD_GAP_CONTRACT_OK "
            f"version={version} step_min={step_min} horizon={horizon} gap_bins="
            f"{gap_end_exclusive - gap_start} "
            f"negative_control={negative_control}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
