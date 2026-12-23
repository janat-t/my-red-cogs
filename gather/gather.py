import discord
from redbot.core import Config, commands

ACCESS = discord.PermissionOverwrite(
    view_channel=True, send_messages=True, read_message_history=True
)


class Gather(commands.Cog):
    """Create private channels that people join by reacting."""

    def __init__(self, bot):
        self.bot = bot
        self.config = Config.get_conf(self, identifier=5184268020261223, force_registration=True)
        self.config.register_guild(channels={}, category=None)

    async def red_delete_data_for_user(self, **kwargs):
        return

    @commands.command()
    @commands.guild_only()
    @commands.bot_has_permissions(
        manage_channels=True, manage_roles=True, add_reactions=True, read_message_history=True
    )
    async def gather(self, ctx, *, name: commands.Range[str, 1, 100]):
        """Create a private channel. Whoever reacts to the bot's message joins it."""
        category_id = await self.config.guild(ctx.guild).category()
        category = ctx.guild.get_channel(category_id) or ctx.channel.category
        channel = await ctx.guild.create_text_channel(
            name,
            category=category,
            overwrites={
                ctx.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                ctx.guild.me: ACCESS,
                ctx.author: ACCESS,
            },
            reason=f"gather by {ctx.author}",
        )
        message = await ctx.send(
            f"{ctx.author.mention} is gathering people for **{channel.name}**. "
            "React to this message to join!",
            allowed_mentions=discord.AllowedMentions.none(),
        )
        async with self.config.guild(ctx.guild).channels() as channels:
            channels[str(message.id)] = channel.id
        await message.add_reaction("✅")

    @commands.group()
    @commands.guild_only()
    @commands.admin_or_permissions(manage_channels=True)
    async def gatherset(self, ctx):
        """Settings for gather."""

    @gatherset.command(name="category")
    async def gatherset_category(self, ctx, *, category: discord.CategoryChannel = None):
        """Set the category for new channels.

        Leave it empty to use the category where the command is run.
        """
        if category is None:
            await self.config.guild(ctx.guild).category.clear()
            await ctx.send("New channels will go in the category where the command is run.")
        else:
            await self.config.guild(ctx.guild).category.set(category.id)
            await ctx.send(f"New channels will go in **{category.name}**.")

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        member = payload.member
        if member is None or member.bot:
            return
        guild = member.guild
        if await self.bot.cog_disabled_in_guild(self, guild):
            return
        channels = await self.config.guild(guild).channels()
        channel = guild.get_channel(channels.get(str(payload.message_id)))
        if channel is None or not channel.overwrites_for(member).is_empty():
            return
        await channel.set_permissions(member, overwrite=ACCESS, reason="Reacted to gather message")
        await channel.send(f"Welcome {member.mention}!")

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        async with self.config.guild(channel.guild).channels() as channels:
            for message_id in [m for m, c in channels.items() if c == channel.id]:
                del channels[message_id]
