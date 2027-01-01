import pytest

from core import i18n


@pytest.fixture(autouse=True)
def chinese():
    """Most tests check Chinese texts; test_i18n.py covers English, the default."""
    i18n.set_language("zh")
    yield
    i18n.set_language(i18n.DEFAULT)
