# scripts/fix_album_media.py — оборачиваем файлы в InputMediaPhoto перед send_media_group
import shutil
from pathlib import Path

p = Path("bot/sender.py")
s = p.read_text(encoding="utf-8")

old = """    album = await media.build_album(items)
    if album:
        await bot.send_media_group(uid, album)"""

new = """    album = await media.build_album(items)
    if album:
        from aiogram.types import InputMediaPhoto
        group = [m if isinstance(m, InputMediaPhoto) else InputMediaPhoto(media=m) for m in album]
        await bot.send_media_group(uid, group)"""

if new in s:
    print("уже исправлено")
else:
    assert old in s, "❌ якорь не найден — пришли grep -n 'build_album' -A 3 bot/sender.py"
    shutil.copy(p, str(p) + ".bak_album")
    p.write_text(s.replace(old, new, 1), encoding="utf-8")
    print("✅ альбом исправлен; бэкап bot/sender.py.bak_album")
