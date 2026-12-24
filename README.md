# my-red-cogs

Cogs for [Red-DiscordBot](https://github.com/Cog-Creators/Red-DiscordBot). The examples use `!` as the prefix.

## Install

```
!load downloader
!repo add my-cogs https://github.com/janat-t/my-red-cogs
!cog install my-cogs gather
!load gather
```

The bot owner turns on the slash commands with:

```
!slash enablecog gather
!slash sync
```

Update with `!cog update`. If an update adds or changes slash commands, run both `!slash` commands again.

## gather

`gather`, `gatherleave` and `gatherdone` work with `!` or `/`. With `/`, only you see the replies to `/gatherleave` and `/gatherdone`.

`!gather beach-party` creates a private channel and posts a message with a Join button. Whoever presses it is added to the channel, and pressing it again offers to leave. Anyone can use it.

`/gathersecret surprise-party` privately asks you to pick people, then creates a channel with only them in it. Nothing is posted anywhere else. The server owner and administrators can still see the channel.

`/gatheradd`, run inside a gather channel, adds more people, and `/gatherremove` removes them without announcing it. Someone who was removed can't join again until they are added back with `/gatheradd`. Both work for the person who created the channel and anyone with Manage Channels.

`!gatherconfig category <category>` sets where new channels are created (admins, or anyone with Manage Channels). Without a category, it goes back to using the category where `!gather` is run.

`!gatherdone`, run inside a gather channel, offers buttons to delete it permanently or archive it. It works for the person who created the channel and anyone with Manage Channels. Archiving makes the channel read-only for its members and stops new people joining.

`!gatherconfig archive <category>` sets where archived channels go. Archiving is off until this is set.

`!gatherleave`, run inside a gather channel, removes your own access. You can join again later.

`!gatherconfig board <channel>` also lists every new `!gather` channel in that channel, with its own Join button. A listing disappears when its channel is deleted or archived. Without a channel, new ones are no longer listed.

`!gatherconfig add <channels...>` lists one or more existing channels, which lets anyone who can see the list join them. `!gatherdone` refuses channels added this way. `!gatherconfig remove <channels...>` takes channels off the list and leaves their members alone.

`!gatherconfig refresh` updates the messages in the list after channels are renamed.

`!gatherconfig list` DMs you a menu of the active gather channels you can see, one per page: whether it is open, secret or an existing channel, who created it, how many people joined, when it was made and where it is listed. Archived channels are not included.

`!gatherconfig cleanup` removes data left behind by channels deleted while the bot was offline (admins, or anyone with Manage Channels).

The bot needs these permissions: Manage Channels, Manage Roles, View Channels, Send Messages, Read Message History. Archiving also needs Create Public Threads, Create Private Threads and Send Messages in Threads, because Discord only lets a bot deny permissions it has. It also needs the Message Content intent.
