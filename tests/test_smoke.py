import importlib

import pytest

SUBPACKAGES = [
    "ingest",
    "detect",
    "agent",
    "mcp_server",
    "finetune",
    "guard",
    "api",
    "evals",
    "faults",
]


@pytest.mark.parametrize("name", SUBPACKAGES)
def test_subpackage_imports(name: str) -> None:
    """Test that all subpackages can be imported."""
    module = importlib.import_module(f"rca_copilot.{name}")
    assert module.__name__ == f"rca_copilot.{name}"
