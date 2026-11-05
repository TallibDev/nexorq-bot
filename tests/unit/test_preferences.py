import pytest

from nexorq.domain.store import validate_changes


@pytest.mark.parametrize("value", ["0٩:00", "18:0９", "9:00", "24:00", "00:60"])
def test_typed_time_requires_unambiguous_ascii_hh_mm(value):
    with pytest.raises(ValueError):
        validate_changes({"quiet_start": value})
