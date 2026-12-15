"""Manual and continuous imports from owner-selected public fictional channels."""

import asyncio
from hashlib import sha256

import discord
from discord import app_commands

from cwp.evidence import ensure, lookup
from cwp.models import Approved, Audit, Revision, Season, Source


def validate(target, channel):
    if channel.guild.id != target.guild or channel.id in (
        target.channel,
        target.review,
        target.world,
        target.country,
        target.newspaper,
    ):
        raise ValueError("Choose a separate source channel on this server.")
    if not channel.permissions_for(channel.guild.default_role).view_channel:
        raise ValueError("Private channels cannot be archived.")
    perms = channel.permissions_for(channel.guild.me)
    if not (perms.view_channel and perms.read_message_history):
        raise ValueError("Grant the bot View Channel and Read Message History.")


def archive(db, guild, actor, action, channel=None, messages=()):
    with db.begin() as s:
        sid = s.query(Season).filter_by(name="ColdWarPowers · 1949").one().id
        prefix = f"{guild}/"
        sources = (
            s.query(Approved)
            .filter_by(season_id=sid, platform="discord")
            .filter(Approved.location.startswith(prefix))
        )
        if action in ("channels", "status"):
            enabled = [f"<#{a.location.split('/')[1]}>" for a in sources.filter_by(enabled=True)]
            if action == "channels":
                return "Selected channels: " + (", ".join(enabled) or "none")
            count = (
                s.query(Source)
                .filter(Source.approved_id.in_(sources.with_entities(Approved.id)))
                .count()
            )
            return f"{len(enabled)} selected channels · {count} archived messages including disabled channels."
        location = prefix + str(channel)
        allowed = sources.filter_by(location=location).one_or_none()
        if action == "track" and not allowed:
            allowed = ensure(
                s, Approved, sid, platform="discord", location=location, enabled=True, priority=5
            )
        if not allowed or (action not in ("track", "untrack") and not allowed.enabled):
            raise ValueError("Select this channel with /cwp-track first.")
        if action == "check":
            return
        details = {"location": location}
        s.add(
            Audit(
                season_id=sid, actor=f"discord:{actor}", action=f"discord-{action}", details=details
            )
        )
        if action in ("track", "untrack"):
            allowed.enabled = action == "track"
            return (
                f"Selected <#{channel}>. No history read."
                if allowed.enabled
                else f"Disabled <#{channel}>. Existing records retained."
            )
        if action not in ("backfill", "live"):
            raise ValueError("Unknown collection action.")
        added = edited = 0
        for msg in messages:
            if (
                msg.guild.id != guild
                or msg.channel.id != channel
                or msg.author.bot
                or msg.webhook_id
                or msg.is_system()
                or not msg.content.strip()
            ):
                continue
            key = str(msg.id)
            source = lookup(s, Source, sid, platform="discord", external=key)
            if source is None:
                source = ensure(
                    s,
                    Source,
                    sid,
                    platform="discord",
                    external=key,
                    approved_id=allowed.id,
                    author=str(msg.author.id),
                    published=msg.created_at.isoformat(),
                    availability="unreviewed",
                )
            if source.approved_id != allowed.id or source.availability != "unreviewed":
                continue
            last = (
                s.query(Revision)
                .filter_by(source_id=source.id)
                .order_by(Revision.version.desc())
                .first()
            )
            digest = sha256(msg.content.encode()).hexdigest()
            timestamp = (msg.edited_at or msg.created_at).isoformat()
            if last and (last.digest == digest or timestamp <= last.payload["timestamp"]):
                continue
            ensure(
                s,
                Revision,
                sid,
                source_id=source.id,
                version=last.version + 1 if last else 1,
                digest=digest,
                payload={"body": msg.content, "url": msg.jump_url, "timestamp": timestamp},
            )
            if last:
                edited += 1
            else:
                added += 1
        details.update(added=added, edited=edited, scanned=len(messages))
        return f"Scanned {len(messages)} · {added} new · {edited} edited. Stored for review only."


async def collect(pilot, interaction, action, channel=None, limit=25):
    async with pilot.lock:
        target = pilot.target
        target.check(interaction)
        if channel and channel.guild.id != target.guild:
            raise ValueError("Choose a channel on this server.")
        if action in ("track", "backfill"):
            validate(target, channel)
        args = (pilot.db, target.guild, interaction.user.id)
        cid = channel.id if channel else None
        messages = []
        if action == "backfill":
            await asyncio.to_thread(archive, *args, "check", cid)
            messages = [m async for m in channel.history(limit=limit)]
            current = interaction.guild.get_channel(cid)
            if current is None:
                raise ValueError("Channel unavailable.")
            validate(target, current)
        return await asyncio.to_thread(archive, *args, action, cid, messages)


async def receive(pilot, client, guild, cid, *, message=None, edit=None):
    if guild != pilot.target.guild:
        return
    async with pilot.lock:

        def current():
            channel = client.get_channel(cid)
            if not isinstance(channel, discord.TextChannel):
                return None
            validate(pilot.target, channel)
            return channel

        try:
            channel = current()
            if channel is None:
                return
            args = (pilot.db, guild, client.user.id)
            await asyncio.to_thread(archive, *args, "check", cid)
            if edit is not None:
                message = await channel.fetch_message(edit)
                if current() is None:
                    return
            if not message.author.bot and not message.webhook_id:
                await asyncio.to_thread(archive, *args, "live", cid, [message])
        except ValueError:
            return
        except discord.HTTPException:
            print("Could not retrieve an edit. Use /cwp-backfill to retry.")


def register_collection(tree, guild, pilot, *, live=False):
    async def run(interaction, action, channel=None, limit=25):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            result = await collect(pilot, interaction, action, channel, limit)
            if action in ("track", "status", "channels"):
                result += " Continuous collection enabled." if live else " Manual imports only."
        except ValueError as exc:
            result = str(exc)
        except discord.HTTPException:
            result = "History unavailable. Check bot permissions."
        await interaction.followup.send(result, ephemeral=True)

    @tree.command(
        name="cwp-track",
        description="Select a public fictional channel for collection",
        guild=guild,
    )
    async def track(interaction: discord.Interaction, channel: discord.TextChannel):
        await run(interaction, "track", channel)

    @tree.command(
        name="cwp-untrack", description="Disable imports without deleting records", guild=guild
    )
    async def untrack(interaction: discord.Interaction, channel: discord.TextChannel):
        await run(interaction, "untrack", channel)

    @tree.command(name="cwp-channels", description="List selected fictional channels", guild=guild)
    async def channels(interaction: discord.Interaction):
        await run(interaction, "channels")

    @tree.command(name="cwp-status", description="Count archived Discord messages", guild=guild)
    async def status(interaction: discord.Interaction):
        await run(interaction, "status")

    @tree.command(
        name="cwp-backfill",
        description="Import recent fictional text from one selected channel",
        guild=guild,
    )
    async def backfill(
        interaction: discord.Interaction,
        channel: discord.TextChannel,
        limit: app_commands.Range[int, 1, 100] = 25,
    ):
        await run(interaction, "backfill", channel, limit)
