"""Tests for non-intrusive window placement helpers."""

from src.wemeet.window_ops import apply_non_intrusive_placement, list_monitors


def test_apply_non_intrusive_none_mode():
    msg = apply_non_intrusive_placement(0, mode="none")
    assert "保持默认" in msg


def test_list_monitors_does_not_crash():
    monitors = list_monitors()
    assert isinstance(monitors, list)
