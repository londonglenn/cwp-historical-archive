"""Open testing in the configured channels of one private server."""

import asyncio
import json
import os
from dataclasses import asdict, dataclass
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import discord
from discord import app_commands
from sqlalchemy.exc import IntegrityError

from cwp.config import Settings
from cwp.credentials import credential, get_token
from cwp.db import connect, sessions
from cwp.evidence import lookup
from cwp.export import export
from cwp.models import Publication, Report, Season
from cwp.reports import closed, content, editions, log, moderate

ROUTES = Path("data/demo/discord-channels.json")


@dataclass(frozen=True)
class Target:
    guild: int
    channel: int
    review: int | None = None
    world: int | None = None
    country: int | None = None
    newspaper: int | None = None

    def destination(self, scope):
        field = scope if scope in {"world", "newspaper"} else "country"
        return getattr(self, field) or self.channel

    def persist(self, path=ROUTES):
        path.parent.mkdir(exist_ok=True, parents=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf8")
        tmp.replace(path)

    @classmethod
    def load(cls, path=ROUTES):
        config = cls(**json.loads(path.read_text(encoding="utf8")))
        if (
            not config.guild
            or not config.channel
            or any(
                v is not None and (type(v) is not int or v <= 0) for v in asdict(config).values()
            )
        ):
            raise ValueError("Invalid Discord channel configuration")
        return config

    def check(self, interaction):
        if (
            interaction.guild_id != self.guild
            or interaction.channel_id not in {self.channel, self.review or self.channel}
            or not interaction.guild
            or interaction.guild.id != self.guild
        ):
            raise ValueError("Use the configured testing or review channel on this server.")


@dataclass
class Preview:
    id: str
    label: str
    state: str
    filename: str
    pdf: bytes
    summary: str = ""

    def embed(self):
        card = discord.Embed(title=self.label, description=self.summary[:1800], color=0x172C40)
        card.set_footer(text="Fictional simulation • CWP Historical Archive")
        return card


class Pilot:
    def __init__(self, db, target, day):
        self.db = db
        self.target = target
        self.day = day
        self.lock = asyncio.Lock()

    def prepare(self, scope, actor, action="review", expected=None):
        with self.db.begin() as s:
            season = s.query(Season).filter_by(name="ColdWarPowers · 1949").one()
            periods = closed(s, season.id, self.day)
            if not periods:
                raise ValueError("No completed period. Run the demo first.")
            period = periods[-1]
            report = lookup(s, Report, season.id, period_id=period.id, scope=scope)
            if not report:
                raise ValueError("Choose world, newspaper or an exact country name such as Canada.")
            ed = editions(s, report)[0]
            if action != "review" and expected != ed.id:
                raise ValueError("Revision changed. Request a new preview.")
            if action in {"approve", "reject"}:
                if ed.state == "draft":
                    moderate(s, report, "submit", actor, ed.number)
                moderate(s, report, action, actor, ed.number)
            if action == "publish":
                if ed.state != "approved":
                    raise ValueError("Approve this revision first.")
                if lookup(s, Publication, season.id, edition_id=ed.id, destination="discord-pilot"):
                    raise ValueError(
                        "Delivery already attempted. Check the channel before retrying."
                    )
                s.add(
                    Publication(season_id=season.id, edition_id=ed.id, destination="discord-pilot")
                )
                log(s, ed, actor, "discord-reserved", str(self.target.destination(scope)))
            title = {
                "world": "World Historical Review",
                "newspaper": "The International Record",
            }.get(scope, scope + " Country Report")
            label = f"{title} • {period.year} H{period.half} • r{ed.number}"
            if action == "reject":
                return Preview(ed.id, label, ed.state, "", b"")
            with TemporaryDirectory() as folder:
                path = export(s, report, ed, Path(folder))
                sections = content(s, ed)
                lines = sections.get("Executive summary", next(iter(sections.values()), []))
                summary = "\n\n".join(
                    discord.utils.escape_markdown(line["text"]) for line in lines[:2]
                )
                return Preview(ed.id, label, ed.state, path.name, path.read_bytes(), summary)

    async def deliver(self, scope, actor, expected, channel):
        async with self.lock:
            if (
                channel is None
                or channel.id != self.target.destination(scope)
                or channel.guild.id != self.target.guild
            ):
                raise ValueError("Incorrect or unavailable publication destination.")
            preview = await asyncio.to_thread(self.prepare, scope, actor, "publish", expected)
            try:
                extra = {}
                if channel.permissions_for(channel.guild.me).embed_links:
                    extra["embed"] = preview.embed()
                message = await channel.send(
                    f"**{preview.label}**\nFictional ColdWarPowers simulation · Private pilot",
                    file=discord.File(BytesIO(preview.pdf), filename=preview.filename),
                    allowed_mentions=discord.AllowedMentions.none(),
                    **extra,
                )
            except discord.HTTPException as error:
                if error.status in {400, 403, 404, 413}:
                    with self.db.begin() as s:
                        s.query(Publication).filter_by(
                            edition_id=expected, destination="discord-pilot"
                        ).delete()
                    raise ValueError(
                        "Discord refused the file. Check channel permissions and upload limits."
                    ) from error
                raise
            with self.db.begin() as s:
                from cwp.models import Edition

                ed = s.get(Edition, expected)
                record = lookup(
                    s, Publication, ed.season_id, edition_id=expected, destination="discord-pilot"
                )
                record.destination = f"discord:{self.target.guild}:{channel.id}:{message.id}"
                report = s.get(Report, ed.report_id)
                for old in editions(s, report):
                    if old.state == "published":
                        old.state = "superseded"
                ed.state = "published"
                log(s, ed, actor, "discord-sent", record.destination)
            return message.jump_url


def controls(pilot, scope, preview):
    destination = pilot.target.destination(scope)
    view = discord.ui.View(timeout=600)
    options = {
        "draft": ["approve", "reject"],
        "pending": ["approve", "reject"],
        "approved": ["publish"],
    }.get(preview.state, [])
    for action in options:
        button = discord.ui.Button(
            label="Post PDF to shown channel" if action == "publish" else action.title(),
            style=discord.ButtonStyle.danger if action == "reject" else discord.ButtonStyle.success,
        )

        async def clicked(interaction, choice=action):
            await respond(pilot, interaction, scope, choice, preview.id, destination)

        button.callback = clicked
        view.add_item(button)
    return view


async def respond(pilot, interaction, scope, action="review", expected=None, destination=None):
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        pilot.target.check(interaction)
        actor = f"discord:{interaction.user.id}"
        if action == "publish":
            if destination != pilot.target.destination(scope):
                raise ValueError("Destination changed. Request a new preview.")
            channel = (
                interaction.channel
                if destination == interaction.channel_id
                else interaction.guild.get_channel(destination)
            )
            url = await pilot.deliver(scope, actor, expected, channel)
            return await interaction.followup.send(f"Published {url}", ephemeral=True)
        async with pilot.lock:
            preview = await asyncio.to_thread(pilot.prepare, scope, actor, action, expected)
        kwargs = {}
        if preview.pdf:
            kwargs["file"] = discord.File(BytesIO(preview.pdf), filename=preview.filename)
        await interaction.followup.send(
            f"**{preview.label}** · {preview.state} · Fictional demo\nDestination: <#{pilot.target.destination(scope)}>",
            ephemeral=True,
            view=controls(pilot, scope, preview),
            **kwargs,
        )
    except ValueError as exc:
        await interaction.followup.send(str(exc), ephemeral=True)
    except (IntegrityError, discord.HTTPException, OSError):
        await interaction.followup.send(
            "Delivery or review could not be confirmed. Check the channel and run /cwp-review again.",
            ephemeral=True,
        )


def client_for(pilot, *, collection=False, live=False, after_login=None, reddit=None):
    collection = collection or live
    guild = discord.Object(id=pilot.target.guild)

    class Client(discord.Client):
        feed_task = None

        async def close(self):
            if self.feed_task:
                self.feed_task.cancel()
                await asyncio.gather(self.feed_task, return_exceptions=True)
            await super().close()

        async def setup_hook(self):
            if after_login:
                after_login()
            if reddit:
                self.feed_task = asyncio.create_task(reddit.poll(self))
            print("Invite this dedicated bot to your private server if needed:")
            print(
                discord.utils.oauth_url(
                    self.user.id,
                    permissions=discord.Permissions(
                        view_channel=True, send_messages=True, attach_files=True
                    ),
                    guild=guild,
                    disable_guild_select=True,
                    scopes=["bot", "applications.commands"],
                ),
                flush=True,
            )

        async def on_ready(self):
            await register()

        async def on_guild_join(self, joined):
            if joined.id == guild.id:
                await register()

    client = Client(
        intents=discord.Intents(guilds=True, message_content=collection, guild_messages=live),
        max_messages=None,
        allowed_mentions=discord.AllowedMentions.none(),
    )
    tree = app_commands.CommandTree(client)
    if collection:
        from cwp.collection import register_collection
        from cwp.reddit import register_reddit

        register_collection(tree, guild, pilot, live=live)
        register_reddit(tree, guild, pilot, reddit)
        if live:
            from cwp.collection import receive

            @client.event
            async def on_thread_create(thread):
                if isinstance(thread.parent, discord.ForumChannel):
                    await receive(pilot, client, thread.guild.id, thread.id, edit=thread.id)

            @client.event
            async def on_message(message):
                if message.guild and not message.author.bot:
                    await receive(
                        pilot, client, message.guild.id, message.channel.id, message=message
                    )

            @client.event
            async def on_raw_message_edit(payload):
                if "content" in payload.data:
                    await receive(
                        pilot, client, payload.guild_id, payload.channel_id, edit=payload.message_id
                    )

    @tree.command(
        name="cwp-review",
        description="Privately review a fictional PDF before posting",
        guild=guild,
    )
    @app_commands.describe(scope="world, newspaper or an exact country name such as Canada")
    async def review(interaction: discord.Interaction, scope: str = "world"):
        await respond(pilot, interaction, scope.strip())

    @tree.command(
        name="cwp-setup",
        description="Set the private pilot review and publication channels",
        guild=guild,
    )
    async def setup(
        interaction: discord.Interaction,
        review: discord.TextChannel,
        world: discord.TextChannel,
        country: discord.TextChannel,
        newspaper: discord.TextChannel,
    ):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            pilot.target.check(interaction)
            channels = (review, world, country, newspaper)
            for channel in channels:
                if channel.guild.id != pilot.target.guild:
                    raise ValueError("Choose channels on this server.")
                perms = channel.permissions_for(interaction.guild.me)
                if not (perms.view_channel and perms.send_messages and perms.attach_files):
                    raise ValueError(
                        f"Check View Channel, Send Messages and Attach Files in {channel.mention}."
                    )
            async with pilot.lock:
                selected = Target(
                    pilot.target.guild, pilot.target.channel, *(c.id for c in channels)
                )
                selected.persist()
                pilot.target = selected
            await interaction.followup.send(
                f"Review: {review.mention} • World: {world.mention} • Country: {country.mention} • Newspaper: {newspaper.mention}",
                ephemeral=True,
            )
        except (ValueError, OSError) as error:
            await interaction.followup.send(str(error), ephemeral=True)

    async def register():
        channel = client.get_channel(pilot.target.channel)
        if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
            print(
                "Waiting for the configured server and text channel. Check bot access.", flush=True
            )
            return
        perms = channel.permissions_for(channel.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.attach_files):
            print("Grant View Channel, Send Messages and Attach Files, then restart.", flush=True)
            return
        await tree.sync(guild=guild)
        pilot.target.persist()
        print(
            f"Ready in #{channel.name}. All members with channel access can use the bot.",
            flush=True,
        )

    return client


def main():
    import argparse

    parser = argparse.ArgumentParser(description="CWP private Discord pilot")
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--collection", action="store_true", help="Enable manual fictional channel imports"
    )
    parser.add_argument(
        "--live", action="store_true", help="Archive selected public channels continuously"
    )
    parser.add_argument(
        "--reddit", action="store_true", help="Poll r/ColdWarPowers with approved OAuth credentials"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--save-token", action="store_true")
    group.add_argument("--forget-token", action="store_true")
    args = parser.parse_args()
    if args.reddit and not args.live:
        parser.error("--reddit requires --live")
    if (args.save_token or args.forget_token) and os.name != "nt":
        parser.error("Token storage requires Windows.")
    if args.check:
        pilot = Pilot(sessions(connect()), Target(1, 2), Settings().demo_day)
        client_for(pilot)
        sample = pilot.prepare("world", "offline")
        print(
            f"Offline check passed: {sample.label}, {sample.state}, {len(sample.pdf)} PDF bytes. No Discord connection."
        )
        return

    def identifier(key):
        value = os.getenv(key) or input(f"{key} (copy ID from Discord): ").strip()
        if not value.isdecimal() or not 15 <= len(value) <= 20:
            raise SystemExit("Use a Discord numeric ID.")
        return int(value)

    target = (
        Target.load()
        if ROUTES.is_file()
        else Target(identifier("CWP_GUILD_ID"), identifier("CWP_CHANNEL_ID"))
    )
    if args.forget_token:
        credential(target.guild, "forget")
        print("Saved token removed.")
        return
    token = get_token(target.guild, args.save_token)

    def save():
        credential(target.guild, "save", token)
        print("Token saved in Windows Credential Manager.")

    settings = Settings()
    if args.collection or args.live:
        from alembic import command
        from alembic.config import Config

        command.upgrade(Config("alembic.ini"), "head")
    pilot = Pilot(sessions(connect()), target, settings.demo_day)
    reddit = None
    if args.reddit:
        from cwp.reddit import Feed, RedditAPI

        try:
            reddit = Feed(pilot.db, target.guild, RedditAPI(settings))
        except ValueError as error:
            raise SystemExit(str(error)) from None
    client = client_for(
        pilot,
        reddit=reddit,
        collection=args.collection,
        live=args.live,
        after_login=save if args.save_token else None,
    )
    try:
        client.run(token)
    except discord.LoginFailure:
        raise SystemExit(
            "Discord rejected the token. On Windows use --save-token to replace a saved token."
        ) from None


if __name__ == "__main__":
    main()
