# -*- coding: utf-8 -*-
"""Парсер объявлений отключений: сайт администрации Альметьевского района."""
import json
import re
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timedelta

NEWS_URL = "https://almetyevsk.tatarstan.ru/index.htm/news/2300059.htm"
TG_URL = "https://t.me/s/almetyevsk_vodokanal"
BASE = "https://almetyevsk.tatarstan.ru"

MONTHS = {n: i + 1 for i, n in enumerate(
    ["января", "февраля", "марта", "апреля", "мая", "июня",
     "июля", "августа", "сентября", "октября", "ноября", "декабря"])}

KIND_HINTS = [
    ("холодной воды", "water"),
    ("горячей воды", "water"),
    ("водоснабжени", "water"),
    ("порыв", "water"),
    ("электроэнерг", "power"),
    ("отоплен", "heat"),
    ("газоснабж", "gas"),
]


def detect_kind(text):
    low = text.lower()
    for hint, kind in KIND_HINTS:
        if hint in low:
            return kind
    return "water"  # чаще всего речь про воду


def parse_date(text, year=None):
    """Ищет дату вида «10 декабря», «08.12», «08.12.2026»."""
    if year is None:
        year = datetime.now().year
    m = re.search(r"(\d{1,2})\s+([а-яё]+)", text.lower())
    if m and m.group(2) in MONTHS:
        return datetime(year, MONTHS[m.group(2)], int(m.group(1)))
    m = re.search(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?", text)
    if m:
        return datetime(int(m.group(3) or year), int(m.group(2)), int(m.group(1)))
    return None


def fetch_news_links(soup):
    """Собирает ссылки на отдельные новости из раздела объявлений."""
    links = []
    for item in soup.select("a"):
        href = item.get("href", "")
        title = item.get_text(" ", strip=True)
        if not title or len(title) < 15:
            continue
        low = title.lower()
        if not any(h in low for h, _ in KIND_HINTS):
            continue  # берём только объявления про ЖКХ-отключения
        if href.startswith("/"):
            href = BASE + href
        links.append((href, title))
    return links


def fetch_article_body(url):
    """Тянет текст новости — оттуда берём адреса."""
    try:
        resp = requests.get(url, timeout=30,
                            headers={"User-Agent": "Mozilla/5.0 (alm-today-bot)"})
        resp.raise_for_status()
        resp.encoding = "utf-8"
        soup = BeautifulSoup(resp.text, "html.parser")
        texts = [p.get_text(" ", strip=True) for p in soup.select("p, li")]
        return "\n".join(t for t in texts if len(t) > 20)[:3000]
    except Exception as e:
        print(f"article {url}: {e}")
        return ""


# Адрес: сокращение обязательно с точкой («ул.», «пр.») либо полное слово.
# Числа после тире не считаем домом, если за ними идёт дата («153 - 07.12.2026»).
ADDRESS_RE = re.compile(
    r"(?:(?:ул|пр|пер)\.\s*|(?:улица|проспект|переулок)\s+)"
    r"[А-ЯЁа-яё\-]+"
    r"(?:\s*,?\s*\d+[а-яА-Я]?(?:\s*[-–—]\s*\d+[а-яА-Я]?)?(?!\s*[.\d]))?"
)

# Перечень домов через запятую сразу после адреса: «…, 155, 153, 147»
CONT_RE = re.compile(r"^(?:\s*,\s*(?:и\s+)?\d+[а-яА-Я]?)+")

# Слова, которые адресом быть не могут (страховка)
BAD_ADDR = re.compile(
    r"^(?:прекращена|будет|без|вода|воды|работ|окончания|подача|мкд|горгаз|см)\b"
)


def _find_in_line(text):
    """Извлекает адреса из одного куска текста."""
    out = []
    for m in ADDRESS_RE.finditer(text):
        addr = m.group(0).strip()
        if BAD_ADDR.search(addr.lower()):
            continue
        out.append(addr)
        tail
