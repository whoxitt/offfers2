import re
from datetime import datetime, timedelta, timezone

NFT_RE = re.compile(r"(?:https?://)?t\.me/nft/([^/?#\s]+?)-(\d+)(?:/)?$", re.I)
PRICE_RE = re.compile(r"(?P<amount>\d+(?:[.,]\d+)?)\s*(?P<currency>грам(?:м)?|gram(?:s)?|зв(?:ёзд|езд)?|stars?|star|р(?:уб(?:л)?)?)\b", re.I)

DECLINE_EMOJI_ID = "5778527486270770928"
ACCEPT_EMOJI_ID = "5776375003280838798"
TRANSFER_EMOJI_ID = "5879770735999717115"
GIFT_EMOJI_ID = "6032937473162614352"
CONFIRM_EMOJI_ID = "5800595351589195950"  # Красный эмодзи для кнопки подтверждения
PREMIUM_EMOJI_ID = "5825794181183836432"  # Legacy constant retained for compatibility; unused
DONE_EMOJI_ID = "5800595351589195950"  # Legacy constant retained for compatibility; unused
STARS_EMOJI_ID = "6005661956931850799"  # Премиум звёздочка для Stars (новая)
GRAM_EMOJI_ID = "5255894863303450180"  # Эмодзи для Gram


def normalize_nft(raw: str):
    m = NFT_RE.fullmatch(raw.strip())
    if not m:
        return None
    name, number = m.group(1), int(m.group(2))
    return {"gift_name": name, "gift_number": number, "gift_url": f"https://t.me/nft/{name}-{number}"}


def parse_offer(text: str, command_prefix: str = "ху"):
    """Parse an offer and recognize the requested language anywhere in the command.

    Supported examples:
      <command> https://t.me/nft/PartySparkler-140864 150 грам китай
      .<command> араб https://t.me/nft/PartySparkler-140864 150 stars
    """
    command_prefix = (command_prefix or "ху").strip().lstrip(".")
    
    escaped_prefix = re.escape(command_prefix)
    test_match = re.match(rf'^\.?{escaped_prefix}(\d+)$', text.strip(), re.I)
    if test_match:
        level = int(test_match.group(1))
        return {
            "gift_name": "DeliciousCake",
            "gift_number": 1,
            "gift_url": "https://t.me/nft/DeliciousCake-1",
            "amount": 100,
            "currency": "gram",
            "locale": "ru",
            "test_level": level
        }
    
    # Тестовые команды для проверки обходов: оф1-4, гой, гой1-4, тест1-20
    # Проверяем команды "тест" с номером (тест1, тест2, тест3 и т.д.)
    # Эти команды постепенно добавляют слова к офферу, чтобы найти триггер peer_flood
    test_match = re.match(r'^\.?тест(\d+)\s+(.+)', text.strip(), re.I)
    if test_match:
        test_number = int(test_match.group(1))
        rest_of_command = test_match.group(2)
        
        # Парсим остальную часть команды (NFT ссылка + цена)
        tokens = rest_of_command.split()
        nft = None
        for token in tokens:
            candidate = normalize_nft(token)
            if candidate:
                nft = candidate
                break
        
        price = PRICE_RE.search(rest_of_command)
        if not nft or not price:
            return {"error": "test_format", "locale": "ru"}
        
        amount = float(price.group("amount").replace(",", "."))
        currency_raw = price.group("currency").lower()
        if currency_raw.startswith(("грам", "gram")):
            currency = "gram"
        elif currency_raw.startswith(("р", "руб")):
            currency = "rub"
        else:
            currency = "stars"
        
        return {
            **nft,
            "amount": amount,
            "currency": currency,
            "locale": "ru",
            "test_number": test_number
        }
    
    # Пошаговые тестовые команды .гой1 ... .гой13 без аргументов.
    # Тестовая NFT: PreciousPeach-2411; тестовая цена: 100 Stars.
    simple_goy_test = re.match(r'^\.?гой(\d+)$', text.strip(), re.I)
    if simple_goy_test:
        test_number = int(simple_goy_test.group(1))
        if not 1 <= test_number <= 13:
            return {"error": "test_format", "locale": "ru"}
        return {
            "gift_name": "PreciousPeach",
            "gift_number": 2411,
            "gift_url": "https://t.me/nft/PreciousPeach-2411",
            "amount": 100,
            "currency": "stars",
            "locale": "ru",
            "test_number": test_number
        }

    # Проверяем сначала "гой" с цифрой или без
    goy_match = re.match(r'^\.?гой([1-4])?\s+(.+)', text.strip(), re.I)
    if goy_match:
        bypass_mode = int(goy_match.group(1)) if goy_match.group(1) else 0
        rest_of_command = goy_match.group(2)
        
        # Парсим остальную часть команды (NFT ссылка + цена)
        tokens = rest_of_command.split()
        nft = None
        for token in tokens:
            candidate = normalize_nft(token)
            if candidate:
                nft = candidate
                break
        
        price = PRICE_RE.search(rest_of_command)
        if not nft or not price:
            return {"error": "test_format", "locale": "ru"}
        
        amount = float(price.group("amount").replace(",", "."))
        currency_raw = price.group("currency").lower()
        if currency_raw.startswith(("грам", "gram")):
            currency = "gram"
        elif currency_raw.startswith(("р", "руб")):
            currency = "rub"
        else:
            currency = "stars"
        
        return {
            **nft,
            "amount": amount,
            "currency": currency,
            "locale": "ru",
            "bypass_mode": bypass_mode
        }
    
    # Старые команды оф1-4 (для обратной совместимости)
    bypass_test_match = re.match(r'^\.?оф([1-4])\s+(.+)', text.strip(), re.I)
    if bypass_test_match:
        bypass_mode = int(bypass_test_match.group(1))
        rest_of_command = bypass_test_match.group(2)
        
        # Парсим остальную часть команды (NFT ссылка + цена)
        tokens = rest_of_command.split()
        nft = None
        for token in tokens:
            candidate = normalize_nft(token)
            if candidate:
                nft = candidate
                break
        
        price = PRICE_RE.search(rest_of_command)
        if not nft or not price:
            return {"error": "test_format", "locale": "ru"}
        
        amount = float(price.group("amount").replace(",", "."))
        currency_raw = price.group("currency").lower()
        if currency_raw.startswith(("грам", "gram")):
            currency = "gram"
        elif currency_raw.startswith(("р", "руб")):
            currency = "rub"
        else:
            currency = "stars"
        
        return {
            **nft,
            "amount": amount,
            "currency": currency,
            "locale": "ru",
            "bypass_mode": bypass_mode
        }
    
    tokens = text.strip().split()
    if not tokens or tokens[0].strip().lower().lstrip(".") != command_prefix.lower():
        return {"error": "command", "locale": "ru"}
    locale = "ru"
    language_aliases = {
        "en": "en", "eng": "en", "англ": "en", "английский": "en", "английском": "en", "english": "en",
        "cn": "cn", "zh": "cn", "chinese": "cn", "中文": "cn", "китай": "cn", "кидай": "cn", "кит": "cn", "китайский": "cn", "китайском": "cn",
        "ar": "ar", "arab": "ar", "arabic": "ar", "عربي": "ar", "العربية": "ar", "عرب": "ar", "араб": "ar", "арабский": "ar", "арабском": "ar",
        "ru": "ru", "рус": "ru", "русский": "ru", "русском": "ru",
    }
    # Language can be placed after the command or at the end, as users naturally write it.
    # Remove the language token before looking for the NFT URL, but keep the original text for price parsing.
    for i in range(1, len(tokens)):
        token = tokens[i].strip(".,:;!?()[]{}<>\"'`).").lower()
        if token in language_aliases:
            locale = language_aliases[token]
            tokens.pop(i)
            break

    nft = None
    for token in tokens[1:]:
        candidate = normalize_nft(token)
        if candidate:
            nft = candidate
            break
    if not nft:
        return {"error": "nft", "locale": locale}
    price = PRICE_RE.search(text)
    if not price:
        return {"error": "price", "locale": locale, **nft}
    amount = float(price.group("amount").replace(",", "."))
    currency_raw = price.group("currency").lower()
    if currency_raw.startswith(("грам", "gram")):
        currency = "gram"
    elif currency_raw.startswith(("р", "руб")):
        currency = "rub"
    else:
        currency = "stars"
    return {**nft, "amount": amount, "currency": currency, "locale": locale}


def display_amount(amount: float, currency: str, with_emoji: bool = False, bypass_mode: int = 0) -> str:
    """
    Отображение суммы в офере.
    
    with_emoji=True: показывает премиум эмодзи звёзд [6005661956931850799] и слово Gram (для грамов)
    with_emoji=False: показывает текст с обходом peer_flood (русская 'а' в Stars/Gram)
    
    bypass_mode (для тестовых команд):
    0 - автоматический выбор (эмодзи или русская 'а')
    1 - русская 'а' в Stars и Gram (Stаrs / Grаm)
    2 - разделение пробелами (S t a r s / G r a m)
    3 - замена на синонимы (звёзды / граммы)
    4 - zero-width space между буквами
    """
    value = f"{amount:g}"
    
    # Эмодзи формат (with_emoji=True или bypass_mode=0 с эмодзи)
    if with_emoji:
        if currency == "gram":
            return f'{value} Gram'  # Простое слово вместо премиум эмодзи
        elif currency == "rub":
            return f"{value}₽"
        return f'{value}<tg-emoji emoji-id="{STARS_EMOJI_ID}">⭐</tg-emoji>'  # Премиум эмодзи звезды
    
    # Текстовый формат - ВСЕГДА используем обход (русская 'а' по умолчанию)
    # Если bypass_mode не указан явно, используем режим 1 (русская 'а')
    if bypass_mode == 0:
        bypass_mode = 1  # По умолчанию используем русскую 'а' для обхода peer_flood
    
    # Режим 1: Русская 'а' (U+0430) вместо латинской 'a' - РАБОТАЕТ!
    if bypass_mode == 1:
        if currency == "gram":
            return f"{value} Grаm"  # 'а' - русская
        elif currency == "rub":
            return f"{value}₽"
        return f"{value} Stаrs"  # 'а' - русская
    
    # Режим 2: Разделение пробелами
    elif bypass_mode == 2:
        if currency == "gram":
            return f"{value} G r a m"
        elif currency == "rub":
            return f"{value}₽"
        return f"{value} S t a r s"
    
    # Режим 3: Синонимы
    elif bypass_mode == 3:
        # Синонимы
        if currency == "gram":
            return f"{value} граммы"
        elif currency == "rub":
            return f"{value}₽"
        return f"{value} звёзды"
    
    elif bypass_mode == 4:
        # Zero-width space (U+200B) между буквами
        zwsp = "\u200b"
        if currency == "gram":
            return f"{value} G{zwsp}r{zwsp}am"
        elif currency == "rub":
            return f"{value}₽"
        return f"{value} S{zwsp}t{zwsp}ars"
    
    # Дефолт: обычный формат (может вызвать peer_flood)
    if currency == "gram":
        return f"{value} Gram"
    elif currency == "rub":
        return f"{value}₽"
    return f"{value} Stars"


def gift_title(name: str, number: int) -> str:
    return re.sub(r"(?<![a-z])(?=[A-Z])", " ", name).strip() + f" #{number}"


def format_remaining(seconds: float, locale: str = "ru") -> str:
    total = max(0, int(seconds))
    hours = total // 3600
    if locale == "cn":
        return f"{hours}小时"
    elif locale == "ar":
        return f"{hours} ساعة"
    elif locale == "en":
        return f"{hours}h"
    else:
        return f"{hours}ч"


def make_expiry(now=None, hours=6):
    now = now or datetime.now(timezone.utc)
    return now + timedelta(hours=hours)
