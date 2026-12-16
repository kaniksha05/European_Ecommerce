"""Single entry-point orchestrator: Profile -> Silver/Quarantine -> Gold."""

from __future__ import annotations

import time

from retail_project.src.pipeline.gold import run_gold
from retail_project.src.pipeline.profile import run_profile
from retail_project.src.pipeline.silver import run_silver


def run_all() -> None:
    t0 = time.perf_counter()
    print("=== European E-Commerce (UCI Online Retail II + ECB FX) Pipeline ===")

    t = time.perf_counter()
    run_profile()
    print(f"  -> profile completed in {time.perf_counter() - t:.2f}s")

    t = time.perf_counter()
    run_silver()
    print(f"  -> silver + quarantine completed in {time.perf_counter() - t:.2f}s")

    t = time.perf_counter()
    run_gold()
    print(f"  -> gold star schema & KPIs completed in {time.perf_counter() - t:.2f}s")

    print(f"=== Pipeline finished successfully in {time.perf_counter() - t0:.2f}s ===")


if __name__ == "__main__":
    run_all()
