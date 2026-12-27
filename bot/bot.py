import asyncio
import base64
import json
import logging
import os
import re
import time
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks

from logic import MODES, TIERS, best_tier, is_tester_role, tier_label, tier_role

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("speartiers")

HERE = Path(__file__).parent
if (HERE / ".env").exists():
    for line in (HERE / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

TOKEN = os.environ.get("DISCORD_TOKEN")
GH_TOKEN = os.environ.get("GITHUB_TOKEN")
GH_REPO = os.environ.get("GITHUB_REPO")  # "username/repository"
DATA_DIR = Path(os.environ.get("DATA_DIR") or ("/data" if os.path.isdir("/data") and os.access("/data", os.W_OK) else HERE))
STATE_FILE = DATA_DIR / "state.json"

SERVER_TITLE = "[1.21+] Spear Tiers Community"
REGION_LABEL = "EU"
MAX_QUEUE = 20
RED, BLUE, GREEN = 0xED4245, 0x3B82F6, 0x57F287

MODE_CHOICES = [app_commands.Choice(name=v, value=k) for k, v in MODES.items()]
TIER_CHOICES = [app_commands.Choice(name=tier_label(t), value=t) for t in TIERS]
REGION_CHOICES = [app_commands.Choice(name=r, value=r) for r in ("EU", "NA", "AS")]


def load_state():
    state = {"channels": {}, "queue_channels": {}, "queue_messages": {}, "queues": {}, "testers": {},
             "last_session": {}, "links": {}, "players": {}, "tickets": {}, "restricted": {}}
    if STATE_FILE.exists():
        state.update(json.loads(STATE_FILE.read_text(encoding="utf-8")))
    return state


S = load_state()


def save():
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(S, indent=1), encoding="utf-8")
    tmp.replace(STATE_FILE)


def queue(mode):
    return S["queues"].setdefault(mode, [])


def testers(mode):
    return S["testers"].setdefault(mode, [])


# ---------------------------------------------------------------- website data
def public_data():
    players = [{"uuid": u, **p} for u, p in S["players"].items() if p.get("tiers")]
    players.sort(key=lambda p: p["name"].lower())
    return {"players": players}


class GitHub:
    def __init__(self):
        self.last = None

    def url(self):
        return f"https://api.github.com/repos/{GH_REPO}/contents/docs/data/tiers.json"

    def headers(self):
        return {"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"}

    async def read(self, session):
        async with session.get(self.url(), headers=self.headers()) as r:
            if r.status == 404:
                return None, None
            r.raise_for_status()
            j = await r.json()
            return json.loads(base64.b64decode(j["content"])), j["sha"]

    async def publish(self, session):
        data = public_data()
        if data == self.last or not (GH_TOKEN and GH_REPO):
            return
        remote, sha = await self.read(session)
        if remote != data:
            body = {"message": "Update tiers", "content": base64.b64encode(json.dumps(data, indent=1).encode()).decode()}
            if sha:
                body["sha"] = sha
            async with session.put(self.url(), headers=self.headers(), json=body) as r:
                r.raise_for_status()
        self.last = data


gh = GitHub()


# ---------------------------------------------------------------- bot
class Bot(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions(everyone=True, users=True, roles=False))
        self.tree = app_commands.CommandTree(self)
        self.lock = asyncio.Lock()
        self.session = None

    async def setup_hook(self):
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
        for mode in MODES:
            self.add_view(JoinView(mode))
        # restore tiers from the website file if the host lost our data
        if not S["players"] and GH_TOKEN and GH_REPO:
            try:
                remote, _ = await gh.read(self.session)
                for p in (remote or {}).get("players", []):
                    S["players"][p.pop("uuid")] = p
                save()
            except Exception:
                log.exception("Could not restore from GitHub")
        publisher.start()

    async def on_ready(self):
        for guild in self.guilds:
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            for uid in list(S["links"]):
                member = guild.get_member(int(uid))
                if member:
                    sync_member(member)
        save()
        log.info("Logged in as %s", self.user)

    async def on_member_update(self, before, after):
        if before.roles != after.roles:
            sync_member(after)
            save()


bot = Bot()


@tasks.loop(seconds=30)
async def publisher():
    try:
        await gh.publish(bot.session)
    except Exception:
        log.exception("Publishing to GitHub failed, retrying in 30 seconds")


def sync_member(member):
    """Discord tier roles are the source of truth for the website and mod."""
    link = S["links"].get(str(member.id))
    if not link:
        return
    existing = {r[0] for r in (tier_role(x.name) for x in member.guild.roles) if r}
    mine = {}
    for role in member.roles:
        found = tier_role(role.name)
        if found:
            mine.setdefault(found[0], []).append(found[1])
    player = S["players"].setdefault(link["uuid"], {"name": link["name"], "region": REGION_LABEL, "tiers": {}, "retired": []})
    player["name"] = link["name"]
    for mode in existing:
        if mode in mine:
            player["tiers"][mode] = best_tier(mine[mode])
        else:
            player["tiers"].pop(mode, None)


# ---------------------------------------------------------------- helpers
async def reply(i, text):
    if i.response.is_done():
        await i.followup.send(text, ephemeral=True)
    else:
        await i.response.send_message(text, ephemeral=True)


def is_staff(member):
    return member.guild_permissions.manage_guild or member.guild_permissions.moderate_members


def is_tester(member, mode):
    return any(is_tester_role(r.name, mode) for r in member.roles)


async def in_commands_channel(i):
    cid = S["channels"].get("commands")
    if cid and i.channel_id != cid:
        await reply(i, f"Please use this command in <#{cid}>.")
        return False
    return True


def queue_embed(mode):
    q = "\n".join(f"**{n}.** <@{u}>" for n, u in enumerate(queue(mode), 1)) or "*Empty*"
    t = "\n".join(f"**{n}.** <@{u}>" for n, u in enumerate(testers(mode), 1))
    e = discord.Embed(color=BLUE, title="📢 Tier Testing Queue",
                      description="⏱️ The queue updates instantly. Use `/leave` if you wish to be removed "
                                  f"from the waitlist or queue.\n\n**__Queue:__**\n{q}\n\n**Active Testers:**\n{t}")
    e.set_footer(text=f"{MODES[mode]} • {REGION_LABEL}")
    return e


def closed_embed(mode, guild):
    last = S["last_session"].get(mode)
    last = f"<t:{last}:f>" if last else "Never"
    e = discord.Embed(color=RED, title="No Testers Online",
                      description="No testers for your gamemode are available at this time.\n"
                                  "You will be pinged when a tester is available.\nCheck back later!\n\n"
                                  f"Last testing session: {last}")
    e.set_author(name=SERVER_TITLE, icon_url=guild.icon.url if guild.icon else None)
    e.set_footer(text=f"{MODES[mode]} • {REGION_LABEL}")
    return e


async def refresh_queue(guild, mode, ping=False):
    channel = guild.get_channel(S["queue_channels"].get(mode, 0))
    if not channel:
        return
    is_open = bool(testers(mode))
    kwargs = {"content": "@here" if is_open else None,
              "embed": queue_embed(mode) if is_open else closed_embed(mode, guild),
              "view": JoinView(mode) if is_open else None}
    old = S["queue_messages"].get(mode)
    if old:
        try:
            msg = channel.get_partial_message(old)
            if not ping:
                await msg.edit(**kwargs)
                return
            await msg.delete()
        except discord.NotFound:
            pass
    if kwargs["view"] is None:
        del kwargs["view"]
    sent = await channel.send(**kwargs)
    S["queue_messages"][mode] = sent.id
    save()


class JoinView(discord.ui.View):
    def __init__(self, mode):
        super().__init__(timeout=None)
        self.mode = mode
        button = discord.ui.Button(label="Join Queue", style=discord.ButtonStyle.primary, custom_id=f"join:{mode}")
        button.callback = self.join
        self.add_item(button)

    async def join(self, i):
        async with bot.lock:
            uid, q = i.user.id, queue(self.mode)
            if not testers(self.mode):
                error = "This queue is closed."
            elif str(uid) not in S["links"]:
                error = "Link your Minecraft account first with `/verify`."
            elif str(uid) in S["restricted"]:
                error = "You are restricted from testing."
            elif uid in q:
                error = "You are already in this queue."
            elif uid in testers(self.mode):
                error = "You are testing this gamemode yourself."
            elif any(t["player"] == uid for t in S["tickets"].values()):
                error = "You already have an open test ticket."
            elif len(q) >= MAX_QUEUE:
                error = "The queue is full."
            else:
                error = None
                q.append(uid)
                save()
        if error:
            return await reply(i, error)
        await reply(i, f"You joined the queue at position {len(q)}.")
        await refresh_queue(i.guild, self.mode)


async def get_ticket(i):
    ticket = S["tickets"].get(str(i.channel_id))
    if not ticket:
        await reply(i, "Use this command inside a test ticket.")
        return None
    if not (is_tester(i.user, ticket["mode"]) or is_staff(i.user)):
        await reply(i, "Only a tester of this gamemode can do that.")
        return None
    return ticket


async def close_ticket(channel, delay=5):
    S["tickets"].pop(str(channel.id), None)
    save()
    await asyncio.sleep(delay)
    try:
        await channel.delete()
    except discord.NotFound:
        pass


# ---------------------------------------------------------------- commands for everyone
@bot.tree.command(description="Link your Minecraft account")
@app_commands.guild_only()
async def verify(i: discord.Interaction, username: str):
    if not await in_commands_channel(i):
        return
    if not re.fullmatch(r"[A-Za-z0-9_]{3,16}", username):
        return await reply(i, "That is not a valid Minecraft username.")
    await i.response.defer(ephemeral=True)
    try:
        async with bot.session.get(f"https://api.mojang.com/users/profiles/minecraft/{username}") as r:
            if r.status in (204, 404):
                return await reply(i, "That Minecraft account does not exist.")
            r.raise_for_status()
            profile = await r.json()
    except Exception:
        log.exception("Mojang lookup failed")
        return await reply(i, "Minecraft could not be reached. Try again in a minute.")
    uid, uuid = str(i.user.id), profile["id"]
    if any(l["uuid"] == uuid and k != uid for k, l in S["links"].items()):
        return await reply(i, "That account is already linked to someone else. Ask a staff member.")
    old = S["links"].get(uid)
    if old and old["uuid"] != uuid:
        S["players"].pop(old["uuid"], None)
    S["links"][uid] = {"uuid": uuid, "name": profile["name"]}
    sync_member(i.user)
    save()
    await reply(i, f"✅ Verified as **{profile['name']}**.")


@bot.tree.command(description="Leave the testing queue")
@app_commands.guild_only()
async def leave(i: discord.Interaction):
    if not await in_commands_channel(i):
        return
    left = [m for m in MODES if i.user.id in queue(m)]
    for m in left:
        queue(m).remove(i.user.id)
    save()
    await reply(i, "You left the queue." if left else "You are not in a queue.")
    for m in left:
        await refresh_queue(i.guild, m)


# ---------------------------------------------------------------- tester commands
open_group = app_commands.Group(name="open", description="Open a queue", guild_only=True)
close_group = app_commands.Group(name="close", description="Close a queue or ticket", guild_only=True)


@open_group.command(name="queue", description="Start testing a gamemode")
@app_commands.choices(gamemode=MODE_CHOICES)
async def open_queue(i: discord.Interaction, gamemode: str):
    if not is_tester(i.user, gamemode):
        return await reply(i, f"You need the {MODES[gamemode]} Tester role.")
    if not i.guild.get_channel(S["queue_channels"].get(gamemode, 0)):
        return await reply(i, "No queue channel set yet. An admin must use `/setup queue`.")
    if i.user.id in testers(gamemode):
        return await reply(i, "You already opened this queue.")
    await i.response.defer(ephemeral=True)
    first = not testers(gamemode)
    testers(gamemode).append(i.user.id)
    if i.user.id in queue(gamemode):
        queue(gamemode).remove(i.user.id)
    S["last_session"][gamemode] = int(time.time())
    save()
    await refresh_queue(i.guild, gamemode, ping=first)
    await reply(i, f"You are now testing {MODES[gamemode]}.")


@close_group.command(name="queue", description="Stop testing a gamemode")
@app_commands.choices(gamemode=MODE_CHOICES)
async def close_queue(i: discord.Interaction, gamemode: str):
    if not (is_tester(i.user, gamemode) or is_staff(i.user)):
        return await reply(i, f"You need the {MODES[gamemode]} Tester role.")
    if i.user.id not in testers(gamemode):
        return await reply(i, "You are not an active tester in this queue.")
    await i.response.defer(ephemeral=True)
    testers(gamemode).remove(i.user.id)
    S["last_session"][gamemode] = int(time.time())
    if not testers(gamemode):
        queue(gamemode).clear()
    save()
    await refresh_queue(i.guild, gamemode)
    await reply(i, "You stopped testing.")


@close_group.command(name="ticket", description="Close this test ticket")
async def close_ticket_cmd(i: discord.Interaction):
    if await get_ticket(i):
        await reply(i, "Closing this ticket...")
        await close_ticket(i.channel)


bot.tree.add_command(open_group)
bot.tree.add_command(close_group)


@bot.tree.command(name="next", description="Test the next player in the queue")
@app_commands.guild_only()
@app_commands.choices(gamemode=MODE_CHOICES)
async def next_player(i: discord.Interaction, gamemode: str = None):
    mine = [m for m in MODES if i.user.id in testers(m)]
    if gamemode is None:
        waiting = [m for m in mine if queue(m)]
        gamemode = waiting[0] if waiting else (mine[0] if mine else None)
    if gamemode not in mine:
        return await reply(i, "Open the queue first with `/open queue`.")
    await i.response.defer(ephemeral=True)
    async with bot.lock:
        member = None
        while queue(gamemode) and not member:
            uid = queue(gamemode).pop(0)
            if str(uid) in S["links"] and str(uid) not in S["restricted"] \
                    and not any(t["player"] == uid for t in S["tickets"].values()):
                member = i.guild.get_member(uid)
        save()
    if not member:
        await refresh_queue(i.guild, gamemode)
        return await reply(i, "The queue is empty.")
    link = S["links"][str(member.id)]
    allow = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, attach_files=True)
    overwrites = {i.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                  member: allow, i.user: allow, i.guild.me: allow}
    category = i.guild.get_channel(S["channels"].get("tickets", 0))
    try:
        channel = await i.guild.create_text_channel(f"{link['name']}-test", category=category, overwrites=overwrites)
    except discord.HTTPException:
        queue(gamemode).insert(0, member.id)
        save()
        return await reply(i, "I could not create the ticket. Check my permissions.")
    S["tickets"][str(channel.id)] = {"player": member.id, "tester": i.user.id, "mode": gamemode, **link}
    save()
    await channel.send(f"Welcome {member.mention}! Your test is starting soon.\n"
                       f"Tester: {i.user.mention} • Gamemode: **{MODES[gamemode]}** • IGN: `{link['name']}`")
    await refresh_queue(i.guild, gamemode)
    await reply(i, f"Ticket created: {channel.mention}")


@bot.tree.command(description="Submit the result of this test")
@app_commands.guild_only()
@app_commands.choices(region=REGION_CHOICES, gamemode=MODE_CHOICES, rank_earned=TIER_CHOICES, previous_rank=TIER_CHOICES)
async def result(i: discord.Interaction, region: str, gamemode: str, rank_earned: str, previous_rank: str = None):
    ticket = await get_ticket(i)
    if not ticket:
        return
    if not (is_tester(i.user, gamemode) or is_staff(i.user)):
        return await reply(i, f"You need the {MODES[gamemode]} Tester role.")
    if ticket.get("done"):
        return await reply(i, "A result was already submitted.")
    results = i.guild.get_channel(S["channels"].get("results", 0))
    member = i.guild.get_member(ticket["player"])
    if not results or not member:
        return await reply(i, "The results channel is not set, or the player left the server.")
    new_role = next((r for r in i.guild.roles if tier_role(r.name) == (gamemode, rank_earned)), None)
    if not new_role:
        return await reply(i, f"I can't find the {rank_earned} {MODES[gamemode]} role. Run `/checkroles`.")
    await i.response.defer(ephemeral=True)
    old = [r for r in member.roles if (tier_role(r.name) or ("",))[0] == gamemode and r != new_role]
    try:
        if old:
            await member.remove_roles(*old, reason="New tier")
        await member.add_roles(new_role, reason=f"Tested by {i.user}")
    except discord.Forbidden:
        return await reply(i, "I can't change that role. Move my bot role above the tier roles.")
    ticket["done"] = True
    uuid, name = ticket["uuid"], ticket["name"]
    player = S["players"].setdefault(uuid, {"name": name, "region": region, "tiers": {}, "retired": []})
    player["region"] = region
    player["tiers"][gamemode] = rank_earned
    if gamemode in player["retired"]:
        player["retired"].remove(gamemode)
    save()
    e = discord.Embed(color=RED, title=f"{name}'s Test Results 🏆")
    e.set_thumbnail(url=f"https://mc-heads.net/body/{uuid}/right")
    for label, value in (("Tester", i.user.mention), ("Region", region), ("Username", name),
                         ("Previous Rank", tier_label(previous_rank) if previous_rank else "Unranked"),
                         ("Rank Earned", tier_label(rank_earned)), ("Gamemode", MODES[gamemode])):
        e.add_field(name=f"{label}:", value=value, inline=False)
    await results.send(content=member.mention, embed=e)
    await reply(i, "Result posted. Closing this ticket...")
    await close_ticket(i.channel)


@bot.tree.command(description="Skip a player who does not respond")
@app_commands.guild_only()
@app_commands.describe(username="Minecraft or Discord username of the player in this ticket")
async def skip(i: discord.Interaction, username: str):
    ticket = await get_ticket(i)
    if not ticket:
        return
    member = i.guild.get_member(ticket["player"])
    names = {ticket["name"].lower()}
    if member:
        names |= {member.name.lower(), member.display_name.lower(), str(member.id), member.mention}
    if username.strip().lstrip("@").lower() not in names:
        return await reply(i, f"That is not the player of this ticket ({ticket['name']}).")
    await reply(i, "Player skipped. Closing this ticket...")
    if member:
        await i.channel.set_permissions(member, overwrite=discord.PermissionOverwrite(view_channel=False))
    await close_ticket(i.channel)


@bot.tree.command(description="The player passed the evaluation and now tests for HT3")
@app_commands.guild_only()
async def passeval(i: discord.Interaction):
    ticket = await get_ticket(i)
    if not ticket:
        return
    await i.response.send_message(f"<@{ticket['player']}> passed the evaluation and is now testing for **High Tier 3**.")
    await i.channel.edit(name=f"eval-{ticket['name']}")


@bot.tree.command(description="Add someone to this ticket")
@app_commands.guild_only()
async def add(i: discord.Interaction, user: discord.Member):
    if not await get_ticket(i):
        return
    await i.channel.set_permissions(user, view_channel=True, send_messages=True, read_message_history=True)
    await i.response.send_message(f"{user.mention} was added to the ticket.")


# ---------------------------------------------------------------- staff commands
@bot.tree.command(description="Restrict a player from testing")
@app_commands.guild_only()
@app_commands.default_permissions(moderate_members=True)
async def restrict(i: discord.Interaction, user: discord.Member, reason: str, evidence: discord.Attachment = None):
    if not is_staff(i.user):
        return await reply(i, "Only staff can do that.")
    channel = i.guild.get_channel(S["channels"].get("punishments", 0))
    if not channel:
        return await reply(i, "No punishments channel set. Use `/setup channel`.")
    await i.response.defer(ephemeral=True)
    S["restricted"][str(user.id)] = reason
    changed = [m for m in MODES if user.id in queue(m)]
    for m in changed:
        queue(m).remove(user.id)
    save()
    link = S["links"].get(str(user.id))
    text = f"{user.mention} > {reason}"
    if link:
        u = link["uuid"]
        text += f"\n\n{link['name']} - `{u[:8]}-{u[8:12]}-{u[12:16]}-{u[16:20]}-{u[20:]}`"
    kwargs = {"allowed_mentions": discord.AllowedMentions(everyone=False, users=[user], roles=False)}
    if evidence:
        kwargs["file"] = await evidence.to_file()
    try:
        await channel.send(text, **kwargs)
    except discord.HTTPException:
        kwargs.pop("file", None)
        await channel.send(f"{text}\n{evidence.url if evidence else ''}", **kwargs)
    for m in changed:
        await refresh_queue(i.guild, m)
    await reply(i, "Player restricted.")


@bot.tree.command(description="Remove a testing restriction")
@app_commands.guild_only()
@app_commands.default_permissions(moderate_members=True)
async def unrestrict(i: discord.Interaction, user: discord.Member):
    if not is_staff(i.user):
        return await reply(i, "Only staff can do that.")
    found = S["restricted"].pop(str(user.id), None)
    save()
    await reply(i, "Restriction removed." if found is not None else "That player is not restricted.")


@bot.tree.command(description="Remove someone's linked Minecraft account")
@app_commands.guild_only()
@app_commands.default_permissions(moderate_members=True)
async def unverify(i: discord.Interaction, user: discord.Member):
    if not is_staff(i.user):
        return await reply(i, "Only staff can do that.")
    link = S["links"].pop(str(user.id), None)
    if link:
        S["players"].pop(link["uuid"], None)
    save()
    await reply(i, "Account unlinked." if link else "That user is not verified.")


@bot.tree.command(description="Mark a tier as retired (run again to undo)")
@app_commands.guild_only()
@app_commands.default_permissions(moderate_members=True)
@app_commands.choices(gamemode=MODE_CHOICES)
async def retire(i: discord.Interaction, user: discord.Member, gamemode: str):
    if not is_staff(i.user):
        return await reply(i, "Only staff can do that.")
    link = S["links"].get(str(user.id))
    player = S["players"].get(link["uuid"]) if link else None
    if not player or gamemode not in player["tiers"]:
        return await reply(i, "That player has no tier in this gamemode.")
    player["retired"].remove(gamemode) if gamemode in player["retired"] else player["retired"].append(gamemode)
    save()
    await reply(i, "Retired status updated.")


setup = app_commands.Group(name="setup", description="Bot setup", guild_only=True,
                           default_permissions=discord.Permissions(manage_guild=True))


@setup.command(name="channel", description="Set the commands, results, punishments channel or ticket category")
@app_commands.choices(kind=[app_commands.Choice(name=n, value=n) for n in ("commands", "results", "punishments", "tickets")])
async def setup_channel(i: discord.Interaction, kind: str, channel: discord.abc.GuildChannel):
    if not i.user.guild_permissions.manage_guild:
        return await reply(i, "Only admins can do that.")
    wanted = discord.CategoryChannel if kind == "tickets" else discord.TextChannel
    if not isinstance(channel, wanted):
        return await reply(i, "Pick a category for tickets, and a text channel for the others.")
    S["channels"][kind] = channel.id
    save()
    await reply(i, f"{kind} set to {channel.mention}.")


@setup.command(name="queue", description="Set the queue channel of a gamemode")
@app_commands.choices(gamemode=MODE_CHOICES)
async def setup_queue(i: discord.Interaction, gamemode: str, channel: discord.TextChannel):
    if not i.user.guild_permissions.manage_guild:
        return await reply(i, "Only admins can do that.")
    await i.response.defer(ephemeral=True)
    S["queue_channels"][gamemode] = channel.id
    S["queue_messages"].pop(gamemode, None)
    save()
    await refresh_queue(i.guild, gamemode)
    await reply(i, f"{MODES[gamemode]} queue set to {channel.mention}.")


bot.tree.add_command(setup)


@bot.tree.command(description="Check which tier and tester roles the bot can find")
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def checkroles(i: discord.Interaction):
    lines = []
    for mode, label in MODES.items():
        found = {tier_role(r.name)[1] for r in i.guild.roles if (tier_role(r.name) or ("",))[0] == mode}
        missing = [t for t in TIERS if t not in found]
        tester = any(is_tester_role(r.name, mode) for r in i.guild.roles)
        lines.append(f"**{label}**: tester role {'✅' if tester else '❌'} • "
                     f"{'all 10 tier roles ✅' if not missing else 'missing: ' + ', '.join(missing)}")
    await reply(i, "\n".join(lines))


@bot.tree.error
async def on_error(i: discord.Interaction, error):
    log.error("Command failed", exc_info=error)
    await reply(i, "Something went wrong. Check my permissions and the console.")


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("DISCORD_TOKEN is missing")
    bot.run(TOKEN)
