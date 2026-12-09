# scripts/fix_album_media2.py — оборачиваем файлы в InputMediaPhoto в каталоге радара
import shutil
from pathlib import Path

p = Path("bot/handlers/user.py")
s = p.read_text(encoding="utf-8")

old = "    if media_list: await cb.message.answer_media_group(media_list)"

new = """    if media_list:
        from aiogram.types import InputMediaPhoto
        group = [m if isinstance(m, InputMediaPhoto) else InputMediaPhoto(media=m) for m in media_list]
        await cb.message.answer_media_group(group)"""

if new in s:
    print("уже исправлено")
else:
    assert old in s, "❌ якорь не найден — пришли sed -n '163,167p' bot/handlers/user.py"
    shutil.copy(p, str(p) + ".bak_album")
    p.write_text(s.replace(old, new, 1), encoding="utf-8")
    print("✅ каталог радара исправлен; бэкап bot/handlers/user.py.bak_album")
