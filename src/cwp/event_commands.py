"""Private event commands for the owner and review-channel moderators."""

import asyncio
from typing import Literal

import discord
from discord import app_commands

from cwp.collection import validate
from cwp.event_review import decide, find, normalize_key, records, related, save


def visible(target, interaction):
    guild = interaction.guild
    if not guild or guild.id != target.guild:
        raise ValueError("Wrong server.")
    if interaction.user.id == guild.owner_id:
        target.check(interaction)
    elif (
        not target.review
        or interaction.channel_id != target.review
        or not interaction.permissions.manage_messages
    ):
        raise ValueError("Review requires Manage Messages in the configured review channel.")
    ids = []
    for channel in [*guild.text_channels, *getattr(guild, "forums", [])]:
        try:
            validate(target, channel)
        except ValueError:
            continue
        perms = channel.permissions_for(interaction.user)
        if perms.view_channel and perms.read_message_history:
            ids.append(channel.id)
    return ids


def clean(value, size=500):
    return discord.utils.escape_markdown(value)[:size]


def card(record, items):
    data = record.row.candidate
    embed = discord.Embed(
        title=clean(data["title"], 220),
        url=record.revision.payload["url"],
        description=clean(
            f"{data['date']} · {', '.join(data['countries'])} · {data['status']}", 350
        ),
    )
    embed.add_field(
        name="Effective date · Duration",
        value=clean(f"{data['effective_date']} · {data['duration']}"),
        inline=False,
    )
    embed.add_field(
        name="Amounts and percentages",
        value=clean(" · ".join(data["amounts"]) or "Unknown", 300),
        inline=False,
    )
    for i, item in enumerate(data["evidence"], 1):
        embed.add_field(
            name=f"{i}. {item['kind'].title()}", value=clean(item["quote"], 440), inline=False
        )
    links = [
        f"{other.key} · {other.row.state} · {other.row.candidate['title']} ({', '.join(shared)})"
        for _, other, shared in related(record, items)
    ]
    if links:
        embed.add_field(
            name="Possible connections · shared terms",
            value=clean("\n".join(links), 750),
            inline=False,
        )
    embed.set_footer(text=f"{record.row.state.upper()} · source revision {record.revision.version}")
    return embed


async def show(interaction, record, items):
    embed = card(record, items)
    if len(embed) > 5900 and embed.fields[-1].name.startswith("Possible"):
        embed.remove_field(len(embed.fields) - 1)
    await interaction.followup.send(
        f"Event ID `{record.key}` · {record.row.state}",
        embed=embed,
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


async def persist(pilot, interaction, rid, event):
    async with pilot.lock:
        args = (pilot.db, pilot.target.guild, visible(pilot.target, interaction))
        record = await asyncio.to_thread(save, *args, interaction.user.id, rid, event)
        items = await asyncio.to_thread(records, *args)
    await show(interaction, record, items)


def register(tree, guild, pilot):
    async def choices(interaction: discord.Interaction, current: str):
        try:
            ids = visible(pilot.target, interaction)
        except ValueError:
            return []
        items = await asyncio.to_thread(records, pilot.db, guild.id, ids)
        query = normalize_key(current)
        result = []
        for item in items:
            title = " ".join(item.row.candidate["title"].split())
            if query in item.key or query in title.casefold():
                result.append(
                    app_commands.Choice(
                        name=f"{item.key} · {item.row.state} · {title}"[:100], value=item.key
                    )
                )
            if len(result) == 25:
                break
        return result

    async def handle(interaction, key=None, action=None, field=None, value=None, page=1):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with pilot.lock:
                args = (pilot.db, guild.id, visible(pilot.target, interaction))
                if action:
                    record = await asyncio.to_thread(
                        decide, *args, interaction.user.id, key, action, field, value
                    )
                items = await asyncio.to_thread(records, *args)
            if key is not None:
                await show(interaction, record if action else find(items, key), items)
                return
            lines = [
                f"`{r.key}` · {r.row.state} · {clean(r.row.candidate['title'], 100)}"
                for r in items[(page - 1) * 10 : page * 10]
            ]
            await interaction.followup.send(
                f"Page {page} · {len(items)} current events\n" + "\n".join(lines),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)

    @tree.command(
        name="cwp-events",
        description="List current historical event IDs and review states",
        guild=guild,
    )
    async def events(interaction: discord.Interaction, page: app_commands.Range[int, 1, 10000] = 1):
        await handle(interaction, page=page)

    @tree.command(
        name="cwp-event", description="Inspect evidence and possible connections", guild=guild
    )
    @app_commands.autocomplete(event_id=choices)
    async def event(interaction: discord.Interaction, event_id: str):
        await handle(interaction, event_id)

    @tree.command(
        name="cwp-verify",
        description="Correct a pending interpretation or approve or reject it",
        guild=guild,
    )
    @app_commands.describe(
        field="title, date, countries, amounts, effective_date, duration, status, kind 1 or quote 1",
        value="Replacement text. Separate countries or amounts with |",
    )
    @app_commands.autocomplete(event_id=choices)
    async def verify(
        interaction: discord.Interaction,
        event_id: str,
        action: Literal["correct", "approve", "reject"],
        field: str | None = None,
        value: str | None = None,
    ):
        await handle(interaction, event_id, action, field, value)
