import asyncio
import hashlib
import html
import os
import re

import requests
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler,
                          ContextTypes, MessageHandler, filters)

API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "FreeMediaTelegramBot/1.0 (personal project)"}
LIMIT = 49 * 1024 * 1024


def clean(value):
    return html.unescape(re.sub(r"<[^>]+>", "", value or "")).strip()


def search(query):
    params = {"action": "query", "format": "json", "generator": "search",
              "gsrsearch": query, "gsrnamespace": 6, "gsrlimit": 20,
              "prop": "imageinfo", "iiprop": "url|size|extmetadata"}
    r = requests.get(API, params=params, headers=HEADERS, timeout=30)
    r.raise_for_status()
    pages = r.json().get("query", {}).get("pages", {}).values()
    items = []
    for page in sorted(pages, key=lambda p: p.get("index", 0)):
        info = page.get("imageinfo", [{}])[0]
        if not info.get("url") or info.get("size", 0) > LIMIT:
            continue
        meta = info.get("extmetadata", {})
        get = lambda key: clean(meta.get(key, {}).get("value"))
        items.append({
            "title": page["title"].removeprefix("File:"),
            "url": info["url"],
            "page": info.get("descriptionurl", ""),
            "license": get("LicenseShortName") or "см. страницу файла",
            "author": get("Artist") or "см. страницу файла",
        })
    return items[:8]


def fetch(url):
    with requests.get(url, headers=HEADERS, stream=True, timeout=60) as r:
        r.raise_for_status()
        data = bytearray()
        for chunk in r.iter_content(65536):
            data += chunk
            if len(data) > LIMIT:
                raise RuntimeError("Файл больше 50 МБ")
        return bytes(data)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Напишите, что найти (лучше на английском), например: cat, piano, ocean.\n"
        "Ищу свободные материалы на Wikimedia Commons.")


async def find(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        items = await asyncio.to_thread(search, update.message.text.strip())
    except Exception as e:
        await update.message.reply_text(f"Ошибка поиска: {str(e)[:300]}")
        return
    if not items:
        await update.message.reply_text("Ничего не найдено.")
        return
    buttons = [[InlineKeyboardButton(item["title"][:60], callback_data=str(i))]
               for i, item in enumerate(items)]
    message = await update.message.reply_text("Выберите файл:",
                                              reply_markup=InlineKeyboardMarkup(buttons))
    context.chat_data[message.message_id] = items


async def press(update: Update, context: ContextTypes.DEFAULT_TYPE):
    button = update.callback_query
    await button.answer()
    items = context.chat_data.get(button.message.message_id)
    if not items:
        await button.message.reply_text("Список устарел, повторите поиск.")
        return
    item = items[int(button.data)]
    caption = (f"{item['title'][:200]}\nАвтор: {item['author'][:200]}\n"
               f"Лицензия: {item['license'][:100]}\n{item['page']}")[:1024]
    try:
        data = await asyncio.to_thread(fetch, item["url"])
        await button.message.reply_document(data, filename=item["title"][-100:],
                                            caption=caption, write_timeout=300, read_timeout=300)
    except Exception as e:
        await button.message.reply_text(f"Не получилось: {str(e)[:300]}\n{item['page']}")


def main():
    token = os.environ["BOT_TOKEN"]
    base = os.environ["RENDER_EXTERNAL_URL"]  # Render задаёт сам
    app = Application.builder().token(token).concurrent_updates(8).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, find))
    app.add_handler(CallbackQueryHandler(press))
    secret = hashlib.sha256(token.encode()).hexdigest()
    app.run_webhook(listen="0.0.0.0", port=int(os.environ.get("PORT", 10000)),
                    url_path="telegram", webhook_url=f"{base}/telegram",
                    secret_token=secret)


if __name__ == "__main__":
    main()
