import csv
import io
import os

import discord
from discord import app_commands
from discord.ext import commands

from database import DB_PATH
import database as db


class ConfirmImportView(discord.ui.View):
    def __init__(self, owner_id: int, attachment: discord.Attachment):
        super().__init__(timeout=60)
        self.owner_id = owner_id
        self.attachment = attachment

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("Only the person who ran this command can confirm.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="Overwrite Database", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(content="⏳ Downloading and writing new database...", view=self)

        try:
            file_bytes = await self.attachment.read()
            # Write to a temp path first, then swap in -- avoids leaving a
            # half-written/corrupt db file if the download drops partway.
            tmp_path = DB_PATH + ".incoming"
            with open(tmp_path, "wb") as f:
                f.write(file_bytes)
            os.replace(tmp_path, DB_PATH)
        except Exception as e:
            await interaction.edit_original_response(content=f"❌ Import failed: `{e}`", view=self)
            return

        await interaction.edit_original_response(
            content=(
                "✅ Database replaced. **Restart the bot now** (redeploy on your host, or restart the process) "
                "so every cog reloads with the new data instead of a stale in-memory connection."
            ),
            view=self,
        )
        self.stop()

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(content="Cancelled -- database left untouched.", view=self)
        self.stop()


class Backup(commands.Cog):
    """
    Two export tools:

    /exportlevels   -> CSV of every member's XP/level in this server.
                       Good for spreadsheets, record-keeping, or just eyeballing data.

    /exportdb       -> sends the ENTIRE raw database file (bot.db) as-is.
                       This is the one to use when switching hosting platforms:
                       download it here, then on the new host set DB_PATH to point
                       at a volume, drop this file in at that path (or use /importdb
                       there if you build one), and every server's data -- levels,
                       warns, confessions, everything stored in bot.db -- carries over
                       with zero data loss. No re-setup needed.
    """

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="exportlevels", description="[Admin] Download this server's XP/levels as a CSV")
    @app_commands.checks.has_permissions(manage_guild=True)
    async def exportlevels(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)

        rows = db.get_all_user_xp(interaction.guild.id)  # expected: list of (user_id, xp, level)
        if not rows:
            await interaction.followup.send("No XP data recorded for this server yet.", ephemeral=True)
            return

        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["user_id", "username", "xp", "level"])
        for user_id, xp, level in rows:
            member = interaction.guild.get_member(user_id)
            username = str(member) if member else "unknown (left server)"
            writer.writerow([user_id, username, xp, level])

        buffer.seek(0)
        file_bytes = io.BytesIO(buffer.getvalue().encode("utf-8"))
        file = discord.File(file_bytes, filename=f"{interaction.guild.id}_levels.csv")

        await interaction.followup.send(
            content=f"📊 Exported **{len(rows)}** member(s)' XP/level data.",
            file=file,
            ephemeral=True,
        )

    @app_commands.command(name="exportdb", description="[Owner] Download the entire raw bot database file")
    async def exportdb(self, interaction: discord.Interaction):
        # Bot-owner only -- this is the whole database across every server, not
        # just this one, so it's locked to whoever owns the bot application.
        app_info = await self.bot.application_info()
        if interaction.user.id != app_info.owner.id:
            await interaction.response.send_message(
                "Only the bot owner can export the full database.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)

        if not os.path.exists(DB_PATH):
            await interaction.followup.send(f"No database file found at `{DB_PATH}`.", ephemeral=True)
            return

        size_mb = os.path.getsize(DB_PATH) / (1024 * 1024)
        if size_mb > 24:  # Discord's non-boosted upload cap is 25MB
            await interaction.followup.send(
                f"The database is {size_mb:.1f}MB -- too big to send as a Discord attachment. "
                f"You'll need to pull it directly from the host's filesystem/volume instead.",
                ephemeral=True,
            )
            return

        file = discord.File(DB_PATH, filename="bot.db")
        await interaction.followup.send(
            content=(
                "📦 Here's the full database file.\n\n"
                "**To move to a new host:** set `DB_PATH` there (e.g. `/data/bot.db` on a mounted volume), "
                "then place this file at that exact path before first start. Every server's data carries over."
            ),
            file=file,
            ephemeral=True,
        )

    @app_commands.command(name="importdb", description="[Owner] Restore the database from a .db file you upload")
    @app_commands.describe(file="The bot.db file to restore (replaces the current database)")
    async def importdb(self, interaction: discord.Interaction, file: discord.Attachment):
        # Bot-owner only -- this overwrites the ENTIRE database, every server's data.
        app_info = await self.bot.application_info()
        if interaction.user.id != app_info.owner.id:
            await interaction.response.send_message(
                "Only the bot owner can import a database.", ephemeral=True
            )
            return

        if not file.filename.endswith(".db"):
            await interaction.response.send_message(
                "That doesn't look like a `.db` file -- please upload the exact file `/exportdb` gave you.",
                ephemeral=True,
            )
            return

        view = ConfirmImportView(interaction.user.id, file)
        await interaction.response.send_message(
            "⚠️ **This will overwrite the current database entirely** -- every server's levels, warns, "
            "confessions, everything currently stored will be replaced with what's in this file. "
            "The bot will need a restart afterward to pick up the new data cleanly.\n\n"
            "This can't be undone. Proceed?",
            view=view,
            ephemeral=True,
        )

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.MissingPermissions):
            await interaction.response.send_message("You don't have permission to use this command.", ephemeral=True)
        else:
            if not interaction.response.is_done():
                await interaction.response.send_message(f"Error: {error}", ephemeral=True)


async def setup(bot: commands.Bot):
    await bot.add_cog(Backup(bot))
