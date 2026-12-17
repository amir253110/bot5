"""📚 Bot 5 — Vikipediya ensiklopediya boti (uz / ru / en)."""

from __future__ import annotations

from html import escape
from urllib.parse import quote

import aiohttp
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from common import (
    main_entry, register_basics, reply_menu, safe_edit, setup_logging, trunc, with_loading,
)

log = setup_logging("wiki")
router = Router()

BTN_SEARCH = "🔎 Qidirish"
BTN_RANDOM = "🎲 Tasodifiy maqola"
BTN_LANG = "🌐 Til"
MENU = reply_menu([[BTN_SEARCH, BTN_RANDOM], [BTN_LANG]], "Qidiruv so'zini yozing...")

LANGS = {"uz": "🇺🇿 O'zbekcha", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}
USER_LANG: dict[int, str] = {}
CACHE: dict[tuple[int, int], dict] = {}
HEADERS = {"User-Agent": "SuperBots/1.0 (Telegram encyclopedia bot)"}

register_basics(
    router,
    title="📚 <b>Ensiklopediya boti</b>",
    body=(
        "Vikipediyadan istalgan mavzu bo'yicha ma'lumot toping!\n\n"
        "✍️ Shunchaki so'z yoki mavzuni yozing\n🎲 Tasodifiy maqola oling\n"
        "🌐 Tilni tanlang: o'zbekcha, ruscha, inglizcha"
    ),
    help_text="📚 Mavzu nomini yozing — men natijalarni topaman. 🌐 Til tugmasi orqali tilni o'zgartiring.",
    kb=MENU,
)


def lang_of(uid: int) -> str:
    return USER_LANG.get(uid, "uz")


def btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


# ───────────── API ─────────────

async def wiki_search(lang: str, query: str) -> list[str]:
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout, headers=HEADERS) as s:
        async with s.get(
            f"https://{lang}.wikipedia.org/w/api.php",
            params={"action": "query", "list": "search", "srsearch": query,
                    "srlimit": 6, "format": "json"},
        ) as r:
            r.raise_for_status()
            js = await r.json(content_type=None)
    return [str(it["title"]) for it in js.get("query", {}).get("search", []) if "title" in it]


async def wiki_summary(lang: str, title: str | None = None) -> dict | None:
    if title is None:
        url = f"https://{lang}.wikipedia.org/api/rest_v1/page/random/summary"
    else:
        url = f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'), safe='')}"
    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout, headers=HEADERS) as s:
        async with s.get(url) as r:
            if r.status == 404:
                return None
            r.raise_for_status()
            return await r.json(content_type=None)


# ───────────── ko'rinish ─────────────

def cut_text(text: str, n: int = 1000) -> str:
    text = " ".join(text.split())
    if len(text) <= n:
        return text
    cut = text[:n]
    dot = cut.rfind(". ")
    if dot > n * 0.5:
        return cut[: dot + 1]
    return cut.rsplit(" ", 1)[0] + "…"


def article_view(js: dict, lang: str, can_go_back: bool) -> tuple[str, InlineKeyboardMarkup]:
    title = escape(str(js.get("title", "?")))
    desc = js.get("description")
    extract = cut_text(str(js.get("extract") or "Bu maqolada qisqacha matn yo'q."))
    text = f"📖 <b>{title}</b>\n"
    if desc:
        text += f"<i>{escape(str(desc))}</i>\n"
    text += f"\n{escape(extract)}\n\n🌐 <i>{lang}.wikipedia.org</i>"
    rows: list[list[InlineKeyboardButton]] = []
    page = (js.get("content_urls") or {}).get("desktop", {}).get("page")
    if isinstance(page, str) and page.startswith("https://"):
        rows.append([InlineKeyboardButton(text="🔗 To'liq maqola", url=page)])
    nav = []
    if can_go_back:
        nav.append(btn("🔙 Natijalar", "wk:back"))
    nav.append(btn("🎲 Tasodifiy", "wk:rand"))
    rows.append(nav)
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


def results_view(query: str, titles: list[str]) -> tuple[str, InlineKeyboardMarkup]:
    rows = [[btn(f"📄 {trunc(t, 48)}", f"wk:{i}")] for i, t in enumerate(titles)]
    return f"🔎 <b>«{escape(trunc(query, 60))}»</b> bo'yicha natijalar:", InlineKeyboardMarkup(inline_keyboard=rows)


# ───────────── handlerlar ─────────────

@router.message(F.text == BTN_SEARCH)
async def ask_query(m: Message, state: FSMContext) -> None:
    await state.clear()
    await m.answer(f"✍️ Qidirmoqchi bo'lgan mavzuni yozing.\nJoriy til: {LANGS[lang_of(m.from_user.id if m.from_user else 0)]}")


@router.message(F.text == BTN_LANG)
async def choose_lang(m: Message, state: FSMContext) -> None:
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[[btn(name, f"wl:{code}") for code, name in LANGS.items()]])
    await m.answer("🌐 <b>Tilni tanlang:</b>", reply_markup=kb)


@router.callback_query(F.data.startswith("wl:"))
async def set_lang(call: CallbackQuery) -> None:
    await call.answer()
    code = (call.data or "").split(":", 1)[-1]
    if code not in LANGS or not isinstance(call.message, Message):
        return
    USER_LANG[call.from_user.id] = code
    await safe_edit(call.message, f"✅ Til o'zgartirildi: <b>{LANGS[code]}</b>\nEndi mavzu nomini yozing.")


async def show_random(msg: Message, lang: str, edit: bool) -> None:
    target = msg if edit else await msg.answer("⠋ <b>Maqola qidirilmoqda</b>")
    try:
        js = await with_loading(target, "Maqola qidirilmoqda", wiki_summary(lang))
    except Exception:
        log.exception("Wiki random xatosi")
        await safe_edit(target, "⚠️ Vikipediyaga ulanib bo'lmadi. Keyinroq urinib ko'ring.")
        return
    if js is None:
        await safe_edit(target, "🔎 Maqola topilmadi.")
        return
    text, kb = article_view(js, lang, can_go_back=False)
    await safe_edit(target, text, kb)


@router.message(F.text == BTN_RANDOM)
async def random_article(m: Message, state: FSMContext) -> None:
    await state.clear()
    await show_random(m, lang_of(m.from_user.id if m.from_user else 0), edit=False)


@router.callback_query(F.data == "wk:rand")
async def random_cb(call: CallbackQuery) -> None:
    await call.answer()
    if isinstance(call.message, Message):
        await show_random(call.message, lang_of(call.from_user.id), edit=True)


@router.callback_query(F.data == "wk:back")
async def back_cb(call: CallbackQuery) -> None:
    msg = call.message
    if not isinstance(msg, Message):
        await call.answer()
        return
    info = CACHE.get((msg.chat.id, msg.message_id))
    if not info:
        await call.answer("Natijalar eskirgan, qayta qidiring", show_alert=True)
        return
    await call.answer()
    text, kb = results_view(info["query"], info["titles"])
    await safe_edit(msg, text, kb)


@router.callback_query(F.data.regexp(r"^wk:\d+$"))
async def open_result(call: CallbackQuery) -> None:
    msg = call.message
    if not isinstance(msg, Message) or not call.data:
        await call.answer()
        return
    info = CACHE.get((msg.chat.id, msg.message_id))
    try:
        title = info["titles"][int(call.data.split(":")[1])] if info else None
    except (IndexError, ValueError):
        title = None
    if not info or title is None:
        await call.answer("Natijalar eskirgan, qayta qidiring", show_alert=True)
        return
    await call.answer()
    try:
        js = await with_loading(msg, "Maqola yuklanmoqda", wiki_summary(info["lang"], title), min_time=0.8)
    except Exception:
        log.exception("Wiki summary xatosi")
        await safe_edit(msg, "⚠️ Maqolani yuklab bo'lmadi.")
        return
    if js is None:
        await safe_edit(msg, "🔎 Maqola topilmadi.")
        return
    text, kb = article_view(js, info["lang"], can_go_back=True)
    await safe_edit(msg, text, kb)


@router.message(F.text)
async def search_any(m: Message, state: FSMContext) -> None:
    query = (m.text or "").strip()
    if not query or query.startswith("/"):
        await m.answer("🤔 Mavzu nomini yozing yoki menyudan foydalaning 👇", reply_markup=MENU)
        return
    await state.clear()
    lang = lang_of(m.from_user.id if m.from_user else 0)
    status = await m.answer("⠋ <b>Qidirilmoqda</b>")
    try:
        titles = await with_loading(status, "Qidirilmoqda", wiki_search(lang, query[:200]))
    except Exception:
        log.exception("Wiki search xatosi")
        await safe_edit(status, "⚠️ Vikipediyaga ulanib bo'lmadi. Keyinroq urinib ko'ring.")
        return
    if not titles:
        await safe_edit(status, f"🔎 «{escape(trunc(query, 60))}» bo'yicha hech narsa topilmadi.\n🌐 Boshqa tilda urinib ko'ring.")
        return
    CACHE[(status.chat.id, status.message_id)] = {"lang": lang, "titles": titles, "query": query}
    while len(CACHE) > 300:
        CACHE.pop(next(iter(CACHE)))
    text, kb = results_view(query, titles)
    await safe_edit(status, text, kb)


if __name__ == "__main__":
    main_entry(router, "wiki", [
        ("start", "Botni ishga tushirish"), ("menu", "Asosiy menyu"),
        ("help", "Yordam"), ("cancel", "Bekor qilish"),
    ])
