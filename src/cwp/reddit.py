"""Read-only OAuth polling of the CWP public submission listing."""

import asyncio
import base64
import json
import re
import time
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode

import discord

from cwp.models import RedditPost, RedditSync, Season

SUB = "ColdWarPowers"


class RedditAPI:
    def __init__(self, settings):
        if not (
            settings.reddit_client_id
            and settings.reddit_client_secret
            and re.fullmatch(r"[A-Za-z0-9_-]{1,32}", settings.reddit_contact)
        ):
            raise ValueError(
                "Configure the approved Reddit client ID, secret and contact username in .env."
            )
        self.settings = settings
        self.token = ""
        self.expires = self.next_request = 0.0

    def request(self, path, auth, body=None):
        wait = self.next_request - time.monotonic()
        if wait > 2:
            raise ValueError(f"Reddit API cooldown. Retry in {int(wait) + 1} seconds.")
        if wait > 0:
            time.sleep(wait)
        headers = {
            "Authorization": auth,
            "User-Agent": f"windows:cwp-historical-archive:v0.1 (by /u/{self.settings.reddit_contact})",
        }
        if body:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        conn = HTTPSConnection("www.reddit.com" if body else "oauth.reddit.com", timeout=25)
        try:
            conn.request("POST" if body else "GET", path, body, headers)
            res = conn.getresponse()
            self.next_request = time.monotonic() + 1
            if res.status == 429 or float(res.getheader("X-Ratelimit-Remaining", "100")) <= 1:
                pause = float(
                    res.getheader("Retry-After") or res.getheader("X-Ratelimit-Reset") or 60
                )
                self.next_request = time.monotonic() + max(1, pause)
            if res.status == 401:
                self.expires = 0
            if res.status != 200:
                raise ValueError(
                    f"Reddit returned HTTP {res.status}. Check approval, credentials and rate limits."
                )
            return json.loads(res.read(12000000))
        finally:
            conn.close()

    def listing(self, path, **params):
        if time.monotonic() >= self.expires:
            pair = (
                self.settings.reddit_client_id
                + ":"
                + self.settings.reddit_client_secret.get_secret_value()
            )
            result = self.request(
                "/api/v1/access_token",
                "Basic " + base64.b64encode(pair.encode()).decode(),
                "grant_type=client_credentials",
            )
            self.token = result["access_token"]
            self.expires = time.monotonic() + int(result["expires_in"]) - 60
        data = self.request(
            path + "?" + urlencode({"raw_json": 1, "limit": 100, **params}), "Bearer " + self.token
        )["data"]
        return [x["data"] for x in data["children"] if x["kind"] == "t3"], data.get("after")


def store_page(db, scope, posts, start, now, checked=()):
    added = changed = removed = 0
    with db.begin() as s:
        query = s.query(RedditPost).filter_by(**scope)
        missing = set(checked)
        for post in posts:
            key = post["name"]
            if (
                not re.fullmatch("t3_[a-z0-9]+", key)
                or post["subreddit"].casefold() != SUB.casefold()
            ):
                continue
            if checked and key not in missing:
                continue
            posted = int(post["created_utc"])
            old = query.filter_by(fullname=key).one_or_none()
            body = post.get("selftext") or ""
            if (
                post.get("subreddit_type") != "public"
                or post.get("removed_by_category")
                or body.strip() in {"[deleted]", "[removed]"}
                or post.get("author") == "[deleted]"
            ):
                if old:
                    s.delete(old)
                    removed += 1
                missing.discard(key)
                continue
            if posted < start and not old:
                continue
            path = post["permalink"]
            if not re.fullmatch(
                rf"/r/{SUB}/comments/{key[3:]}/[A-Za-z0-9_-]*/?", path, re.IGNORECASE
            ):
                continue
            missing.discard(key)
            if not old:
                old = RedditPost(**scope, fullname=key, posted=posted)
                s.add(old)
                added += 1
            elif (old.title, old.body) != (post["title"], body):
                changed += 1
            old.title = post["title"]
            old.body = body
            old.permalink = "https://www.reddit.com" + path
            old.checked = now
        if missing:
            removed += query.filter(RedditPost.fullname.in_(missing)).delete(
                synchronize_session=False
            )
    return added, changed, removed


class Feed:
    def __init__(self, db, guild, api):
        self.db = db
        self.api = api
        self.lock = asyncio.Lock()
        self.error = ""
        with db() as s:
            sid = s.query(Season).filter_by(name="ColdWarPowers · 1949").one().id
        self.scope = {"guild": str(guild), "season_id": sid, "subreddit": SUB}

    def status(self):
        with self.db() as s:
            state = s.query(RedditSync).filter_by(**self.scope).one_or_none()
            count = s.query(RedditPost).filter_by(**self.scope).count()
            last = f"<t:{state.last_success}:R>" if state and state.last_success else "never"
            gap = " Listing ended early. Coverage incomplete." if state and state.gap else ""
            return (
                f"r/{SUB} · {count} public submissions · last live sync {last}.{gap} {self.error}"
            )

    def sync(self, since=None):
        now = int(time.time())
        with self.db.begin() as s:
            state = s.query(RedditSync).filter_by(**self.scope).one_or_none()
            if not state:
                state = RedditSync(**self.scope, cursor=now, last_success=0, gap=False)
                s.add(state)
            start = since if since is not None else state.cursor
            due = [
                r.fullname
                for r in s.query(RedditPost)
                .filter_by(**self.scope)
                .filter(RedditPost.checked < now - 86400)
                .order_by(RedditPost.checked)
                .limit(100)
            ]
        totals = [0, 0, 0]

        def ingest(posts, checked=()):
            counts = store_page(self.db, self.scope, posts, start, now, checked)
            for i, n in enumerate(counts):
                totals[i] += n

        if due:
            posts, _ = self.api.listing("/api/info", id=",".join(due))
            ingest(posts, due)
        page = {}
        seen = set()
        reached = False
        for _ in range(20):
            posts, after = self.api.listing(f"/r/{SUB}/new", **page)
            ingest(posts)
            if any(int(p["created_utc"]) < start and not p.get("stickied") for p in posts):
                reached = True
                break
            if not after or after in seen:
                break
            seen.add(after)
            page = {"after": after}
        with self.db.begin() as s:
            state = s.query(RedditSync).filter_by(**self.scope).one()
            if since is None:
                state.cursor = max(start, now - 120)
                state.last_success = now
            state.gap = state.gap or not reached
        note = (
            "Reached cutoff."
            if reached
            else "Listing ended before cutoff. Earlier posts may be missing."
        )
        return f"r/{SUB} · {totals[0]} new · {totals[1]} edited · {totals[2]} removed. {note}"

    async def run(self, since=None):
        async with self.lock:
            try:
                result = await asyncio.to_thread(self.sync, since)
                self.error = ""
                return result
            except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError):
                self.error = "Reddit unavailable. Check OAuth access or rate limits. Retry later."
                return self.error

    async def poll(self, client):
        await client.wait_until_ready()
        while not client.is_closed():
            if client.get_guild(int(self.scope["guild"])):
                await self.run()
            await asyncio.sleep(120)


def register_reddit(tree, guild, pilot, feed):
    from cwp.collection import cutoff

    async def handle(interaction, since=None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            pilot.target.check(interaction)
            if not feed:
                result = "Reddit disabled. Configure approved credentials and restart with --live --reddit."
            elif since is None:
                result = await asyncio.to_thread(feed.status)
            elif feed.lock.locked():
                result = "A Reddit import is already running. Retry shortly."
            else:
                result = await feed.run(int(cutoff(since).timestamp()))
        except ValueError as exc:
            result = str(exc)
        await interaction.followup.send(result, ephemeral=True)

    @tree.command(
        name="cwp-reddit-status", description="Show the CWP Reddit inbox and last poll", guild=guild
    )
    async def status(interaction: discord.Interaction):
        await handle(interaction)

    @tree.command(
        name="cwp-reddit-backfill",
        description="Import public r/ColdWarPowers posts from YYYY-MM-DD UTC",
        guild=guild,
    )
    async def backfill(interaction: discord.Interaction, since: str):
        await handle(interaction, since)
