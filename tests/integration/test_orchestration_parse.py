"""Airflow DAG import test requiring only the local orchestration extra."""

from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path

import pytest

AIRFLOW_AVAILABLE = importlib.util.find_spec("airflow") is not None


@pytest.mark.integration
@pytest.mark.skipif(not AIRFLOW_AVAILABLE, reason="Airflow orchestration extra is not installed")
def test_airflow_dag_parses_without_cloud_connections() -> None:
    dag_bag = importlib.import_module("airflow.models").DagBag
    dag_folder = Path(__file__).parents[2] / "airflow" / "dags"
    bag = dag_bag(dag_folder=str(dag_folder), include_examples=False)
    assert bag.import_errors == {}
    assert "arxiv_weekday_ingestion" in bag.dags
