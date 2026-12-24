# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A public repo of Red-DiscordBot cogs, installed on a live bot through Red's Downloader. Pushing to `main` is the release: users get it with `!cog update`. There is no build step or linter.

## Commands

Red does not support the newest Python versions, so use 3.9–3.11 for a local environment (outside the repo, or gitignored):

```
python3.11 -m venv <venv>
<venv>/bin/pip install Red-DiscordBot pytest pytest-asyncio
```

Run the tests from the repo root:

```
<venv>/bin/python -m pytest
<venv>/bin/python -m pytest -k test_join_and_leave
```

Tests use Red's real `Config` on temporary storage and fake Discord objects. They call command bodies directly, e.g. `Gather.gather.callback(cog, ctx, name=...)`, which skips argument conversion and permission checks. `tests/` must not get an `__init__.py`, or Red's Downloader would treat it as a cog.

Permissions, button presses and channel visibility can only be fully checked on a live Discord server.

## Repo conventions

- Each cog is a top-level package: `__init__.py` with an async `setup(bot)`, a module with the cog class, and its own `info.json`. The root `info.json` describes the repo.
- Update `end_user_data_statement` and `red_delete_data_for_user` together if a cog starts storing user IDs or other user data.
- Never change a cog's `Config` identifier: existing servers would lose their settings.

## How `gather` works

`!gather <name>` creates the private channel straight away, then posts a message where the command was run. The link between the two is the per-server `Config` entry `channels = {str(message_id): channel_id}`, which lets people join after a bot restart.

- `on_raw_reaction_add` only serves announcements from before the Join button existed; it ignores messages that have components.
- `channels` can hold two messages per channel: the announcement and, when a board is set, its listing. Both have a Join button and are looked up by message ID, so the Join button's `custom_id` is the same everywhere and must not change, or buttons already posted stop working.
- `/gathersecret` channels have no join message. Their entry in `channels` is keyed by the channel's own ID, which no message can match, so nobody can join by button or reaction.
- `/gatherremove` sets the `BLOCKED` overwrite instead of clearing access, so the Join button refuses that person; `/gatheradd` undoes it. A View Channel denial set by hand looks identical, so `/gatheradd` undoes that too.
- `!gatherconfig list` replies by DM and leaves out channels the caller can't view, so secret channel names are not leaked. A channel is secret if its own ID is a key in `channels`.
- `gather`, `gatherleave` and `gatherdone` are hybrid: `!` and `/` share one body. Each defers first, because slash commands must be answered within 3 seconds; `ctx.defer` does nothing for `!`. The defer also decides who sees the reply: public for `gather` (everyone needs the Join button), private for the other two.
- In a slash command `ctx.clean_prefix` is `/`, so hybrid commands that mention `gatherconfig` must use `get_valid_prefixes`.
- Red does not check for a disabled cog on slash commands, so `interaction_check` does.
- `JoinView` is persistent: `cog_load` registers it and `cog_unload` stops it, so a reload does not leave the old cog answering. `post_join` stops the view it sends for the same reason.
- Per-channel `listing = [board_id, message_id]` stores where a listing is, so it can be deleted after the board changes. `added` marks channels listed with `!gatherconfig add`, which `!gatherdone` must never delete.
- Membership is not stored. A member is in the channel if they have a permission overwrite on it, and that check is also what prevents repeat welcomes.
- `!gatherdone` deletes or archives a channel. The creator's user ID is stored per channel for its permission check; channels from before this was added have none, so only people with Manage Channels can close them.
- Deleting and archiving both end in `forget_channel`, which removes the mapping and the creator. An archived channel is therefore no longer a gather channel: nobody can join it, and `!gatherdone` refuses it.
- Channels deleted while the bot is offline never reach `on_guild_channel_delete`; `!gatherconfig cleanup` removes what they leave behind. Settings and admin commands live under `!gatherconfig`, not as `!gather` subcommands, because a subcommand name would become unusable as the first word of a channel name.
- A configured category that no longer exists falls back to the category where the command was run.

Deliberate choices, not bugs:
- Anyone can run `!gather` and `/gathersecret`; `!gatherconfig`, `!gatherdone`, `/gatheradd` and `/gatherremove` are restricted. `!gatherconfig add` also checks the caller's permissions in the target channel, so nobody can open up a private channel they cannot manage.
- Duplicate channel names are allowed.
- `!gather` lists the channel publicly even when run in a private channel; `/gathersecret` is the way to avoid that. It must stay a slash command with ephemeral replies, because a prefix command would be visible in chat.
- Leaving is refused when a member's overwrite is not exactly `ACCESS`, so hand-set permissions are never wiped.
- The announcement uses `AllowedMentions.none()` so a user-supplied name cannot ping anyone.
- `gatherconfig category` and `gatherconfig archive` must not annotate their argument as `Optional[...]`: a mistyped category would then convert to `None` and silently reset the setting.
