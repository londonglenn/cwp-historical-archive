from datetime import date
from io import BytesIO
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from pypdf import PdfReader

from cwp import world
from cwp.attribution import correction, infer
from cwp.cli import initialize
from cwp.db import sessions
from cwp.world_commands import update


def test_attribution():
    names = ["Canada", "Argentina"]
    assert "possible NPC" in infer({"body": "**Government of Argentina**\nWe reject this."}, names)
    assert infer({"body": "Argentina rejected this."}, names) == "unknown"
    roles = {"observed": "later lookup", "roles": {"1": "Canada"}}
    assert "tentative" in infer({"body": "We agree", "country_roles": roles}, names)
    assert "conflicting" in infer({"body": "NPC Argentina", "country_roles": roles}, names)
    assert "confirmed" in correction("NPC Argentina")
    assert infer({"body": "[OOC] Canada"}, names) == "out of character"


def test_report(engine, monkeypatch):
    initialize(engine, date(2026, 1, 12))
    db = sessions(engine)

    def record(state, key):
        return NS(
            row=NS(
                state=state,
                version=1,
                candidate={
                    "date": "18 March 1952",
                    "title": "Treaty",
                    "evidence": [{"quote": "Canada offered $65 million subject to approval."}],
                },
            ),
            revision=NS(
                version=1,
                payload={
                    "body": "Canada offered $65 million subject to approval.",
                    "url": "https://discord.com/channels/1/2/3",
                },
            ),
            key=key,
        )

    items = [record("approved", "a"), record("pending", "b"), record("rejected", "c")]
    monkeypatch.setattr(world, "records", lambda *_: items)
    rows = world.select_events(db, 1, [2], 1952)
    assert len(rows) == 1
    with pytest.raises(ValueError):
        world.select_events(db, 1, [2], 1953)
    draft = world.select_events(db, 1, [2], 1952, True)
    assert len(draft) == 2
    provider = Mock()
    provider.generate.return_value = (
        '{"articles":[{"number":1,"text":"Canada paid $65 million in cash."}]}',
        {},
    )
    articles = world.write(rows, provider)
    assert articles[0]["verbatim"]
    doc = PdfReader(BytesIO(world.pdf(articles, 1952, False)))
    assert "subject to approval" in doc.pages[0].extract_text()
    assert doc.pages[0]["/Annots"][0].get_object()["/A"]["/URI"] == rows[0]["url"]
    args = db, 1, world.fingerprint(rows), 10
    with pytest.raises(ValueError):
        update(*args, "create", draft)
    update(*args, "create", articles)
    with pytest.raises(ValueError):
        update(*args, "reserve")
    update(*args, "approve")
    update(*args, "reserve")
    with pytest.raises(ValueError):
        update(*args, "reserve")
    update(*args, "sent", url="local")
    assert update(*args, "load").state == "published"


def test_command(engine, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    import discord

    from cwp import world_commands
    from cwp.pilot import Pilot, Target

    initialize(engine, date(2026, 1, 12))
    pilot = Pilot(sessions(engine), Target(1, 2, 3, 4), date(2026, 1, 12))
    rows = [
        {
            "state": "approved",
            "url": "https://discord.com/channels/1/2/3",
            "revision": 1,
            "key": "a",
            "date": "1952",
            "title": "Agreement",
            "speaker": "Canada · player (moderator confirmed)",
        }
    ]
    monkeypatch.setattr(world_commands, "select_events", lambda *_: rows.copy())
    monkeypatch.setattr(
        world_commands,
        "write",
        lambda rows: [{**r, "text": "Signed.", "verbatim": False} for r in rows],
    )

    async def simulate():
        client = discord.Client(intents=discord.Intents.none())
        tree = discord.app_commands.CommandTree(client)
        guild = NS(id=1, owner_id=10, text_channels=[])
        channel = Mock(spec=discord.TextChannel, id=4, guild=guild)
        channel.send = AsyncMock(return_value=NS(jump_url="sent"))
        guild.get_channel = lambda cid: channel
        world_commands.register_world(tree, guild, pilot)
        command = tree.get_command("cwp-report", guild=guild)
        send = AsyncMock()
        interaction = NS(
            user=NS(id=11),
            guild=guild,
            guild_id=1,
            channel_id=2,
            response=NS(defer=AsyncMock()),
            followup=NS(send=send),
        )
        await command.callback(interaction, 1952, True)
        assert "view" not in send.call_args.kwargs
        await command.callback(interaction, 1952)
        preview = send.await_args_list[-2].args[0]
        assert "Signed." in preview and rows[0]["url"] in preview
        assert all(
            "file" not in call.kwargs and call.kwargs["ephemeral"] for call in send.await_args_list
        )
        channel.send.assert_not_called()
        publish = send.call_args.kwargs["view"].children[0]
        rows[0]["revision"] = 2
        await publish.callback(interaction)
        channel.send.assert_not_called()
        rows[0]["revision"] = 1
        await publish.callback(interaction)
        await publish.callback(interaction)
        channel.send.assert_awaited_once()
        assert channel.send.call_args.args[0] == preview
        assert "file" not in channel.send.call_args.kwargs
        await client.close()

    asyncio.run(simulate())


def test_discord_pages():
    from cwp.world_commands import messages

    rows = [
        {
            "title": f"Event {i}",
            "date": "1952",
            "url": f"https://discord.com/channels/1/2/{i}",
            "text": "Nickel exports grew. " * 50,
            "verbatim": False,
        }
        for i in range(6)
    ]
    rows[-1]["text"] = "🌏" * 2050
    pages = messages(rows, 1952)
    assert len(pages) > 1
    for index, page in enumerate(pages, 1):
        assert len(page.encode("utf-16-le")) <= 4000
        assert f"{index}/{len(pages)}" in page and "[Source]" in page
    assert "".join(pages).count("🌏") == 2050


def test_separate_review_model(monkeypatch):
    monkeypatch.setenv("CWP_OLLAMA_MODEL", "small")
    monkeypatch.setenv("CWP_REVIEW_MODEL", "larger")
    assert world.review_provider().model == "larger"
    assert world.Settings().ollama_model == "small"
    monkeypatch.setenv("CWP_REVIEW_MODEL", "")
    assert world.review_provider().model == "small"
    monkeypatch.setenv("CWP_REVIEW_MODEL", "model:cloud")
    with pytest.raises(ValueError):
        world.review_provider()


def test_regional_review():
    import json

    from cwp.regional import OTHER, region, regional_review
    from cwp.world_commands import messages

    provider = Mock()

    def generate(prompt, data, schema):
        packet = json.loads(data)
        assert "$" not in data and "1952" not in data
        area = packet["section"]
        if area == "The World as a Whole":
            prose = "Investment linked the two regions, though the terms varied."
        elif area == "North America":
            assert len(packet["records"]) == 2
            assert "$22 million" not in data
            prose = "The northern railway plan received a financing offer subject to congressional approval."
        else:
            assert area == "Latin America and the Caribbean"
            assert "$30 million" not in data
            prose = "Cuba prepared to build a new processing plant."
        return json.dumps({"text": prose}), {}

    provider.generate.side_effect = generate

    def row(i, countries, title, quote):
        return {
            "title": title,
            "countries": countries,
            "state": "approved",
            "date": "1952",
            "evidence": [{"quote": quote}],
            "url": f"https://discord.com/channels/1/2/{i}",
        }

    rows = [
        row(1, ["Canada"], "Plan", "Canada planned a railway."),
        row(
            2,
            ["United States", "Canada"],
            "Offer",
            "An offer of $30 million was subject to congressional approval.",
        ),
        row(3, ["Canada", "Cuba"], "Cuba approves plant", "The Cuban plant will cost $22 million."),
    ]
    result = regional_review(rows, provider)
    pages = messages(result, 1952)
    assert len(pages) == 3 and "The World as a Whole" in pages[0]
    assert "North America" in pages[1] and "Latin America and the Caribbean" in pages[2]
    assert not any(a["verbatim"] for a in result)
    assert all(sum(r["url"] in page for page in pages) == 1 for r in rows)
    assert region({**rows[0], "countries": []}) == "North America"
    assert region(row(4, [], "Shipping", "A dock was built.")) == OTHER
    assert "[1. Plan]" in pages[1] and "[3. Cuba approves plant]" in pages[2]
    assert region({**rows[0], "countries": ["France"]}) == "Western Europe"
    provider.generate.side_effect = None
    provider.generate.return_value = ('{"text":"The railway was granted $500 million."}', {})
    fallback = regional_review(rows, provider)
    assert all(s["verbatim"] for s in fallback)
    assert "$500 million" not in "".join(messages(fallback, 1952))


def test_separate_treaty_provisions():
    from cwp.regional import filter_provisions

    sources = [
        {"title": "Treaty signed", "quotes": ["A mineral partnership."]},
        {"title": "Facility approved", "quotes": []},
    ]
    text = "A new partnership began. The agreement includes a facility approval. Trade expanded."
    assert filter_provisions(text, sources) == "A new partnership began. Trade expanded."
    sources[0]["quotes"].append("The treaty authorizes the facility.")
    assert filter_provisions(text, sources) == text
