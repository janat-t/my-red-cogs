import discord
from redbot.core import Config, app_commands, commands
from redbot.core.utils.chat_formatting import pagify
from redbot.core.utils.views import SimpleMenu

ACCESS = discord.PermissionOverwrite(
    view_channel=True, send_messages=True, read_message_history=True
)


BLOCKED = discord.PermissionOverwrite(view_channel=False)

READ_ONLY = dict(
    send_messages=False,
    send_messages_in_threads=False,
    create_public_threads=False,
    create_private_threads=False,
)

CREATE_FAILED = (
    "I couldn't create that channel. The category may be full (50 channels), I may be missing "
    "permissions, or Discord may not accept the name."
)


class JoinView(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="Join", style=discord.ButtonStyle.success, custom_id="gather:join")
    async def join_button(self, interaction, button):
        await interaction.response.defer()
        text, view = await self.cog.press_join(interaction)
        await interaction.followup.send(text, view=view, ephemeral=True)


class LeaveView(discord.ui.View):
    def __init__(self, cog, channel):
        super().__init__(timeout=60)
        self.cog = cog
        self.channel = channel

    @discord.ui.button(label="Leave", style=discord.ButtonStyle.danger)
    async def leave_button(self, interaction, button):
        self.stop()
        await interaction.response.defer()
        try:
            text = await self.cog.leave(self.channel, interaction.user)
        except discord.HTTPException:
            text = "I couldn't remove you from that channel. Please ask an admin."
        await interaction.edit_original_response(content=text, view=None)


class PickView(discord.ui.View):
    def __init__(self, on_pick):
        super().__init__(timeout=180)
        self.on_pick = on_pick

    @discord.ui.select(
        cls=discord.ui.UserSelect, placeholder="Choose people", min_values=1, max_values=25
    )
    async def pick(self, interaction, select):
        self.stop()
        await interaction.response.defer()
        # Someone who is not in the server arrives as a User and cannot be given access
        members = [m for m in select.values if isinstance(m, discord.Member)]
        text = await self.on_pick(interaction, members)
        await interaction.edit_original_response(content=text, view=None)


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
        try:
            await interaction.channel.delete(reason=f"gatherdone by {self.author}")
        except discord.HTTPException:
            await interaction.followup.send(
                "I couldn't delete this channel. I may be missing permissions."
            )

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
    """Create private channels that people join with a button."""

    def __init__(self, bot):
        self.bot = bot
        self.config = Config.get_conf(self, identifier=5184268020261223, force_registration=True)
        self.config.register_guild(channels={}, category=None, archive=None, board=None)
        self.config.register_channel(creator=None, listing=None, added=False)

    async def cog_load(self):
        self.join_view = JoinView(self)
        self.bot.add_view(self.join_view)

    async def cog_unload(self):
        self.join_view.stop()

    async def red_delete_data_for_user(self, *, requester, user_id):
        for channel_id, data in (await self.config.all_channels()).items():
            if data["creator"] == user_id:
                await self.config.channel_from_id(channel_id).creator.clear()

    async def interaction_check(self, interaction):
        if not await self.bot.cog_disabled_in_guild(self, interaction.guild):
            return True
        await interaction.response.send_message(
            "This command is turned off in this server.", ephemeral=True
        )
        return False

    async def can_manage(self, channel, member):
        creator = await self.config.channel(channel).creator()
        return member.id == creator or channel.permissions_for(member).manage_channels

    async def manage_people(self, interaction, question, on_pick):
        if not await self.is_gather(interaction.channel):
            text = "Run this inside an active gather channel."
        elif not await self.can_manage(interaction.channel, interaction.user):
            text = "Only the person who created this channel or an admin can do that."
        else:
            await interaction.response.send_message(
                f"{question} Pick everyone, then close the menu.",
                view=PickView(on_pick),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(text, ephemeral=True)

    async def describe(self, channel, secret):
        guild = channel.guild
        data = await self.config.channel(channel).all()
        if data["added"]:
            kind = "Existing channel"
        elif secret:
            kind = "Secret"
        else:
            kind = "Open"
        if data["creator"] is None:
            creator = "Not recorded"
        else:
            member = guild.get_member(data["creator"])
            creator = (
                discord.utils.escape_markdown(member.display_name)
                if member
                else "Left the server"
            )
        people = [
            guild.get_member(target.id)
            for target, overwrite in channel.overwrites.items()
            if overwrite.view_channel
        ]
        joined = sum(1 for member in people if member is not None and not member.bot)
        lines = [
            f"Gather channels in {guild.name}",
            f"**Name:** {channel.mention}",
            f"**Type:** {kind}",
            f"**Created by:** {creator}",
            f"**Joined:** {joined}",
            f"**Made:** {discord.utils.format_dt(channel.created_at, 'D')}",
        ]
        if data["listing"]:
            board_id, message_id = data["listing"]
            url = f"https://discord.com/channels/{guild.id}/{board_id}/{message_id}"
            lines.append(f"[Join message]({url})")
        else:
            lines.append("**Listed:** No")
        return "\n".join(lines)

    async def is_gather(self, channel):
        return channel.id in (await self.config.guild(channel.guild).channels()).values()

    async def post_join(self, channel, destination, text):
        view = JoinView(self)
        message = await destination.send(
            text, view=view, allowed_mentions=discord.AllowedMentions.none()
        )
        # Leave clicks to the view from cog_load, or this message would keep the old cog on reload
        view.stop()
        async with self.config.guild(channel.guild).channels() as channels:
            channels[str(message.id)] = channel.id
        return message

    def listing_text(self, channel, creator_id):
        text = f"**#{channel.name}**"
        if creator_id is not None:
            text += f", started by <@{creator_id}>"
        return text

    async def list_channel(self, channel, board, creator_id):
        message = await self.post_join(channel, board, self.listing_text(channel, creator_id))
        await self.config.channel(channel).listing.set([board.id, message.id])

    async def unlist_channel(self, guild, channel_id):
        listing = await self.config.channel_from_id(channel_id).listing()
        if listing is None:
            return
        board_id, message_id = listing
        async with self.config.guild(guild).channels() as channels:
            channels.pop(str(message_id), None)
        await self.config.channel_from_id(channel_id).listing.clear()
        board = guild.get_channel(board_id)
        if board is not None:
            try:
                await board.get_partial_message(message_id).delete()
            except discord.HTTPException:
                pass

    async def forget_channel(self, guild, channel_id):
        await self.unlist_channel(guild, channel_id)
        async with self.config.guild(guild).channels() as channels:
            for message_id in [m for m, c in channels.items() if c == channel_id]:
                del channels[message_id]
        await self.config.channel_from_id(channel_id).clear()

    async def give_access(self, channel, member):
        await channel.set_permissions(member, overwrite=ACCESS, reason="Joined through gather")

    async def welcome(self, channel, members):
        await channel.send(f"Welcome {' '.join(m.mention for m in members)}!")

    async def join(self, channel, member):
        await self.give_access(channel, member)
        await self.welcome(channel, [member])

    async def leave(self, channel, member):
        if channel.overwrites_for(member) != ACCESS:
            return "You have custom permissions in that channel, so please ask an admin."
        await channel.set_permissions(member, overwrite=None, reason="Left through gather")
        if member.id == channel.guild.owner_id or any(
            channel.permissions_for(role).view_channel for role in member.roles
        ):
            return f"{member.mention} left, but can still see this channel through a role."
        return f"{member.mention} left **{channel.name}**."

    async def press_join(self, interaction):
        guild, member = interaction.guild, interaction.user
        if await self.bot.cog_disabled_in_guild(self, guild):
            return "Joining is turned off in this server.", discord.utils.MISSING
        channels = await self.config.guild(guild).channels()
        channel = guild.get_channel(channels.get(str(interaction.message.id)))
        if channel is None:
            return "That channel is no longer open.", discord.utils.MISSING
        overwrite = channel.overwrites_for(member)
        if overwrite.view_channel:
            return f"You're already in {channel.mention}.", LeaveView(self, channel)
        if not overwrite.is_empty():
            return "You can't join that channel. Please ask an admin.", discord.utils.MISSING
        try:
            await self.join(channel, member)
        except discord.HTTPException:
            return "I couldn't add you to that channel. Please ask an admin.", discord.utils.MISSING
        return f"You're in: {channel.mention}", discord.utils.MISSING

    async def archive_channel(self, channel, category, author):
        overwrites = channel.overwrites
        for target, overwrite in overwrites.items():
            if target.id != channel.guild.me.id:
                overwrite.update(**READ_ONLY)
        await channel.edit(
            category=category, overwrites=overwrites, reason=f"gatherdone by {author}"
        )
        await self.forget_channel(channel.guild, channel.id)

    async def create_channel(self, source, author, name, members=()):
        guild = source.guild
        category_id = await self.config.guild(guild).category()
        category = guild.get_channel(category_id) or source.channel.category
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: ACCESS,
        }
        for member in (author, *members):
            overwrites[member] = ACCESS
        return await guild.create_text_channel(
            name, category=category, overwrites=overwrites, reason=f"gather by {author}"
        )

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.bot_has_permissions(
        manage_channels=True, manage_roles=True, read_message_history=True
    )
    @app_commands.describe(name="Name of the new channel")
    async def gather(self, ctx, *, name: commands.Range[str, 1, 100]):
        """Create a private channel that people join with a button.

        It is also shown in the list channel, if there is one.
        """
        await ctx.defer()
        try:
            channel = await self.create_channel(ctx, ctx.author, name)
        except discord.HTTPException:
            await ctx.send(CREATE_FAILED)
            return
        board = ctx.guild.get_channel(await self.config.guild(ctx.guild).board())
        text = (
            f"{ctx.author.mention} is gathering people for **{channel.name}**. "
            "Press Join to get in!"
        )
        if board is not None:
            try:
                await self.list_channel(channel, board, ctx.author.id)
            except discord.HTTPException:
                text += f" (I couldn't list it in {board.mention}.)"
        await self.post_join(channel, ctx, text)
        await self.config.channel(channel).creator.set(ctx.author.id)

    @app_commands.command()
    @app_commands.guild_only()
    @app_commands.describe(name="Name of the new channel")
    async def gathersecret(self, interaction, name: app_commands.Range[str, 1, 100]):
        """Create a private channel with only the people you pick. Nobody else is told."""

        async def create(interaction, members):
            author = interaction.user
            members = [m for m in members if not m.bot and m.id != author.id]
            if not members:
                return "Pick at least one other person. Run the command again to retry."
            try:
                channel = await self.create_channel(interaction, author, name, members)
            except discord.HTTPException:
                return CREATE_FAILED
            # There is no join message, so the channel's own ID marks it as a gather channel
            async with self.config.guild(channel.guild).channels() as channels:
                channels[str(channel.id)] = channel.id
            await self.config.channel(channel).creator.set(author.id)
            await self.welcome(channel, [author, *members])
            return f"Created {channel.mention}."

        await interaction.response.send_message(
            f"Who should be in **{name}**? Pick everyone, then close the menu.",
            view=PickView(create),
            ephemeral=True,
        )

    @app_commands.command()
    @app_commands.guild_only()
    async def gatheradd(self, interaction):
        """Add people to this gather channel."""
        channel = interaction.channel

        async def add(interaction, members):
            added = []
            failed = False
            for member in members:
                overwrite = channel.overwrites_for(member)
                if member.bot or not (overwrite.is_empty() or overwrite == BLOCKED):
                    continue
                try:
                    await self.give_access(channel, member)
                except discord.HTTPException:
                    failed = True
                else:
                    added.append(member)
            if added:
                await self.welcome(channel, added)
            text = f"Added {len(added)}."
            if len(added) < len(members):
                text += " I skipped bots, people already in, and people with custom permissions."
            if failed:
                text += " Some people couldn't be added. I may be missing permissions."
            return text

        await self.manage_people(interaction, "Who should be added?", add)

    @app_commands.command()
    @app_commands.guild_only()
    async def gatherremove(self, interaction):
        """Remove people from this gather channel. They can't rejoin unless added back."""
        channel = interaction.channel

        async def remove(interaction, members):
            creator = await self.config.channel(channel).creator()
            removed = 0
            failed = False
            for member in members:
                if (
                    member.bot
                    or member.id in (creator, interaction.user.id)
                    or channel.overwrites_for(member) != ACCESS
                ):
                    continue
                try:
                    await channel.set_permissions(
                        member, overwrite=BLOCKED, reason=f"gatherremove by {interaction.user}"
                    )
                except discord.HTTPException:
                    failed = True
                else:
                    removed += 1
            text = f"Removed {removed}."
            if removed < len(members):
                text += (
                    " I skip you, the creator, bots, people who didn't join through me, "
                    "and people with custom permissions."
                )
            if failed:
                text += " Some people couldn't be removed. I may be missing permissions."
            return text

        await self.manage_people(interaction, "Who should be removed?", remove)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.bot_has_permissions(manage_channels=True, manage_roles=True)
    async def gatherdone(self, ctx):
        """Delete or archive this gather channel.

        For the person who created it, or anyone with Manage Channels.
        """
        await ctx.defer(ephemeral=True)
        # As a slash command, ctx.clean_prefix is "/", but gatherconfig only exists with a prefix
        prefix = (await self.bot.get_valid_prefixes(ctx.guild))[0]
        settings = await self.config.guild(ctx.guild).all()
        if ctx.channel.id not in settings["channels"].values():
            await ctx.send("Run this inside an active channel made by `gather`.")
            return
        if await self.config.channel(ctx.channel).added():
            await ctx.send(
                "This channel wasn't made by `gather`, so I won't close it. An admin can take it "
                f"off the list with `{prefix}gatherconfig remove`."
            )
            return
        if not await self.can_manage(ctx.channel, ctx.author):
            await ctx.send("Only the person who created this channel or an admin can do that.")
            return
        archive = ctx.guild.get_channel(settings["archive"])
        text = "All done here? **Delete** permanently removes this channel and everything in it. "
        if archive:
            text += f"**Archive** moves it to **{archive.name}** and makes it read-only."
        else:
            text += f"To enable **Archive**, an admin can run `{prefix}gatherconfig archive`."
        await ctx.send(text, view=DoneView(self, ctx.author, archive), delete_after=60)

    @commands.hybrid_command()
    @commands.guild_only()
    @commands.bot_has_permissions(manage_roles=True)
    async def gatherleave(self, ctx):
        """Leave this gather channel."""
        await ctx.defer(ephemeral=True)
        if not await self.is_gather(ctx.channel):
            await ctx.send("Run this inside an active gather channel.")
        elif not ctx.channel.overwrites_for(ctx.author).view_channel:
            await ctx.send("You didn't join this channel through me, so I can't remove you.")
        else:
            await ctx.send(
                await self.leave(ctx.channel, ctx.author),
                allowed_mentions=discord.AllowedMentions.none(),
            )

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

    @gatherconfig.command(name="board")
    async def gatherconfig_board(self, ctx, *, channel: discord.TextChannel = None):
        """Set the channel where new gather channels are listed.

        Leave it empty to stop listing new channels.
        """
        if channel is None:
            await self.config.guild(ctx.guild).board.clear()
            await ctx.send("New channels won't be listed any more.")
            return
        perms = channel.permissions_for(ctx.guild.me)
        if not (perms.view_channel and perms.send_messages):
            await ctx.send(f"I need View Channel and Send Messages in {channel.mention} first.")
            return
        await self.config.guild(ctx.guild).board.set(channel.id)
        await ctx.send(f"New channels will be listed in {channel.mention}.")

    @gatherconfig.command(name="add", require_var_positional=True)
    async def gatherconfig_add(self, ctx, *channels: discord.TextChannel):
        """List existing channels, so anyone who sees the list can join them."""
        board = ctx.guild.get_channel(await self.config.guild(ctx.guild).board())
        if board is None:
            await ctx.send(f"Set a list channel first: `{ctx.clean_prefix}gatherconfig board`.")
            return
        lines = []
        for channel in dict.fromkeys(channels):
            problem = await self.add_channel(ctx, channel, board)
            lines.append(f"{channel.mention}: {problem or 'listed'}")
        for page in pagify("\n".join(lines)):
            await ctx.send(page)

    async def add_channel(self, ctx, channel, board):
        if await self.config.channel(channel).listing() is not None:
            return (
                "already listed. To post it again, use "
                f"`{ctx.clean_prefix}gatherconfig remove` first"
            )
        if not channel.permissions_for(ctx.author).manage_channels:
            return "you need Manage Channels there"
        perms = channel.permissions_for(ctx.guild.me)
        if not (
            perms.view_channel
            and perms.send_messages
            and perms.read_message_history
            and perms.manage_roles
        ):
            return (
                "I need View Channel, Send Messages, Read Message History and Manage Permissions "
                "there"
            )
        added = not await self.is_gather(channel)
        try:
            creator_id = await self.config.channel(channel).creator()
            await self.list_channel(channel, board, creator_id)
        except discord.HTTPException:
            return f"I couldn't post in {board.mention}"
        await self.config.channel(channel).added.set(added)

    @gatherconfig.command(name="remove", require_var_positional=True)
    async def gatherconfig_remove(self, ctx, *channels: discord.TextChannel):
        """Take channels off the list. The channels and their members stay as they are."""
        lines = []
        for channel in dict.fromkeys(channels):
            data = await self.config.channel(channel).all()
            if data["listing"] is None:
                lines.append(f"{channel.mention}: wasn't listed")
                continue
            if data["added"]:
                await self.forget_channel(ctx.guild, channel.id)
            else:
                await self.unlist_channel(ctx.guild, channel.id)
            lines.append(f"{channel.mention}: taken off the list")
        for page in pagify("\n".join(lines)):
            await ctx.send(page)

    @gatherconfig.command(name="refresh")
    async def gatherconfig_refresh(self, ctx):
        """Update the messages in the list to the current channel names."""
        channel_ids = set((await self.config.guild(ctx.guild).channels()).values())
        updated = 0
        failed = []
        async with ctx.typing():
            for channel_id in sorted(channel_ids):
                channel = ctx.guild.get_channel(channel_id)
                data = await self.config.channel_from_id(channel_id).all()
                if channel is None or data["listing"] is None:
                    continue
                board_id, message_id = data["listing"]
                board = ctx.guild.get_channel(board_id)
                if board is None:
                    failed.append(channel)
                    continue
                try:
                    await board.get_partial_message(message_id).edit(
                        content=self.listing_text(channel, data["creator"]),
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.HTTPException:
                    failed.append(channel)
                else:
                    updated += 1
        lines = [f"Messages up to date: {updated}."]
        if failed:
            lines.append(
                "I couldn't update these. Their message may have been deleted, so use "
                f"`{ctx.clean_prefix}gatherconfig remove` and then `add` to post them again:"
            )
            lines += [channel.mention for channel in failed]
        for page in pagify("\n".join(lines)):
            await ctx.send(page)

    @gatherconfig.command(name="list")
    async def gatherconfig_list(self, ctx):
        """DM you all active gather channels that you can see."""
        channels = await self.config.guild(ctx.guild).channels()
        pages = []
        hidden = deleted = 0
        for channel_id in sorted(set(channels.values())):
            channel = ctx.guild.get_channel(channel_id)
            if channel is None:
                deleted += 1
            elif not channel.permissions_for(ctx.author).view_channel:
                hidden += 1
            else:
                pages.append(await self.describe(channel, str(channel_id) in channels))
        notes = ""
        if hidden:
            notes += f"\n{hidden} more that you can't access"
        if deleted:
            notes += f"\n{deleted} deleted: run {ctx.clean_prefix}gatherconfig cleanup"
        if not pages:
            await ctx.send(f"There are no active gather channels to show.{notes}")
            return
        color = await ctx.embed_color()
        embeds = [
            discord.Embed(description=page, color=color).set_footer(
                text=f"Page {number}/{len(pages)}{notes}"
            )
            for number, page in enumerate(pages, 1)
        ]
        try:
            await SimpleMenu(embeds).start_dm(ctx.author)
        except discord.HTTPException:
            await ctx.send("I couldn't DM you. Please allow DMs from this server and try again.")
        else:
            await ctx.send("I sent you the list in a DM.")

    @gatherconfig.command(name="cleanup")
    async def gatherconfig_cleanup(self, ctx):
        """Remove data left by channels deleted while the bot was offline."""
        settings = self.config.guild(ctx.guild)
        channel_ids = set((await settings.channels()).values())
        gone = [c for c in channel_ids if ctx.guild.get_channel(c) is None]
        for channel_id in gone:
            await self.forget_channel(ctx.guild, channel_id)
        for setting in (settings.category, settings.archive, settings.board):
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
        source = guild.get_channel_or_thread(payload.channel_id)
        message = await source.fetch_message(payload.message_id)
        # Only announcements from before the Join button are joined by reacting
        if not message.components:
            await self.join(channel, member)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel):
        await self.forget_channel(channel.guild, channel.id)
