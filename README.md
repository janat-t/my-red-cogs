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

`!gatherconfig category <category>` sets where new channels are created (admins, or anyone with Manage Channels). Without a category, it goes back to using the category where `!gather` is run.

`!gatherdone`, run inside a gather channel, offers buttons to delete it permanently or archive it. It works for the person who created the channel and anyone with Manage Channels. Archiving makes the channel read-only for its members and stops new people joining.

`!gatherconfig archive <category>` sets where archived channels go. Archiving is off until this is set.

`!gatherconfig cleanup` removes data left behind by channels deleted while the bot was offline (admins, or anyone with Manage Channels).

Removing a reaction does not remove access.

The bot needs these permissions: Manage Channels, Manage Roles, View Channels, Send Messages, Add Reactions, Read Message History. Archiving also needs Create Public Threads, Create Private Threads and Send Messages in Threads, because Discord only lets a bot deny permissions it has. It also needs the Message Content intent.
