"""新闻查询与媒体播放的端侧消歧回归。"""
from __future__ import annotations

import os
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fast_intent import classify


def test_explicit_news_lookup_goes_to_online_news_instead_of_media_playback():
    result = classify("查一下今天人工智能行业的重要新闻")
    assert result is not None
    assert result["name"] == "info.news"


def test_explicit_listen_and_ambiguous_clip_keep_media_semantics():
    assert classify("我要听体育新闻")["name"] == "media.play"
    assert classify("来段新闻")["name"] == "media.play"


@pytest.mark.parametrize("text", [
    "深入调研一下第2条新闻的来龙去脉", "深入分析新闻联播的报道", "解释一下第二条新闻",
    "上一条新闻说了什么", "关于这条新闻的背景", "这条新闻会停播吗",
    "关税新闻", "停电新闻", "听证会新闻", "放假新闻", "播放量最高的新闻",
])
def test_news_as_the_subject_of_a_follow_up_never_controls_playback(text):
    result = classify(text)
    assert result is None or result["name"] not in {"media.play", "media.stop"}


@pytest.mark.parametrize(("text", "intent"), [
    ("帮我停止播放新闻", "media.stop"), ("把体育新闻关掉", "media.stop"),
    ("请播放新闻联播", "media.play"), ("帮我播报今天的头条", "media.play"),
    ("播放有关关税的新闻", "media.play"), ("我要听新能源汽车新闻", "media.play"),
])
def test_a_spoken_news_playback_command_preserves_its_direction(text, intent):
    assert classify(text)["name"] == intent
