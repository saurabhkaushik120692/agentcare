"""Tests for our own template filters."""

from datetime import UTC, datetime, timedelta

import pytest

from app.web.templating import time_ago


@pytest.mark.parametrize(
    ("age", "text"),
    [
        (timedelta(seconds=-5), "just now"),  # the database's clock may be a little ahead
        (timedelta(seconds=59), "just now"),
        (timedelta(minutes=1), "1 minute ago"),
        (timedelta(minutes=59), "59 minutes ago"),
        (timedelta(hours=1, minutes=40), "1 hour ago"),
        (timedelta(hours=49), "2 days ago"),
    ],
)
def test_time_ago(age: timedelta, text: str) -> None:
    assert time_ago(datetime.now(UTC) - age) == text
