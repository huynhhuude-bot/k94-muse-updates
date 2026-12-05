from hhd_core.workflow_presets import DEFAULT_PRESETS, _validate


def test_builtin_presets_are_valid():
    assert len(DEFAULT_PRESETS) >= 4
    for preset in DEFAULT_PRESETS.values():
        assert _validate(preset)["id"] == preset["id"]


def test_invalid_preset_is_rejected():
    try:
        _validate({"id": "bad", "kind": "unsupported"})
    except ValueError as exc:
        assert "workflow" in str(exc)
    else:
        raise AssertionError("invalid workflow kind was accepted")
