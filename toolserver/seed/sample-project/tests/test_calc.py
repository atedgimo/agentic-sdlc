import pytest

import calc


def test_add():
    assert calc.add(2, 3) == 5


def test_subtract():
    assert calc.subtract(5, 3) == 2


def test_multiply():
    assert calc.multiply(3, 4) == 12


def test_divide():
    assert calc.divide(8, 2) == 4


def test_divide_by_zero_raises_value_error():
    with pytest.raises(ValueError):
        calc.divide(1, 0)
