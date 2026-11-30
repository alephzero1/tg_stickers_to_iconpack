import os
import shutil
import logging
import asyncio
import struct
import pefile

from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import FSInputFile
from PIL import Image

 
import uuid
from dotenv import load_dotenv
load_dotenv()

BOT_TOKEN = str(os.getenv("BOT_TOKEN")) # TG токен

logging.basicConfig(level=logging.INFO)
bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

def convert_webp_to_png(webp_path: str, png_path: str) -> bool:
    try:
        with Image.open(webp_path) as img:
            img.save(png_path, "PNG")
        return True
    except Exception as e:
        logging.error(f"Ошибка конвертации WEBP->PNG: {e}")
        return False

def convert_png_to_ico(png_path: str, ico_path: str) -> bool:
    try:
        with Image.open(png_path) as img:
            sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
            img.save(ico_path, format='ICO', sizes=sizes)
        return True
    except Exception as e:
        logging.error(f"Ошибка конвертации PNG->ICO: {e}")
        return False

def create_dll_from_icons(icons_dir: str, dll_path: str) -> bool:
    try:
        icons_files = [f for f in os.listdir(icons_dir) if f.lower().endswith('.ico')]
        icons_files.sort(key=lambda x: int(x.split('_')[1].split('.')[0]))
    except Exception as e:
        logging.error(f"Ошибка сортировки ICO: {e}")
        return False

    if not icons_files:
        logging.error("Нет ICO-файлов для добавления.")
        return False

    icon_groups = []  # Каждая группа = один оригинальный .ico
    global_icon_id = 1

    for i, ico_name in enumerate(icons_files):
        ico_path = os.path.join(icons_dir, ico_name)
        try:
            with open(ico_path, 'rb') as f:
                ico_data = f.read()

            if len(ico_data) < 6:
                continue
            reserved, icontype, count = struct.unpack('<HHH', ico_data[:6])
            if reserved != 0 or icontype != 1:
                continue

            images = []
            offset = 6
            for j in range(count):
                if offset + 16 > len(ico_data):
                    break
                width, height, colors, reserved_byte, planes, bit_count, bytes_in_res, image_offset = struct.unpack(
                    '<BBBBHHII', ico_data[offset:offset + 16])

                width = width if width != 0 else 256
                height = height if height != 0 else 256

                if image_offset + bytes_in_res > len(ico_data):
                    break

                image_data = ico_data[image_offset:image_offset + bytes_in_res]
                images.append({
                    'width': width,
                    'height': height,
                    'colors': colors,
                    'planes': planes,
                    'bit_count': bit_count,
                    'bytes_in_res': bytes_in_res,
                    'icon_id': global_icon_id,
                    'data': image_data,
                })
                global_icon_id += 1
                offset += 16

            if images:
                icon_groups.append({'group_id': i + 1, 'images': images})
        except Exception as e:
            logging.error(f"Ошибка чтения {ico_name}: {e}")
            continue

    if not icon_groups:
        logging.error("Не удалось извлечь иконки из ICO.")
        return False

    RT_ICON = 3
    RT_GROUP_ICON = 14
    num_icons = sum(len(g['images']) for g in icon_groups)
    num_groups = len(icon_groups)

    # --- Расчёт размеров дерева ресурсов ---
    size_root = 16 + 2 * 8  # root dir + RT_ICON + RT_GROUP_ICON entries
    size_rt_icon = 16 + num_icons * 8 + num_icons * (16 + 8) + num_icons * 16
    size_rt_group = 16 + num_groups * 8 + num_groups * (16 + 8) + num_groups * 16

    header_size = (size_root + size_rt_icon + size_rt_group + 3) & ~3
    raw_data_offset = header_size
    # --- Размещение сырых данных ---
    current_raw = 0
    for g in icon_groups:
        for img in g['images']:
            img['data_offset'] = current_raw
            current_raw += len(img['data'])
            pad = (4 - (current_raw % 4)) % 4
            current_raw += pad

    group_data_map = {}
    for g in icon_groups:
        group_data = struct.pack('<HHH', 0, 1, len(g['images']))
        for img in g['images']:
            group_data += struct.pack('<BBBBHHIH',
                                      img['width'] if img['width'] != 256 else 0,
                                      img['height'] if img['height'] != 256 else 0,
                                      img['colors'], 0,
                                      img['planes'], img['bit_count'],
                                      img['bytes_in_res'], img['icon_id'])
        group_data_map[g['group_id']] = {
            'offset': current_raw,
            'size': len(group_data),
            'data': group_data
        }
        current_raw += len(group_data)
        pad = (4 - (current_raw % 4)) % 4
        current_raw += pad

    rsrc_section_size = raw_data_offset + current_raw
    rsrc_va = 0x1000

    # --- Сборка секции .rsrc ---
    rsrc = bytearray(rsrc_section_size)

    def write_dir(buf, off, ids=0):
        struct.pack_into('<IIHHHH', buf, off, 0, 0, 0, 0, 0, ids)

    def write_entry(buf, off, name, is_dir, target):
        flag = 0x80000000 if is_dir else 0
        struct.pack_into('<II', buf, off, name, flag | target)

    def write_data_entry(buf, off, rva, size, codepage=0):
        struct.pack_into('<IIII', buf, off, rva, size, codepage, 0)

    # Root
    write_dir(rsrc, 0, ids=2)
    write_entry(rsrc, 16, RT_ICON, True, size_root)
    write_entry(rsrc, 24, RT_GROUP_ICON, True, size_root + size_rt_icon)

    # RT_ICON branch
    rt_icon_base = size_root
    write_dir(rsrc, rt_icon_base, ids=num_icons)
    rt_icon_entry_off = rt_icon_base + 16
    rt_icon_lang_base = rt_icon_base + 16 + num_icons * 8
    rt_icon_data_base = rt_icon_lang_base + num_icons * 24

    icon_idx = 0
    for g in icon_groups:
        for img in g['images']:
            entry_off = rt_icon_entry_off + icon_idx * 8
            lang_dir_off = rt_icon_lang_base + icon_idx * 24
            data_entry_off = rt_icon_data_base + icon_idx * 16

            write_entry(rsrc, entry_off, img['icon_id'], True, lang_dir_off)
            write_dir(rsrc, lang_dir_off, ids=1)
            write_entry(rsrc, lang_dir_off + 16, 0x0409, False, data_entry_off)

            data_rva = rsrc_va + raw_data_offset + img['data_offset']
            write_data_entry(rsrc, data_entry_off, data_rva, len(img['data']))
            icon_idx += 1

    # RT_GROUP_ICON branch
    rt_group_base = size_root + size_rt_icon
    write_dir(rsrc, rt_group_base, ids=num_groups)
    rt_group_entry_off = rt_group_base + 16
    rt_group_lang_base = rt_group_base + 16 + num_groups * 8
    rt_group_data_base = rt_group_lang_base + num_groups * 24

    for gi, g in enumerate(icon_groups):
        entry_off = rt_group_entry_off + gi * 8
        lang_dir_off = rt_group_lang_base + gi * 24
        data_entry_off = rt_group_data_base + gi * 16

        write_entry(rsrc, entry_off, g['group_id'], True, lang_dir_off)
        write_dir(rsrc, lang_dir_off, ids=1)
        write_entry(rsrc, lang_dir_off + 16, 0x0409, False, data_entry_off)

        ginfo = group_data_map[g['group_id']]
        data_rva = rsrc_va + raw_data_offset + ginfo['offset']
        write_data_entry(rsrc, data_entry_off, data_rva, ginfo['size'])

    # Пишем сырые данные
    for g in icon_groups:
        for img in g['images']:
            off = raw_data_offset + img['data_offset']
            rsrc[off:off + len(img['data'])] = img['data']

    for g in icon_groups:
        ginfo = group_data_map[g['group_id']]
        off = raw_data_offset + ginfo['offset']
        rsrc[off:off + ginfo['size']] = ginfo['data']

    # --- Сборка PE32 заголовка ---
    file_align = 0x200
    sect_align = 0x1000
    rsrc_raw_size = (len(rsrc) + file_align - 1) // file_align * file_align
    image_size = rsrc_va + (len(rsrc) + sect_align - 1) // sect_align * sect_align

    pe_data = bytearray()

    # DOS Header
    dos = bytearray(64)
    dos[0:2] = b'MZ'
    struct.pack_into('<I', dos, 0x3C, 64)
    pe_data.extend(dos)

    # PE Signature
    pe_data.extend(b'PE\x00\x00')

    # COFF Header
    coff = struct.pack('<HHIIIHH',
                       0x14c, 1, 0, 0, 0, 224, 0x210E)
    pe_data.extend(coff)

    # Optional Header
    opt = bytearray(224)
    struct.pack_into('<H', opt, 0, 0x10b)
    opt[2] = 1
    struct.pack_into('<I', opt, 4, 0)
    struct.pack_into('<I', opt, 8, rsrc_raw_size)
    struct.pack_into('<I', opt, 12, 0)
    struct.pack_into('<I', opt, 16, 0)
    struct.pack_into('<I', opt, 20, 0)
    struct.pack_into('<I', opt, 24, 0)
    struct.pack_into('<I', opt, 28, 0x10000000)
    struct.pack_into('<I', opt, 32, sect_align)
    struct.pack_into('<I', opt, 36, file_align)
    struct.pack_into('<H', opt, 40, 6)
    struct.pack_into('<H', opt, 42, 0)
    struct.pack_into('<H', opt, 44, 0)
    struct.pack_into('<H', opt, 46, 0)
    struct.pack_into('<H', opt, 48, 6)
    struct.pack_into('<H', opt, 50, 0)
    struct.pack_into('<I', opt, 52, 0)
    struct.pack_into('<I', opt, 56, image_size)
    struct.pack_into('<I', opt, 60, file_align)
    struct.pack_into('<I', opt, 64, 0)
    struct.pack_into('<H', opt, 68, 2)
    struct.pack_into('<H', opt, 70, 0)
    struct.pack_into('<I', opt, 72, 0x100000)
    struct.pack_into('<I', opt, 76, 0x1000)
    struct.pack_into('<I', opt, 80, 0x100000)
    struct.pack_into('<I', opt, 84, 0x1000)
    struct.pack_into('<I', opt, 88, 0)
    struct.pack_into('<I', opt, 92, 16)
    struct.pack_into('<II', opt, 96 + 2 * 8, rsrc_va, len(rsrc))
    pe_data.extend(opt)

    # Section Header .rsrc
    sh = bytearray(40)
    sh[0:8] = b'.rsrc\x00\x00\x00'
    struct.pack_into('<IIIIIIHHI', sh, 8,
                     len(rsrc), rsrc_va, rsrc_raw_size, file_align,
                     0, 0, 0, 0, 0x40000040)
    pe_data.extend(sh)

    while len(pe_data) < file_align:
        pe_data.append(0)

    pe_data.extend(rsrc)
    while len(pe_data) % file_align:
        pe_data.append(0)

    try:
        with open(dll_path, 'wb') as f:
            f.write(pe_data)
    except Exception as e:
        logging.error(f"Ошибка записи DLL: {e}")
        return False

    # Пересчёт checksum через pefile для максимальной валидности
    try:
        pe = pefile.PE(dll_path)
        header = pe.OPTIONAL_HEADER
        assert header is not None
        setattr(header, "CheckSum", pe.generate_checksum)
        pe.write(dll_path)
        pe.close()
    except Exception as e:
        logging.warning(f"Не удалось пересчитать checksum: {e}")

    logging.info(f"DLL создан: {dll_path} ({num_groups} групп, {num_icons} иконок)")
    return True


def cleanup_directory(directory: str):
    if os.path.exists(directory):
        shutil.rmtree(directory)
        logging.info(f"Временная папка {directory} удалена.")


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    await message.answer(
        "Привет! Я бот для конвертации Telegram-стикерпаков в иконки Windows.\n\n"
        "Просто отправь мне **ссылку** на стикерпак (например, `AnimatedStickersPack`), и я:\n"
        "1. Скачаю стикеры\n"
        "2. Конвертирую их в ICO\n"
        "3. Упакую в DLL-файл`\n"
        "4. Пришлю готовую библиотеку.\n\n"
        "⚠️ Размер итогового файла не должен превышать 50 МБ."
    )

@dp.message()
async def handle_sticker_pack(message: types.Message):
    if message.text is None or message.from_user is None: 
        await message.answer("Пришлите ссылку на стикерпак текстом")
        return
    
    to_parse = message.text.strip()
    pack_name = to_parse.strip().rstrip('/').split('/')[-1]
    user_id = message.from_user.id
    temp_dir = f"temp_{user_id}_{uuid.uuid4().hex}" # Уникальная папка

    status_msg = await message.answer(f"🔍 Получаю стикерпак `{pack_name}`...")

    # 1. Поиск стикерпака
    try:
        sticker_set = await bot.get_sticker_set(pack_name)
    except Exception:
        await status_msg.edit_text(f"❌ Стикерпак `{pack_name}` не найден. Проверьте название.")
        return

    if not sticker_set.stickers:
        await status_msg.edit_text("❌ В этом стикерпаке нет стикеров.")
        return

    os.makedirs(temp_dir, exist_ok=True)
    await status_msg.edit_text(f"📦 Найдено {len(sticker_set.stickers)} стикеров. Обрабатываю...")

    # 2. Обработка стикеров
    for i, sticker in enumerate(sticker_set.stickers):
        if i % 5 == 0: # Обновляем инфу каждые 5 стикеров
            await status_msg.edit_text(f"🔄 Обработка: {i}/{len(sticker_set.stickers)}")
        file_info = await bot.get_file(sticker.file_id)
        webp_path = os.path.join(temp_dir, f"sticker_{i}.webp")
        await bot.download_file(str(file_info.file_path), destination=webp_path)
        # Конвертируем в PNG
        png_path = os.path.join(temp_dir, f"sticker_{i}.png")
        if not convert_webp_to_png(webp_path, png_path):
            await status_msg.edit_text(f"❌ Ошибка конвертации стикера {i+1}.")
            cleanup_directory(temp_dir)
            return
        # Конвертируем в ICO
        ico_path = os.path.join(temp_dir, f"sticker_{i}.ico")
        if not convert_png_to_ico(png_path, ico_path):
            await status_msg.edit_text(f"❌ Ошибка конвертации стикера {i+1} в ICO.")
            cleanup_directory(temp_dir)
            return

        # Удаляем временные файлы
        os.remove(webp_path)
        os.remove(png_path)

    await status_msg.edit_text(f"✅ Сконвертировано {len(sticker_set.stickers)} иконок. Создаю DLL...")

    # 3. Создаём DLL
    dll_name = f"{pack_name}.dll"
    dll_path = os.path.join(temp_dir, dll_name)

    if not create_dll_from_icons(temp_dir, dll_path):
        await status_msg.edit_text("❌ Ошибка при создании DLL.")
        cleanup_directory(temp_dir)
        return

    await status_msg.edit_text("📤 Отправляю DLL...")

    # 4. Отправляем результат
    try:
        document = FSInputFile(dll_path, filename=dll_name)
        await message.answer_document(
            document=document,
            caption=f"✅ Готово! DLL для `{pack_name}` содержит {len(sticker_set.stickers)} иконок.\n\n"
                    "**Как использовать:**\n"
                    "1. Скопируйте файл в удобное место.\n"
                    "2. В свойствах папки → 'Настройка' → 'Сменить иконку' → 'Обзор'.\n"
                    "3. Выберите этот DLL и укажите номер иконки (1, 2, 3...)."
        )
    except Exception as e:
        await status_msg.edit_text(f"❌ Ошибка отправки: {e}. Возможно, файл слишком большой.")
        logging.error(f"Ошибка отправки: {e}")

    # 5. Очистка
    cleanup_directory(temp_dir)
    await status_msg.delete()

async def main():
    logging.info("Бот запущен...")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())