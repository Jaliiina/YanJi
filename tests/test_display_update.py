"""Chart display updates must not create a new analysis plan."""

from yanji.contracts import DisplayUpdate
from yanji.research_context import is_display_only_change


def test_display_only_change_detection():
    before = {"variable": "年龄", "title": "旧标题", "palette": "forest", "top_n": 15}
    after = {"variable": "年龄", "title": "新标题", "palette": "ocean", "top_n": 10}
    assert is_display_only_change(before, after)
    assert not is_display_only_change(before, {**after, "variable": "体重"})


def test_display_update_contract():
    body = DisplayUpdate(title="组成图", palette="earth", top_n=8, group_order=["A", "B"])
    assert body.palette == "earth"
    assert body.group_order == ["A", "B"]
