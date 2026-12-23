"""Import smoke tests for the canonical page rendering package."""

from importlib import import_module

import pytest


RENDERING_SUBMODULES = (
    "menu",
    "helpers",
    "helpers.button_actions",
    "helpers.form_action_executor",
    "helpers.form_config_normalizer",
    "helpers.form_data_loader",
    "helpers.form_validator",
    "helpers.gui_sql_preview",
    "helpers.page_runtime",
    "helpers.page_operations",
    "helpers.param_utils",
)


@pytest.mark.parametrize("submodule", RENDERING_SUBMODULES)
def test_rendering_submodule_imports_from_canonical_package(submodule):
    module_name = f"Web.page_system.rendering.{submodule}"

    assert import_module(module_name).__name__ == module_name
