"""Сборка DLL с иконками из картинок. Ничего не знает о Telegram."""

import io
import struct
from collections.abc import Iterable

from PIL import Image, ImageOps

ICON_SIZES = (256, 128, 64, 48, 32, 16)

RT_ICON = 3
RT_GROUP_ICON = 14
LANG_EN_US = 0x0409

FILE_ALIGN = 0x200
SECTION_ALIGN = 0x1000
RSRC_RVA = 0x1000
SUBDIR = 0x80000000


def _align(value: int, boundary: int) -> int:
    return (value + boundary - 1) // boundary * boundary


def render_icon(source: bytes) -> list[tuple[int, bytes]]:
    """Картинка (WEBP/PNG/JPEG) -> список (размер, PNG) для всех размеров."""
    with Image.open(io.BytesIO(source)) as img:
        base = ImageOps.pad(
            img.convert("RGBA"),
            (256, 256),
            method=Image.Resampling.LANCZOS,
            color=(0, 0, 0, 0),
        )

    result = []
    for size in ICON_SIZES:
        scaled = base if size == 256 else base.resize((size, size), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        scaled.save(buffer, "PNG")
        result.append((size, buffer.getvalue()))
    return result


def _directory(entries: list[tuple[int, int]]) -> bytes:
    """Каталог ресурсов: заголовок и записи (ID, смещение)."""
    header = struct.pack("<IIHHHH", 0, 0, 0, 0, 0, len(entries))
    return header + b"".join(struct.pack("<II", key, target) for key, target in entries)


def _build_rsrc(types: dict[int, list[tuple[int, bytes]]]) -> bytes:
    """Дерево тип -> ID -> язык -> данные. ID внутри типа идут по возрастанию."""
    count = sum(len(items) for items in types.values())

    # Порядок блоков: корень, каталоги типов, каталоги языков, описания данных, данные
    root_size = 16 + 8 * len(types)
    type_dirs_size = sum(16 + 8 * len(items) for items in types.values())
    lang_start = root_size + type_dirs_size
    entry_start = lang_start + 24 * count
    data_start = entry_start + 16 * count

    root, type_dirs, lang_dirs, data_entries = [], [], [], []
    blobs = bytearray()
    type_offset = root_size
    index = 0

    for type_id, items in types.items():
        root.append((type_id, SUBDIR | type_offset))
        names = []
        for name_id, data in items:
            names.append((name_id, SUBDIR | (lang_start + 24 * index)))
            lang_dirs.append(_directory([(LANG_EN_US, entry_start + 16 * index)]))
            rva = RSRC_RVA + data_start + len(blobs)
            data_entries.append(struct.pack("<IIII", rva, len(data), 0, 0))
            blobs += data
            blobs += bytes(-len(blobs) % 4)
            index += 1
        type_dirs.append(_directory(names))
        type_offset += 16 + 8 * len(items)

    return b"".join([_directory(root), *type_dirs, *lang_dirs, *data_entries, bytes(blobs)])


def _wrap_pe(rsrc: bytes) -> bytes:
    """Минимальная 32-битная DLL с единственной секцией .rsrc."""
    raw_size = _align(len(rsrc), FILE_ALIGN)
    image_size = RSRC_RVA + _align(len(rsrc), SECTION_ALIGN)

    dos = bytearray(64)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 64)

    coff = struct.pack("<HHIIIHH", 0x14C, 1, 0, 0, 0, 224, 0x210E)

    optional = bytearray(224)
    for offset, fmt, value in (
        (0, "H", 0x10B),            # PE32
        (2, "B", 1),                # версия компоновщика
        (8, "I", raw_size),         # размер данных
        (28, "I", 0x10000000),      # базовый адрес
        (32, "I", SECTION_ALIGN),
        (36, "I", FILE_ALIGN),
        (40, "H", 6),               # версия ОС
        (48, "H", 6),               # версия подсистемы
        (56, "I", image_size),
        (60, "I", FILE_ALIGN),      # размер заголовков
        (68, "H", 2),               # подсистема GUI
        (72, "I", 0x100000),        # стек
        (76, "I", 0x1000),
        (80, "I", 0x100000),        # куча
        (84, "I", 0x1000),
        (92, "I", 16),              # число каталогов данных
    ):
        struct.pack_into("<" + fmt, optional, offset, value)
    struct.pack_into("<II", optional, 96 + 2 * 8, RSRC_RVA, len(rsrc))

    section = struct.pack(
        "<8sIIIIIIHHI",
        b".rsrc", len(rsrc), RSRC_RVA, raw_size, FILE_ALIGN, 0, 0, 0, 0, 0x40000040,
    )

    headers = bytes(dos) + b"PE\0\0" + coff + bytes(optional) + section
    return headers.ljust(FILE_ALIGN, b"\0") + rsrc.ljust(raw_size, b"\0")


def build_dll(icons: Iterable[list[tuple[int, bytes]]]) -> bytes:
    """Принимает результаты render_icon, возвращает содержимое DLL."""
    images: list[tuple[int, bytes]] = []
    groups: list[tuple[int, bytes]] = []

    for group_id, icon in enumerate(icons, start=1):
        group = bytearray(struct.pack("<HHH", 0, 1, len(icon)))
        for size, png in icon:
            icon_id = len(images) + 1
            side = size % 256  # 256 записывается как 0
            group += struct.pack("<BBBBHHIH", side, side, 0, 0, 1, 32, len(png), icon_id)
            images.append((icon_id, png))
        groups.append((group_id, bytes(group)))

    if not groups:
        raise ValueError("Нет иконок для сборки")

    return _wrap_pe(_build_rsrc({RT_ICON: images, RT_GROUP_ICON: groups}))