from __future__ import annotations

from pathlib import Path

import yaml

from ocr_service.api import app
from ocr_service.contracts import ArtifactMetadata, JobView, ResultView


ROOT = Path(__file__).resolve().parents[2]


def test_static_openapi_matches_runtime_surface_and_result_fields() -> None:
    static = yaml.safe_load(
        (ROOT / "docs/service/openapi.yaml").read_text(encoding="utf-8")
    )
    runtime = app.openapi()

    assert set(static["paths"]) == set(runtime["paths"])
    for path, operations in static["paths"].items():
        assert set(operations) == set(runtime["paths"][path])

    static_schemas = static["components"]["schemas"]
    runtime_schemas = runtime["components"]["schemas"]
    assert set(static_schemas["ArtifactMetadata"]["properties"]) == set(
        ArtifactMetadata.model_fields
    )
    assert set(static_schemas["JobView"]["properties"]) == set(JobView.model_fields)
    assert set(static_schemas["ResultView"]["properties"]) == set(
        ResultView.model_fields
    )
    for name in ("ArtifactMetadata", "JobView", "ResultView"):
        assert set(static_schemas[name].get("required", [])) == set(
            runtime_schemas[name].get("required", [])
        )
    artifact_mapping = static_schemas["ResultView"]["properties"]["artifacts"]
    assert "$ref" in artifact_mapping["additionalProperties"]
    assert "properties" not in artifact_mapping
