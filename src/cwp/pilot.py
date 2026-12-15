"""One private guild, one publication channel, and owner-only interactions."""

import asyncio
import os
from dataclasses import dataclass
from getpass import getpass
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

import discord
from discord import app_commands
from sqlalchemy.exc import IntegrityError

from cwp.config import Settings
from cwp.db import connect, sessions
from cwp.evidence import lookup
from cwp.export import export
from cwp.models import Publication, Report, Season
from cwp.reports import closed, editions, log, moderate


@dataclass(frozen=True)
class Target:
    guild: int
    channel: int

    def check(self, interaction):
        if (
            interaction.guild_id != self.guild
            or interaction.channel_id != self.channel
            or not interaction.guild
            or interaction.user.id != interaction.guild.owner_id
        ):
            raise ValueError("Only the test server owner can use this in the configured channel.")


@dataclass
class Preview:
    id: str
    label: str
    state: str
    filename: str
    pdf: bytes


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
                log(s, ed, actor, "discord-reserved", str(self.target.channel))
            title = {
                "world": "World Historical Review",
                "newspaper": "The International Record",
            }.get(scope, scope + " Country Report")
            label = f"{title} • {period.year} H{period.half} • r{ed.number}"
            if action == "reject":
                return Preview(ed.id, label, ed.state, "", b"")
            with TemporaryDirectory() as folder:
                path = export(s, report, ed, Path(folder))
                return Preview(ed.id, label, ed.state, path.name, path.read_bytes())

    async def deliver(self, scope, actor, expected, channel):
        if channel.id != self.target.channel or channel.guild.id != self.target.guild:
            raise ValueError("Incorrect publication destination.")
        async with self.lock:
            preview = await asyncio.to_thread(self.prepare, scope, actor, "publish", expected)
            try:
                message = await channel.send(
                    f"**{preview.label}**\nFictional ColdWarPowers simulation · Private pilot",
                    file=discord.File(BytesIO(preview.pdf), filename=preview.filename),
                    allowed_mentions=discord.AllowedMentions.none(),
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
                record.destination = (
                    f"discord:{self.target.guild}:{self.target.channel}:{message.id}"
                )
                report = s.get(Report, ed.report_id)
                for old in editions(s, report):
                    if old.state == "published":
                        old.state = "superseded"
                ed.state = "published"
                log(s, ed, actor, "discord-sent", record.destination)
            return message.jump_url


def controls(pilot, scope, preview):
    view = discord.ui.View(timeout=600)
    options = {
        "draft": ["approve", "reject"],
        "pending": ["approve", "reject"],
        "approved": ["publish"],
    }.get(preview.state, [])
    for action in options:
        button = discord.ui.Button(
            label="Post PDF to this channel" if action == "publish" else action.title(),
            style=discord.ButtonStyle.danger if action == "reject" else discord.ButtonStyle.success,
        )

        async def clicked(interaction, choice=action):
            await respond(pilot, interaction, scope, choice, preview.id)

        button.callback = clicked
        view.add_item(button)
    return view


async def respond(pilot, interaction, scope, action="review", expected=None):
    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        pilot.target.check(interaction)
        actor = f"discord:{interaction.user.id}"
        if action == "publish":
            url = await pilot.deliver(scope, actor, expected, interaction.channel)
            return await interaction.followup.send(f"Published {url}", ephemeral=True)
        async with pilot.lock:
            preview = await asyncio.to_thread(pilot.prepare, scope, actor, action, expected)
        kwargs = {}
        if preview.pdf:
            kwargs["file"] = discord.File(BytesIO(preview.pdf), filename=preview.filename)
        await interaction.followup.send(
            f"**{preview.label}** · {preview.state} · Fictional demo",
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


def client_for(pilot):
    guild = discord.Object(id=pilot.target.guild)

    class Client(discord.Client):
        async def setup_hook(self):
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
        intents=discord.Intents(guilds=True), allowed_mentions=discord.AllowedMentions.none()
    )
    tree = app_commands.CommandTree(client)

    @tree.command(
        name="cwp-review",
        description="Privately review a fictional PDF before posting",
        guild=guild,
    )
    @app_commands.describe(scope="world, newspaper or an exact country name such as Canada")
    async def review(interaction: discord.Interaction, scope: str = "world"):
        await respond(pilot, interaction, scope.strip())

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
        print(f"Ready in #{channel.name}. Server owner can use /cwp-review", flush=True)

    return client


def main():
    import argparse

    parser = argparse.ArgumentParser(description="CWP private Discord pilot")
    parser.add_argument("--check", action="store_true")
    if parser.parse_args().check:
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

    target = Target(identifier("CWP_GUILD_ID"), identifier("CWP_CHANNEL_ID"))
    token = os.getenv("CWP_BOT_TOKEN") or getpass("Dedicated test bot token (hidden): ").strip()
    if not token:
        raise SystemExit("Bot token required.")
    settings = Settings()
    pilot = Pilot(sessions(connect()), target, settings.demo_day)
    client = client_for(pilot)
    try:
        client.run(token)
    except discord.LoginFailure:
        raise SystemExit(
            "Discord rejected the bot token. Check the dedicated test application."
        ) from None


if __name__ == "__main__":
    main()
