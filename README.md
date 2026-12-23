# my-red-cogs

Cogs for [Red-DiscordBot](https://github.com/Cog-Creators/Red-DiscordBot). The examples use `!` as the prefix.

## Install

```
!load downloader
!repo add my-cogs https://github.com/janat-t/my-red-cogs
!cog install my-cogs gather
!load gather
```

Update with `!cog update`.

## gather

`!gather beach-party` creates a private channel and posts a message. Whoever reacts to that message, with any emoji, is added to the channel. Anyone can use it.

`!gatherset category <category>` sets where new channels are created (admins, or anyone with Manage Channels). Without a category, it goes back to using the category where `!gather` is run.

Removing a reaction does not remove access.

The bot needs these permissions: Manage Channels, Manage Roles, View Channels, Send Messages, Add Reactions, Read Message History. It also needs the Message Content intent.
