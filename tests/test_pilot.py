import asyncio
from datetime import date
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest

from cwp.cli import initialize
from cwp.db import sessions
from cwp.demo import REGIONS, seed
from cwp.evidence import process
from cwp.models import Publication, Season
from cwp.pilot import Pilot, Target, client_for, controls, respond
from cwp.reports import schedule


def test_pilot(engine):
    day = date(2026, 1, 12)
    initialize(engine, day)
    db = sessions(engine)
    with db.begin() as s:
        sid = s.query(Season).one().id
        seed(s, sid)
        process(s, sid, REGIONS)
        schedule(s, sid, day)
    target = Target(1, 2)
    pilot = Pilot(db, target, day)
    guild = NS(id=1, owner_id=3)
    channel = NS(id=2, guild=guild, send=AsyncMock(return_value=NS(id=99, jump_url="local")))
    interaction = NS(
        guild=guild,
        guild_id=1,
        channel_id=2,
        user=NS(id=3),
        channel=channel,
        response=NS(defer=AsyncMock()),
        followup=NS(send=AsyncMock()),
    )
    for key, value in (("guild_id", 4), ("channel_id", 5), ("user", NS(id=6))):
        with pytest.raises(ValueError):
            target.check(NS(**{**vars(interaction), key: value}))

    async def simulate():
        client = client_for(pilot)
        assert not client.intents.message_content and not client.intents.messages
        await respond(pilot, interaction, "world")
        first = interaction.followup.send.call_args.kwargs
        assert first["ephemeral"] and first["file"].fp.read(5) == b"%PDF-"
        review = pilot.prepare("world", "test")
        with pytest.raises(ValueError):
            await pilot.deliver("world", "test", review.id, channel)
        with pytest.raises(ValueError):
            pilot.prepare("world", "test", "approve", "stale")
        await first["view"].children[0].callback(interaction)
        channel.send.assert_not_called()
        publish = interaction.followup.send.call_args.kwargs["view"].children[0]
        await publish.callback(interaction)
        await publish.callback(interaction)
        channel.send.assert_awaited_once()
        assert pilot.prepare("world", "test").state == "published"
        reject = pilot.prepare("Canada", "test")
        await controls(pilot, "Canada", reject).children[1].callback(interaction)
        assert pilot.prepare("Canada", "test").state == "rejected"
        await client.close()

    asyncio.run(simulate())
    with db() as s:
        assert s.query(Publication).one().destination == "discord:1:2:99"
