import re

from ulmo import __about__


def test_about_metadata():
    assert __about__.__title__ == "Ulmo"
    assert re.fullmatch(r"\d+\.\d+\.\d+", __about__.__version__)
    assert __about__.__brief__
    assert __about__.__author__
