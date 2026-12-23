import discord
from redbot.core import Config, commands

ACCESS = discord.PermissionOverwrite(
    view_channel=True, send_messages=True, read_message_history=True
)


READ_ONLY = dict(
    send_messages=False,
    send_messages_in_threads=False,
    create_public_threads=False,
    create_private_threads=False,
)


class DoneView(discord.ui.View):
    def __init__(self, cog, author, archive):
        super().__init__(timeout=60)
        self.cog = cog
        self.author = author
        self.archive = archive
        self.archive_button.disabled = archive is None

    async def interaction_check(self, interaction):
        if interaction.user.id == self.author.id:
            return True
        await interaction.response.send_message(
            "Only the person who ran the command can choose.", ephemeral=True
        )
        return False

    @discord.ui.button(label="Delete", style=discord.ButtonStyle.danger)
    async def delete_button(self, interaction, button):
        self.stop()
        await interaction.response.defer()
        await interaction.channel.delete(reason=f"gatherdone by {self.author}")

    @discord.ui.button(label="Archive", style=discord.ButtonStyle.primary)
    async def archive_button(self, interaction, button):
        self.stop()
        await interaction.response.defer()
        try:
            await self.cog.archive_channel(interaction.channel, self.archive, self.author)
        except discord.HTTPException:
            await interaction.followup.send(
                f"I couldn't archive this channel. **{self.archive.name}** may be full "
                "(50 channels), or I may be missing permissions."
            )
        else:
            await interaction.followup.send("Archived. This channel is now read-only.")

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_button(self, interaction, button):
        self.stop()
        await interaction.response.defer()
        await interaction.delete_original_response()


class Gather(commands.Cog):
    """Create private channels that people join by reacting."""

    def __init__(self, bot):
        self.bot = bot
        self.config = Config.get_conf(self, identifier=5184268020261223, force_registration=True)
        self.config.register_guild(channels={}, category=None, archive=None)
        self.config.register_channel(creator=None)

    async def red_delete_data_for_user(self, *, requester, user_id):
        for channel_id, data in (await self.config.all_channels()).items():
            if data["creator"] == user_id:
                await self.config.channel_from_id(channel_id).clear()

    async def forget_channel(self, channel):
        async with self.config.guild(channel.guild).channels() as channels:
            for message_id in [m for m, c in channels.items() if c == channel.id]:
                del channels[message_id]
        await self.config.channel(channel).clear()

    async def archive_channel(self, channel, category, author):
        overwrites = channel.overwrites
        for target, overwrite in overwrites.items():
            if target.id != channel.guild.me.id:
                overwrite.update(**READ_ONLY)
        await channel.edit(
            category=category, overwrites=overwrites, reason=f"gatherdone by {author}"
        )
        await self.forget_channel(channel)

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
        await self.config.channel(channel).creator.set(ctx.author.id)
        await message.add_reaction("✅")

    @commands.command()
    @commands.guild_only()
    @commands.bot_has_permissions(manage_channels=True, manage_roles=True)
    async def gatherdone(self, ctx):
        """Delete or archive this gather channel.

        For the person who created it, or anyone with Manage Channels.
        """
        settings = await self.config.guild(ctx.guild).all()
        if ctx.channel.id not in settings["channels"].values():
            await ctx.send("Run this inside an active channel made by `gather`.")
            return
        creator = await self.config.channel(ctx.channel).creator()
        if (
            ctx.author.id != creator
            and not ctx.channel.permissions_for(ctx.author).manage_channels
        ):
            await ctx.send("Only the person who created this channel or an admin can do that.")
            return
        archive = ctx.guild.get_channel(settings["archive"])
        text = "All done here? **Delete** permanently removes this channel and everything in it. "
        if archive:
            text += f"**Archive** moves it to **{archive.name}** and makes it read-only."
        else:
            text += f"To enable **Archive**, an admin can run `{ctx.clean_prefix}gatherconfig archive`."
        await ctx.send(text, view=DoneView(self, ctx.author, archive), delete_after=60)

    @commands.group()
    @commands.guild_only()
    @commands.admin_or_permissions(manage_channels=True)
    async def gatherconfig(self, ctx):
        """Settings for gather."""

    @gatherconfig.command(name="category")
    async def gatherconfig_category(self, ctx, *, category: discord.CategoryChannel = None):
        """Set the category for new channels.

        Leave it empty to use the category where the command is run.
        """
        if category is None:
            await self.config.guild(ctx.guild).category.clear()
            await ctx.send("New channels will go in the category where the command is run.")
        else:
            await self.config.guild(ctx.guild).category.set(category.id)
            await ctx.send(f"New channels will go in **{category.name}**.")

    @gatherconfig.command(name="archive")
    async def gatherconfig_archive(self, ctx, *, category: discord.CategoryChannel = None):
        """Set the category for archived channels.

        Leave it empty to turn archiving off.
        """
        if category is None:
            await self.config.guild(ctx.guild).archive.clear()
            await ctx.send("Archiving is off.")
        else:
            await self.config.guild(ctx.guild).archive.set(category.id)
            await ctx.send(f"Archived channels will go in **{category.name}**.")

    @gatherconfig.command(name="cleanup")
    async def gatherconfig_cleanup(self, ctx):
        """Remove data left by channels deleted while the bot was offline."""
        settings = self.config.guild(ctx.guild)
        async with settings.channels() as channels:
            gone = {m: c for m, c in channels.items() if ctx.guild.get_channel(c) is None}
            for message_id in gone:
                del channels[message_id]
        for channel_id in gone.values():
            await self.config.channel_from_id(channel_id).clear()
        for setting in (settings.category, settings.archive):
            if ctx.guild.get_channel(await setting()) is None:
                await setting.clear()
        await ctx.send(f"Cleaned up. Deleted channels removed from my data: {len(gone)}.")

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
        await self.forget_channel(channel)
