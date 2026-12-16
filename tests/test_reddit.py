import asyncio
from datetime import date
from unittest.mock import Mock

import pytest

from cwp.cli import initialize
from cwp.config import Settings
from cwp.db import sessions
from cwp.models import RedditPost
from cwp.reddit import Feed, RedditAPI


def post(key, created):
    return {
        "name": "t3_" + key,
        "title": "Fictional deal",
        "selftext": "A fictional announcement",
        "created_utc": created,
        "subreddit": "ColdWarPowers",
        "permalink": f"/r/ColdWarPowers/comments/{key}/example/",
        "subreddit_type": "public",
    }


def test_feed(engine, monkeypatch):
    initialize(engine, date(2026, 1, 12))
    db = sessions(engine)
    api = Mock()
    clock = [2000000000]
    monkeypatch.setattr("cwp.reddit.time", Mock(time=lambda: clock[0]))
    feed = Feed(db, 1, api)
    api.listing.side_effect = [
        ([post("abc", 2000000000), post("def", 1999999900)], "next"),
        (
            [
                post("ghi", 1999999800),
                post("old", 1999999700),
                dict(post("hidden", 1999999801), subreddit_type="private"),
            ],
            None,
        ),
    ]
    assert "3 new" in feed.sync(1999999800)
    assert api.listing.call_args.kwargs["after"] == "next"
    assert "3 public" in feed.status()
    assert "0 public" in Feed(db, 2, api).status()
    api.listing.side_effect = None
    api.listing.return_value = ([post("abc", 2000000000), post("def", 1999999900)], None)
    assert "0 new" in feed.sync()
    clock[0] += 400
    restarted = Feed(db, 1, api)
    api.listing.return_value = (
        [
            post("recent", 2000000300),
            dict(post("abc", 2000000000), selftext="Edited"),
            post("old", 1999999700),
        ],
        None,
    )
    assert "1 new · 1 edited" in restarted.sync()
    api.listing.return_value = ([post("recent", 2000000300)], None)
    assert "may be missing" in restarted.sync(1900000000)
    clock[0] += 90000
    api.listing.side_effect = [
        ([post("recent", 2000000300)], None),
        ([post("old", 1999999700)], None),
    ]
    assert "3 removed" in restarted.sync()
    with db() as s:
        assert s.query(RedditPost).one().fullname == "t3_recent"
    api.listing.side_effect = OSError("simulated")
    assert "unavailable" in asyncio.run(feed.run())


def test_oauth(monkeypatch):
    with pytest.raises(ValueError):
        RedditAPI(Settings(_env_file=None, reddit_contact=""))
    api = RedditAPI(
        Settings(reddit_client_id="test", reddit_client_secret="dummy", reddit_contact="fiction")
    )
    response = {"data": {"children": [{"kind": "t3", "data": post("abc", 100)}], "after": None}}
    request = Mock(side_effect=[{"access_token": "dummy", "expires_in": 3600}, response, response])
    monkeypatch.setattr(api, "request", request)
    assert api.listing("/r/ColdWarPowers/new")[0][0]["name"] == "t3_abc"
    api.listing("/r/ColdWarPowers/new")
    assert request.call_count == 3
    assert request.call_args.args[1] == "Bearer dummy"
