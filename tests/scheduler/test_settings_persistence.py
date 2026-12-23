from Scheduler.settings_manager import replace_setting_definition, replace_setting_value


def test_replacing_setting_definition_returns_detached_mapping():
    original = {
        "batch_size": {
            "value": 10,
            "default": 10,
        }
    }

    updated = replace_setting_definition(
        original,
        "timeout",
        {"value": 30, "default": 30},
    )

    assert updated is not original
    assert updated["batch_size"] is not original["batch_size"]
    assert "timeout" not in original
    assert updated["timeout"]["value"] == 30


def test_replacing_nested_setting_value_does_not_mutate_original():
    original = {
        "batch_size": {
            "value": 10,
            "default": 10,
        }
    }

    updated = replace_setting_value(original, "batch_size", 25)

    assert updated["batch_size"]["value"] == 25
    assert original["batch_size"]["value"] == 10


def test_replacing_value_rejects_missing_setting():
    try:
        replace_setting_value({}, "missing", 1)
    except KeyError as exc:
        assert exc.args == ("missing",)
    else:
        raise AssertionError("Expected missing setting to raise KeyError")
