"""Manual and continuous imports from owner-selected public fictional channels."""

import asyncio
import re
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import discord
from discord import app_commands

from cwp.attribution import snapshot
from cwp.evidence import ensure, lookup
from cwp.models import Approved, Audit, Revision, Season, Source

SourceChannel = discord.TextChannel | discord.ForumChannel


def parent_id(channel):
    if isinstance(channel, discord.Thread):
        if channel.is_private() or not isinstance(channel.parent, discord.ForumChannel):
            return None
        return channel.parent.id
    return channel.id


async def selected_post(forum, post):
    match = re.fullmatch(
        rf"(?:https://discord.com/channels/{forum.guild.id}/)?(\d+)(?:/\d+)?", post.strip()
    )
    if not match:
        raise ValueError("Supply a forum post link or thread ID from this server.")
    thread = await forum.guild.fetch_channel(int(match[1]))
    if not isinstance(thread, discord.Thread) or parent_id(thread) != forum.id:
        raise ValueError("Select a public post in this forum.")
    return thread


async def forum_history(forum, limit, post=None):
    if post:
        threads = [await selected_post(forum, post)]
    else:
        archived = [thread async for thread in forum.archived_threads(limit=10)]
        unique = {t.id: t for t in [*archived, *forum.threads] if parent_id(t) == forum.id}
        threads = sorted(unique.values(), key=lambda t: t.last_message_id or t.id, reverse=True)[
            :10
        ]
    found = {}
    # Reserve room for starters before a busy discussion consumes the budget.
    for thread in threads[:limit]:
        try:
            starter = await thread.fetch_message(thread.id)
        except discord.NotFound:
            continue
        found[starter.id] = starter
    for thread in threads:
        if len(found) >= limit:
            break
        async for message in thread.history(limit=limit - len(found) + 1):
            found[message.id] = message
            if len(found) >= limit:
                break
    return list(found.values())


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


def archive(db, guild, actor, action, channel=None, messages=(), *, counts=False):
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
                or parent_id(msg.channel) != channel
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
                payload={
                    "body": msg.content,
                    "url": msg.jump_url,
                    "timestamp": timestamp,
                    "country_roles": snapshot(s, sid, msg, action == "live", last),
                    **(
                        {"thread_id": msg.channel.id, "thread_title": msg.channel.name}
                        if isinstance(msg.channel, discord.Thread)
                        else {}
                    ),
                },
            )
            if last:
                edited += 1
            else:
                added += 1
        details.update(added=added, edited=edited, scanned=len(messages))
        if counts:
            return added, edited
        return f"Scanned {len(messages)} · {added} new · {edited} edited. Stored for review only."


def cutoff(since):
    try:
        start = datetime.strptime(since.strip(), "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError:
        raise ValueError("Use a Discord posting date in YYYY-MM-DD format (UTC).") from None
    if start.year < 2015 or start > datetime.now(UTC):
        raise ValueError("Use a Discord posting date from 2015 through today, not an in-game date.")
    return start


async def dated_sources(channel, start, post):
    if not isinstance(channel, discord.ForumChannel):
        if post:
            raise ValueError("The post option requires a forum.")
        yield channel
    elif post:
        yield await selected_post(channel, post)
    else:
        seen = set()
        for thread in channel.threads:
            if parent_id(thread) == channel.id:
                seen.add(thread.id)
                yield thread
        async for thread in channel.archived_threads(limit=None):
            if thread.archive_timestamp and thread.archive_timestamp < start:
                break
            if thread.id not in seen and parent_id(thread) == channel.id:
                yield thread


async def dated_import(pilot, interaction, channel, since, post=None):
    start = cutoff(since)
    end = datetime.now(UTC)
    cid = channel.id
    args = (pilot.db, pilot.target.guild, interaction.user.id)

    async def authorize():
        pilot.target.check(interaction)
        current = interaction.guild.get_channel(cid)
        if not current or channel.guild.id != pilot.target.guild:
            raise ValueError("Channel unavailable.")
        validate(pilot.target, current)
        await asyncio.to_thread(archive, *args, "check", cid)

    await authorize()
    scanned = added = edited = 0
    batch = []

    async def flush():
        nonlocal scanned, added, edited
        async with pilot.lock:
            await authorize()
            new, changes = await asyncio.to_thread(
                archive, *args, "backfill", cid, batch, counts=True
            )
            scanned += len(batch)
            added += new
            edited += changes
            batch.clear()

    async for source in dated_sources(channel, start, post):
        await authorize()
        async for message in source.history(
            limit=None, after=start - timedelta(milliseconds=1), before=end, oldest_first=True
        ):
            if start <= message.created_at < end:
                batch.append(message)
                if len(batch) == 100:
                    await flush()
    if batch:
        await flush()
    return f"Since {start.date()} UTC · Scanned {scanned} · {added} new · {edited} edited. Stored for review only."


async def collect(pilot, interaction, action, channel=None, limit=25, post=None):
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
            if isinstance(channel, discord.ForumChannel):
                messages = await forum_history(channel, limit, post)
            elif post:
                raise ValueError("The post option requires a forum.")
            else:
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
            if (
                not isinstance(channel, (discord.TextChannel, discord.Thread))
                or parent_id(channel) is None
            ):
                return None
            validate(
                pilot.target, channel.parent if isinstance(channel, discord.Thread) else channel
            )
            return channel

        try:
            channel = current()
            if channel is None:
                return
            args = (pilot.db, guild, client.user.id)
            source = parent_id(channel)
            await asyncio.to_thread(archive, *args, "check", source)
            if edit is not None:
                message = await channel.fetch_message(edit)
                if current() is None:
                    return
            if not message.author.bot and not message.webhook_id:
                await asyncio.to_thread(archive, *args, "live", source, [message])
        except ValueError:
            return
        except discord.HTTPException:
            print("Could not retrieve an edit. Use /cwp-backfill to retry.")


def register_collection(tree, guild, pilot, *, live=False):
    from cwp.event_commands import persist, register, visible
    from cwp.extraction import extract, latest
    from cwp.world_commands import register_world

    register(tree, guild, pilot)
    register_world(tree, guild, pilot)
    processing = asyncio.Lock()

    @tree.command(
        name="cwp-process",
        description="Propose a historical event using local Ollama",
        guild=guild,
    )
    async def process(interaction: discord.Interaction, channel: SourceChannel, message_id: str):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if channel.id not in visible(pilot.target, interaction):
                raise ValueError("Choose an accessible public source channel.")
            validate(pilot.target, channel)
            if processing.locked():
                raise ValueError("Another preview is running. Try again shortly.")
            link = message_id.strip().rstrip("/")
            key = (
                link.rsplit("/", 1)[-1]
                if link.startswith("https://discord.com/channels/")
                else link
            )
            if not key.isdecimal():
                raise ValueError(
                    "Paste a numeric message ID or a message link from the selected channel."
                )
            args = (pilot.db, pilot.target.guild, channel.id, key)
            async with processing:
                rid, _, data = await asyncio.to_thread(latest, *args)
                links = {data["url"]}
                if str(data.get("thread_id")) == key:
                    links.add(data["url"].rsplit("/", 1)[0])
                if link != key and link not in links:
                    raise ValueError("The link does not match the archived source.")
                event = await asyncio.to_thread(extract, data["body"])
                current = interaction.guild.get_channel(channel.id)
                if not current or (await asyncio.to_thread(latest, *args))[0] != rid:
                    raise ValueError("Source changed. Request a fresh preview.")
                validate(pilot.target, current)
            await persist(pilot, interaction, rid, event)
        except ValueError as error:
            await interaction.followup.send(str(error), ephemeral=True)

    async def run(interaction, action, channel=None, limit=None, post=None, since=None):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if since is not None:
                if limit is not None:
                    raise ValueError(
                        "Use since for all matching messages or limit for recent history."
                    )
                result = await dated_import(pilot, interaction, channel, since, post)
            else:
                result = await collect(pilot, interaction, action, channel, limit or 25, post)
            if action in ("track", "status", "channels"):
                result += " Continuous collection enabled." if live else " Manual imports only."
        except ValueError as exc:
            result = str(exc)
        except discord.HTTPException:
            result = (
                "History unavailable. Check permissions and retry. Completed batches are retained."
            )
        await interaction.followup.send(result, ephemeral=True)

    @tree.command(
        name="cwp-track",
        description="Select a public fictional channel for collection",
        guild=guild,
    )
    async def track(interaction: discord.Interaction, channel: SourceChannel):
        await run(interaction, "track", channel)

    @tree.command(
        name="cwp-untrack", description="Disable imports without deleting records", guild=guild
    )
    async def untrack(interaction: discord.Interaction, channel: SourceChannel):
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
    @app_commands.describe(
        since="All messages posted on or after YYYY-MM-DD at midnight UTC. Omit limit.",
        post="Optional forum post link or thread ID",
        limit="Recent messages only, default 25. Omit when using since.",
    )
    async def backfill(
        interaction: discord.Interaction,
        channel: SourceChannel,
        limit: app_commands.Range[int, 1, 100] | None = None,
        post: str | None = None,
        since: str | None = None,
    ):
        await run(interaction, "backfill", channel, limit, post, since)
