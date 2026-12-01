import asyncio
import logging
import os
import re

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from dotenv import load_dotenv

from dll_builder import build_dll, render_icon

load_dotenv()
logging.basicConfig(level=logging.INFO)

MAX_DLL_SIZE = 50 * 1024 * 1024  # лимит Telegram на отправку файла ботом
PACK_RE = re.compile(
    r"(?:(?:https?://)?t\.me/(?:addstickers|addemoji)/)?([A-Za-z0-9_]{1,64})/?(?:\?\S*)?"
)

dp = Dispatcher()
build_lock = asyncio.Semaphore(1)  # одна сборка за раз, остальные ждут


def parse_pack_name(text: str) -> str | None:
    match = PACK_RE.fullmatch(text.strip())
    return match.group(1) if match else None


async def download_icon(bot: Bot, sticker: types.Sticker) -> list[tuple[int, bytes]] | None:
    """Скачивает стикер (или его превью) и готовит иконку. None, если не вышло."""
    source: types.Sticker | types.PhotoSize | None = sticker
    if sticker.is_animated or sticker.is_video:
        source = sticker.thumbnail
    if source is None:
        return None

    try:
        buffer = await bot.download(source.file_id)
        if buffer is None:
            return None
        # Pillow работает в отдельном потоке, чтобы бот не "зависал"
        return await asyncio.to_thread(render_icon, buffer.read())
    except Exception:
        logging.exception("Не удалось обработать стикер %s", sticker.file_unique_id)
        return None


async def send_pack_dll(bot: Bot, message: types.Message, pack_name: str) -> None:
    status = await message.answer("⏳ В очереди...")

    async with build_lock:
        try:
            await status.edit_text(f"🔍 Получаю стикерпак {pack_name}...")
            try:
                stickers = (await bot.get_sticker_set(pack_name)).stickers
            except Exception:
                logging.exception("Не удалось получить стикерпак %s", pack_name)
                await status.edit_text(f"❌ Не получилось найти стикерпак {pack_name}.")
                return

            icons = []
            for number, sticker in enumerate(stickers):
                if number % 10 == 0:
                    await status.edit_text(f"🔄 Обработка: {number}/{len(stickers)}")
                icon = await download_icon(bot, sticker)
                if icon:
                    icons.append(icon)

            if not icons:
                await status.edit_text("❌ Не удалось обработать ни одного стикера.")
                return

            await status.edit_text("🛠 Создаю DLL...")
            dll = await asyncio.to_thread(build_dll, icons)
            if len(dll) > MAX_DLL_SIZE:
                await status.edit_text("❌ DLL получилась больше 50 МБ.")
                return

            caption = f"✅ Готово! Иконок в DLL: {len(icons)}."
            skipped = len(stickers) - len(icons)
            if skipped:
                caption += f"\nПропущено стикеров: {skipped}."
            caption += (
                "\n\nСвойства папки или ярлыка → «Сменить значок» → «Обзор» → "
                "выберите этот файл."
            )
            await message.answer_document(
                types.BufferedInputFile(dll, filename=f"{pack_name}.dll"),
                caption=caption,
            )
            await status.delete()
        except Exception:
            logging.exception("Ошибка при сборке %s", pack_name)
            await status.edit_text("❌ Что-то пошло не так. Попробуйте ещё раз.")


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer(
        "Привет! Я превращаю стикерпаки Telegram в DLL с иконками Windows.\n\n"
        "Пришлите ссылку на стикерпак, его название или любой стикер из него.\n"
        "Для анимированных и видеостикеров берётся статичное превью."
    )


@dp.message(F.sticker)
async def handle_sticker(message: types.Message):
    sticker = message.sticker
    if sticker is None or sticker.set_name is None:
        await message.reply("Этот стикер не входит ни в один стикерпак.")
        return

    keyboard = types.InlineKeyboardMarkup(
        inline_keyboard=[[types.InlineKeyboardButton(text="Собрать DLL", callback_data="build")]]
    )
    # reply, а не answer: по нажатию кнопки возьмём стикер из исходного сообщения
    await message.reply(
        f"Стикерпак: https://t.me/addstickers/{sticker.set_name}", reply_markup=keyboard
    )


@dp.callback_query(F.data == "build")
async def handle_build_button(callback: types.CallbackQuery, bot: Bot):
    message = callback.message
    original = message.reply_to_message if isinstance(message, types.Message) else None
    if (
        not isinstance(message, types.Message)
        or original is None
        or original.sticker is None
        or original.sticker.set_name is None
    ):
        await callback.answer("Пришлите стикер ещё раз.", show_alert=True)
        return

    await callback.answer()
    await message.edit_reply_markup(reply_markup=None)  # защита от повторного нажатия
    await send_pack_dll(bot, message, original.sticker.set_name)


@dp.message(F.text)
async def handle_link(message: types.Message, bot: Bot):
    pack_name = parse_pack_name(message.text or "")
    if pack_name is None:
        await message.answer("Пришлите ссылку на стикерпак, его название или стикер.")
        return
    await send_pack_dll(bot, message, pack_name)


@dp.message()
async def handle_other(message: types.Message):
    await message.answer("Пришлите ссылку на стикерпак или стикер.")


async def main():
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("Не задан BOT_TOKEN в .env")
    logging.info("Бот запущен...")
    await dp.start_polling(Bot(token=token))


if __name__ == "__main__":
    asyncio.run(main())