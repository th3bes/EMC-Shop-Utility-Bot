This repository is for a Discord bot used for tracking various things with the Minecraft server Earth MC's API.

It currently has features for:
* Full transaction-tracking of **consenting** players' in-game shops per-Discord server
* "Vote Party" tracking and countdowns

---

If you do not wish to host this bot yourself, use this link to invite the ***Cape Flattery Times*** bot to your Discord server:
https://discord.com/oauth2/authorize?client_id=1504953897603694623

---

To set up the bot in a server:
* Run **/setvotechannel** in the *Text Channel* that you want to receive Vote Party notifications in.
* Run **/setlogchannel** in the *Text Channel* that you want to recieve Shop Transaction Logs in.
* Ensure the bot has the following permissions in the channels you have selected:
  * **View Channel**
  * **Send Messages**
  * **Embed Links**
  * **Mention @everyone, @here, and All Roles** (for Vote Party channel only, can be ignored if you don't want people to be pinged for Vote Parties)

Each player that wishes to have their shop transaction logs sent to the discord server they are in must:
* Run **/register** and supply their Minecraft username (case sensitive) and their EarthMC API key (can be found by running the command [ */api key create* ] or [ */api key copy* ] in-game)

Players may unregister from a server they previously registered in by:
* Run **/unregister**. Players must do this in *every* server they wish to unregister from which they were previously registered in.

---

NO AI WAS USED IN THE DEVELOPMENT OF THIS BOT. AI GENERATED "CONTRIBUTIONS" WILL BE REJECTED.