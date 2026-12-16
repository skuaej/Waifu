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
from TEAMZYRO import DATABASE_ID, ALT_DATABASE_ID, collection, user_collection, db, rarity_map, ZYRO, bot, require_power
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
        is_image_document = bool(
            reply and reply.document
            and (reply.document.mime_type or "").startswith("image/")
        )
        if not reply or not (reply.photo or is_image_document or reply.video):
            return await message.reply_text(
                "Please reply to a photo, image document, or video."
            )

        args = message.text.split()
        if len(args) < 4 or len(args) > 5:
            return await message.reply_text(WRONG_FORMAT_TEXT)

        try:
            rarity = int(args[3])
        except (TypeError, ValueError):
            return await message.reply_text(WRONG_FORMAT_TEXT)

        if rarity not in rarity_map:
            return await message.reply_text(f"Invalid rarity. Use 1-{len(rarity_map)}")

        character_name = args[1].replace("-", " ").title()
        anime = args[2].replace("-", " ").title()
        event_type = args[4].replace("-", " ").upper() if len(args) == 5 else None
        rarity_text = rarity_map[rarity]
        available_id = await find_available_id()

        character = {
            "name": character_name,
            "anime": anime,
            "rarity": rarity_text,
            "id": available_id
        }
        if event_type:
            character["event"] = event_type
            character["type"] = event_type

        processing = await message.reply("Processing and saving the canonical image...")
        path = None
        try:
            path = await reply.download()
            if not path or not os.path.isfile(path):
                raise RuntimeError("Telegram could not download the replied media.")

            main_chat_id = (
                int(DATABASE_ID)
                if str(DATABASE_ID).lstrip("-").isdigit()
                else DATABASE_ID
            )
            caption_lines = [
                f"**Character Name:** {character_name}",
                f"**Anime Name:** {anime}",
                f"**Rarity:** {rarity_text}",
                f"**ID:** {available_id}"
            ]
            if event_type:
                caption_lines.append(f"**Event:** {get_event_display(event_type)}")
            caption = "\n".join(caption_lines)

            if reply.video:
                api_message = await bot.send_video(
                    chat_id=main_chat_id,
                    video=FSInputFile(path),
                    caption=caption
                )
                character["vid_url"] = api_message.video.file_id
                character["vid_url_format"] = "bot_api"

                try:
                    pyrogram_message = await client.send_video(
                        chat_id=main_chat_id, video=path, caption=caption
                    )
                    if pyrogram_message.video:
                        character["pyrogram_vid_url"] = pyrogram_message.video.file_id
                except Exception:
                    pass

                if ALT_DATABASE_ID:
                    try:
                        alt_chat_id = (
                            int(ALT_DATABASE_ID)
                            if str(ALT_DATABASE_ID).lstrip("-").isdigit()
                            else ALT_DATABASE_ID
                        )
                        await bot.send_video(
                            chat_id=alt_chat_id, video=FSInputFile(path), caption=caption
                        )
                    except Exception:
                        pass
            else:
                # The Bot API file_id is canonical for the Mini App proxy.
                api_message = await bot.send_photo(
                    chat_id=main_chat_id,
                    photo=FSInputFile(path),
                    caption=caption
                )
                character["img_url"] = api_message.photo[-1].file_id
                character["img_url_format"] = "bot_api"

                try:
                    pyrogram_message = await client.send_photo(
                        chat_id=main_chat_id, photo=path, caption=caption
                    )
                    if pyrogram_message.photo:
                        character["pyrogram_img_url"] = pyrogram_message.photo.file_id
                except Exception:
                    pass

                # Archive failure must not block the canonical image/catalogue save.
                if ALT_DATABASE_ID:
                    try:
                        alt_chat_id = (
                            int(ALT_DATABASE_ID)
                            if str(ALT_DATABASE_ID).lstrip("-").isdigit()
                            else ALT_DATABASE_ID
                        )
                        await bot.send_photo(
                            chat_id=alt_chat_id, photo=FSInputFile(path), caption=caption
                        )
                    except Exception:
                        pass

            await collection.insert_one(character)
            await processing.delete()

            reply_txt = (
                f"➥ **Character ID:** {available_id}\n"
                f"➥ **Rarity:** {rarity_text}\n"
                "➥ **Image:** Automatically saved in Bot API format"
            )
            if event_type:
                reply_txt += f"\n➥ **Event:** {get_event_display(event_type)}"
            await message.reply_text(reply_txt)

        except Exception as exc:
            await processing.edit_text(
                f"Character upload unsuccessful. Error: {str(exc)[:300]}"
            )
        finally:
            if path and os.path.isfile(path):
                try:
                    os.remove(path)
                except OSError:
                    pass


@ZYRO.on_message(filters.command(["fiximages"]))
@require_power("add")
async def migrate_character_images(client, message):
    """Use a forwarded Slice DB photo to repair the catalogue and archive a copy."""
    import re

    # The forwarded photo + /fiximages must be posted in the main Slice DB group.
    main_chat_id = int(DATABASE_ID) if str(DATABASE_ID).lstrip("-").isdigit() else DATABASE_ID
    if str(message.chat.id) != str(main_chat_id):
        return await message.reply_text(
            "Run /fiximages in the main Slice DB group configured as DATABASE_ID."
        )

    reply = message.reply_to_message
    if not reply or not reply.photo:
        return await message.reply_text(
            "Forward a character photo with its original caption into this group, "
            "then reply to that photo with /fiximages."
        )

    caption = reply.caption or ""
    candidates = re.findall(
        r"(?:character\s*)?id\s*[:#-]?\s*0*(\d+)",
        caption,
        flags=re.IGNORECASE
    )
    if not candidates:
        candidates = re.findall(r"#\s*0*(\d+)", caption)
    if not candidates:
        return await message.reply_text(
            "Character ID not found. The forwarded caption must contain ID: 123 or #123."
        )

    char_id = candidates[0].lstrip("0") or "0"
    numeric_id = int(char_id)
    doc = await collection.find_one({"id": {"$in": [char_id, numeric_id]}})
    if not doc:
        return await message.reply_text(f"Character #{char_id} was not found in the catalogue.")

    status = await message.reply_text(f"Repairing character #{char_id}...")
    temp_path = None
    try:
        fd, temp_path = tempfile.mkstemp(prefix="waifu-fix-", suffix=".jpg")
        os.close(fd)
        downloaded = await client.download_media(reply, file_name=temp_path)
        if not downloaded or not os.path.isfile(downloaded):
            raise RuntimeError("Could not download forwarded photo")

        # Main DB group is the canonical image source used by the Mini App.
        main_id = int(DATABASE_ID) if str(DATABASE_ID).lstrip("-").isdigit() else DATABASE_ID
        main_copy = await bot.send_photo(
            chat_id=main_id,
            photo=FSInputFile(downloaded),
            caption=f"Character ID: {char_id} | {doc.get('name', 'Unknown')}"
        )
        bot_file_id = main_copy.photo[-1].file_id

        # ALT_DATABASE_ID is archive-only: save a duplicate, but do not use
        # its file_id for the Mini App image URL.
        if ALT_DATABASE_ID:
            alt_id = int(ALT_DATABASE_ID) if str(ALT_DATABASE_ID).lstrip("-").isdigit() else ALT_DATABASE_ID
            await bot.send_photo(
                chat_id=alt_id,
                photo=FSInputFile(downloaded),
                caption=f"Character ID: {char_id} | {doc.get('name', 'Unknown')}"
            )

        await collection.update_one(
            {"_id": doc["_id"]},
            {"$set": {
                "img_url": bot_file_id,
                "img_url_format": "bot_api",
                "source_chat_id": reply.forward_from_chat.id if getattr(reply, "forward_from_chat", None) else None,
                "source_message_id": reply.forward_from_message_id if getattr(reply, "forward_from_message_id", None) else None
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
        # Listings may identify the character by char_id even when the
        # embedded character snapshot has no character.id field.
        # Match normal and zero-padded IDs because older listings may store "027".
        padded_id_pattern = r"^0*" + re.escape(char_id) + r"$"
        listing_result = await db["p2p_listings"].update_many(
            {"$or": [
                {"char_id": {"$in": [char_id, numeric_id]}},
                {"char_id": {"$regex": padded_id_pattern}},
                {"character.id": {"$in": [char_id, numeric_id]}},
                {"character.id": {"$regex": padded_id_pattern}}
            ]},
            {"$set": {
                "character.img_url": bot_file_id,
                "character.img_url_format": "bot_api",
                "character.pyrogram_img_url": doc.get("pyrogram_img_url")
            }}
        )
        await status.edit_text(
            f"Repaired catalogue image for #{char_id} ({doc.get('name', 'Unknown')}). "
            f"Marketplace listings matched: {listing_result.matched_count}; "
            f"updated: {listing_result.modified_count}. "
            + ("Alternate-channel copy saved." if ALT_DATABASE_ID else "Set ALT_DATABASE_ID to save an alternate copy.")
        )
    except Exception as exc:
        await status.edit_text(f"Could not repair character #{char_id}: {str(exc)[:250]}")
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
