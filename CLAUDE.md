# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A public repo of Red-DiscordBot cogs, installed on a live bot through Red's Downloader. Pushing to `main` is the release: users get it with `!cog update`. There is no build step, and no linter or test suite is configured.

## Commands

Red does not support the newest Python versions, so use 3.9–3.11 for a local environment (outside the repo, or gitignored):

```
python3.11 -m venv <venv>
<venv>/bin/pip install Red-DiscordBot
```

Check that a cog imports, from the repo root:

```
<venv>/bin/python -c "import gather"
```

If you write pytest tests:
- Pass `-p no:redbot` and import the fixtures explicitly with `from redbot.pytest.core import *`. `config_fr` gives a real `Config` backed by temporary storage; patch `Config.get_conf` to return it.
- Call a command body directly with `Gather.gather.callback(cog, ctx, name=...)`. This skips argument conversion and permission checks, so test those separately.

Permissions, reactions and channel visibility can only be fully checked on a live Discord server.

## Repo conventions

- Each cog is a top-level package: `__init__.py` with an async `setup(bot)`, a module with the cog class, and its own `info.json`. The root `info.json` describes the repo.
- Update `end_user_data_statement` and `red_delete_data_for_user` together if a cog starts storing user IDs or other user data.
- Never change a cog's `Config` identifier: existing servers would lose their settings.

## How `gather` works

`!gather <name>` creates the private channel straight away, then posts a message where the command was run. The link between the two is the per-server `Config` entry `channels = {str(message_id): channel_id}`, which lets people join after a bot restart.

- Joining is handled by `on_raw_reaction_add`. It must stay the raw event, because the non-raw one only fires for messages in the bot's cache.
- Membership is not stored. A member is in the channel if they have a permission overwrite on it, and that check is also what prevents repeat welcomes.
- `on_guild_channel_delete` removes the mapping when a channel is deleted.
- A configured category that no longer exists falls back to the category where the command was run.

Deliberate choices, not bugs:
- Anyone can run `!gather`; only `!gatherset` is restricted.
- Duplicate channel names are allowed.
- Removing a reaction does not remove access.
- The announcement uses `AllowedMentions.none()` so a user-supplied name cannot ping anyone.
- `gatherset category` must not annotate its argument as `Optional[...]`: a mistyped category would then convert to `None` and silently reset the setting.
