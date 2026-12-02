"""Userbot service — Pyrogram-based publisher for Telegram Premium emoji support."""
import io
import logging
from typing import Optional

logger = logging.getLogger(__name__)

try:
    from pyrogram import Client, enums
    from pyrogram.errors import SessionPasswordNeeded
    PYROGRAM_AVAILABLE = True
except ImportError:
    PYROGRAM_AVAILABLE = False
    logger.warning("pyrogram not installed — userbot features disabled")


# Pending auth state: user_id → (client, phone, phone_code_hash)
_pending_auth: dict[int, tuple] = {}


def _get_api_credentials() -> tuple[Optional[int], Optional[str]]:
    try:
        from app.config.settings import settings
        if settings.telegram_api_id and settings.telegram_api_hash:
            return int(settings.telegram_api_id), settings.telegram_api_hash
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
    return None, None


async def start_auth(user_id: int, phone: str) -> Optional[str]:
    """Initiates Pyrogram auth. Returns phone_code_hash on success, None on error."""
    if not PYROGRAM_AVAILABLE:
        return None
    api_id, api_hash = _get_api_credentials()
    if not api_id:
        return None
    # Cancel any existing pending auth
    await cancel_auth(user_id)
    try:
        client = Client(f"ub_{user_id}", api_id=api_id, api_hash=api_hash, in_memory=True)
        await client.connect()
        sent = await client.send_code(phone)
        _pending_auth[user_id] = (client, phone, sent.phone_code_hash)
        return sent.phone_code_hash
    except Exception as e:
        logger.error(f"Userbot start_auth failed for user {user_id}: {e}")
        return None


async def confirm_code(user_id: int, code: str) -> tuple[Optional[str], bool]:
    """Confirm OTP code. Returns (session_string, needs_2fa)."""
    if user_id not in _pending_auth:
        return None, False
    client, phone, phone_code_hash = _pending_auth[user_id]
    try:
        await client.sign_in(phone, phone_code_hash, code)
        session = await client.export_session_string()
        await client.disconnect()
        del _pending_auth[user_id]
        return session, False
    except SessionPasswordNeeded:
        return None, True
    except Exception as e:
        logger.error(f"Userbot confirm_code failed for user {user_id}: {e}")
        try:
            await client.disconnect()
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
        _pending_auth.pop(user_id, None)
        return None, False


async def confirm_password(user_id: int, password: str) -> Optional[str]:
    """Complete 2FA. Returns session_string or None."""
    if user_id not in _pending_auth:
        return None
    client = _pending_auth[user_id][0]
    try:
        await client.check_password(password)
        session = await client.export_session_string()
        await client.disconnect()
        del _pending_auth[user_id]
        return session
    except Exception as e:
        logger.error(f"Userbot confirm_password failed for user {user_id}: {e}")
        try:
            await client.disconnect()
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
        _pending_auth.pop(user_id, None)
        return None


async def cancel_auth(user_id: int) -> None:
    """Cancel pending auth and cleanup."""
    if user_id in _pending_auth:
        client = _pending_auth[user_id][0]
        try:
            await client.disconnect()
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
        del _pending_auth[user_id]


async def send_via_userbot(
    session_string: str,
    channel: str,
    text: str,
    photo_bytes: Optional[bytes] = None,
    media_type: str = "photo",
) -> Optional[int]:
    """
    Send a post via userbot. Returns Telegram message_id on success, None on failure.
    Supports HTML parse mode and all media types.
    """
    if not PYROGRAM_AVAILABLE:
        return None
    api_id, api_hash = _get_api_credentials()
    if not api_id:
        return None
    try:
        client = Client("ub", api_id=api_id, api_hash=api_hash, session_string=session_string)
        async with client:
            if photo_bytes:
                media_io = io.BytesIO(photo_bytes)
                if media_type == "video":
                    msg = await client.send_video(
                        channel, media_io, caption=text,
                        parse_mode=enums.ParseMode.HTML,
                    )
                elif media_type == "animation":
                    msg = await client.send_animation(
                        channel, media_io, caption=text,
                        parse_mode=enums.ParseMode.HTML,
                    )
                else:
                    msg = await client.send_photo(
                        channel, media_io, caption=text,
                        parse_mode=enums.ParseMode.HTML,
                    )
            else:
                msg = await client.send_message(
                    channel, text,
                    parse_mode=enums.ParseMode.HTML,
                    disable_web_page_preview=True,
                )
        return msg.id
    except Exception as e:
        logger.error(f"Userbot send failed to {channel}: {e}")
        return None


def is_available() -> bool:
    """Returns True if Pyrogram is installed and API credentials are configured."""
    if not PYROGRAM_AVAILABLE:
        return False
    api_id, api_hash = _get_api_credentials()
    return bool(api_id and api_hash)
