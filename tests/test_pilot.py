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


def test_routes(tmp_path):
    path = tmp_path / "settings.json"
    target = Target(1, 2, 3, 4, 5, 6)
    target.persist(path)
    saved = Target.load(path)
    assert saved == target
    assert [saved.destination(s) for s in ("world", "Canada", "newspaper")] == [4, 5, 6]
    path.write_text('{"guild":1,"channel":-1}')
    with pytest.raises(ValueError):
        Target.load(path)


@pytest.mark.parametrize("routed", [True, False])
def test_pilot(engine, routed):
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
    guild = NS(id=1, owner_id=3, me=NS())
    channel = NS(id=2, guild=guild, send=AsyncMock(return_value=NS(id=99, jump_url="local")))
    channel.permissions_for = lambda _: NS(embed_links=False)
    interaction = NS(
        guild=guild,
        guild_id=1,
        channel_id=2,
        user=NS(id=6),
        channel=channel,
        response=NS(defer=AsyncMock()),
        followup=NS(send=AsyncMock()),
    )
    target.check(interaction)
    for key, value in (("guild_id", 4), ("channel_id", 5), ("guild", None), ("guild", NS(id=4))):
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
        output = channel
        if routed:
            pilot.target = Target(1, 2, 7, 8, 9, 10)
            await publish.callback(interaction)
            assert "Destination changed" in interaction.followup.send.call_args.args[0]
            output = NS(
                id=8,
                guild=guild,
                send=AsyncMock(return_value=NS(id=99, jump_url="local")),
                permissions_for=lambda _: NS(embed_links=True),
            )
            guild.get_channel = lambda key: output if key == 8 else None
            interaction.channel_id = 7
            await respond(pilot, interaction, "world")
            assert "<#8>" in interaction.followup.send.call_args.args[0]
            publish = interaction.followup.send.call_args.kwargs["view"].children[0]
        await publish.callback(interaction)
        await publish.callback(interaction)
        output.send.assert_awaited_once()
        if routed:
            channel.send.assert_not_called()
            assert output.send.call_args.kwargs["embed"].description
        else:
            assert "embed" not in output.send.call_args.kwargs
        assert pilot.prepare("world", "test").state == "published"
        reject = pilot.prepare("Canada", "test")
        await controls(pilot, "Canada", reject).children[1].callback(interaction)
        assert pilot.prepare("Canada", "test").state == "rejected"
        await client.close()

    asyncio.run(simulate())
    with db() as s:
        assert s.query(Publication).one().destination == f"discord:1:{8 if routed else 2}:99"
