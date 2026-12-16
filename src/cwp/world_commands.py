"""Private world review generation with explicit approval and delivery."""

import asyncio
import textwrap

import discord
from discord import app_commands

from cwp.event_commands import visible
from cwp.models import Audit, DiscordReview, Season
from cwp.regional import WORLD
from cwp.regional import regional_review as write
from cwp.world import fingerprint, select_events


def update(db, guild, digest, actor, action, articles=None, url=""):
    with db.begin() as s:
        sid = s.query(Season).filter_by(name="ColdWarPowers · 1949").one().id
        review = (
            s.query(DiscordReview)
            .filter_by(season_id=sid, guild=str(guild), fingerprint=digest)
            .one_or_none()
        )
        if action == "load":
            return review
        if action == "create":
            if review:
                return review
            if not articles or any(r["state"] != "approved" for r in articles):
                raise ValueError("Only approved events can enter publication review.")
            review = DiscordReview(
                season_id=sid,
                guild=str(guild),
                fingerprint=digest,
                articles=articles,
                state="draft",
                destination="",
            )
            s.add(review)
            s.flush()
        else:
            before, after = {
                "approve": ("draft", "approved"),
                "reserve": ("approved", "sending"),
                "sent": ("sending", "published"),
                "refused": ("sending", "approved"),
            }[action]
            if not review or review.state != before:
                raise ValueError("This review changed. Check /cwp-report before retrying.")
            review.state = after
            review.destination = url
        s.add(
            Audit(
                season_id=sid,
                actor=f"discord:{actor}",
                action=f"world-{action}",
                details={"review": review.id, "destination": url},
            )
        )
        return review


def messages(articles, year, private=False):
    """Keep short articles together, with space for the page number and simulation label."""
    pages = []
    page = ""

    def clean(value):
        return discord.utils.escape_markdown(discord.utils.escape_mentions(value))

    if articles and "overview" in articles[0]:
        page = f"### {WORLD}\n" + clean(articles[0]["overview"])
        blocks = [page]
        previous = None
        number = 0
        for article in articles:
            area = article["region"]
            title = area if area != previous else area + " (continued)"
            previous = area
            references = []
            for row in article["sources"]:
                number += 1
                status = " · pending" if row["state"] == "pending" else ""
                name = clean(" ".join(row["title"].split())).replace("[", r"\[").replace("]", r"\]")
                references.append(f"[{number}. {name}](<{row['url']}>)" + status)
            label = " · Sources only" if article["verbatim"] else ""
            blocks.append(
                f"### {title}{label}\n" + clean(article["text"]) + "\n\n" + "\n".join(references)
            )
        for block in blocks:
            page = ""
            for line in block.splitlines():
                limit = 1800 if line.isascii() else 890
                chunks = (
                    [line]
                    if len(line.encode("utf-16-le")) <= 3600
                    else textwrap.wrap(line, width=limit, break_on_hyphens=False)
                )
                for chunk in chunks or [""]:
                    if len((page + "\n" + chunk).encode("utf-16-le")) > 3660:
                        pages.append(page)
                        page = ""
                    page = (page + "\n" + chunk) if page else chunk
            if page:
                pages.append(page)
        label = (
            "Private draft · includes pending events"
            if private
            else "Fictional ColdWarPowers simulation"
        )
        return [
            f"## World Historical Review · {year}\n*{label} · {i}/{len(pages)}*\n{body}"
            for i, body in enumerate(pages, 1)
        ]

    for article in articles:
        title = clean(article["title"])
        date = clean(article["date"])
        state = f" · {article['state'].upper()}" if private else ""
        source = f"[Source](<{article['url']}>)"
        speaker = article.get("speaker", "")
        if speaker.endswith(" (moderator confirmed)"):
            state += " · " + clean(speaker.removesuffix(" (moderator confirmed)"))
        heading = f"### {title}\n*{date}*{state} · {source}"
        if article["verbatim"]:
            heading += " · Source excerpt"
        text = clean(article["text"])
        width = 1840 - len(heading.encode("utf-16-le")) // 2
        if width < 100:
            raise ValueError("Event heading too long. Shorten the event title before posting.")
        if len(text.encode("utf-16-le")) // 2 > width:
            chunks = textwrap.wrap(text, width=width // 2, break_on_hyphens=False)
        else:
            chunks = [text]
        for chunk in chunks:
            block = heading + "\n" + chunk
            joined = page + "\n\n" + block if page else block
            if page and len(joined.encode("utf-16-le")) // 2 > 1840:
                pages.append(page)
                page = block
            else:
                page = joined
    if page:
        pages.append(page)
    label = (
        "Private draft · includes pending events"
        if private
        else "Fictional ColdWarPowers simulation"
    )
    return [
        f"## World Historical Review · {year}\n*{label} · {i}/{len(pages)}*\n{body}"
        for i, body in enumerate(pages, 1)
    ]


def register_world(tree, guild, pilot):
    busy = asyncio.Lock()

    async def snapshot(interaction, year, private=False):
        pilot.target.check(interaction)
        ids = visible(pilot.target, interaction)
        return await asyncio.to_thread(select_events, pilot.db, guild.id, ids, year, private)

    @tree.command(
        name="cwp-narrative",
        description="Private experimental review linking multiple events. Never posts publicly.",
        guild=guild,
    )
    @app_commands.describe(
        year="In-game year", include_pending="Include unverified drafts for comparison"
    )
    async def compare(
        interaction: discord.Interaction,
        year: app_commands.Range[int, 1000, 9999],
        include_pending: bool = False,
    ):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            rows = await snapshot(interaction, year, include_pending)
            if busy.locked():
                raise ValueError("A review is being generated. Try again shortly.")
            async with busy:
                result = await asyncio.to_thread(write, rows)
            if fingerprint(rows) != fingerprint(await snapshot(interaction, year, include_pending)):
                raise ValueError("Sources changed. Request a new preview.")
            for page in messages(result, year, include_pending):
                await interaction.followup.send(
                    page, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
                )
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)

    async def handle(
        interaction, year, private=False, action="preview", expected=None, destination=None
    ):
        await interaction.response.defer(ephemeral=True, thinking=True)
        send = interaction.followup.send
        try:
            rows = await snapshot(interaction, year, private)
            digest = fingerprint(rows)
            args = pilot.db, guild.id, digest, interaction.user.id
            target = pilot.target.destination("world")
            if not private and not pilot.target.world:
                raise ValueError("Set the world channel with /cwp-setup before publishing.")
            if expected and (expected != digest or target != destination):
                raise ValueError("Sources or destination changed. Request a fresh /cwp-report.")
            review = None if private else await asyncio.to_thread(update, *args, "load")
            if not review:
                if action != "preview":
                    raise ValueError("Request a fresh /cwp-report.")
                if busy.locked():
                    raise ValueError("A world review is being written. Try again shortly.")
                async with busy:
                    articles = await asyncio.to_thread(write, rows)
            else:
                articles = review.articles
            pages = messages(articles, year, private)
            no_mentions = discord.AllowedMentions.none()
            async with pilot.lock:
                if fingerprint(
                    await snapshot(interaction, year, private)
                ) != digest or target != pilot.target.destination("world"):
                    raise ValueError("Sources or destination changed. Request a fresh /cwp-report.")
                if not private:
                    if action == "preview":
                        review = await asyncio.to_thread(update, *args, "create", articles)
                        if review.articles != articles:
                            raise ValueError("Another draft exists. Open /cwp-report again.")
                    elif action in ("approve_publish", "publish"):
                        channel = interaction.guild.get_channel(target)
                        if (
                            not isinstance(channel, discord.TextChannel)
                            or channel.guild.id != guild.id
                            or channel.id != target
                        ):
                            raise ValueError("Publication channel unavailable.")
                        if action == "approve_publish":
                            await asyncio.to_thread(update, *args, "approve")
                        await asyncio.to_thread(update, *args, "reserve", url=str(target))
                        first = None
                        try:
                            for page in pages:
                                msg = await channel.send(page, allowed_mentions=no_mentions)
                                if first is None:
                                    first = msg.jump_url
                        except discord.HTTPException as exc:
                            if first is None and exc.status in {400, 403, 404, 413}:
                                await asyncio.to_thread(update, *args, "refused")
                            raise
                        review = await asyncio.to_thread(update, *args, "sent", url=first)
            if review and review.state == "published":
                return await send(
                    f"Published World Historical Review · {year} · {review.destination}",
                    ephemeral=True,
                )
            if review and review.state == "sending":
                return await send(
                    "Publication started. Check the channel for partial delivery before retrying.",
                    ephemeral=True,
                )
            for page in pages:
                await send(page, allowed_mentions=no_mentions, ephemeral=True)
            count = sum(r["verbatim"] for r in articles)
            note = f"{len(rows)} events · {count} source-only sections · {len(articles) - count} regional summaries"
            if private:
                return await send(
                    f"Private draft only. Publication disabled.\n{note}", ephemeral=True
                )
            view = discord.ui.View(timeout=600)
            approve = review.state == "draft"
            button = discord.ui.Button(
                label="Approve & post" if approve else "Post approved review",
                style=discord.ButtonStyle.success,
            )

            async def click(next_interaction):
                await handle(
                    next_interaction,
                    year,
                    False,
                    "approve_publish" if approve else "publish",
                    digest,
                    target,
                )

            button.callback = click
            view.add_item(button)
            await send(
                f"{note}\nPost {len(pages)} message(s) to <#{target}>?", view=view, ephemeral=True
            )
        except ValueError as exc:
            await send(str(exc), ephemeral=True)
        except discord.HTTPException:
            await send(
                "Delivery could not be confirmed. Check the destination before retrying.",
                ephemeral=True,
            )

    @tree.command(
        name="cwp-report",
        description="Preview a World Historical Review and approve posting to the configured world channel",
        guild=guild,
    )
    @app_commands.describe(
        year="In-game year, e.g. 1952",
        include_pending="Private preview only, includes pending events and disables publication",
    )
    async def report(
        interaction: discord.Interaction,
        year: app_commands.Range[int, 1000, 9999],
        include_pending: bool = False,
    ):
        await handle(interaction, year, include_pending)
