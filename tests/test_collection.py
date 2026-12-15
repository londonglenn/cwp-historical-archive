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
        public.view_channel = False
        await live.on_raw_message_edit(edit)
        public.view_channel = True
        await run("untrack")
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
