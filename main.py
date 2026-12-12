import discord
from discord import app_commands
from discord.ext import commands
import json
import sqlite3
import csv
from contextlib import closing
import httpx
import requests
import uuid
import itertools
from httpx_sse import aconnect_sse, SSEError
import asyncio
from time import mktime
import datetime
from datetime import datetime as dt, timezone, timedelta, time
import os
import math
import random
from collections.abc import Sequence
from dotenv import load_dotenv
from string import capwords
import configparser
from typing import Any

load_dotenv('tokens.env')

API_SERVER_URL  = "https://api.earthmc.net/v4/"
API_PLAYER_URL  = "https://api.earthmc.net/v4/players"
API_SHOP_URL    = "https://api.earthmc.net/v4/shop"
SHOP_EVENTS_URL = "https://api.earthmc.net/v4/events?listen=ShopOutOfStock,ShopOutOfSpace,ShopOutOfGold,ShopSoldItem,ShopBoughtItem"

GLOBAL_EMC_API_KEY = os.getenv('EMC_API_KEY')

SSE_USERS_TO_CONNECT = []
SSE_DISCONNECTED_USERS = []

EMOTE_GOLD = os.getenv('EMOTE_GOLD')
EMOTE_MINECRAFT = os.getenv('EMOTE_MINECRAFT')
EMOTE_DISCORD = os.getenv('EMOTE_DISCORD')
EMOTE_EARTHMC = os.getenv('EMOTE_EARTHMC')

MAX_PAGE_LINES = 20

PERMISSIONS_REMINDER_STR = 'Please ensure the bot has the following permissions in the Vote Party channel:\n* View Channel\n* Send Messages\n* Embed Links\n* View Message History\n* Mention @ everyone, @ here, and All Roles'

intents = discord.Intents.all()
bot = commands.Bot(command_prefix='!', intents=intents)

#    /[=================]\
#    {[=== UTILITIES ===]}
#    \[=================]/


#    {[=== EarthMC ===]}

async def get_player_info(NAME):
    async with httpx.AsyncClient() as client:
        response = await client.post(API_PLAYER_URL, json={"query": [NAME]}, timeout=None, headers={"Authorization": f'Bearer {GLOBAL_EMC_API_KEY}'})
        return response.json()[0]


#    {[=== SQLITE3 DATABASE HELPERS ===]}

# gets the database entry of a user given any one of discord_id, minecraft_username, or minecraft_id
def get_user_database_entry(guild_id: int, discord_id: int = 0, minecraft_username: str = '', minecraft_id: str = '', database_id: int = 0):
    """Get the users database entry of a user given any **ONE** of the following values:
        
    ### Args:
        **guild_id** *(int)*
        **discord_id** *(int, optional)*.
        **minecraft_username** *(str, optional)*.
        **minecraft_id** *(str, optional)*.
        **database_id** *(str, optional)*.
    """
    try:
        with closing(sqlite3.connect(f'databases/{guild_id}.db')) as conn:
            with conn:
                cursor = conn.cursor()
                
                chosenIdentifier: str
                chosenValue: str | int
                
                if discord_id != 0:
                    chosenIdentifier = 'discord_id'
                    chosenValue = discord_id
                elif minecraft_username != '':
                    chosenIdentifier = 'minecraft_username'
                    chosenValue = minecraft_username
                elif minecraft_id != '':
                    chosenIdentifier = 'minecraft_id'
                    chosenValue = minecraft_id
                elif database_id != 0:
                    chosenIdentifier = 'id'
                    chosenValue = database_id
                else:
                    return None
                
                cursor.execute(f'SELECT * FROM users WHERE {chosenIdentifier} = ?', (chosenValue,)) # type: ignore
                row = cursor.fetchone()
                
                if row:
                    return row

    except Exception as e:
        log(f'ERROR GETTING USER ENTRY FROM DATABASE: {e}')
    
    return None

# gets the database id of a user given any one of discord_id, minecraft_username, or minecraft_id
def get_user_database_id(guild_id: int, discord_id: int = 0, minecraft_username: str = '', minecraft_id: str = '', database_id: int = 0):
    """Get the users database id of a user given any **ONE** of the following values:
    
    ### Args:
        **guild_id** *(int)*.
        **discord_id** *(int, optional)*.
        **minecraft_username** *(str, optional)*.
        **minecraft_id** *(str, optional)*.
        **database_id** *(str, optional)*.
    """
    id = get_user_database_entry(guild_id, discord_id, minecraft_username, minecraft_id, database_id)
    if id:
        return id[0]
    return None

# gets the database entry of a shop given an earthmc_id
def get_shop_database_entry(guild_id: int, earthmc_id: int):
    try:
        with closing(sqlite3.connect(f'databases/{guild_id}.db')) as conn:
            with conn:
                cursor = conn.cursor()
                
                cursor.execute(f'SELECT * FROM shops WHERE earthmc_id = ?', (earthmc_id,))
                row = cursor.fetchone()
                
                if row:
                    return row
    except Exception as e:
        log(f'ERROR GETTING SHOP ENTRY FROM DATABASE: {e}')
    return None

# gets the database id of a shop given an earthmc_id
def get_shop_database_id(guild_id: int, earthmc_id: int):
    entry = get_shop_database_entry(guild_id, earthmc_id)
    if entry:
        return entry[0]
    return None


#    {[=== DISCORD COMMAND HELPERS ===]}

#    [ == EMBEDS == ]
class InteractiveView(discord.ui.View):
    def __init__(self, timeout: float = 180.0):
        super().__init__(timeout=timeout)
        self.message: discord.InteractionMessage | None = None
        #_ignore = schedule_delayed_task(175.0, self.custom_on_timeout, True)
    
    async def custom_on_timeout(self):
        await asyncio.sleep((self.timeout or 180) - 10)
        if self.message:
            for child in self.children:
                child.style = discord.ButtonStyle.secondary # type: ignore
                child.disabled = True # type: ignore
            await self.message.edit(view=self)
    
    async def on_timeout(self):
        pass

def create_embed(*content_lines, title: str = '', color: discord.Color = discord.Color.blue(), inline: bool = False):
    if isinstance(content_lines[0], list):
        content_lines = content_lines[0]
    else:
        content_lines = list(content_lines)
    
    embed = discord.Embed(title=title, color=color)
    
    for line in content_lines:
        embed.add_field(name=line[0], value=line[1], inline=inline)
    
    return embed

def create_paged_embed(PAGES, PAGE_NUM: int = 0, TITLE:str = '', COLOR = 0x0080ff, INLINE: bool = False):
    PAGES_LIST = list(PAGES)
    
    PAGE_NUM %= len(PAGES_LIST)
    
    PAGE_TITLE = PAGES_LIST[PAGE_NUM]
    EMBED_TITLE = TITLE if TITLE != '' else PAGE_TITLE
    embed = discord.Embed(title=EMBED_TITLE, color=COLOR)
    
    for content in PAGES[PAGE_TITLE]:
        embed.add_field(name='', value=content, inline=INLINE)
    
    embed.set_footer(text=f'Page {PAGE_NUM+1} of {len(PAGES_LIST)}')
    
    return embed

async def create_and_send_paged_embed(interaction: discord.Interaction, lines, MAX_LINES: int, TITLE: str = '', HEADER: str = '', MONOSPACED: bool = True):
    TIMEOUT = 1200
    current_page = 0
    
    if MONOSPACED and HEADER == '': HEADER = '```'
    
    # format raw lines into usable pages
    pages = {}
    subindex = 0
    last_page_index = 0
    # set up page headers
    for num in range(-(len(lines) // -MAX_LINES)):
        pages[f'Page {num+1}'] = [HEADER]
    
    # populate pages from lines
    for index, line in enumerate(lines):
        page_index = index // MAX_LINES
        if last_page_index != page_index: subindex = 0
        
        page = f'Page {page_index + 1}'
        
        if len(pages[page][subindex]) + len(line) > 1020:
            if MONOSPACED: pages[page][subindex] += '```'
            subindex += 1
            if MONOSPACED: pages[page].append('```')
        
        pages[page][subindex] += line
        
        if index % MAX_LINES == MAX_LINES-1 or index == len(lines)-1: #or index == amount-1:
            pages[page][subindex] += '```'
        else:
            pages[page][subindex] += '\n'
        
        last_page_index = page_index
    
    # only add nav buttons if there's more than 1 page
    button_view = InteractiveView(timeout=TIMEOUT-10)
    if len(pages) > 1:
        async def first_page_callback(interaction: discord.Interaction):
            nonlocal pages, current_page, TITLE
            current_page = 0
            await interaction.response.edit_message(embed=create_paged_embed(pages, PAGE_NUM=current_page, TITLE=TITLE))
        async def prev_page_callback(interaction: discord.Interaction):
            nonlocal pages, current_page, TITLE
            current_page -= 1
            await interaction.response.edit_message(embed=create_paged_embed(pages, PAGE_NUM=current_page, TITLE=TITLE))
        async def next_page_callback(interaction: discord.Interaction):
            nonlocal pages, current_page, TITLE
            current_page += 1
            await interaction.response.edit_message(embed=create_paged_embed(pages, PAGE_NUM=current_page, TITLE=TITLE))
        async def last_page_callback(interaction: discord.Interaction):
            nonlocal pages, current_page, TITLE
            current_page = len(list(pages)) - 1
            await interaction.response.edit_message(embed=create_paged_embed(pages, PAGE_NUM=current_page, TITLE=TITLE))
        
        first_button = discord.ui.Button(emoji='⏪', style=discord.ButtonStyle.blurple)
        first_button.callback = first_page_callback
        prev_button = discord.ui.Button(emoji='⬅️', style=discord.ButtonStyle.blurple)
        prev_button.callback = prev_page_callback
        next_button = discord.ui.Button(emoji='➡️', style=discord.ButtonStyle.blurple)
        next_button.callback = next_page_callback
        last_button = discord.ui.Button(emoji='⏩', style=discord.ButtonStyle.blurple)
        last_button.callback = last_page_callback
        
        button_view.add_item(first_button)
        button_view.add_item(prev_button)
        button_view.add_item(next_button)
        button_view.add_item(last_button)
        
        #asyncio.create_task(button_view.custom_on_timeout())
    
    message = await interaction.response.send_message(embed=create_paged_embed(pages, PAGE_NUM=current_page, TITLE=TITLE), view=button_view)
    button_view.message = await interaction.original_response()
    
    return message

#    [ == GUILDS == ]

def get_guilds_user_registered_in(discord_id: int = 0, minecraft_username: str = '',  minecraft_id: str = ''):
    guild_databases = os.listdir('databases')
    
    guilds_registered_in: list = []
    
    chosenIdentifier: str
    chosenValue: str | int
    if discord_id != 0:
        chosenIdentifier = 'discord_id'
        chosenValue = discord_id
    elif minecraft_username != '':
        chosenIdentifier = 'minecraft_username'
        chosenValue = minecraft_username
    elif minecraft_id != '':
        chosenIdentifier = 'minecraft_id'
        chosenValue = minecraft_id
    else:
        return []
    
    for guild in guild_databases:
        if guild == 'message_deletion_queue.db': continue
        
        with closing(sqlite3.connect(f'databases/{guild}')) as conn:
            with conn:
                cursor = conn.cursor()
                
                cursor.execute(f'SELECT * FROM users WHERE {chosenIdentifier} = ?', (chosenValue,)) # type: ignore
                row = cursor.fetchone()
                
                if row:
                    guilds_registered_in.append(int(guild[:-3]))
    
    return guilds_registered_in

async def get_text_channel(ch_id: int):
    """Attempts to get channel from cache, or fetches channel if its not cached.

    Args:
        ch_id (int): ID of TextChannel

    Returns:
        discord.TextChannel: Requested Channel
        False: If channel exists but it not a TextChannel
        None: If no channel exists with given ID
    """
    channel = bot.get_channel(ch_id)
    if not channel:
        # fetch channel if not cached
        try:
            channel = await bot.fetch_channel(ch_id)
        except Exception as e:
            log(f'ERROR FETCHING CHANNEL {ch_id}: {e}')
            return None
    
    if not isinstance(channel, discord.TextChannel):
        return False
    
    return channel

async def send_message_to_all_servers(message: str, channel_name: str, delete_after: int | float | None = None, embed: discord.Embed | None = None, ping: bool = False):
    """Sends a message to all valid servers in their given channels:
            
        ### Args:
            **channel_name** *(str)* "shop" or "vote"
        """
    
    ORIGINAL_MESSAGE = message
    
    match channel_name:
        case 'shop':
            channel_name = 'shop_log_channel_id'
        case 'vote':
            channel_name = 'vote_party_channel_id'
        case _:
            log(f'Invalid channel to broadcast to.')
            return False
    
    guilds = os.listdir('configs')
    
    # establish sqlite connection so a list of messages that need to be deleted can persist on restart
    # this probably isn't the best way but I cannot be bothered lmaooooooo
    with closing(sqlite3.connect(f'databases/message_deletion_queue.db')) as conn:
        with conn:
            cursor = conn.cursor()
            
            for guild in guilds:
                message = ORIGINAL_MESSAGE
                guild_id = guild[:-4]
                channel_id = int(read_config(int(guild_id))[channel_name])
                
                if channel_id == -1:
                    continue
                
                channel = await get_text_channel(channel_id)
                # ensure channel exists, abandon otherwise
                if not channel:
                    continue
                
                if ping and 'vote' in channel_name:
                    message += f'\n<@{read_config(int(guild_id))['vote_party_role_ping']}>'
                
                try:
                    if delete_after != None:
                        result_message: discord.Message
                        if embed:
                            result_message = await channel.send(content=message, delete_after=delete_after, embed=embed)
                        else:
                            result_message = await channel.send(content=message, delete_after=delete_after)
                        
                        # process result message into deletion queue
                        future_timestamp = math.floor(dt.now(datetime.timezone.utc).timestamp()) + delete_after
                        cursor.execute("""
                            INSERT INTO messages(channel_id, message_id, deletion_time)
                            VALUES(?,?,?)
                        """, ( channel_id, result_message.id, future_timestamp ))
                    else:
                        if embed:
                            await channel.send(content=message, embed=embed)
                        else:
                            await channel.send(content=message)
                except discord.Forbidden:
                    await channel.send('Failed to send an important message. Please ensure the bot has permissions to View Channel, Send Messages, and Embed Links.')
                    continue
                except Exception as e:
                    log(f'ERROR SENDING MESSAGE TO ALL SERVERS: {e}')
                    continue
            conn.commit()
    
    await delete_timed_messages()
    
    return True

async def delete_timed_messages():
    #log('Checking for old messages to delete...')
    with closing(sqlite3.connect(f'databases/message_deletion_queue.db')) as conn:
        with conn:
            cursor = conn.cursor()
            
            current_utc_unix_timestamp = math.floor(dt.now(datetime.timezone.utc).timestamp())
            
            cursor.execute("""
                SELECT * FROM messages WHERE deletion_time <= ?
            """, (current_utc_unix_timestamp,))
            
            deletion_count = 0
            rows = cursor.fetchall()
            for row in rows:
                channel = await get_text_channel(row[0])
                # ensure channel exists, abandon otherwise
                if not channel:
                    continue
                
                try:
                    message = await channel.fetch_message(row[1])
                    await message.delete()
                    deletion_count += 1
                    
                    cursor.execute("""
                        DELETE FROM messages WHERE message_id = ?
                    """, (row[1],))
                except discord.NotFound:
                    cursor.execute("""
                        DELETE FROM messages WHERE message_id = ?
                    """, (row[1],))
                except Exception as e:
                    log(f'ERROR DELETING TIMED MESSAGE: {row[0]} {e}')
            
            if deletion_count > 0:
                log(f'Deleted {deletion_count} old timed message(s)')
            
            cursor.execute("""
                DELETE FROM messages WHERE deletion_time <= ?
            """, (current_utc_unix_timestamp,))
            
            conn.commit()

#    {[=== CONFIG HELPERS ===]}

def create_config(guild_id: int):
    config = configparser.ConfigParser()
    config['Shop'] = {
        'shop_log_channel_id': '-1'
    }
    config['Vote'] = {
        'vote_party_channel_id': '-1',
        'vote_party_role_ping': 'here'
    }
    with open(f'configs/{guild_id}.ini', 'w') as configfile:
        config.write(configfile)

def read_config(guild_id: int):
    config = configparser.ConfigParser()
    config.read(f'configs/{guild_id}.ini')
    return {
        'shop_log_channel_id': config.getint('Shop', 'shop_log_channel_id'),
        'vote_party_channel_id': config.getint('Vote', 'vote_party_channel_id'),
        'vote_party_role_ping': config.get('Vote', 'vote_party_role_ping')
    }

def edit_config(guild_id: int, *args: tuple[str, str, Any]):
    config = configparser.ConfigParser()
    config.read(f'configs/{guild_id}.ini')
    for item in args:
        if not config.has_section(item[0]):
            config.add_section(item[0])
        config[item[0]][item[1]] = str(item[2])
    
    with open(f'configs/{guild_id}.ini', 'w') as configfile:
            config.write(configfile)

async def get_shop_log_channel(guild_id: int):
    ch_id = read_config(guild_id)['shop_log_channel_id']
    log_channel = bot.get_channel(ch_id)
    if log_channel is None:
        log_channel = await bot.fetch_channel(ch_id)
    assert isinstance(log_channel, discord.TextChannel)
    
    return log_channel


#    {[=== AUTOCOMPLETE FUNCTIONS ===]}

# autocomplete function for out_of_stock_shops
async def _shop_username_autocomplete(interaction: discord.Interaction, text: str):
    autos = [app_commands.Choice(name='ALL', value='all')]
    users = []
    try:
        with closing(sqlite3.connect(f'databases/{interaction.guild_id}.db')) as conn:
            with conn:
                cursor = conn.cursor()
                
                cursor.execute("SELECT minecraft_username FROM users")
                users = cursor.fetchall()
    except Exception as e:
        log(f'ERROR IN OUT-OF-STOCK AUTOCOMPLETE: {e}')
    
    for user in users:
        if text.lower() in user[0].lower():
            autos.append(app_commands.Choice(name=user[0], value=user[0]))
    return autos[:25]

# autocomplete function for list_top_customers
async def _top_customers_autocomplete(interaction: discord.Interaction, text: str):
    return [
        app_commands.Choice(name='Transactions', value='unique'),
        app_commands.Choice(name='Gold Spent', value='spent')
    ]

async def _change_vote_party_role_ping_autocomplete(interaction: discord.Interaction, text: str):
    autos = [app_commands.Choice(name='everyone', value='everyone'), app_commands.Choice(name='here', value='here')]
    roles: Sequence[discord.Role] = []
    try:
        if interaction.guild == None:
            return []
        
        roles = interaction.guild.roles
    except Exception as e:
        log(f'ERROR IN VP-ROLE-PING AUTOCOMPLETE: {e}')
    
    for role in roles:
        if text.lower() in role.name.lower() and not '@' in role.name:
            autos.append(app_commands.Choice(name=role.name, value=str(role.id)))
    return autos[:25]

async def _help_autocomplete(interaction: discord.Interaction, text: str):
    return [
        app_commands.Choice(name='register', value='register'),
        app_commands.Choice(name='unregister', value='unregister'),
        app_commands.Choice(name='refreshshops', value='refreshshops'),
        app_commands.Choice(name='shopalias', value='shopalias'),
        app_commands.Choice(name='outofstock', value='outofstock'),
        app_commands.Choice(name='listshops', value='listshops'),
        app_commands.Choice(name='topcustomers', value='topcustomers'),
        app_commands.Choice(name='setlogchannel', value='setlogchannel'),
        app_commands.Choice(name='setvotechannel', value='setvotechannel'),
        app_commands.Choice(name='setvoteping', value='setvoteping'),
        app_commands.Choice(name='settings', value='settings')
    ]

async def _export_table_autocomplete(interaction: discord.Interaction, text: str):
    return [
        app_commands.Choice(name='Transactions', value='transactions'),
        app_commands.Choice(name='Shops', value='shops')
    ]

#    {[=== MISC. ===]}

async def schedule_delayed_task(delay: float, func, asynchronous: bool = False, *args):
    await asyncio.sleep(delay)
    if asynchronous:
        await func(*args)
    else:
        func(*args)

def get_unix_next_occurrence_of_time(hour: int = 0, minute: int = 0, second: int = 0):
    target_time = time(hour, minute, second, 0, datetime.timezone.utc)
    now = dt.now(datetime.timezone.utc)
    
    next_time = dt.combine(now.date(), target_time)
    
    if next_time <= now:
        next_time += timedelta(days=1)
    
    return int(next_time.timestamp())

def get_random_footer_line():
    with open('vp_footer_lines.txt', 'r', encoding='utf-8') as file:
        lines = [line.rstrip() for line in file]
        
        picked = random.randrange(0, len(lines), 1)
        
        # special Tuxeadage moment (special case for a special boy)
        if picked == len(lines):
            return f'Tuxeadage{random.randrange(1, 9999, 1)}'
        
        return lines[picked]

def create_progress_bar_str(num: int, max_num: int):
    real = (num / max_num) * 100
    cur = math.floor(real)
    
    mod = 5
    
    fulls = math.floor((cur / 10) * (10/mod))
    darks = 0
    meds = 0
    if cur % mod > 0 and cur % mod < 5:
        meds = 1
    elif cur % mod >= 5:
        darks = 1
    nones = math.floor(10 * (10/mod)) - fulls - darks - meds
    
    return f'**[`{'█' * fulls * 1}{'▓' * darks * 1}{'▒' * meds * 1}{'░' * nones * 1}`] : `{real:.2f}%`**'

def log(*content):
    now = dt.now()
    time = f'[{str(now.hour).rjust(2, '0')}:{str(now.minute).rjust(2, '0')}:{str(now.second).rjust(2, '0')}]'
    print(f'{time} {' '.join(map(str, content))}')

#    /[================]\
#    {[=== COMMANDS ===]}
#    \[================]/

#    {[=== SERVER SETUP ===]}

# change shop logging channel
@bot.tree.command(name='setlogchannel', description='ADMIN ONLY. Sets the shop logging channel to the current channel')
@commands.has_guild_permissions(administrator=True)
async def change_log_channel(interaction: discord.Interaction):
    if interaction.guild is None or interaction.guild_id is None or interaction.channel_id is None:
        await interaction.response.send_message(f'Command was not used inside of a server\'s text channel. Enter a text channel in a server and try again.', ephemeral=True)
        return
    
    try:
        edit_config(interaction.guild_id, ('Shop', 'shop_log_channel_id', interaction.channel_id))
        
        await interaction.response.send_message(f'Successfully updated the logging channel to <#{interaction.channel_id}>')
    except Exception as e:
        log(f'ERROR CHANGING LOG CHANNEL: {e}')
        await interaction.response.send_message(f'Unknown error occurred while changing shop log channel.', ephemeral=True)

# change vote logging channel
@bot.tree.command(name='setvotechannel', description='ADMIN ONLY. Sets the vote party logging channel to the current channel')
@commands.has_guild_permissions(administrator=True)
async def change_vote_party_channel(interaction: discord.Interaction):
    if interaction.guild is None or interaction.guild_id is None or interaction.channel_id is None:
        await interaction.response.send_message(f'Command was not used inside of a server\'s text channel. Enter a text channel in a server and try again.', ephemeral=True)
        return
    
    try:
        edit_config(interaction.guild_id, ('Vote', 'vote_party_channel_id', interaction.channel_id))
        
        await interaction.response.send_message(f'Successfully updated the logging channel to <#{interaction.channel_id}>.\n{PERMISSIONS_REMINDER_STR}')
    except Exception as e:
        log(f'ERROR CHANGING LOG CHANNEL: {e}')
        await interaction.response.send_message(f'Unknown error occurred while changing vote log channel.', ephemeral=True)

@bot.tree.command(name='setvoteping', description='ADMIN ONLY. Set how server members are pinged when a Vote Party is near.')
@commands.has_guild_permissions(administrator=True)
@app_commands.describe(role_str = 'Enter [here] or [everyone] for @here/@everyone, or the [ID] of a custom role.')
@app_commands.autocomplete(role_str = _change_vote_party_role_ping_autocomplete)
async def change_vote_party_role_ping(interaction: discord.Interaction, role_str: str):
    role_str = role_str.lower()
    
    if interaction.guild is None or interaction.guild_id is None or interaction.channel_id is None:
        await interaction.response.send_message(f'Command was not used inside of a server\'s text channel. Enter a text channel in a server and try again.', ephemeral=True)
        return
    
    try:
        role_name = ''
        if role_str == 'here' or role_str == 'everyone':
            edit_config(interaction.guild_id, ('Vote', 'vote_party_role_ping', role_str))
            role_name = role_str
        elif interaction.guild.get_role(int(role_str)):
            edit_config(interaction.guild_id, ('Vote', 'vote_party_role_ping', f'&{role_str}'))
            role_name = interaction.guild.get_role(int(role_str))
        else:
            raise ValueError
        
        await interaction.response.send_message(f'Successfully updated the Vote Party ping role to {role_name}.\n{PERMISSIONS_REMINDER_STR}')
    except ValueError or discord.NotFound as e:
        await interaction.response.send_message(f'Supplied role ID was invalid OR \"here\"/\"everyone\" was misspelled. Check and try again.', ephemeral=True)
    except Exception as e:
        log(f'ERROR CHANGING VP ROLE PING: {e}')
        await interaction.response.send_message(f'Unknown error occurred while changing vote role ping.', ephemeral=True)

@bot.tree.command(name='help', description='Get info about the bot and its commands.')
@app_commands.describe(command = 'Optional. Get information about a specific command.')
@app_commands.autocomplete(command = _help_autocomplete)
async def help(interaction: discord.Interaction, command: str = 'none'):
    help_messages = {
        'None': [
            [
                '**― GENERAL ―**',
                'If you want a detailed description of a given command, run `/help command:[command name]`'
            ],
            [
                '**― SHOP LOGS ―**',
                'To receive shop transaction logs, ensure a server admin has run the `/setlogchannel` command in the channel that you wish to receive logs in.' + '\n' +
                'Additionally, all users who wish to track their shop transactions must run the /register command and provide their Minecraft username and EarthMC API key.'
            ],
            [
                '**― VOTE PARTY ―**',
                'To receive Vote Party notifications, ensure a server admin has run the `/setvotechannel` command in the channel that you with to receive notifications in.' + '\n' +
                'Optionally, an admin can also run `/setvoteping` to set a custom role to be pinged when a Vote Party is near, instead of the default `@here`.'
            ]
        ],
        'register': [
            [
                '**― COMMAND: `register` ―**',
                'Use to link your Discord account to shop tracking services in *this* Discord server. If you wish to be tracked on a different Discord server, you must `/register` there as well.'
            ],
            [
                '**― ARGUMENTS ―**',
                '***name***\nYour Minecraft username.' + '\n' +
                '***emc_key***\nYour EarthMC API Key. In EarthMC, run `/api key create` or `/api key copy` to get your key.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/register name:Steve emc_key:[key goes here]`'
            ]
        ],
        'unregister': [
            [
                '**― COMMAND: `unregister` ―**',
                'Use to unlink your Discord account from shop tracking services in *this* Discord server. If you with to stop being tracked on other previously registered Discord servers, you must `/unregister` there as well.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/unregister`'
            ]
        ],
        'refreshshops': [
            [
                '**― COMMAND: `refreshshops` ―**',
                'Use to refresh the Bot\'s information on your shops. Only useable once every 30 minutes.' + '\n' +
                'It is recommended to only run this command after completing restocking shops.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/refreshshops`'
            ]
        ],
        'shopalias': [
            [
                '**― COMMAND: `shopalias` ―**',
                'Use to set a custom name for a shop\'s item when it is displayed in other commands.' + '\n' +
                'For example, you may want to set your Enchanted Book shops to be the name of their Enchantment.'
            ],
            [
                '**― ARGUMENTS ―**',
                '***alias***\nA custom name for the shop\'s item.' + '\n' +
                '***pos_x***\nThe shop BARREL\'S X coordinate.' + '\n' +
                '***pos_y***\nThe shop BARREL\'S Y coordinate.' + '\n' +
                '***pos_z***\nThe shop BARREL\'S Z coordinate.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/shopalias alias:Unbreaking 3 pos_x:512 pos_y:70 pos_z:-256`'
            ]
        ],
        'outofstock': [
            [
                '**― COMMAND: `outofstock` ―**',
                'Returns a list of all of your (or the specified user\'s) out of stock shops.'
            ],
            [
                '**― ARGUMENTS ―**',
                '***name***\nOptional. The Minecraft username of the shop holder you wish to get instead of yourself. `ALL` to get out of stock shops for all registered users.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/outofstock name:ALL`'
            ]
        ],
        'listshops': [
            [
                '**― COMMAND: `listshops` ―**',
                'Returns a list of all of your (or the specified user\'s) shops, including their stock and item names.'
            ],
            [   '**― ARGUMENTS ―**',
                '***name***\nOptional. The name of the shop holder you wish to get instead of yourself. `ALL` to get list of all shops for all registered users.' + '\n' +
                '***sorting***\nOptional. Use to sort the shops by various methods.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/listshops name:ALL sorting:ITEM A-Z`'
            ]
        ],
        'topcustomers': [
            [
                '**― COMMAND: `topcustomers` ―**',
                'Returns a list of all customers sorted by either how many unique Transactions they have or by their total Gold Spent. Can also sort within a range of two dates.'
            ],
            [
                '**― ARGUMENTS ―**',
                '***name***\nOptional. The name of the shop holder you wish to get instead of yourself. `ALL` to get list of customers for all registered users.' + '\n' +
                '***criteria***\nOptional. Sort the list of customers by either `Transaction` or `Gold Spent`. Defaults to `Transactions`.' + '\n' +
                '***amount***\nOptional. The maximum size of the list of customers. Defaults to 10. Set to an arbitrarily high number to get list that includes all customers recorded.' + '\n' +
                '***start_date***\nOptional. DD/MM/YYYY. The date to start counting data from. Default value is the start of records.' + '\n' +
                '***end_date***\nOptional. DD/MM/YYYY. The date to end counting data from. Default value is the end of records.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/topcustomers name:ALL criteria:Gold Spent amount:20 start_date:1/9/2026 end_date:14/9/2026`'
            ]
        ],
        'setlogchannel': [
            [
                '**― COMMAND: `setlogchannel` ―**',
                'Sets the channel where shop transaction logs are sent to the channel it is used in. Can only be used by a server member with Administrator permissions.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/setlogchannel`'
            ]
        ],
        'setvotechannel': [
            [
                '**― COMMAND: `setvotechannel` ―**',
                'Sets the channel where vote party logs are sent to the channel it is used in. Can only be used by a server member with Administrator permissions.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/setvotechannel`'
            ]
        ],
        'setvoteping': [
            [
                '**― COMMAND: `setvoteping` ―**',
                'Sets the role that gets pinged when a Vote Party is near. Can only be used by a server member with Administrator permissions.'
            ],
            [
                '**― ARGUMENTS ―**',
                '***role_str***\nThe name/id of the role to ping. Can accept [here] and [everyone] in addition to any role in the server.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/setvoteping role_str:here`'
            ]
        ],
        'settings': [
            [
                '**― COMMAND: `setvoteping` ―**',
                'View the Cape Flattery Times\'s settings. Can only be used by a server member with Administrator permissions.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/settings`'
            ]
        ],
        'exportdata': [
            [
                '**― COMMAND: `exportdata` ―**',
                'Export either Transactions or Shops data as .csv. Can only be used by a server member with Administrator permissions.'
            ],
            [
                '**― EXAMPLE USAGE ―**',
                '`/exportdata table:Transactions`'
            ]
        ]
    }
    msg = help_messages[command] if command in help_messages else help_messages['None']
    embed = create_embed(msg, title='Help', color=discord.Color.green())
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name='settings', description='ADMIN ONLY. View the current settings.')
@commands.has_guild_permissions(administrator=True)
async def view_guild_config(interaction: discord.Interaction):
    if interaction.guild is None or interaction.guild_id is None or interaction.channel_id is None:
        await interaction.response.send_message(f'Command was not used inside of a server\'s text channel. Enter a text channel in a server and try again.', ephemeral=True)
        return
    
    try:
        settings = read_config(interaction.guild_id)
        vp_role_id = settings['vote_party_role_ping'].replace('&', '')
        vp_role: str
        if vp_role_id == 'here' or vp_role_id == 'everyone':
            vp_role = f'@ {vp_role_id}'
        else:
            try:
                role = interaction.guild.get_role(int(vp_role_id))
                if role:
                    vp_role = role.name
                else:
                    vp_role = 'None'
            except ValueError:
                vp_role = 'None'
        
        embed = create_embed(
            [
                [
                    '**― Shop Settings: ―**',
                    f'* Shop Log Channel: <#{settings['shop_log_channel_id']}>\n  * `/setlogchannel`'
                ],
                [
                    '**― Vote Party Settings: ―**',
                    f'* Vote Party Channel: <#{settings['vote_party_channel_id']}>\n  * `/setvotechannel`' + '\n' +
                    f'* Vote Party Role Ping: {vp_role}'
                ]
            ],
            title='Cape Flattery Times Settings', color=discord.Color.light_grey()
        )
        
        await interaction.response.send_message('', embed=embed)
    except Exception as e:
        log(f'ERROR PRINTING GUILD CONFIG: {e}')
        await interaction.response.send_message(f'Unknown error occurred while obtaining Server config data.', ephemeral=True)

#    {[=== REGISTRATION ===]}

# registers a user into the database
@bot.tree.command(name='register', description='Register for QuickShop data tracking')
@app_commands.describe(name = 'Your Minecraft username.', emc_key = 'Your EarthMC API key. Run [/api key create] or [/api key copy] in-game to get your key.')
async def register_user(interaction: discord.Interaction, name: str, emc_key: str):
    if interaction.guild_id is None: return
    global SSE_USERS_TO_CONNECT
    dc_id = interaction.user.id # discord id
    
    log(f'USER {dc_id} ATTEMPTING TO /REGISTER')
    
    # check if discord id is already registered in database
    if get_user_database_entry(interaction.guild_id, discord_id=dc_id) != None:
        log(f'USER {dc_id} ALREADY REGISTERED')
        await interaction.response.send_message(content=f'There is already registered data associated with your Discord account.', ephemeral=True)
        return
    
    # get user's minecraft uuid
    log(f'Attempting to verify Minecraft username [{name}] for {dc_id}...')
    mc_id = ''
    try:
        response = requests.get(f'https://api.mojang.com/users/profiles/minecraft/{name}')
        if response.status_code == 200:
            rspns_json = response.json()
            mc_id = str(uuid.UUID(rspns_json['id']))
            name = rspns_json['name']
        elif response.status_code == 404:
            log(f'Minecraft username INVALID for {dc_id}')
            
            await interaction.response.send_message(content=f'Minecraft username not recognized.', ephemeral=True)
            return
        else:
            raise Exception(f'Error: {response.status_code}')
    except Exception as e:
        log(f'EXCEPTION RAISED WHILE VERIFYING MINECRAFT USERNAME FOR {dc_id}: {e}')
        return
    
    log(f'Successfully verified Minecraft username [{name}] for {dc_id}!')
    
    # verify api key
    # disabled until I can think of a better solution
    log(f'Attempting to verify emc_key for {dc_id}...')
    if len(emc_key) != 171:
        log(f'Invalid API Key')
        await interaction.response.send_message(content=f'Invalid API key or an error occurred. Check your API key and try again in a moment.', ephemeral=True)
        return
    
    # old check, disabled just to keep around
    if True == False:
        try:
            response = requests.post('https://api.earthmc.net/v4/shop', json={"query": [mc_id], "key": emc_key}, headers={"Authorization": f'Bearer {emc_key}'})
            log(response.status_code)
            # reject if name and key don't match
            if response.status_code == 401 or response.status_code == 403:
                log(f'EMC_KEY DOES NOT MATCH USERNAME FOR {dc_id}')
                await interaction.response.send_message(content=f'Your API key does not match with the provided username.', ephemeral=True)
                return
            elif response.status_code == 429:
                log(f'Rate limited....')
                await interaction.response.send_message(content=f'Too many requests. Try again later.', ephemeral=True)
        except:
            return
    
    log(f'Successfully verified emc_key for {dc_id}!')
    
    # add data to users.db
    log(f'Attempting to create data entry for {dc_id}')
    try:
        with closing(sqlite3.connect(f'databases/{interaction.guild_id}.db')) as conn:
            with conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    INSERT INTO users(discord_id,minecraft_username,minecraft_id,earthmc_api_key)
                    VALUES(?,?,?,?)
                """, ( dc_id, name, mc_id, emc_key))
        log(f'Successfully created data entry for {dc_id}')
        await interaction.response.send_message(content=f'You have successfully registered to track your QuickShop data.\nYou may now run /refreshshops in Discord to begin tracking.', ephemeral=True)
        
        try:
            user_data = get_user_database_entry(interaction.guild_id, discord_id=dc_id)
            assert user_data is not None
            
            if len(get_guilds_user_registered_in(discord_id=dc_id)) <= 1 and not user_data[0] in SSE_USERS_TO_CONNECT:
                SSE_USERS_TO_CONNECT.append(user_data[3])
                SSE_DISCONNECTED_USERS.append(user_data)
        except:
            pass
        
    except Exception as e:
        log(f'ERROR CREATING DATABASE ENTRY FOR USER: {e}')
        return

# TODO: finish user data removal
# removes all data of user from database
@bot.tree.command(name='unregister', description='Unregister from QuickShop data tracking')
@app_commands.describe()
async def unregister_user(interaction: discord.Interaction):
    if interaction.guild_id is None: return
    global SSE_USERS_TO_CONNECT
    global SSE_DISCONNECTED_USERS
    
    dc_id = interaction.user.id
    
    log(f'Attempting to unregister user {dc_id}...')
    
    try:
        db_id = get_user_database_id(interaction.guild_id, discord_id=dc_id)
        if db_id != None:
            with closing(sqlite3.connect(f'databases/{interaction.guild_id}.db')) as conn:
                with conn:
                    cursor = conn.cursor()
                    
                    cursor.execute("DELETE FROM users WHERE id = ?", (db_id,))
                    cursor.execute("DELETE FROM shops WHERE owner_id = ?", (db_id,))
            
            log(f'Completed unregistration of user {db_id} ({dc_id})')
            await interaction.response.send_message(content=f'You have been successfully unregistered from QuickShop data tracking.', ephemeral=True)
            
            # wrap in try except in case user wasn't in either list
            try:
                if len(get_guilds_user_registered_in(discord_id=dc_id)) <= 0:
                    SSE_USERS_TO_CONNECT.pop(SSE_USERS_TO_CONNECT.index(dc_id))
                    SSE_DISCONNECTED_USERS.pop(SSE_DISCONNECTED_USERS.index(dc_id))
            except:
                pass
        else:
            await interaction.response.send_message(content=f'You were not previously registered. No changes were made.', ephemeral=True)
    except Exception as e:
        log(f'ERROR UNREGISTERING USER: {e}')


#    {[=== SHOP COMMANDS ===]}

# polls EarthMC to populate a user's shop list
@bot.tree.command(name='refreshshops', description='!! USABLE ONCE PER HOUR !! Refreshes user shop data. Run after creating shops or changing prices.')
@app_commands.describe(name = 'Only input if you know what you\'re doing. Minecraft username of registered User you wish to refresh')
async def refresh_user_shop_data(interaction: discord.Interaction, name: str = ''):
    if interaction.guild_id is None: return
    dc_id = interaction.user.id
    
    log(f'Attempting to refresh shop data for {dc_id}...')
    
    try:
        # valid user is registered
        user_data = get_user_database_entry(interaction.guild_id, minecraft_username=name) if name != '' else get_user_database_entry(interaction.guild_id, discord_id=dc_id)
        if user_data == None:
            await interaction.response.send_message(content=f'User was not previously registered. No changes were made.', ephemeral=True)
            return
        
        log('user exists')
        
        db_id = user_data[0]
        mc_id = user_data[2]
        emc_key = user_data[4]
        
        async with httpx.AsyncClient() as client:
            log('Sending POST to server')
            
            response = await client.post(API_SHOP_URL, json={"query": [mc_id], "key": emc_key}, headers={"Authorization": f'Bearer {emc_key}'})
            
            log(f'{response}, {response.status_code}')
            
            # handle too many requests
            if response.status_code == 429:
                await interaction.response.send_message(content=f'Too many requests. Try again later.', ephemeral=True)
                return
            
            shop_json: dict = response.json()[0] if response.status_code != 404 else {}
            with closing(sqlite3.connect(f'databases/{interaction.guild_id}.db')) as conn:
                with conn:
                    cursor = conn.cursor()
                    
                    log(f'Getting old shops for {db_id}')
                    
                    cursor.execute("SELECT * FROM shops WHERE owner_id = ?", (db_id,))
                    old_shops = cursor.fetchall()
                    
                    log('Processing Shops...')
                    
                    for _, shop in shop_json.items():
                        try:
                            cursor.execute(
                                """
                                UPDATE shops
                                SET item_name = ?, price = ?, per_transaction = ?, shop_type = ?, stock = ?
                                WHERE owner_id = ? AND earthmc_id = ?
                                """,
                                (shop['item'], shop['price'], shop['amount'], shop['type'], shop['stock'], db_id, shop['id'])
                            )
                        except Exception as e:
                            log(f'ERROR IN UPDATING SHOPS LOOP: {e}')
                            raise e
                        
                        if cursor.rowcount == 0: # rowcount will be 0 if no rows were updated
                            try:
                                cursor.execute(
                                    """
                                    INSERT INTO shops(owner_id,earthmc_id,item_name,price,per_transaction,shop_type,stock,pos_x,pos_y,pos_z)
                                    VALUES(?,?,?,?,?,?,?,?,?,?)
                                    """,
                                    (db_id, shop['id'], shop['item'], shop['price'], shop['amount'], shop['type'], shop['stock'], shop['location']['x'], shop['location']['y'], shop['location']['z']))
                            except Exception as e:
                                log(f'ERROR IN INSERTING NEW SHOPS LOOP: {e}')
                                raise e
                        else:
                            try:
                                line = next((row for row in old_shops if row[2] == shop['id']), None)
                                if line is not None:
                                    popped = old_shops.pop(old_shops.index(line))
                                    #log(f'Popped old shop {popped}')
                            except Exception as e:
                                log(f'ERROR IN POPPING VALID OLD SHOPS: {e}')
                                raise e
                        
                    
                    try:
                        log(f'Removing {len(old_shops)} from {dc_id}\'s shops...')
                        for shop in old_shops:
                            log(f'Removing shop with earthmc_id {shop[2]}')
                            cursor.execute("DELETE FROM shops WHERE earthmc_id = ?", (shop[2],))
                    except Exception as e:
                        log(f'ERROR IN REMOVING OLD SHOPS LOOP')
                        raise e
                    
            log(f'SUCCESSFULLY REFRESHED SHOPS FOR {dc_id}')
        await interaction.response.send_message(content=f'Shop data successfully refreshed.', ephemeral=True)
    except Exception as e:
        log(f'ERROR IN REFRESH USER SHOP DATA: {e}')
        await interaction.response.send_message(content=f'An error occurred while attempting to refresh shop data.', ephemeral=True)

@bot.tree.command(name='shopalias', description='Change the displayed name of a shop\'s item when using commands like outofstock or listshops.')
@app_commands.describe(alias = 'The custom name for a shop\'s item.', pos_x = 'The shop BARREL\'s X position', pos_y = 'The shop BARREL\'s Y position', pos_z = 'The shop BARREL\'s Z position')
async def change_shop_alias(interaction: discord.Interaction, alias: str, pos_x: int, pos_y: int, pos_z: int):
    log(f'Attempting to change shop alias for shop at {pos_x} {pos_y} {pos_z} to: {alias} ...')
    try:
        with closing(sqlite3.connect(f'databases/{interaction.guild_id}.db')) as conn:
            with conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    UPDATE shops
                    SET alias = ?
                    WHERE pos_x = ? AND pos_y = ? AND pos_z = ?
                """, (alias, pos_x, pos_y, pos_z))
                
                if cursor.rowcount == 0:
                    log(f'Found no rows to change alias for')
                    await interaction.response.send_message(f'Could not find shop at provided position. Check arguments and try again.', ephemeral=True)
                    return
    except Exception as e:
        log(f'Failed adding alias to shop: {e}')
        await interaction.response.send_message(f'An error occurred. Try again later.', ephemeral=True)
        return
    
    log(f'Successfully changed alias of shop')
    await interaction.response.send_message(f'Successfully changed alias of shop to \"{alias}\"', ephemeral=True)

# gets list of out of stock shops from database
@bot.tree.command(name='outofstock', description='Get a list of your out-of-stock shops. May be outdated, possibly run /refreshshops.')
@app_commands.describe(
    name = 'Optional. Get list for this registered User instead or type ALL to get a list for all tracked shops.')
@app_commands.autocomplete(name = _shop_username_autocomplete)
async def get_out_of_stock_shops(interaction: discord.Interaction, name: str = ''):
    if interaction.guild_id is None: return
    dc_id = interaction.user.id
    
    log(f'Attempting to get out of stock shops for {name if name != '' else dc_id}...')
    
    # validate User is registered
    # uses name if it's not empty or 'all', otherwise uses discord_id of User
    user_data = get_user_database_entry(interaction.guild_id, minecraft_username=name) if name != '' and name.lower() != 'all' else get_user_database_entry(interaction.guild_id, discord_id=dc_id)
    
    # user_data can be None if name is 'all' since we wont be fetching any-one User's data
    if name.lower() != 'all' and user_data == None:
        log(f'No registered User or invalid arguments when getting out of stock shops for {name if name != '' else dc_id}')
        await interaction.response.send_message(content=f'User was not previously registered. No changes were made.', ephemeral=True)
        return
    
    
    # get rows from database
    rows = None
    try:
        with closing(sqlite3.connect(f'databases/{interaction.guild_id}.db')) as conn:
            with conn:
                cursor = conn.cursor()
                
                if name.lower() != 'all':
                    cursor.execute('SELECT * FROM shops WHERE owner_id = ? AND stock = 0', (user_data[0],)) # type: ignore
                    rows = cursor.fetchall()
                else:
                    cursor.execute('SELECT * FROM shops WHERE stock = 0')
                    rows = cursor.fetchall()
    except Exception as e:
        log(f'ERROR IN OUT OF STOCK (accessing database): {e}')
        await interaction.response.send_message(content=f'An error occurred accessing database. Try again later.', ephemeral=True)
        return
    
    try:
        # cancel further processing if there are no out of stock shops
        if len(rows) == 0:
            await interaction.response.send_message(content=f'There are no out of stock shops for the requested User(s)', ephemeral=True)
            return
        
        # sort rows alphabetically
        rows = sorted(rows, key=lambda x: x[3])
        
        lines = []
        for row in rows:
            item_name: str = row[11] if row[11] is not None else row[3]
            item_name = item_name.replace('TRIM_SMITHING_TEMPLATE', 'TRIM')
            item_name = capwords(item_name.replace('_', ' '))
            
            lines.append(item_name)
        
        embed_title = f'Out of Stock shops for {name if name != '' else user_data[1]}' # type: ignore
        await create_and_send_paged_embed(interaction, lines, 20, embed_title)
        
        log(f'Sent out of stock shops for {name if name != '' else dc_id}!')
    except Exception as e:
        log(f'ERROR FETCHING OUT OF STOCK SHOPS: {e}')

# gets list of all shops of User (or all) from database
@bot.tree.command(name='listshops', description='List of all your shops. May be outdated, possibly run /refreshshops.')
@app_commands.describe(
    name = 'Optional. Get list for this registered User instead or type ALL to get a list for all tracked shops.',
    sorting = 'Optional. Method to sort listed shops by. Defaults to ITEM A-Z'
)
@app_commands.autocomplete(name = _shop_username_autocomplete)
@app_commands.choices(sorting=[
    app_commands.Choice(name='ITEM A-Z', value='name_a'),
    app_commands.Choice(name='ITEM Z-A', value='name_d'),
    app_commands.Choice(name='STOCK LOW-HIGH', value='stock_a'),
    app_commands.Choice(name='STOCK HIGH-LOW', value='stock_d'),
    app_commands.Choice(name='OWNER A-Z', value='owner_a'),
    app_commands.Choice(name='OWNER Z-A', value='owner_d')
])
async def list_shops_command(interaction: discord.Interaction, name: str = '', sorting: str = 'name_a'):
    if interaction.guild_id is None: return
    MAX_USERNAME_LEN = 12
    dc_id = interaction.user.id
    
    log(f'Attempting to get shops for {name if name != '' else dc_id}...')
    
    # validate User is registered
    # uses name if it's not empty or 'all', otherwise uses discord_id of User
    user_data = get_user_database_entry(interaction.guild_id, minecraft_username=name) if name != '' and name.lower() != 'all' else get_user_database_entry(interaction.guild_id, discord_id=dc_id)
    
    # user_data can be None if name is 'all' since we wont be fetching any-one User's data
    if name.lower() != 'all' and user_data == None:
        log(f'No registered User or invalid arguments when getting shops for {name if name != '' else dc_id}')
        await interaction.response.send_message(content=f'User was not previously registered. No changes were made.', ephemeral=True)
        return
    
    # get rows from database
    rows = None
    try:
        with closing(sqlite3.connect(f'databases/{interaction.guild_id}.db')) as conn:
            with conn:
                cursor = conn.cursor()
                
                if name.lower() != 'all':
                    cursor.execute('SELECT * FROM shops WHERE owner_id = ?', (user_data[0],)) # type: ignore
                    rows = cursor.fetchall()
                else:
                    cursor.execute('SELECT * FROM shops')
                    rows = cursor.fetchall()
    except Exception as e:
        log(f'ERROR IN LIST SHOPS (accessing database): {e}')
        await interaction.response.send_message(content=f'An error occurred accessing database. Try again later.', ephemeral=True)
        return
    
    # create pages from database
    
    try:
        # cancel further processing if there are no out of stock shops
        if len(rows) == 0:
            await interaction.response.send_message(content=f'There are no out of stock shops for the requested User(s)', ephemeral=True)
            return
        
        # sort rows by chosen method
        sort_index: int
        sort_reversed: bool = False
        match sorting:
            case 'name_a':
                sort_index = 3
                sort_reversed = False
            case 'name_d':
                sort_index = 3
                sort_reversed = True
            case 'stock_a':
                sort_index = 7
                sort_reversed = False
            case 'stock_d':
                sort_index = 7
                sort_reversed = True
            case 'owner_a':
                sort_index = 1
                sort_reversed = False
            case 'owner_d':
                sort_index = 1
                sort_reversed = True
            case _:
                sort_index = 3
                sort_reversed = False
        
        if sorting.find('owner') == -1:
            rows = sorted(rows, key=lambda x: x[sort_index], reverse=sort_reversed)
        else:
            rows = sorted(rows, key=lambda x: get_user_database_entry(interaction.guild_id, database_id=x[1])[1], reverse=sort_reversed) # type: ignore
        
        lines = []
        for row in rows:
            owner_str: str = get_user_database_entry(interaction.guild_id, database_id=row[1])[1] # type: ignore
            owner_str = owner_str[:9] + '...' if len(owner_str) > MAX_USERNAME_LEN else owner_str
            owner_str = owner_str.ljust(MAX_USERNAME_LEN, ' ')
            
            stock_str: str = str(row[7]).ljust(5, ' ')
            mode_str:  str = ('SELL' if row[6] == 'selling' else 'BUY').ljust(4, ' ')
            price_str: str = str(row[4]).ljust(5, ' ')
            
            item_str: str = row[11] if row[11] is not None else row[3]
            item_str = item_str.replace('TRIM_SMITHING_TEMPLATE', 'TRIM')
            item_str = capwords(item_str.replace('_', ' '))
            
            # split item_str into <14 character segments for word wrapping
            words = iter(item_str.split())
            sub_lines, current = [], next(words)
            for word in words:
                if len(current) + 1 + len(word) > 14:
                    sub_lines.append(current)
                    current = word
                else:
                    current += ' ' + word
            sub_lines.append(current)
            
            for i, line in enumerate(sub_lines):
                if i > 0:
                    sub_lines[i] = f'\n{(' ' * MAX_USERNAME_LEN)} │       │      │       │ {line}'
            
            item_str = ' '.join(sub_lines)
            
            lines.append(
                f'{'─' * MAX_USERNAME_LEN}─┼───────┼──────┼───────┼───────────────\n'
                + f'{owner_str} │ {stock_str} │ {mode_str} │ {price_str} │ {item_str}'
            )
        
        PAGE_HEADER = f'```\nOWNER        │ STOCK │ TYPE │ PRICE │ ITEM NAME\n'
        EMBED_TITLE = f'Shops for {name if name != '' else user_data[1]}' # type: ignore
        await create_and_send_paged_embed(interaction, lines, 15, EMBED_TITLE, PAGE_HEADER)
        log(f'Sent shops for {name if name != '' else dc_id}!')
    except Exception as e:
        log(f'ERROR FETCHING SHOPS: {e}')

# returns a list of the 10 most active customers per shop owner OR overall
@bot.tree.command(name='topcustomers', description='List top 10 most active customers for yourself or other Users')
@app_commands.describe(
    name = 'Optional. Get list for this registered User instead or type ALL to get list for all Users',
    criteria = 'Optional. Sort by either unique Transactions or total Gold Spent. Defaults to Transactions',
    amount = 'Optional. Amount of customers to list. Defaults to 10',
    start_date = 'Optional. DD/MM/YYYY. Sets lower bound for Date range. Defaults to beginning of recorded transactions',
    end_date = 'Optional. DD/MM/YYYY. Sets upper bound for Date range. Defaults to today at 11:59:59 PM'
)
@app_commands.autocomplete(name = _shop_username_autocomplete, criteria = _top_customers_autocomplete)
async def list_top_customers(interaction: discord.Interaction, name: str = '', criteria: str = 'unique', amount: int = 10, start_date: str = '', end_date: str = ''):
    if interaction.guild_id is None: return
    dc_id = interaction.user.id
    user_data = get_user_database_entry(interaction.guild_id, minecraft_username=name) if name != '' and name.lower() != 'all' else get_user_database_entry(interaction.guild_id, discord_id=dc_id)
    
    # validate name input
    if name.lower() != 'all' and user_data == None:
        log(f'No registered User or invalid arguments when getting shops for {name if name != '' else dc_id}')
        await interaction.response.send_message(content=f'User was not previously registered. If you ran this command on yourself, `/register` and try again.', ephemeral=True)
        return
    
    # parse start/end date strings
    start_timestamp: int = int(mktime(dt.strptime(start_date, "%d/%m/%Y").timetuple())) if start_date != '' else 1
    end_timestamp:   int = int(mktime(dt.strptime(end_date, "%d/%m/%Y").replace(hour=23,minute=59,second=59).timetuple())) if end_date != '' else get_unix_next_occurrence_of_time(23, 59, 59)
    
    # validate timestamps
    if start_timestamp >= end_timestamp:
        await interaction.response.send_message(content=f'start_date was more recent or the same as end_date. Check inputted values and try again.', ephemeral=True)
        return
    
    # get data from database
    rows = tuple()
    try:
        with closing(sqlite3.connect(f'databases/{interaction.guild_id}.db')) as conn:
            with conn:
                cursor = conn.cursor()
                
                where_str: str = ''
                args: tuple
                
                if name.lower() != 'all':
                    where_str = 'owner_id = ? AND shop_type = ?'
                    args = (user_data[0], 'selling', start_timestamp, end_timestamp) #type: ignore
                else:
                    where_str = 'shop_type = ?'
                    args = ('selling', start_timestamp, end_timestamp)
                
                cursor.execute(f"""
                    SELECT buyer_username, gold_delta FROM transactions
                    WHERE {where_str} AND timestamp BETWEEN ? AND ?
                """, args)
                rows = cursor.fetchall()
                
                if len(rows) == 0:
                    await interaction.response.send_message(content=f'There were 0 recorded transactions for the requested User(s) in the specified timeframe', ephemeral=True)
                    return
    except Exception as e:
        log(f'ERROR IN TOP SHOPPERS (accessing database): {e}')
        await interaction.response.send_message(content=f'An error occurred accessing database. Try again later.', ephemeral=True)
        return
    
    # process data and send message
    try:
        processed = {}
        # customer[0] = username, customer[1] = gold spent
        for customer in rows:
            if processed.get(customer[0], False):
                processed[customer[0]][0] += 1
                processed[customer[0]][1] += customer[1]
            else:
                processed[customer[0]] = [1, customer[1]]
        
        sorted_occurrences: dict
        if criteria == 'unique':
            sorted_occurrences = dict(sorted(processed.items(), key=lambda item: item[1][0], reverse=True))
        elif criteria == 'spent':
            sorted_occurrences = dict(sorted(processed.items(), key=lambda item: item[1][1], reverse=True))
        
        top_customers = dict(itertools.islice(sorted_occurrences.items(), amount)) # pyright: ignore[reportPossiblyUnboundVariable]
        
        if len(top_customers) < amount:
            amount = len(top_customers)
        amt_width = len(str(amount))
        
        MAX_LINES = 30
        PAGE_HEADER = f'```\n{'#'.rjust(amt_width, '#')}  USERNAME         │ PURCHASES │ GOLD SPENT\n'
        lines = []
        
        for index, (key, value) in enumerate(top_customers.items()):
            username_str: str = str(key).ljust(16)
            transactions_str: str = str(value[0]).ljust(9)
            gold_str: str = str(value[1])
            
            lines.append(f'{str(index+1).rjust(amt_width)}. {username_str} │ {transactions_str} │ {gold_str}')
        
        EMBED_TITLE = f'Top {amount} customers for {name if name != '' else user_data[1]}' # type: ignore
        await create_and_send_paged_embed(interaction, lines, MAX_LINES, EMBED_TITLE, PAGE_HEADER)
        log(f'Sent top {amount} customers for {name if name != '' else dc_id}!')
    except Exception as e:
        log(f'ERROR IN TOP SHOPPERS (parsing input and populating pages): {e}')
        await interaction.response.send_message(content=f'An error occurred parsing input(s). Check your command input(s) and try again.', ephemeral=True)

@bot.tree.command(name='exportdata', description='ADMIN ONLY. Export either Transactions or Shops as a .csv')
@commands.has_guild_permissions(administrator=True)
@app_commands.autocomplete(table = _export_table_autocomplete)
async def export_table_to_discord(interaction: discord.Interaction, table: str = ''):
    if interaction.guild is None or interaction.guild_id is None or interaction.channel_id is None:
        await interaction.response.send_message(f'Command was not used inside of a server\'s text channel. Enter a text channel in a server and try again.', ephemeral=True)
        return

    table = table.lower()
    if table != 'transactions' and table != 'shops':
        await interaction.response.send_message(f'No such table \"{table}\". Valid tables are \"Transactions\" or \"Shops\". Try again.', ephemeral=True)
        return
    file_name = f'{interaction.guild_id}_{table}.csv'

    try:
        with closing(sqlite3.connect(f'databases/{interaction.guild_id}.db')) as conn:
            cursor = conn.cursor()
            cursor.execute(f'SELECT * FROM {table}')
            
            with open(file=file_name, mode='w', newline='', encoding='utf-8') as file:
                writer = csv.writer(file)
                writer.writerow([col[0] for col in cursor.description])
                writer.writerows(cursor)
    except Exception as e:
        await interaction.response.send_message(f'Error creating .csv file. Try again. If problem persists contact bot owner.', ephemeral=True)
        log(f'ERROR CREATING .CSV FOR EXPORT: {e}')
        return
    
    try:
        await interaction.response.send_message(content=f'Exported data for {table}. Deleting in 5 minutes.', file=discord.File(file_name), delete_after=300)
        os.remove(file_name)
    except Exception as e:
        log(f'ERROR SENDING .CSV FOR EXPORT: {e}')
        return

#    {[=== SHOP AREAS ===]}

@bot.tree.command(name='createregion', description='Create a new shop region, used for organizing shops.')
@app_commands.describe(
    name = 'Name of the new region you are creating',
    x1 = 'The X coordinate of the first corner of the region',
    y1 = 'The Y coordinate of the first corner of the region',
    z1 = 'The Z coordinate of the first corner of the region',
    x2 = 'The X coordinate of the second corner of the region',
    y2 = 'The Y coordinate of the second corner of the region',
    z2 = 'The Z coordinate of the second corner of the region',
)
async def create_shop_region(interaction: discord.Interaction, name: str, x1: int, y1: int, z1: int, x2: int, y2: int, z2: int):
    await interaction.response.send_message('Unimplemented', ephemeral=True)
    pass

@bot.tree.command(name='deleteregion', description='Delete a shop region.')
@app_commands.describe(
    name = 'Name of the region you are deleting'
)
async def delete_shop_region(interaction: discord.Interaction, name: str):
    await interaction.response.send_message('Unimplemented', ephemeral=True)
    pass




#    /[===============]\
#    {[=== GENERAL ===]}
#    \[===============]/

# clear old timed messages every 60 seconds
async def delete_timed_messages_loop():
    # sleep for 30 seconds before starting loop so
    # get_server_status_loop() and this function aren't synced
    # when running delete_timed_messages()
    await asyncio.sleep(30)
    while True:
        try:
            await delete_timed_messages()
        except Exception as e:
            log(f'ERROR IN DELETE TIMED MESSAGES LOOP: {e}')
        
        await asyncio.sleep(60)

# vote party counting
async def get_server_status_loop():
    MAX_COUNT = 4
    count = 3
    votesRemainingHistory = [0, 0, 0, 0, 0] # amount of votes remaining per minute for the last 5 minutes
    lastVoteCount = None
    
    while True:
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(API_SERVER_URL, headers={"Authorization": f'Bearer {GLOBAL_EMC_API_KEY}'})
                if response.status_code < 300:
                    data = response.json()
                    
                    # fill the list with data to make the deltas not weird in case it gets sent early
                    for i in range(count, len(votesRemainingHistory)):
                        votesRemainingHistory[i] = data['voteParty']['numRemaining']
                    #log(votesRemainingHistory)
                else:
                    log('SERVER STATUS RATE LIMITED.')
                    log(f'Server Status Response: {response}')
                    await asyncio.sleep(70) # wait slightly longer so the minute is fully passed
                    continue
            
            curVotesRemaining = votesRemainingHistory[count]
            if lastVoteCount == None: lastVoteCount = curVotesRemaining
            count += 1
            
            await delete_timed_messages()
            
            # set the bot's status to show votes remaining
            await bot.change_presence(activity=discord.CustomActivity(name=f'{curVotesRemaining} votes until Vote Party'))
            
            # process if MAX_COUNT and send update to discord
            if count == MAX_COUNT or curVotesRemaining <= 250:
                deltas = []
                for i in range(MAX_COUNT-1):
                    deltas.append(votesRemainingHistory[i] - votesRemainingHistory[i+1])
                votesPerMinute = max(sum(deltas) / len(deltas), 0)
                
                EMERGENCY_PING = curVotesRemaining <= 200 and count == MAX_COUNT
                
                update_minutes = MAX_COUNT if curVotesRemaining > 250 else 1
                next_time = dt.now(datetime.timezone.utc) + timedelta(minutes=1 * update_minutes)
                
                next_update_str = f'Refreshes <t:{int(next_time.timestamp())}:R>'
                
                site_1 = f'[Site 1](<https://minecraftservers.org/vote/383495?utm_source=earthmc.net>)'
                site_2 = f'[Site 2](<https://www.minerank.com/earthmc/vote?utm_source=earthmc.net>)'
                site_3 = f'[Site 3](<https://minecraft-mp.com/server/332214/vote/?utm_source=earthmc.net>)'
                site_4 = f'[Site 4](<https://topminecraftservers.org/vote/42353?utm_source=earthmc.net>)'
                
                next_five_pm = get_unix_next_occurrence_of_time(0, 0, 0)
                next_ten_pm  = get_unix_next_occurrence_of_time(5, 0, 0)
                
                vote_sites_str_1 = f'{site_1} & {site_2} next reset: <t:{next_five_pm}:t>, <t:{next_five_pm}:R>'
                vote_sites_str_2 = f'{site_3} & {site_4} next reset: <t:{next_ten_pm}:t>, <t:{next_ten_pm}:R>'
                
                delete_time = 60 * update_minutes
                
                embed = create_embed(
                    [
                        [
                            '**― Vote Progress ―**',
                            f'{create_progress_bar_str(5000-curVotesRemaining, 5000)}' + '\n' +
                            f'Votes Per Minute: *{votesPerMinute:.2f}*' + '\n' +
                            next_update_str
                        ],
                        [
                            '**― Vote Sites ―**',
                            vote_sites_str_1 + '\n' +
                            vote_sites_str_2
                        ]
                    ],
                    title=f'{curVotesRemaining} Votes Remaining', color=discord.Color.green()
                )
                embed.set_footer(text=get_random_footer_line())
                
                await send_message_to_all_servers('', 'vote', delete_after=delete_time, embed=embed, ping=EMERGENCY_PING)
            
            # send message for vote party occurring
            if curVotesRemaining > lastVoteCount and curVotesRemaining - lastVoteCount > 4500: # include the last check so even if the server reports a minor wrong number it wont be counted
                #log(f'cur: {curVotesRemaining}, last: {lastVoteCount}')
                timestamp = round(dt.now(timezone.utc).timestamp())
                TIME = f'<t:{timestamp}>, <t:{timestamp}:R>'
                
                embed = create_embed(
                    [
                        [
                            '**― Vote Progress ―**',
                            f'{create_progress_bar_str(5000, 5000)}' + '\n' +
                            f'{TIME}'
                        ]
                    ],
                    title=f'{EMOTE_GOLD} VOTE PARTY OCCURRED {EMOTE_GOLD}', color=discord.Color.yellow()
                )
                embed.set_footer(text=f'bruh moment')
                
                await send_message_to_all_servers('', 'vote', embed=embed)
            
            lastVoteCount = curVotesRemaining
            count %= MAX_COUNT
            await asyncio.sleep(60)
        except Exception as e:
            count = 0
            log(f'FAILED IN get_server_status_loop: {e}')

#    {[=== SSE MANAGEMENT ===]}

# function for staging sse connections so that they dont hit the server all at once when a disconnect happens
async def sse_manager():
    global SSE_USERS_TO_CONNECT # list of member ids grouped in lists by guild_id
    global SSE_DISCONNECTED_USERS
    
    RECONNECT_INTERVAL = 2
    reconnect_timer = 0
    
    # init SSE_DISCONNECTED_USERS with all currently registered users
    try:
        guild_databases = os.listdir('databases')
        
        for guild_db in guild_databases:
            if guild_db == 'message_deletion_queue.db': continue
            
            # assumes all files in databases are .db
            with closing(sqlite3.connect(f'databases/{guild_db}')) as conn:
                with conn:
                    cursor = conn.cursor()
                    
                    for user in cursor.execute("SELECT * FROM users").fetchall():
                        if not user[3] in SSE_USERS_TO_CONNECT: # dont make a user connect if we've already connected them from a different server
                            # in the relevant guild_id array, add user ids to USERS_TO_CONNECT
                            SSE_USERS_TO_CONNECT.append(user[3])
                            SSE_DISCONNECTED_USERS.append(user)
    except Exception as e:
        log(f'ERROR DURING SSE STARTUP: {e}')
    
    #log(SSE_USERS_TO_CONNECT)
    #log(SSE_DISCONNECTED_USERS)
    
    while True:
        try:
            if len(SSE_DISCONNECTED_USERS) > 0:
                # checks if the id of the user is in the SSE_USERS_TO_CONNECT list for the given guild_id.
                # the only case where a user will not be in SSE_USERS_TO_CONNECT is if they used /unregister, so we can just discard them
                user = SSE_DISCONNECTED_USERS.pop(0)
                #log(user[3], SSE_USERS_TO_CONNECT)
                if user[3] in SSE_USERS_TO_CONNECT:
                    log(f'Connecting SSE for {user[1]}. Users left in guild-queue: {len(SSE_DISCONNECTED_USERS) or 0}')
                    reconnect_timer = RECONNECT_INTERVAL
                    
                    header = {"Authorization": f'Bearer {user[4]}'}
                    asyncio.create_task(listen_to_sse(header, user), name=f'SSE Thread: {user[3]}')
        except Exception as e:
            log(f'Error reconnecting user in sse manager: {e}')
        
        await asyncio.sleep(3)
        reconnect_timer -= 1

# since each registered user has their own SSE Listener, we can tell who got what SSE just by passing their discord id every SSE
async def listen_to_sse(HEADER, user_data):
    global SSE_DISCONNECTED_USERS
    
    DISCORD_ID = user_data[3]
    USERNAME = user_data[1]
    
    try:
        async with httpx.AsyncClient() as client:
            log(f'LISTENER CREATED FOR {USERNAME} ({DISCORD_ID})') # log(f'LISTENER CREATED FOR {USERNAME} ({DISCORD_ID}) WITH HEADER {HEADER}')
            
            sse_timeout = httpx.Timeout(10.0, read=3600)
            async with aconnect_sse(client, "GET", SHOP_EVENTS_URL, headers=HEADER, timeout=sse_timeout) as event_source:
                log(event_source.response.headers.get("content-type",  ''))
                
                content_type = event_source.response.headers.get("content-type",  '')
                
                if 'application/json' in content_type:
                    log('RATE LIMIT', await event_source.response.aread())
                    await asyncio.sleep(60)
                
                elif 'text/event-stream' in content_type:
                    async for sse in event_source.aiter_sse():
                        EVENT_DATA = json.loads(sse.data)
                        
                        match sse.event:
                            case "ShopSoldItem":
                                log(f'{USERNAME} SHOP SOLD ITEM')
                                await on_shop_transaction(EVENT_DATA, DISCORD_ID, USERNAME)
                            case "ShopBoughtItem":
                                log(f'{USERNAME} SHOP BOUGHT ITEM')
                                await on_shop_transaction(EVENT_DATA, DISCORD_ID, USERNAME, buying=True)
                            case _:
                                #log(f'Unhandled Response: {sse.event}')
                                pass
    except SSEError as e:
        log(f'SSE RATE LIMITED {e}')
        await asyncio.sleep(60)
    except httpx.TimeoutException:
        log(f'SSE TIMEOUT FOR {USERNAME} ({DISCORD_ID})')
    except Exception as e:
        log(f'ERROR IN listen_to_sse FOR USER {USERNAME} ({DISCORD_ID}): {e}')
    
    log(f'SSE: {USERNAME} Disconnected')
    SSE_DISCONNECTED_USERS.append(user_data)

# gather information to send to Discord Log and Database
async def on_shop_transaction(EVENT_DATA, DISCORD_ID: int, USERNAME: str, buying: bool = False):
    SHOP_DATA = EVENT_DATA['shop']
    
    #log(EVENT_DATA)
    
    for guild_id in get_guilds_user_registered_in(discord_id=DISCORD_ID):
        try:
            TIME = f'<t:{EVENT_DATA['timestamp']}>, <t:{EVENT_DATA['timestamp']}:R>'
            STOCK = SHOP_DATA['stock']
            STOCK_WARNING = ''
            if SHOP_DATA['stock'] <= 0:
                STOCK_WARNING = f'**‼️ <@{DISCORD_ID}> OUT OF STOCK ‼️**'
            
            _name = get_shop_database_entry(guild_id, SHOP_DATA['id'])
            if _name is not None:
                _name = _name[11] if _name[11] else SHOP_DATA['item'].replace('_', ' ')
            else:
                _name = SHOP_DATA['item'].replace('_', ' ')
            ITEM_NAME = f'{_name}'
            RAW_AMOUNT = EVENT_DATA['amount']
            BULK_AMOUNT = int(RAW_AMOUNT / SHOP_DATA['amount'])
            EARNED: str
            BUYER: str
            
            if buying: # shop BOUGHT item
                EARNED = f'-{int(SHOP_DATA['price'] * BULK_AMOUNT)}'
                BUYER = EVENT_DATA['seller']
            else: # shop SOLD item
                EARNED = f'+{int(SHOP_DATA['price'] * BULK_AMOUNT)}'
                BUYER = EVENT_DATA['buyer']
            
            buyer_info = await get_player_info(BUYER)
            BUYER_DISCORD = f'\n{EMOTE_DISCORD} `{buyer_info['discord']}` ' if buyer_info.get('discord') is not None else ''
            BUYER_TOWN = buyer_info['town']['name'] if buyer_info['status']['hasTown'] == True else 'Townless' # not sure if this'll work at all
            BUYER_NATION = buyer_info['nation']['name'] if buyer_info['status']['hasNation'] == True else 'Nationless' # not sure if this'll work at all
            BUYER_TOWN_RANK = 'Mayor of ' if buyer_info['status']['isMayor'] else ''
            BUYER_NATION_RANK = 'Ruler of ' if buyer_info['status']['isKing'] else ''
            
            OWNER_STR  = f'**OWNER:** {USERNAME}'# f'**OWNER:** <@{DISCORD_ID}>'#f'**OWNER:** {USERNAME}'
            SOLD_STR   = f'**SOLD:** __{RAW_AMOUNT}x {ITEM_NAME}__ ***({BULK_AMOUNT}x bulk)***' if not buying else f'**BOUGHT:** __{RAW_AMOUNT}x {ITEM_NAME}__ ***({BULK_AMOUNT}x bulk)***'
            STOCK_STR  = f'**REMAINING {'STOCK' if not buying else 'SPACE'}: __{STOCK}__**'
            EARNED_STR = f'**{'EARNED' if not buying else 'SPENT'}: {EARNED}** {EMOTE_GOLD}'
            BUYER_STR  = f'{EMOTE_MINECRAFT} `{BUYER}`{BUYER_DISCORD}\n*{EMOTE_EARTHMC} {BUYER_TOWN_RANK}{BUYER_TOWN}*, **{BUYER_NATION_RANK}{BUYER_NATION}**'
            
            # add entry to transactions database table and update the shop's stock
            try:
                with closing(sqlite3.connect(f'databases/{guild_id}.db')) as conn:
                    with conn:
                        cursor = conn.cursor()
                        
                        earthmc_id = SHOP_DATA['id']
                        shop_id = get_shop_database_id(guild_id, earthmc_id)
                        
                        log(f'{USERNAME} SHOP: UPDATING SHOP {shop_id}\'s STOCK TO {STOCK}...')
                        cursor.execute("""
                            UPDATE shops SET stock = ? WHERE earthmc_id = ?
                        """, (STOCK, earthmc_id))
                        
                        log(f'{USERNAME} SHOP: ADDING TRANSACTION TO DATABASE...')
                        cursor.execute("""
                            INSERT INTO transactions(owner_id,earthmc_shop_id,item_name,price,shop_type,raw_amount,bulk_amount,gold_delta,buyer_username,timestamp)
                            VALUES(?,?,?,?,?,?,?,?,?,?)
                        """, (get_user_database_id(guild_id, discord_id=DISCORD_ID), earthmc_id, SHOP_DATA['item'], SHOP_DATA['price'], SHOP_DATA['type'], RAW_AMOUNT, BULK_AMOUNT, EARNED, BUYER, EVENT_DATA['timestamp']))
                        
                
                log(f'{USERNAME} SHOP: ADDED TRANSACTION TO DATABASE')
            except Exception as e:
                log(f'ERROR SAVING TRANSACTION TO DATABASE: {e}')
            
            # send message to Discord Log
            try:
                color = discord.Color.green() if int(STOCK) > 0 else discord.Color.red()
                embed = create_embed(
                    [
                        [
                            f'{TIME}',
                            ''
                        ],
                        [
                            '**― Transaction Info ―**',
                            f'{OWNER_STR}' + '\n' +
                            f'{SOLD_STR}' + '\n' +
                            f'{STOCK_STR}' + '\n' +
                            f'{EARNED_STR}'
                        ],
                        [
                            '**― Buyer ―**',
                            f'{BUYER_STR}'
                        ]
                    ],
                    title='SHOP SOLD ITEM' if not buying else 'SHOP BOUGHT ITEM', color=color
                )
                log_channel = await get_shop_log_channel(guild_id)
                await log_channel.send(content=STOCK_WARNING, embed=embed)
                log(f'{USERNAME} SHOP: SENT TRANSACTION LOG')
            except Exception as e:
                log(f'{USERNAME} SHOP: FAILED TRANSACTION LOG: {e}')
        except Exception as e:
            log(f'ERROR IN SHOP_SOLD_ITEM: {e}')


#    {[=== BOT EVENTS ===]}

@bot.event
async def on_guild_join(guild: discord.Guild):
    log(f'Joined a new server: {guild.name} (ID: {guild.id})')
    
    log(f'Creating database tables for {guild.name}')
    try:
        with closing(sqlite3.connect(f'databases/{guild.id}.db')) as conn:
            with conn:
                cursor = conn.cursor()
                
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY,
                        minecraft_username TEXT UNIQUE NOT NULL,
                        minecraft_id TEXT UNIQUE NOT NULL,
                        discord_id INTEGER UNIQUE NOT NULL,
                        earthmc_api_key TEXT UNIQUE NOT NULL
                    );
                """)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS shops (
                        id INTEGER PRIMARY KEY,
                        owner_id INTEGER NOT NULL,
                        earthmc_id INTEGER UNIQUE NOT NULL,
                        item_name TEXT NOT NULL,
                        price INTEGER NOT NULL,
                        per_transaction INTEGER NOT NULL,
                        shop_type TEXT NOT NULL,
                        stock INTEGER NOT NULL,
                        pos_x INTEGER NOT NULL,
                        pos_y INTEGER NOT NULL,
                        pos_z INTEGER NOT NULL,
                        alias TEXT
                    )
                """)
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS transactions (
                        id INTEGER PRIMARY KEY,
                        owner_id INTEGER NOT NULL,
                        earthmc_shop_id INTEGER NOT NULL,
                        item_name TEXT NOT NULL,
                        price INTEGER NOT NULL,
                        shop_type TEXT NOT NULL,
                        raw_amount INTEGER NOT NULL,
                        bulk_amount INTEGER NOT NULL,
                        gold_delta INTEGER NOT NULL,
                        buyer_username TEXT NOT NULL,
                        timestamp INTEGER NOT NULL
                    )
                """)
    except Exception as e:
        raise e
    
    log(f'Creating config ini file for {guild.name}')
    try:
        create_config(guild.id)
    except Exception as e:
        raise e
    
    # find channel to sent initial welcome message
    target_channel = guild.system_channel
    
    # if there is no system channel for whatever reason,
    # filter for text channels where the bot has permission to send text messages
    if target_channel is None:
        for channel in guild.text_channels:
            if channel.permissions_for(guild.me).send_messages:
                target_channel = channel
                break
    
    if target_channel:
        try:
            await target_channel.send(f'Thank you for adding me to your server! Use `/help` to learn what to do next!')
        except discord.Forbidden:
            log(f'Could not send a message to {guild.name} due to missing permissions')

@bot.event
async def on_guild_remove(guild: discord.Guild):
    log(f'Left a server: {guild.name} (ID: {guild.id})')
    
    log(f'Removing Database for {guild.name}')
    try:
        os.remove(f'databases/{guild.id}.db')
        os.remove(f'configs/{guild.id}.ini')
    except Exception as e:
        log(e)

async def sync_commands():
    await bot.tree.sync()
    log(f'SYNCED COMMANDS')

@bot.event
async def on_ready():
    log(f'Bot is initializing...')
    
    # sync commands with Discord
    asyncio.create_task(sync_commands())
    
    # start polling EarthMC for server status updates (vote party, etc.)
    log(f'Starting server poll loop...')
    asyncio.create_task(get_server_status_loop(), name="Server Status Thread")
    
    # start checking for old timed messages to delete
    #log(f'Starting old messages deletion loop...')
    #asyncio.create_task(delete_timed_messages_loop(), name="Old Messages Deletion Thread")
    
    # Create SSE listeners for registered users
    log(f'Starting SSE Manager...')
    asyncio.create_task(sse_manager(), name="SSE Manager Thread")
    
    log(f'------ BOT STARTUP COMPLETE ------')


bot.run(os.getenv("DISCORD_TOKEN")) # type: ignore