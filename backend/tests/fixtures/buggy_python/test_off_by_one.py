"""Tests for the off-by-one bug fixture."""

import pytest
from off_by_one import sum_first_n, find_max


def test_sum_first_n():
    """Test sum of first n positive integers."""
    # sum_first_n(5) should be 1+2+3+4+5 = 15
    # But the buggy version does range(5) = 0+1+2+3+4 = 10
    assert sum_first_n(5) == 15


def test_sum_first_n_zero():
    assert sum_first_n(0) == 0


def test_sum_first_n_one():
    assert sum_first_n(1) == 1


def test_find_max():
    """Test finding maximum in list."""
    # Buggy version misses the last element due to range(1, len-1)
    assert find_max([1, 5, 3, 9, 2]) == 9
    assert find_max([10]) == 10
    assert find_max([-5, -1, -10]) == -1


def test_find_max_empty():
    with pytest.raises(ValueError):
        find_max([])