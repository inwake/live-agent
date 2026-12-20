import sys

from tests.fake_live import Live

sys.modules["Live"] = Live
