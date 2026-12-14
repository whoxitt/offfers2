"""
Inline-офферы через @mention бота
Позволяет создавать офферы прямо в чате через inline-режим
"""
import logging
import uuid
import html
from datetime import datetime, timezone
from typing import Optional

from aiogram import F, Router
from aiogram.types import (
    InlineQuery, InlineQueryResultArticle, InputTextMessageContent,
    InlineKeyboardMarkup, InlineKeyboardButton, ChosenInlineResult,
    CallbackQuery, LinkPreviewOptions
)

from offer import (
    parse_offer, display_amount, gift_title, format_remaining, make_expiry,
    ACCEPT_EMOJI_ID, DECLINE_EMOJI_ID, TRANSFER_EMOJI_ID, GIFT_EMOJI_ID
)
from database import Database
from config import Config

log = logging.getLogger("inline_offer")

# Router для inline-функциональности
inline_router = Router()

# Глобальные переменные для конфига и БД (устанавливаются при инициализации)
_db: Optional[Database] = None
_cfg: Optional[Config] = None
_bot = None  # Bot instance


def init_inline_router(db: Database, cfg: Config):
    """Инициализация роутера с доступом к БД и конфигу"""
    global _db, _cfg, _bot
    _db = db
    _cfg = cfg
    # Импортируем Bot из aiogram
    from aiogram import Bot
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode
    _bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


def get_global_transfer_username() -> str:
    """Получить глобальный профиль передачи из БД"""
    return (_db.get_setting("global_transfer_username", "") or "").strip().lstrip("@")


def get_offer_amount_style() -> str:
    """Получить стиль отображения суммы офера"""
    return _db.get_setting("offer_amount_style", "premium")


@inline_router.inline_query()
async def inline_offer_handler(inline_query: InlineQuery):
    """
    Обработчик inline-запросов для создания офферов
    
    Формат: @bot https://t.me/nft/Name-123 500 зв
    """
    query_text = inline_query.query.strip()
    sender_id = inline_query.from_user.id
    sender_username = inline_query.from_user.username or ""
    
    log.info(f"[INLINE QUERY] user_id={sender_id} username={sender_username} query={query_text}")
    
    # Проверка доступа
    if _db.is_blocked(sender_id):
        await inline_query.answer(
            results=[],
            cache_time=1,
            is_personal=True,
            switch_pm_text="❌ Вы заблокированы",
            switch_pm_parameter="blocked"
        )
        return
    
    if not _db.has_access(sender_id, _cfg.owner_id, _cfg.offer_access_mode):
        await inline_query.answer(
            results=[],
            cache_time=1,
            is_personal=True,
            switch_pm_text="🔒 Купить доступ",
            switch_pm_parameter="buy"
        )
        return
    
    # Парсинг запроса
    if not query_text:
        await inline_query.answer(
            results=[],
            cache_time=1,
            is_personal=True,
            switch_pm_text="💡 Инструкция по использованию",
            switch_pm_parameter="help"
        )
        return
    
    # Парсим офер
    command_prefix = _db.get_setting("offer_command", "ху") or "ху"
    # Добавляем команду если её нет
    if not query_text.startswith(command_prefix):
        query_text = f"{command_prefix} {query_text}"
    
    parsed = parse_offer(query_text, command_prefix)
    
    if parsed.get("error"):
        await inline_query.answer(
            results=[],
            cache_time=1,
            is_personal=True,
            switch_pm_text="❌ Неверный формат",
            switch_pm_parameter="help"
        )
        return
    
    # Получаем информацию о продавце
    bc = _db.get_connection_for_user(sender_id)
    if not bc:
        await inline_query.answer(
            results=[],
            cache_time=1,
            is_personal=True,
            switch_pm_text="❌ Подключите Telegram Business",
            switch_pm_parameter="business"
        )
        return
    
    seller_name = " ".join(x for x in [bc["first_name"], bc["last_name"]] if x) or "Пользователь"
    
    # Формируем превью офера
    title = gift_title(parsed["gift_name"], parsed["gift_number"])
    use_emoji = get_offer_amount_style() != "plain"
    amount_text = display_amount(
        parsed["amount"], 
        parsed["currency"],
        with_emoji=use_emoji
    )
    
    # Создаем уникальный ID для этого inline-офера
    inline_offer_id = str(uuid.uuid4())
    
    # Сохраняем данные офера во временное хранилище (используем settings)
    offer_data = {
        "seller_id": sender_id,
        "seller_username": sender_username,
        "seller_name": seller_name,
        "gift_name": parsed["gift_name"],
        "gift_number": parsed["gift_number"],
        "gift_url": parsed["gift_url"],
        "amount": parsed["amount"],
        "currency": parsed["currency"],
        "locale": parsed["locale"],
        "bypass_mode": parsed.get("bypass_mode", 0)
    }
    
    # Сохраняем во временное хранилище через settings
    import json
    _db.set_setting(f"inline_offer:{inline_offer_id}", json.dumps(offer_data))
    
    # Формируем ПОЛНЫЙ текст офера (сразу с кнопками)
    # Формат времени: "Сделка активна в течение 23ч 59м."
    offer_expire_hours = _cfg.offer_expire_hours
    total_seconds = int(offer_expire_hours * 3600) - 60
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    time_text = f"{hours}ч {minutes}м."
    
    # Текст офера
    message_text = f"<b>{seller_name}</b> хoчeт пpиoбрecти Ваш пoдарок {title} за <b>{amount_text}</b>.\n\nCдeлка aктивна в течeние <b>{time_text}</b>"
    
    # Кнопки Принять/Отклонить
    locale = parsed["locale"]
    labels = {
        "ru": ("Отклонить", "Принять"),
        "en": ("Decline", "Accept"),
        "cn": ("拒绝", "接受"),
        "ar": ("رفض", "قبول")
    }
    decline_text, accept_text = labels.get(locale, labels["ru"])
    
    # Временные callback данные (будут заменены после создания офера в БД)
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(
            text=decline_text,
            icon_custom_emoji_id=DECLINE_EMOJI_ID,
            callback_data=f"inline_offer:decline:{inline_offer_id}"
        ),
        InlineKeyboardButton(
            text=accept_text,
            icon_custom_emoji_id=ACCEPT_EMOJI_ID,
            callback_data=f"inline_offer:accept:{inline_offer_id}"
        )
    ]])
    
    # Описание для превью
    description = f"{amount_text} за {title}"
    
    # Результат для inline-режима
    result = InlineQueryResultArticle(
        id=inline_offer_id,
        title=f"📦 Офер: {title}",
        description=description,
        thumbnail_url="https://i.imgur.com/5Qn7XJP.png",  # Иконка подарка
        input_message_content=InputTextMessageContent(
            message_text=message_text,
            parse_mode="HTML",
            link_preview_options=LinkPreviewOptions(
                url=parsed["gift_url"],
                show_above_text=True
            )
        ),
        reply_markup=keyboard
    )
    
    await inline_query.answer(
        results=[result],
        cache_time=1,
        is_personal=True
    )
    
    log.info(f"[INLINE OFFER CREATED] inline_offer_id={inline_offer_id} seller_id={sender_id}")


@inline_router.callback_query(F.data.startswith("inline_offer:"))
async def inline_offer_action(callback: CallbackQuery):
    """
    Обработчик кнопок Принять/Отклонить для inline-офферов
    """
    try:
        parts = callback.data.split(":")
        if len(parts) < 3:
            await callback.answer("❌ Некорректные данные", show_alert=True)
            return
        
        action = parts[1]  # accept или decline
        inline_offer_id = parts[2]
        
        buyer_id = callback.from_user.id
        buyer_username = callback.from_user.username or ""
        buyer_url = f"tg://user?id={buyer_id}"
        
        log.info(f"[INLINE OFFER ACTION] action={action} inline_offer_id={inline_offer_id} buyer_id={buyer_id}")
        
        # Получаем данные офера
        import json
        offer_json = _db.get_setting(f"inline_offer:{inline_offer_id}")
        if not offer_json:
            await callback.answer("❌ Офер истёк или не найден", show_alert=True)
            return
        
        offer_data = json.loads(offer_json)
        seller_id = offer_data["seller_id"]
        seller_name = offer_data["seller_name"]
        seller_username = offer_data["seller_username"]
        
        # Проверка что покупатель не продавец
        if buyer_id == seller_id:
            await callback.answer("❌ Нельзя принять свой офер", show_alert=True)
            return
        
        # Проверяем есть ли уже офер в БД (защита от двойного нажатия)
        # Используем inline_message_id как уникальный идентификатор
        inline_message_id = callback.inline_message_id
        if not inline_message_id:
            await callback.answer("❌ Не удалось определить сообщение", show_alert=True)
            return
        
        # Проверяем существует ли уже офер с таким inline_message_id
        existing_offer = _db.get_offer_by_inline_message_id(inline_message_id)
        
        if existing_offer:
            # Офер уже обработан
            await callback.answer("❌ Этот офер уже обработан", show_alert=True)
            return
        
        # Создаем офер в БД
        now = datetime.now(timezone.utc)
        expires = make_expiry(now, _cfg.offer_expire_hours)
        
        # Формируем transfer_url
        profile = _db.get_profile(seller_id)
        global_transfer_username = get_global_transfer_username()
        transfer_username = global_transfer_username or (
            (profile["name"] if profile and profile["name"] else seller_username) or ""
        )
        transfer_url = (
            f"tg://send_gift?to={transfer_username.lstrip('@')}" 
            if transfer_username 
            else f"tg://user?id={seller_id}"
        )
        
        db_offer_data = {
            "seller_id": seller_id,
            "seller_username": seller_username,
            "buyer_id": buyer_id,
            "buyer_username": buyer_username,
            "buyer_url": buyer_url,
            "gift_name": offer_data["gift_name"],
            "gift_number": offer_data["gift_number"],
            "gift_url": offer_data["gift_url"],
            "amount": offer_data["amount"],
            "currency": offer_data["currency"],
            "locale": offer_data["locale"],
            "status": "pending",
            "created_at": now.isoformat(),
            "expires_at": expires.isoformat(),
            "message_chat_id": None,  # Для inline нет chat_id
            "message_id": None,  # Для inline нет message_id
            "business_connection_id": None,  # inline-офферы не используют business
            "transfer_url": transfer_url,
            "bypass_mode": offer_data.get("bypass_mode", 0),
            "inline_message_id": inline_message_id  # Сохраняем inline_message_id
        }
        
        offer_id = _db.create_offer(db_offer_data)
        
        log.info(f"[INLINE OFFER DB CREATED] offer_id={offer_id} seller_id={seller_id} buyer_id={buyer_id} action={action}")
        
        # Обрабатываем действие
        title = gift_title(offer_data["gift_name"], offer_data["gift_number"])
        use_emoji = (get_offer_amount_style() != "plain") and (offer_data.get("bypass_mode", 0) == 0)
        amount_text = display_amount(
            offer_data["amount"],
            offer_data["currency"],
            with_emoji=use_emoji,
            bypass_mode=offer_data.get("bypass_mode", 0)
        )
        
        if action == "accept":
            # Принятие офера
            global_transfer_username = get_global_transfer_username()
            url = (f"tg://send_gift?to={global_transfer_username}" if global_transfer_username
                   else transfer_url)
            
            # Alert popups support custom emoji tags
            if offer_data['currency'] == "gram":
                alert_amount_text = f"{offer_data['amount']:g} Gram"
            elif offer_data['currency'] == "stars":
                from offer import STARS_EMOJI_ID
                alert_amount_text = f'{offer_data["amount"]:g}<tg-emoji emoji-id="{STARS_EMOJI_ID}">⭐</tg-emoji>'
            else:
                alert_amount_text = f"{offer_data['amount']:g}₽"
            
            locale = offer_data["locale"]
            if locale == "ru":
                final = f"Пoдaрoк {title} уcпeшнo прoдaн!\n\n• Пeрeдaйтe дaнный пoдaрoк пoкупaтeлю, для зaчислeния {amount_text} нa вaш бaлaнc."
                alert_message = f"Вaш пoдaрoк {title} уcпeшнo прoдaн.\n\nПeрeдaйтe пoдaрoк пoкупaтeлю для зaчислeния {alert_amount_text}."
            elif locale == "cn":
                final = f"礼物 {title} 已成功售出！\n\n• 请将礼物转交给买家，以获得 {amount_text}。"
                alert_message = f"您的礼物 {title} 已成功售出。\n\n请将礼物转交给买家以获得 {alert_amount_text}。"
            elif locale == "ar":
                final = f"تم بيع الهدية {title} بنجاح!\n\n• انقل الهدية إلى المشتري لتحصل على {amount_text}."
                alert_message = f"تم بيع هديتك {title} بنجاح.\n\nانقل الهدية إلى المشتري لتحصل على {alert_amount_text}."
            else:
                final = f"Gift: {title} suссеssfully sоld!\n\n• Trаnsfеr thе gift tо thе buyеr tо rесеivе {amount_text}."
                alert_message = f"Your gift {title} successfully sold.\n\nTransfer the gift to the buyer to receive {alert_amount_text}."
            
            # Создаём кнопку "Передать"
            from offer import TRANSFER_EMOJI_ID
            labels = {"ru": "Передать\u2004", "en": "Transfer\u2004", "cn": "转赠\u2004", "ar": "نقل الهدية"}
            transfer_text = labels.get(locale, labels["ru"])
            keyboard = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text=transfer_text,
                    icon_custom_emoji_id=TRANSFER_EMOJI_ID,
                    url=url
                )
            ]])
            
            # Редактируем inline-сообщение
            await _bot.edit_message_text(
                inline_message_id=inline_message_id,
                text=final,
                parse_mode="HTML",
                reply_markup=keyboard,
                link_preview_options=LinkPreviewOptions(
                    url=offer_data["gift_url"],
                    show_above_text=True
                )
            )
            
            _db.update_offer_status(offer_id, "accepted", url)
            log.info("[INLINE OFFER ACCEPT] offer_id=%s seller_id=%s buyer_id=%s", offer_id, seller_id, buyer_id)
            
            # Уведомляем продавца
            try:
                await _bot.send_message(seller_id, f"✅ Ваш офер принят\nПодарок: {title}\nСумма: {amount_text}")
            except Exception:
                log.warning("Could not notify seller about accepted offer")
            
            await callback.answer(alert_message, show_alert=True)
            
        elif action == "decline":
            # Отклонение офера
            locale = offer_data["locale"]
            decline_text = {
                "ru": "Предложение отклонено.",
                "en": "Оffеr dесlinеd.",
                "cn": "报价已拒绝。",
                "ar": "تم رفض العرض."
            }.get(locale, "Предложение отклонено.")
            
            final = f"❌ <b>{decline_text}</b>"
            
            # Редактируем inline-сообщение
            await _bot.edit_message_text(
                inline_message_id=inline_message_id,
                text=final,
                parse_mode="HTML"
            )
            
            _db.update_offer_status(offer_id, "declined")
            log.info("[INLINE OFFER DECLINE] offer_id=%s", offer_id)
            
            # Уведомляем продавца
            try:
                await _bot.send_message(seller_id, f"❌ Ваш офер отклонён\nПодарок: {title}")
            except Exception:
                log.warning("Could not notify seller about declined offer")
            
            await callback.answer(decline_text)
        
        # Удаляем временные данные
        _db.set_setting(f"inline_offer:{inline_offer_id}", "")
        
    except Exception as e:
        log.exception(f"[INLINE OFFER ACTION ERROR] {e}")
        await callback.answer("❌ Произошла ошибка", show_alert=True)


@inline_router.chosen_inline_result()
async def chosen_inline_result_handler(chosen: ChosenInlineResult):
    """
    Обработчик выбранного inline-результата
    Логируем факт отправки офера
    """
    log.info(f"[INLINE OFFER SENT] result_id={chosen.result_id} from_user={chosen.from_user.id}")
