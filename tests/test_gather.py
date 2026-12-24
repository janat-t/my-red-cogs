import asyncio
import datetime
import itertools
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
from discord.ext import commands as commands_ext
from discord.ext.commands import run_converters
from redbot.core import commands
from redbot.pytest.core import *  # noqa: F401,F403

from gather.gather import ACCESS, BLOCKED, DoneView, Gather, JoinView, LeaveView, PickView

ALL = discord.Permissions.all()
VIEW = discord.Permissions(view_channel=True)
NOT_FOUND = discord.HTTPException(NS(status=400, reason="x"), "no")


class Channel:
    type = discord.ChannelType.text

    def __init__(self, id, guild, name="c", category=None, overwrites=None):
        self.id, self.guild, self.name, self.category = id, guild, name, category
        self.mention = f"<#{id}>"
        self.created_at = datetime.datetime(2026, 12, 23, tzinfo=datetime.timezone.utc)
        self.overwrites = dict(overwrites or {})
        self.perms = {}
        self.deleted_messages = []
        self.sent = {}
        self.send = AsyncMock(side_effect=self._send)
        self.edit = AsyncMock()
        self.delete = AsyncMock()

    async def _send(self, text, view=None, **kwargs):
        message = NS(id=next(self.guild.ids), text=text, components=[view] if view else [])
        self.sent[message.id] = message
        if view:
            self.guild.store(view, message.id)
        return message

    async def fetch_message(self, id):
        return self.sent[id]

    def overwrites_for(self, target):
        return self.overwrites.get(target, discord.PermissionOverwrite())

    async def set_permissions(self, target, overwrite, reason=None):
        if overwrite is None:
            self.overwrites.pop(target, None)
        else:
            self.overwrites[target] = overwrite

    def permissions_for(self, target):
        return self.perms.get(target, discord.Permissions.none())

    def get_partial_message(self, id):
        async def delete():
            self.deleted_messages.append(id)

        async def edit(content, allowed_mentions):
            assert allowed_mentions.users is False
            if id not in self.sent:
                raise NOT_FOUND
            self.sent[id].text = content

        return NS(delete=delete, edit=edit)


class Member:
    voice = None

    def __init__(self, id, guild, bot=False):
        self.id, self.guild, self.bot, self.roles = id, guild, bot, []
        self.mention = f"<@{id}>"
        self.display_name = f"user_{id}"
        self.send = AsyncMock()
        guild.members[id] = self


class Guild:
    def __init__(self):
        self.id, self.owner_id, self.name = 1, 0, "Friends"
        self.members = {}
        self.ids = itertools.count(1000)
        self.channels = {}
        self.default_role = Member(1, self)
        self.me = Member(999, self, bot=True)
        self.store = lambda view, message_id: None

    def get_channel(self, id):
        return self.channels.get(id)

    get_channel_or_thread = get_channel

    def get_member(self, id):
        return self.members.get(id)

    def add(self, name, **kwargs):
        channel = Channel(next(self.ids), self, name, **kwargs)
        self.channels[channel.id] = channel
        return channel

    async def create_text_channel(self, name, category, overwrites, reason):
        return self.add(name, category=category, overwrites=overwrites)


@pytest.fixture
def env(monkeypatch, config_fr):
    monkeypatch.setattr("gather.gather.Config.get_conf", lambda *a, **k: config_fr)
    guild = Guild()
    bot = NS(
        cog_disabled_in_guild=AsyncMock(return_value=False),
        get_valid_prefixes=AsyncMock(return_value=["!"]),
    )
    general = guild.add("general", category="same")
    author = Member(5, guild)
    ctx = NS(
        guild=guild,
        author=author,
        channel=general,
        send=general.send,
        defer=AsyncMock(),
        clean_prefix="!",
    )
    return NS(cog=Gather(bot), bot=bot, guild=guild, ctx=ctx, author=author, config=config_fr)


@pytest.fixture
async def board(env):
    board = env.guild.add("join-channels")
    board.perms[env.guild.me] = ALL
    await call(env, "gatherconfig_board", channel=board)
    return board


async def call(env, command, **kwargs):
    await getattr(Gather, command).callback(env.cog, env.ctx, **kwargs)
    return env.ctx.send.call_args.args[0]


async def add(env, *channels):
    await Gather.gatherconfig_add.callback(env.cog, env.ctx, *channels)
    return env.ctx.send.call_args.args[0]


async def remove(env, *channels):
    await Gather.gatherconfig_remove.callback(env.cog, env.ctx, *channels)
    return env.ctx.send.call_args.args[0]


async def gather(env, name="beach"):
    before = set(env.guild.channels)
    await call(env, "gather", name=name)
    (new,) = set(env.guild.channels) - before
    return env.guild.channels[new]


async def message_ids(env, channel):
    channels = await env.config.guild(env.guild).channels()
    return [int(m) for m, c in channels.items() if c == channel.id]


def interaction(env, member, **kwargs):
    return NS(
        guild=env.guild,
        user=member,
        response=AsyncMock(),
        followup=AsyncMock(),
        edit_original_response=AsyncMock(),
        delete_original_response=AsyncMock(),
        **kwargs,
    )


async def press(env, member, message_id):
    click = interaction(env, member, message=NS(id=message_id))
    await JoinView(env.cog).join_button.callback(click)
    sent = click.followup.send.call_args
    assert sent.kwargs["ephemeral"] is True
    return sent.args[0], sent.kwargs["view"]


async def react(env, member, message_id):
    await env.cog.on_raw_reaction_add(
        NS(member=member, message_id=message_id, channel_id=env.ctx.channel.id)
    )


def existing_channel(env):
    channel = env.guild.add("book-club")
    channel.perms = {env.guild.me: ALL, env.author: ALL}
    return channel


async def test_gather_creates_private_channel(env):
    channel = await gather(env)
    assert channel.overwrites == {
        env.guild.default_role: discord.PermissionOverwrite(view_channel=False),
        env.guild.me: ACCESS,
        env.author: ACCESS,
    }
    assert channel.category == "same"
    assert await env.config.channel(channel).creator() == 5
    sent = env.ctx.send.call_args.kwargs
    assert isinstance(sent["view"], JoinView)
    assert sent["allowed_mentions"].users is False and sent["allowed_mentions"].everyone is False


async def test_join_and_leave(env):
    channel = await gather(env)
    (message_id,) = await message_ids(env, channel)
    member = Member(6, env.guild)

    text, _ = await press(env, member, message_id)
    assert text.startswith("You're in") and channel.overwrites[member] == ACCESS
    channel.send.assert_awaited_once()

    text, view = await press(env, member, message_id)
    assert "already" in text and isinstance(view, LeaveView)
    click = interaction(env, member)
    await view.leave_button.callback(click)
    assert member not in channel.overwrites
    assert "left **beach**" in click.edit_original_response.call_args.kwargs["content"]


async def test_join_refusals(env):
    channel = await gather(env)
    (message_id,) = await message_ids(env, channel)
    blocked, member = Member(6, env.guild), Member(7, env.guild)
    assert "no longer open" in (await press(env, member, 1))[0]

    channel.overwrites[blocked] = discord.PermissionOverwrite(view_channel=False)
    assert "can't join" in (await press(env, blocked, message_id))[0]
    assert channel.overwrites[blocked].view_channel is False

    channel.set_permissions = AsyncMock(side_effect=NOT_FOUND)
    assert "couldn't add" in (await press(env, member, message_id))[0]
    env.bot.cog_disabled_in_guild.return_value = True
    assert "turned off" in (await press(env, member, message_id))[0]


async def test_reactions_only_work_on_old_announcements(env):
    channel = await gather(env)
    (message_id,) = await message_ids(env, channel)
    member = Member(6, env.guild)
    await react(env, member, message_id)
    assert member not in channel.overwrites

    env.ctx.channel.sent[message_id].components = []
    await react(env, Member(7, env.guild, bot=True), message_id)
    await react(env, None, message_id)
    await react(env, member, 1)
    assert len(channel.overwrites) == 3
    await react(env, member, message_id)
    await react(env, member, message_id)
    assert channel.overwrites[member] == ACCESS
    channel.send.assert_awaited_once()


async def test_leave_command(env):
    channel = await gather(env)
    member, role = Member(6, env.guild), object()
    assert "inside an active" in await call(env, "gatherleave")

    env.ctx = NS(**{**vars(env.ctx), "channel": channel, "author": member})
    assert "didn't join" in await call(env, "gatherleave")

    channel.overwrites[member] = ACCESS
    assert "left **beach**" in await call(env, "gatherleave")
    assert member not in channel.overwrites

    channel.overwrites[member], member.roles, channel.perms[role] = ACCESS, [role], VIEW
    assert "through a role" in await call(env, "gatherleave")


async def test_leave_keeps_custom_permissions(env):
    channel = await gather(env)
    custom = discord.PermissionOverwrite.from_pair(*ACCESS.pair())
    assert custom == ACCESS
    custom.manage_messages = True
    channel.overwrites[env.author] = custom
    assert "custom permissions" in await env.cog.leave(channel, env.author)
    assert channel.overwrites[env.author] is custom


async def test_create_failure_is_explained(env):
    env.guild.create_text_channel = AsyncMock(side_effect=NOT_FOUND)
    assert "couldn't create" in await call(env, "gather", name="beach")
    assert await env.config.guild(env.guild).channels() == {}


async def test_failed_announcement_stores_nothing(env):
    env.ctx.send = AsyncMock(side_effect=RuntimeError)
    with pytest.raises(RuntimeError):
        await gather(env)
    assert await env.config.all_channels() == {}


async def test_gather_is_listed(env, board):
    channel = await gather(env)
    assert len(board.sent) == 1 and len(await message_ids(env, channel)) == 2
    member = Member(6, env.guild)
    (listing,) = board.sent
    assert board.sent[listing].text == "**#beach**, started by <@5>"
    assert (await press(env, member, listing))[0].startswith("You're in")


async def slash(env, command, user, channel=None, **kwargs):
    call = interaction(env, user, channel=channel or env.ctx.channel)
    await getattr(Gather, command).callback(env.cog, call, **kwargs)
    sent = call.response.send_message.call_args
    assert sent.kwargs["ephemeral"] is True
    return sent.args[0], sent.kwargs.get("view")


async def make_secret(env, *people):
    before = set(env.guild.channels)
    _, view = await slash(env, "gathersecret", env.author, name="surprise")
    assert set(env.guild.channels) == before
    text = await view.on_pick(interaction(env, env.author, channel=env.ctx.channel), list(people))
    new = set(env.guild.channels) - before
    return text, env.guild.channels[new.pop()] if new else None


async def test_gathersecret_only_adds_picked_people(env, board):
    friend, robot = Member(6, env.guild), Member(7, env.guild, bot=True)
    public_messages = len(env.ctx.channel.sent)
    text, channel = await make_secret(env, friend, robot, env.author)
    assert text == f"Created {channel.mention}."
    assert set(channel.overwrites) == {env.guild.default_role, env.guild.me, env.author, friend}
    assert channel.overwrites[env.guild.default_role].view_channel is False
    channel.send.assert_awaited_once()
    assert friend.mention in channel.send.call_args.args[0]
    assert not board.sent and len(env.ctx.channel.sent) == public_messages
    assert await env.config.channel(channel).creator() == 5

    outsider = Member(8, env.guild)
    (welcome,) = channel.sent
    assert "no longer open" in (await press(env, outsider, welcome))[0]
    await env.cog.on_raw_reaction_add(
        NS(member=outsider, message_id=welcome, channel_id=channel.id)
    )
    assert outsider not in channel.overwrites


async def test_gathersecret_failures(env):
    text, channel = await make_secret(env, env.author)
    assert "at least one other" in text and channel is None
    env.guild.create_text_channel = AsyncMock(side_effect=NOT_FOUND)
    text, channel = await make_secret(env, Member(6, env.guild))
    assert "couldn't create" in text and channel is None


async def test_secret_channel_lifecycle(env):
    friend = Member(6, env.guild)
    _, channel = await make_secret(env, friend)
    env.ctx = NS(**{**vars(env.ctx), "channel": channel, "author": friend})
    assert "left **surprise**" in await call(env, "gatherleave")
    env.ctx.author = env.author
    await call(env, "gatherdone")
    assert "view" in env.ctx.send.call_args.kwargs
    del env.guild.channels[channel.id]
    assert (await call(env, "gatherconfig_cleanup")).endswith(": 1.")
    assert await env.config.all_channels() == {}


async def test_gatheradd(env):
    friend, blocked = Member(6, env.guild), Member(7, env.guild)
    _, channel = await make_secret(env, friend)
    channel.overwrites[blocked] = discord.PermissionOverwrite(send_messages=False)
    assert (await slash(env, "gatheradd", env.author))[0].startswith("Run this inside")
    text, view = await slash(env, "gatheradd", friend, channel)
    assert "Only the person" in text and view is None

    channel.send.reset_mock()
    _, view = await slash(env, "gatheradd", env.author, channel)
    new = [Member(8, env.guild), Member(9, env.guild)]
    text = await view.on_pick(None, [*new, friend, blocked])
    assert text.startswith("Added 2.") and "skipped" in text
    assert all(channel.overwrites[m] == ACCESS for m in new)
    assert channel.overwrites[blocked] == discord.PermissionOverwrite(send_messages=False)
    channel.send.assert_awaited_once()

    channel.set_permissions = AsyncMock(side_effect=NOT_FOUND)
    assert "couldn't be added" in await view.on_pick(None, [Member(10, env.guild)])


async def test_gatherremove_blocks_until_added_back(env):
    channel = await gather(env)
    (message_id,) = await message_ids(env, channel)
    member = Member(6, env.guild)
    await press(env, member, message_id)
    channel.send.reset_mock()
    assert "Only the person" in (await slash(env, "gatherremove", member, channel))[0]
    assert (await slash(env, "gatherremove", env.author))[0].startswith("Run this inside")

    _, view = await slash(env, "gatherremove", env.author, channel)
    assert await view.on_pick(interaction(env, env.author), [member]) == "Removed 1."
    assert channel.overwrites[member] == BLOCKED
    channel.send.assert_not_awaited()
    assert "can't join" in (await press(env, member, message_id))[0]
    env.ctx.channel.sent[message_id].components = []
    await react(env, member, message_id)
    assert channel.overwrites[member] == BLOCKED

    _, view = await slash(env, "gatheradd", env.author, channel)
    assert await view.on_pick(None, [member]) == "Added 1."
    assert channel.overwrites[member] == ACCESS


async def test_gatherremove_skips_protected_people(env):
    channel = await gather(env)
    admin, custom, outsider = (Member(i, env.guild) for i in (6, 7, 8))
    channel.perms[admin] = ALL
    channel.overwrites[admin] = ACCESS
    channel.overwrites[custom] = discord.PermissionOverwrite(view_channel=True)
    before = dict(channel.overwrites)
    _, view = await slash(env, "gatherremove", admin, channel)
    text = await view.on_pick(
        interaction(env, admin), [admin, env.author, env.guild.me, custom, outsider]
    )
    assert text.startswith("Removed 0.") and "I skip" in text
    assert channel.overwrites == before

    channel.overwrites[outsider] = ACCESS
    channel.set_permissions = AsyncMock(side_effect=NOT_FOUND)
    assert "couldn't be removed" in await view.on_pick(interaction(env, admin), [outsider])


async def test_picker_ignores_people_outside_the_server(env, monkeypatch):
    picked = []

    async def on_pick(interaction, members):
        picked.extend(members)
        return "done"

    member, user = MagicMock(spec=discord.Member), MagicMock(spec=discord.User)
    view = PickView(on_pick)
    monkeypatch.setattr(type(view.pick), "values", [member, user])
    click = interaction(env, env.author)
    await view.pick.callback(click)
    assert picked == [member] and view.is_finished()
    click.edit_original_response.assert_awaited_once_with(content="done", view=None)


async def test_slash_commands_respect_disabled_cog(env):
    call = interaction(env, env.author)
    assert await env.cog.interaction_check(call)
    env.bot.cog_disabled_in_guild.return_value = True
    assert not await env.cog.interaction_check(call)
    names = {c.name: c for c in env.cog.get_app_commands()}
    assert set(names) == {"gathersecret", "gatheradd", "gatherremove"}
    names.update({c.name: c.app_command for c in env.cog.get_commands() if hasattr(c, "app_command")})
    assert set(names) == {
        "gather", "gatherleave", "gatherdone", "gathersecret", "gatheradd", "gatherremove"
    }
    assert all(c.guild_only for c in names.values())


async def run_hybrid(env, command, channel, member, permissions=ALL, **options):
    """Run a command through discord.py's and Red's own slash command handling."""
    bot = commands_ext.Bot("!", intents=discord.Intents.none())
    bot.cog_disabled_in_guild = env.bot.cog_disabled_in_guild
    bot.get_valid_prefixes = env.bot.get_valid_prefixes
    bot.is_owner = AsyncMock(return_value=False)
    bot.loop = asyncio.get_running_loop()
    bot.verify_permissions_hooks = AsyncMock(return_value=None)
    errors = []
    bot.on_command_error = AsyncMock(side_effect=lambda ctx, error: errors.append(error))
    env.cog.bot = bot
    # Red's add_cog does this, and marks the permission rules as ready
    commands.Cog.__init__(env.cog)
    command = getattr(env.cog, command)
    for requires in (command.requires, env.cog.requires):
        requires.ready_event = asyncio.Event()
        requires.ready_event.set()

    channel.category = None

    done = []
    response = NS(
        is_done=lambda: bool(done),
        defer=AsyncMock(side_effect=lambda **kwargs: done.append(kwargs)),
        send_message=AsyncMock(),
    )
    followup = NS(send=AsyncMock(side_effect=lambda **k: NS(id=next(env.guild.ids), delete=AsyncMock())))
    click = MagicMock(
        client=bot, guild=env.guild, user=member, channel=channel, message=None, id=1,
        data={"type": 1}, response=response, followup=followup, command=command.app_command,
        app_permissions=permissions, permissions=VIEW, command_failed=False,
    )
    click.is_expired.return_value = False
    click.namespace = discord.app_commands.Namespace.__new__(discord.app_commands.Namespace)
    click.namespace.__dict__.update(options)

    async def get_context(origin, *, cls=commands.Context):
        return await commands.Context.from_interaction(origin)

    bot.get_context = get_context
    await command.app_command._invoke_with_namespace(click, click.namespace)
    await asyncio.sleep(0)
    return click, errors


async def test_slash_gather(env):
    before = set(env.guild.channels)
    click, errors = await run_hybrid(env, "gather", env.ctx.channel, env.author, name="beach")
    assert errors == []
    click.response.defer.assert_awaited_once_with(ephemeral=False)
    (new,) = set(env.guild.channels) - before
    channel = env.guild.channels[new]
    assert "Press Join" in click.followup.send.call_args.kwargs["content"]
    (message_id,) = await message_ids(env, channel)
    member = Member(6, env.guild)
    assert (await press(env, member, message_id))[0].startswith("You're in")


async def test_slash_leave_and_done_are_private(env):
    channel = await gather(env)
    member = Member(6, env.guild)
    channel.overwrites[member] = ACCESS
    click, errors = await run_hybrid(env, "gatherleave", channel, member)
    assert errors == [] and member not in channel.overwrites
    click.response.defer.assert_awaited_once_with(ephemeral=True)

    click, errors = await run_hybrid(env, "gatherdone", channel, env.author)
    assert errors == []
    click.response.defer.assert_awaited_once_with(ephemeral=True)
    sent = click.followup.send.call_args.kwargs
    assert isinstance(sent["view"], DoneView) and "`!gatherconfig archive`" in sent["content"]


async def test_slash_checks(env):
    count = len(env.guild.channels)
    none = discord.Permissions.none()
    _, errors = await run_hybrid(env, "gather", env.ctx.channel, env.author, none, name="beach")
    assert isinstance(errors[0], commands.BotMissingPermissions)
    env.bot.cog_disabled_in_guild.return_value = True
    click, _ = await run_hybrid(env, "gather", env.ctx.channel, env.author, name="beach")
    assert "turned off" in click.response.send_message.call_args.args[0]
    assert len(env.guild.channels) == count


async def test_listing_failure_still_gathers(env, board):
    board.send = AsyncMock(side_effect=NOT_FOUND)
    channel = await gather(env)
    assert "couldn't list" in env.ctx.send.call_args.args[0]
    assert len(await message_ids(env, channel)) == 1


async def test_board_needs_permissions(env):
    channel = env.guild.add("list")
    channel.perms[env.guild.me] = VIEW
    assert "I need" in await call(env, "gatherconfig_board", channel=channel)
    assert await env.config.guild(env.guild).board() is None
    channel.perms[env.guild.me] = ALL
    await call(env, "gatherconfig_board", channel=channel)
    assert await env.config.guild(env.guild).board() == channel.id
    await call(env, "gatherconfig_board", channel=None)
    assert await env.config.guild(env.guild).board() is None


async def test_add_and_remove_existing_channel(env, board):
    channel = existing_channel(env)
    await add(env, channel)
    (listing,) = board.sent
    assert board.sent[listing].text == "**#book-club**"
    assert await env.config.channel(channel).added() is True
    assert "already listed" in await add(env, channel)
    member = Member(6, env.guild)
    await press(env, member, listing)

    inside = NS(**{**vars(env.ctx), "channel": channel})
    await Gather.gatherdone.callback(env.cog, inside)
    assert "won't close" in inside.send.call_args.args[0]
    assert "view" not in inside.send.call_args.kwargs

    await remove(env, channel)
    assert board.deleted_messages == [listing] and channel.overwrites[member] == ACCESS
    assert await env.config.all_channels() == {}
    assert "wasn't listed" in await remove(env, channel)


async def test_add_refusals(env, board):
    channel = existing_channel(env)
    channel.perms[env.author] = VIEW
    assert "you need" in await add(env, channel)
    channel.perms = {env.author: ALL, env.guild.me: VIEW}
    assert "I need" in await add(env, channel)
    await call(env, "gatherconfig_board", channel=None)
    assert "Set a list channel" in await add(env, channel)
    assert not board.sent


async def test_add_several_channels(env, board):
    first, second, blocked = (existing_channel(env) for _ in range(3))
    blocked.perms[env.guild.me] = VIEW
    reply = await add(env, first, blocked, second, first)
    assert reply.splitlines() == [
        f"{first.mention}: listed",
        f"{blocked.mention}: I need View Channel, Send Messages, Read Message History and "
        "Manage Permissions there",
        f"{second.mention}: listed",
    ]
    assert len(board.sent) == 2
    assert await env.config.channel(blocked).listing() is None

    board.send = AsyncMock(side_effect=NOT_FOUND)
    third = existing_channel(env)
    assert "couldn't post" in await add(env, third)
    assert await env.config.channel(third).added() is False


async def test_remove_several_channels(env, board):
    first, unlisted, kept = (existing_channel(env) for _ in range(3))
    made = await gather(env)
    await add(env, first, kept)
    reply = await remove(env, first, unlisted, made, first)
    assert reply.splitlines() == [
        f"{first.mention}: taken off the list",
        f"{unlisted.mention}: wasn't listed",
        f"{made.mention}: taken off the list",
    ]
    assert len(board.deleted_messages) == 2
    assert await env.config.channel(kept).listing() is not None
    assert await message_ids(env, first) == [] and len(await message_ids(env, made)) == 1


@pytest.mark.parametrize("command", [Gather.gatherconfig_add, Gather.gatherconfig_remove])
async def test_add_and_remove_need_a_channel(command):
    assert command.require_var_positional
    assert command.clean_params["channels"].converter is discord.TextChannel


async def test_removed_gather_channel_can_still_be_closed(env, board):
    channel = await gather(env)
    await remove(env, channel)
    assert len(await message_ids(env, channel)) == 1
    assert await env.config.channel(channel).creator() == 5
    channel.perms = {env.guild.me: ALL, env.author: ALL}
    await add(env, channel)
    assert await env.config.channel(channel).added() is False


@pytest.mark.parametrize(
    "user_id, manages, creator_known, allowed",
    [(5, False, True, True), (6, False, True, False), (6, True, True, True), (5, False, False, False)],
)
async def test_who_can_use_gatherdone(env, user_id, manages, creator_known, allowed):
    channel = await gather(env)
    if not creator_known:
        await env.config.channel(channel).clear()
    user = Member(user_id, env.guild)
    channel.perms[user] = ALL if manages else VIEW
    ctx = NS(**{**vars(env.ctx), "author": user, "channel": channel, "send": AsyncMock()})
    await Gather.gatherdone.callback(env.cog, ctx)
    assert ("view" in ctx.send.call_args.kwargs) is allowed


async def test_gatherdone_outside_gather_channel(env):
    assert "Run this inside" in await call(env, "gatherdone")


async def test_archive(env, board):
    channel = await gather(env)
    assert DoneView(env.cog, env.author, None).archive_button.disabled
    archive = NS(id=9, name="Old")
    click = interaction(env, env.author, channel=channel)
    channel.overwrites = {
        t: discord.PermissionOverwrite.from_pair(*o.pair()) for t, o in channel.overwrites.items()
    }
    await DoneView(env.cog, env.author, archive).archive_button.callback(click)
    edit = channel.edit.call_args.kwargs
    author = edit["overwrites"][env.author]
    assert edit["category"] is archive
    assert author.view_channel and author.send_messages is False
    assert author.create_public_threads is False
    assert edit["overwrites"][env.guild.default_role].view_channel is False
    assert edit["overwrites"][env.guild.me].send_messages is True
    assert board.deleted_messages == list(board.sent)
    assert await message_ids(env, channel) == [] and await env.config.all_channels() == {}


async def test_archive_failure_keeps_channel_active(env):
    channel = await gather(env)
    channel.edit.side_effect = NOT_FOUND
    click = interaction(env, env.author, channel=channel)
    await DoneView(env.cog, env.author, NS(id=9, name="Old")).archive_button.callback(click)
    assert "couldn't archive" in click.followup.send.call_args.args[0]
    assert len(await message_ids(env, channel)) == 1


async def test_done_buttons(env):
    channel = await gather(env)
    click = interaction(env, env.author, channel=channel)
    view = DoneView(env.cog, env.author, None)
    assert await view.interaction_check(click)
    assert not await view.interaction_check(interaction(env, Member(6, env.guild)))
    await view.cancel_button.callback(click)
    channel.delete.assert_not_awaited()
    click.delete_original_response.assert_awaited_once()

    await DoneView(env.cog, env.author, None).delete_button.callback(click)
    channel.delete.assert_awaited_once()
    click.followup.send.assert_not_awaited()
    channel.delete.side_effect = NOT_FOUND
    await DoneView(env.cog, env.author, None).delete_button.callback(click)
    assert "couldn't delete" in click.followup.send.call_args.args[0]


async def test_deleting_channel_clears_data_and_listing(env, board):
    channel = await gather(env)
    del env.guild.channels[channel.id]
    await env.cog.on_guild_channel_delete(channel)
    assert board.deleted_messages == list(board.sent)
    assert await env.config.guild(env.guild).channels() == {}
    assert await env.config.all_channels() == {}


async def test_cleanup(env, board):
    gone, live = await gather(env), await gather(env)
    listing = await env.config.channel(gone).listing()
    del env.guild.channels[gone.id]
    await env.config.guild(env.guild).archive.set(404)
    assert (await call(env, "gatherconfig_cleanup")).endswith(": 1.")
    assert board.deleted_messages == [listing[1]]
    assert set(await env.config.all_channels()) == {live.id}
    assert len(await message_ids(env, live)) == 2
    assert await env.config.guild(env.guild).archive() is None
    assert await env.config.guild(env.guild).board() == board.id
    assert (await call(env, "gatherconfig_cleanup")).endswith(": 0.")


async def test_refresh_updates_renamed_channels(env, board):
    env.ctx.typing = MagicMock(return_value=AsyncMock())
    made, added, lost = await gather(env), existing_channel(env), existing_channel(env)
    _, secret = await make_secret(env, Member(6, env.guild))
    await add(env, added, lost)
    made_id, added_id, lost_id = board.sent
    del board.sent[lost_id]
    made.name, added.name = "bbq", "readers"

    reply = await call(env, "gatherconfig_refresh")
    assert board.sent[made_id].text == "**#bbq**, started by <@5>"
    assert board.sent[added_id].text == "**#readers**"
    assert board.sent[made_id].components
    assert reply.startswith("Messages up to date: 2.") and lost.mention in reply
    assert secret.mention not in reply

    del env.guild.channels[board.id]
    reply = await call(env, "gatherconfig_refresh")
    assert reply.startswith("Messages up to date: 0.") and made.mention in reply


async def test_relisted_gather_channel_keeps_creator(env, board):
    channel = await gather(env)
    channel.perms = {env.guild.me: ALL, env.author: ALL}
    await remove(env, channel)
    await add(env, channel)
    assert list(board.sent.values())[-1].text == "**#beach**, started by <@5>"


async def test_list(env, board):
    env.ctx.embed_color = AsyncMock(return_value=discord.Color.red())
    assert "no active" in await call(env, "gatherconfig_list")

    opened = await gather(env)
    _, secret = await make_secret(env, Member(6, env.guild))
    await make_secret(env, Member(7, env.guild))
    gone = await gather(env)
    added = existing_channel(env)
    await add(env, added)
    del env.guild.channels[gone.id]
    for channel in (opened, secret):
        channel.perms[env.author] = ALL

    async def show():
        assert await call(env, "gatherconfig_list") == "I sent you the list in a DM."
        return env.author.send.call_args.kwargs["view"].source.entries

    pages = await show()
    assert env.author.send.call_args.kwargs["embed"].footer.text.startswith("Page 1/3")
    assert len(pages) == 3
    notes = pages[0].footer.text
    assert "1 more that you can't access" in notes and "1 deleted" in notes
    first, second, third = (page.description for page in pages)
    listing = await env.config.channel(opened).listing()
    assert f"**Name:** {opened.mention}\n**Type:** Open\n**Created by:** user\\_5" in first
    assert "**Joined:** 1" in first and f"/1/{board.id}/{listing[1]})" in first
    assert "**Type:** Secret" in second and "**Joined:** 2" in second
    assert "**Listed:** No" in second
    assert "**Type:** Existing channel\n**Created by:** Not recorded" in third

    del env.guild.members[5]
    assert "Left the server" in (await show())[0].description

    env.author.send.side_effect = NOT_FOUND
    assert "couldn't DM you" in await call(env, "gatherconfig_list")


async def test_category_setting(env):
    category = NS(id=9, name="Events")
    env.guild.channels[9] = category
    await call(env, "gatherconfig_category", category=category)
    assert (await gather(env)).category is category
    del env.guild.channels[9]
    assert (await gather(env)).category == "same"
    env.guild.channels[9] = category
    await call(env, "gatherconfig_category", category=None)
    assert (await gather(env)).category == "same"


@pytest.mark.parametrize("command", [Gather.gatherconfig_category, Gather.gatherconfig_archive])
async def test_mistyped_category_is_an_error(command):
    param = command.clean_params["category"]
    ctx = MagicMock()
    ctx.guild.categories = []
    with pytest.raises(commands.ChannelNotFound):
        await run_converters(ctx, param.annotation, "Typo", param)


async def test_user_data_deletion_only_clears_creator(env, board):
    channel = await gather(env)
    await env.cog.red_delete_data_for_user(requester="user", user_id=6)
    assert await env.config.channel(channel).creator() == 5
    await env.cog.red_delete_data_for_user(requester="user", user_id=5)
    data = await env.config.channel(channel).all()
    assert data["creator"] is None and data["listing"] is not None


async def test_join_button_uses_new_cog_after_reload(env, monkeypatch):
    client = discord.Client(intents=discord.Intents.none())
    store = client._connection._view_store
    env.guild.store, env.bot.add_view = store.add_view, client.add_view
    await env.cog.cog_load()
    channel = await gather(env)
    (message_id,) = await message_ids(env, channel)
    await env.cog.cog_unload()
    assert client.persistent_views == []
    new = Gather(env.bot)
    await new.cog_load()

    hits = []

    async def press_join(self, interaction):
        hits.append(self)
        return "x", discord.utils.MISSING

    monkeypatch.setattr(Gather, "press_join", press_join)
    click = MagicMock(response=AsyncMock(), followup=AsyncMock())
    click.message.id = message_id
    store.dispatch_view(discord.ComponentType.button.value, "gather:join", click)
    await asyncio.sleep(0.05)
    assert hits == [new]


def test_command_permissions():
    level = commands.PrivilegeLevel
    for command in (Gather.gather, Gather.gatherleave, Gather.gatherdone):
        assert command.requires.privilege_level == level.NONE
    assert Gather.gatherconfig.requires.privilege_level == level.ADMIN
