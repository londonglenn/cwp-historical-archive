import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import discord
import pytest

from cwp.cli import initialize
from cwp.collection import collect
from cwp.db import sessions
from cwp.evidence import active
from cwp.models import Revision, Season, Source
from cwp.pilot import Pilot, Target, client_for


def test_collection(engine):
    day = date(2026, 1, 12)
    initialize(engine, day)
    db = sessions(engine)
    pilot = Pilot(db, Target(1, 2, 3, 4, 5, 6), day)
    guild = NS(id=1, owner_id=10, me=object(), default_role=object())
    interaction = NS(guild=guild, guild_id=1, channel_id=2, user=NS(id=10))
    public = NS(view_channel=True, read_message_history=True)
    channel = NS(id=7, guild=guild, permissions_for=lambda role: public)
    guild.get_channel = lambda cid: channel
    calls = []
    msg = NS(
        id=88,
        guild=guild,
        channel=channel,
        author=NS(id=11, bot=False),
        webhook_id=None,
        content="Fictional mining pact",
        created_at=datetime.now(UTC),
        edited_at=None,
        jump_url="fictional",
        is_system=lambda: False,
    )

    async def history(limit):
        calls.append(limit)
        yield msg
        yield NS(**{**vars(msg), "id": 89, "author": NS(bot=True)})

    channel.history = history

    async def simulate():
        client = client_for(pilot, collection=True)
        assert client.intents.message_content and not client.intents.guild_messages
        await client.close()

        async def run(action):
            return await collect(pilot, interaction, action, channel)

        with pytest.raises(ValueError, match="track"):
            await run("backfill")
        interaction.user.id = 12
        with pytest.raises(ValueError, match="owner"):
            await run("track")
        interaction.user.id = 10
        await run("track")
        assert "<#7>" in await collect(pilot, interaction, "channels")
        public.view_channel = False
        with pytest.raises(ValueError, match="Private"):
            await run("backfill")
        public.view_channel = True
        assert not calls
        assert "1 new" in await run("backfill")
        assert "0 new" in await run("backfill")
        msg.content = "Revised mining pact"
        msg.edited_at = msg.created_at + timedelta(minutes=1)
        assert "1 edited" in await run("backfill")
        live = client_for(pilot, live=True)
        assert live.intents.guild_messages and not live.intents.dm_messages
        live._connection.user = NS(id=100)
        source = Mock(spec=discord.TextChannel, id=7, guild=guild)
        source.permissions_for.return_value = public
        live.get_channel = lambda cid: source
        msg.id = 90
        await live.on_message(msg)
        await live.on_message(msg)
        msg.content = "Second revision"
        msg.edited_at += timedelta(minutes=1)
        source.fetch_message = AsyncMock(return_value=msg)
        edit = NS(data={"content": msg.content}, guild_id=1, channel_id=7, message_id=90)
        await live.on_raw_message_edit(edit)
        from cwp.extraction import latest

        assert latest(db, 1, 7, "90")[1:][0] == 2
        assert latest(db, 1, 7, "90")[2]["body"] == msg.content
        public.view_channel = False
        await live.on_raw_message_edit(edit)
        public.view_channel = True
        await run("untrack")
        with pytest.raises(ValueError):
            latest(db, 1, 7, "90")
        await live.on_raw_message_edit(edit)
        source.fetch_message.assert_awaited_once_with(90)
        await live.close()
        with pytest.raises(ValueError):
            await run("backfill")
        assert calls == [25] * 3
        assert "2 archived" in await collect(pilot, interaction, "status")

    asyncio.run(simulate())
    with db() as s:
        assert s.query(Source).filter_by(availability="unreviewed").count() == 2
        assert s.query(Revision).count() == 4
        assert not s.execute(active(s.query(Season).one().id)).all()


def test_forum_dates(engine):
    from cwp.collection import cutoff, dated_import
    from cwp.extraction import latest

    start = cutoff("2025-03-01")
    day = date(2026, 1, 12)
    initialize(engine, day)
    db = sessions(engine)
    pilot = Pilot(db, Target(1, 2), day)
    guild = NS(id=1, owner_id=10, me=object(), default_role=object())
    interaction = NS(guild=guild, guild_id=1, channel_id=2, user=NS(id=10))
    forum = Mock(spec=discord.ForumChannel, id=7, guild=guild)
    forum.permissions_for.return_value = NS(view_channel=True, read_message_history=True)
    guild.get_channel = lambda cid: forum

    def thread(key):
        t = Mock(
            spec=discord.Thread,
            id=key,
            guild=guild,
            last_message_id=key,
            archive_timestamp=start,
        )
        t.parent = forum
        t.name = "Public news"
        t.is_private.return_value = False
        return t

    active, closed, private = thread(40), thread(41), thread(42)
    private.is_private.return_value = True
    forum.threads = [active, private]

    async def archived(**kwargs):
        yield closed

    forum.archived_threads = archived

    def message(t, key, delta):
        return NS(
            guild=guild,
            channel=t,
            id=key,
            created_at=start + timedelta(seconds=delta),
            edited_at=None,
            webhook_id=None,
            author=NS(id=1, bot=False),
            content="Fictional announcement",
            is_system=lambda: False,
            jump_url=f"https://discord.com/channels/1/{t.id}/{key}",
        )

    async def recent(**kwargs):
        yield message(active, 40, 0)
        for i in range(101):
            yield message(active, 100 + i, 1)

    async def older(**kwargs):
        yield message(closed, 41, -1)
        yield message(closed, 300, 1)

    active.history = recent
    closed.history = older
    active.fetch_message = AsyncMock(return_value=message(active, 40, 0))
    closed.fetch_message = AsyncMock(return_value=message(closed, 41, -1))
    guild.fetch_channel = AsyncMock(return_value=closed)

    async def simulate():
        with pytest.raises(ValueError):
            await dated_import(pilot, interaction, forum, "2025-03-01")
        await collect(pilot, interaction, "track", forum)
        assert "103 new" in await dated_import(pilot, interaction, forum, "2025-03-01")
        assert "0 new" in await dated_import(pilot, interaction, forum, "2025-03-01")
        assert latest(db, 1, 7, "40")[2]["thread_id"] == 40
        assert latest(db, 1, 7, "300")[2]["thread_title"] == "Public news"
        with pytest.raises(ValueError):
            latest(db, 1, 7, "41")
        assert "1 new" in await collect(
            pilot, interaction, "backfill", forum, 5, "https://discord.com/channels/1/41"
        )
        client = client_for(pilot, live=True)
        client._connection.user = NS(id=10)
        client.get_channel = lambda cid: active
        await client.on_thread_create(active)
        active.fetch_message.assert_awaited_once_with(40)
        await client.on_message(message(active, 400, 4))
        assert latest(db, 1, 7, "400")[2]["thread_id"] == 40
        await client.close()
        with pytest.raises(ValueError):
            cutoff("1952-01-01")

    asyncio.run(simulate())
