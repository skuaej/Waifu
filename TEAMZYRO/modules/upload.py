# ==========================================
# Telegram channel upload with Bot API image IDs
# The Mini App proxy uses Bot API getFile, so img_url must be
# a Bot API file_id. Keep Pyrogram IDs separately for bot commands.
# ==========================================

import os
import asyncio
import tempfile
from pyrogram import filters
from aiogram.types import FSInputFile
from TEAMZYRO import DATABASE_ID, collection, user_collection, db, rarity_map, ZYRO, bot, require_power
from TEAMZYRO.unit.zyro_rarity import get_event_display

WRONG_FORMAT_TEXT = """Wrong ❌ format...
eg. /upload reply muzan-kibutsuji Demon-slayer 3
eg. /upload reply muzan-kibutsuji Demon-slayer 3 erotic

format:- /upload reply character-name anime-name rarity-number [event-type]
"""


async def find_available_id():
    cursor = collection.find().sort('id', 1)
    ids = []
    async for doc in cursor:
        if 'id' in doc:
            ids.append(int(doc['id']))
    ids.sort()
    for i in range(1, len(ids) + 2):
        if i not in ids:
            return str(i).zfill(2)
    return str(len(ids) + 1).zfill(2)


upload_lock = asyncio.Lock()


@ZYRO.on_message(filters.command(["gupload", "u", "upload"]))
@require_power("add")
async def ul_main(client, message):
    if upload_lock.locked():
        return await message.reply_text("Another upload is in progress. Please wait...")

    async with upload_lock:
        reply = message.reply_to_message
        if not reply or not (reply.photo or reply.document or reply.video):
            return await message.reply_text("Please reply to a photo, document, or video.")

        args = message.text.split()
        if len(args) < 4 or len(args) > 5:
            return await message.reply_text(WRONG_FORMAT_TEXT)

        character_name = args[1].replace('-', ' ').title()
        anime = args[2].replace('-', ' ').title()
        rarity = int(args[3])
        event_type = args[4].replace('-', ' ').upper() if len(args) == 5 else None

        if rarity not in rarity_map:
            return await message.reply_text(f"Invalid rarity. Use 1-{len(rarity_map)}")

        rarity_text = rarity_map[rarity]
        available_id = await find_available_id()
        character = {
            'name': character_name,
            'anime': anime,
            'rarity': rarity_text,
            'id': available_id
        }
        if event_type:
            character['event'] = event_type
            character['type'] = event_type

        processing = await message.reply("Processing...")
        path = await reply.download()

        try:
            actual_chat_id = int(DATABASE_ID) if str(DATABASE_ID).lstrip('-').isdigit() else DATABASE_ID
            caption_lines = [
                f"**Character Name:** {character_name}",
                f"**Anime Name:** {anime}",
                f"**Rarity:** {rarity_text}",
                f"**ID:** {available_id}"
            ]
            if event_type:
                caption_lines.append(f"**Event:** {get_event_display(event_type)}")
            caption = "\n".join(caption_lines)

            if reply.photo or reply.document:
                # Keep the Pyrogram ID for existing bot-side features.
                pyrogram_message = await client.send_photo(
                    chat_id=actual_chat_id, photo=path, caption=caption
                )
                character['pyrogram_img_url'] = (
                    pyrogram_message.photo.file_id if pyrogram_message.photo else None
                )

                # Save a Bot API file_id for the Mini App's /api/image proxy.
                api_message = await bot.send_photo(
                    chat_id=actual_chat_id, photo=FSInputFile(path)
                )
                character['img_url'] = api_message.photo[-1].file_id
                character['img_url_format'] = 'bot_api'

            elif reply.video:
                pyrogram_message = await client.send_video(
                    chat_id=actual_chat_id, video=path, caption=caption
                )
                character['pyrogram_vid_url'] = (
                    pyrogram_message.video.file_id if pyrogram_message.video else None
                )
                api_message = await bot.send_video(
                    chat_id=actual_chat_id, video=FSInputFile(path)
                )
                character['vid_url'] = api_message.video.file_id
                character['vid_url_format'] = 'bot_api'

            await collection.insert_one(character)
            await processing.delete()

            reply_txt = f"➥ **Character ID:** `{available_id}`\n➥ **Rarity:** {rarity_text}"
            if event_type:
                reply_txt += f"\n➥ **Event:** {get_event_display(event_type)}"
            await message.reply_text(reply_txt)

        except Exception as e:
            await processing.edit_text(
                f"Character upload unsuccessful. Error: {str(e)[:300]}"
            )
        finally:
            try:
                os.remove(path)
            except Exception:
                pass


@ZYRO.on_message(filters.command(["fiximages"]))
@require_power("add")
async def migrate_character_images(client, message):
    """Repair one character image from a forwarded channel post.

    Bots cannot read channel history. Forward a channel photo into this chat,
    then reply to that forwarded photo with /fiximages.
    """
    reply = message.reply_to_message
    if not reply or not reply.photo:
        return await message.reply_text(
            "Reply to a forwarded character photo with /fiximages.\n"
            "The forwarded post must keep its caption containing ID: 123 or #123."
        )

    import re

    caption = reply.caption or ""
    candidates = re.findall(
        r"(?:character\\s*)?id\\s*[:#-]?\\s*0*(\\d+)",
        caption,
        flags=re.IGNORECASE
    )
    if not candidates:
        candidates = re.findall(r"#\\s*0*(\\d+)", caption)

    if not candidates:
        return await message.reply_text(
            "I couldn't find a character ID in that post's caption. "
            "The caption needs ID: 123 or #123."
        )

    char_id = candidates[0].lstrip("0") or "0"
    numeric_id = int(char_id)
    doc = await collection.find_one({
        "id": {"$in": [char_id, numeric_id]}
    })
    if not doc:
        return await message.reply_text(
            f"No character with ID {char_id} was found in the catalogue."
        )

    status = await message.reply_text(
        f"Repairing image for character #{char_id}..."
    )
    temp_path = None
    try:
        fd, temp_path = tempfile.mkstemp(prefix="waifu-forward-", suffix=".jpg")
        os.close(fd)
        downloaded = await client.download_media(reply, file_name=temp_path)
        if not downloaded or not os.path.isfile(downloaded):
            raise RuntimeError("Could not download the forwarded photo")

        actual_chat_id = int(DATABASE_ID) if str(DATABASE_ID).lstrip("-").isdigit() else DATABASE_ID
        api_message = await bot.send_photo(
            chat_id=actual_chat_id,
            photo=FSInputFile(downloaded)
        )
        bot_file_id = api_message.photo[-1].file_id

        await collection.update_one(
            {"_id": doc["_id"]},
            {"$set": {
                "img_url": bot_file_id,
                "img_url_format": "bot_api",
                "source_chat_id": (
                    reply.forward_from_chat.id
                    if getattr(reply, "forward_from_chat", None) else None
                ),
                "source_message_id": (
                    reply.forward_from_message_id
                    if getattr(reply, "forward_from_message_id", None) else None
                )
            }}
        )

        await user_collection.update_many(
            {"characters.id": {"$in": [char_id, numeric_id]}},
            {"$set": {
                "characters.$[ch].img_url": bot_file_id,
                "characters.$[ch].img_url_format": "bot_api"
            }},
            array_filters=[{"ch.id": {"$in": [char_id, numeric_id]}}]
        )
        await db["p2p_listings"].update_many(
            {"character.id": {"$in": [char_id, numeric_id]}},
            {"$set": {
                "character.img_url": bot_file_id,
                "character.img_url_format": "bot_api"
            }}
        )

        await status.edit_text(
            f"Image repaired successfully for character #{char_id} "
            f"({doc.get('name', 'Unknown')})."
        )
    except Exception as exc:
        await status.edit_text(
            f"Could not repair character #{char_id}. Error: {str(exc)[:250]}"
        )
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
