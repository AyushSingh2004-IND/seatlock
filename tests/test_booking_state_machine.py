from types import SimpleNamespace

import pytest

from services.booking import ALLOWED_TRANSITIONS, BookingError, transition


def make_booking(status):
    return SimpleNamespace(status=status)


@pytest.mark.parametrize("start,end", [
    ("HELD", "PAID"),
    ("HELD", "EXPIRED"),
    ("HELD", "CANCELLED"),
    ("PAID", "CONFIRMED"),
])
def test_allowed_transitions(start, end):
    booking = make_booking(start)
    transition(booking, end)
    assert booking.status == end


@pytest.mark.parametrize("start,end", [
    ("CONFIRMED", "HELD"),
    ("EXPIRED", "PAID"),
    ("CANCELLED", "CONFIRMED"),
    ("PAID", "HELD"),
    ("HELD", "CONFIRMED"),
])
def test_forbidden_transitions_raise_and_change_nothing(start, end):
    booking = make_booking(start)
    with pytest.raises(BookingError):
        transition(booking, end)
    assert booking.status == start


def test_final_states_have_no_way_out():
    for status in ("CONFIRMED", "EXPIRED", "CANCELLED"):
        assert ALLOWED_TRANSITIONS[status] == set()