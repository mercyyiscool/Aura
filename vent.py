import discord
from discord import app_commands
from discord.ext import commands

MAX_VENT_LENGTH = 1500


def build_vent_embed(content: str) -> discord.Embed:
    embed = discord.Embed(
        description=content,
        color=discord.Color.from_rgb(90, 90, 110),
        timestamp=discord.utils.utcnow(),
    )
    embed.set_footer(text="anonymous vent")
    return embed


class VentModal(discord.ui.Modal, title="Vent Anonymously"):
    content = discord.ui.TextInput(
        label="What's on your mind?",
        style=discord.TextStyle.paragraph,
        placeholder="Say whatever you want -- nobody will see your name.",
        max_length=MAX_VENT_LENGTH,
        required=True,
    )

    def __init__(self, channel: discord.TextChannel):
        super().__init__()
        self.channel = channel

    async def on_submit(self, interaction: discord.Interaction):
        try:
            await self.channel.send(embed=build_vent_embed(str(self.content)))
        except discord.Forbidden:
            await interaction.response.send_message(
                f"I don't have permission to post in {self.channel.mention}.", ephemeral=True
            )
            return
        except discord.HTTPException as e:
            await interaction.response.send_message(f"Something went wrong posting that: {e}", ephemeral=True)
            return

        await interaction.response.send_message(
            f"✅ Posted anonymously in {self.channel.mention}.", ephemeral=True
        )

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        if not interaction.response.is_done():
            await interaction.response.send_message(f"Something went wrong: {error}", ephemeral=True)


class Vent(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="vent", description="Post an anonymous message in a channel")
    @app_commands.describe(channel="Which channel to post it in (defaults to this one)")
    async def vent(self, interaction: discord.Interaction, channel: discord.TextChannel = None):
        target = channel or interaction.channel
        if not isinstance(target, discord.TextChannel):
            await interaction.response.send_message("Pick a regular text channel.", ephemeral=True)
            return

        perms = target.permissions_for(interaction.guild.me)
        if not perms.send_messages or not perms.embed_links:
            await interaction.response.send_message(
                f"I don't have permission to post embeds in {target.mention}.", ephemeral=True
            )
            return

        await interaction.response.send_modal(VentModal(target))


async def setup(bot: commands.Bot):
    await bot.add_cog(Vent(bot))
