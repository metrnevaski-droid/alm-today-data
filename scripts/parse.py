# -*- coding: utf-8 -*-
"""Парсер объявлений отключений для «Альметьевск сегодня».

Источники:
  1. Telegram-каналы (открытая веб-версия t.me/s/...):
     - Водоканал Альметьевск        — аварии и отключения воды
     - ДПС Альметьевск              — посты ДПС, камеры, перекрытия
     - Газпром межрегионгаз Казань  — газ (республиканский охват)
  2. Раздел объявлений сайта администрации АМР.
"""
import json
import re
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timedelta

NEWS_URL = "https://almetyevsk.tatarstan.ru/index.htm/news/2300059.htm"
BASE = "https://almetyevsk.tatarstan.ru"

TG_SOURCES = [
    ("Водоканал (Telegram)", "https://t.me/s/almetyevsk_vodokanal"),
    ("ДПС Альметьевск (Telegram)", "https://t.me/s/almetyevsk_dps"),
    ("Межрегионгаз Казань (Telegram)", "https://t.me/s/news_mrgtatar"),
]

# Порядок важен: газ проверяем раньше воды, иначе «порыв газопровода»
# уйдёт в water из-за слова «порыв».
KIND_HINTS = [
    ("газоснабж", "gas"),
    ("отключение газа", "gas"),
    ("газопровод", "gas"),
    ("утечк", "gas"),
    ("электроэнерг", "power"),
    ("отоплен", "heat"),
    ("холодной воды", "water"),
    ("горячей воды", "water"),
    ("водоснабжени", "water"),
    ("порыв", "water"),
    ("перекрыти", "road"),
    ("ограничение движения", "road"),
    ("ремонт дорог", "road"),
    ("камера фотовидеофиксации", "camera"),
    ("дпс", "police"),
    ("гибдд", "police"),
    ("рейд", "police"),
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


MONTHS = {n: i + 1 for i, n in enumerate(
    ["января", "февраля", "марта", "апреля", "мая", "июня",
     "июля", "августа", "сентября", "октября", "ноября", "декабря"])}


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
            continue  # берём только объявления про отключения и дороги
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
        tail = text[m.end():]
        cont = CONT_RE.match(tail)
        if cont:
            base = re.match(r"^[^,]*", addr).group(0).strip()
            for num in re.findall(r"\d+[а-яА-Я]?", cont.group(0)):
                out.append(f"{base}, {num}")
    return out


def extract_places(body):
    """Собирает адреса: сначала из построчных списков, затем из всего текста."""
    addresses = []
    for line in re.split(r"[\n]", body):
        if re.match(r"\s*[-–—•]\s*", line):
            addresses += _find_in_line(line)
    if not addresses:
        addresses = _find_in_line(body)
    cleaned = []
    for a in addresses:
        a = a.strip(" .,;:-–—")
        if len(a) > 4 and not BAD_ADDR.search(a.lower()):
            cleaned.append(a)
    places = sorted(set(cleaned))
    return "Адреса: " + ", ".join(places) if places else "см. текст поста"


def extract_times(body):
    """Возвращает (время_начала, время_конца|None, до_окончания_работ)."""
    low = body.lower()
    m = re.search(r"с\s+(\d{1,2})(?::(\d{2}))?", low)
    if m is None:
        return "09:00", "20:00", False
    from_t = f"{int(m.group(1)):02d}:{m.group(2) or '00'}"
    if re.search(r"до\s+окончания", low):
        return from_t, None, True
    m2 = re.search(r"до\s+(\d{1,2})(?::(\d{2}))?", low[m.end():])
    if m2:
        return from_t, f"{int(m2.group(1)):02d}:{m2.group(2) or '00'}", False
    return from_t, None, True


KIND_TITLES = {
    "water": "Отключение воды",
    "power": "Отключение электроэнергии",
    "heat": "Отключение отопления",
    "gas": "Отключение газа",
    "road": "Ограничение движения",
    "police": "Анонс ГИБДД",
    "camera": "Камера фотовидеофиксации",
}

PREFIX_RE = re.compile(r"^в\s+связи\s+с\s+", re.IGNORECASE)
LEAD_NOUNS = {
    "аварией": "авария", "аварии": "авария",
    "заменой": "замена", "замену": "замена",
    "заявкой": "заявка", "ремонтом": "ремонт",
    "опрессовкой": "опрессовка", "проверкой": "проверка",
    "устранением": "устранение", "повреждением": "повреждение",
}

# Всё, что режем из заголовка: дата («07.12.2026г.»), время («с 09:00»)
CUT_RE = re.compile(
    r"(?:\s*[-–—]\s*)?\d{1,2}\.\d{1,2}(?:\.\d{2,4})?\s*г?\.?"
    r"|\s+с\s+\d{1,2}[:.]\d{2}"
)
# У длинных заголовков отрезаем хвост с адресами — они уже в place
STREET_RE = re.compile(r"\s+(?:ул|пр|пер)\.\s+.*$")


def clean_title(raw, kind):
    """Чистит заголовок поста: убирает дату/время и канцелярское «В связи с …»."""
    t = raw.split("\n")[0].strip()
    t = CUT_RE.split(t)[0]
    if len(t) > 90:
        t = STREET_RE.split(t)[0]
    t = t.strip(" ,;:.:-–—")

    m = PREFIX_RE.match(t)
    if m:
        rest = t[m.end():]
        parts = rest.split(" ", 1)
        first = LEAD_NOUNS.get(parts[0].lower(), parts[0].lower())
        t = first + (" " + parts[1] if len(parts) > 1 else "")

    t = (t[:1].upper() + t[1:]) if t else ""
    if len(t) < 10:
        t = KIND_TITLES.get(kind, "Отключение")
    return t


def fetch_telegram_channel(source_name, channel_url):
    """Посты одного Telegram-канала из открытой веб-версии."""
    events = []
    try:
        resp = requests.get(channel_url, timeout=20,
                            headers={"User-Agent": "Mozilla/5.0 (alm-today-bot)"})
        resp.raise_for_status()
        resp.encoding = "utf-8"
        soup = BeautifulSoup(resp.text, "html.parser")

        for post in soup.select("div.tgme_widget_message"):
            text_el = post.select_one("div.tgme_widget_message_text")
            time_el = post.select_one("time")
            if not text_el:
                continue
            # \n вместо пробела — сохраняем списки адресов отдельными строками
            text = text_el.get_text("\n", strip=True)
            low = text.lower()
            if not any(h in low for h, _ in KIND_HINTS):
                continue

            date = parse_date(text)
            if date is None and time_el and time_el.get("datetime"):
                try:
                    date = datetime.fromisoformat(
                        time_el["datetime"].replace("Z", "+00:00")).replace(tzinfo=None)
                except ValueError:
                    pass
            if date is None:
                continue
            if date.date() < (datetime.now() - timedelta(days=5)).date():
                continue  # посты старше 5 дней не нужны

            kind = detect_kind(text)
            from_t, to_t, until = extract_times(text)
            events.append({
                "kind": kind,
                "title": clean_title(text, kind)[:120],
                "place": extract_places(text),
                "from": f"{date:%Y-%m-%dT}{from_t}:00",
                "to": f"{date:%Y-%m-%dT}{to_t or '23:59'}:00",
                "source": source_name,
                "note": channel_url.replace("/s/", "/"),
                **({"until": True} if until else {}),
            })
    except Exception as e:
        print(f"telegram {source_name}: {e}")
    return events


def fetch_admin_news():
    events = []
    try:
        resp = requests.get(NEWS_URL, timeout=30,
                            headers={"User-Agent": "Mozilla/5.0 (alm-today-bot)"})
        resp.raise_for_status()
        resp.encoding = "utf-8"
        soup = BeautifulSoup(resp.text, "html.parser")

        for href, title in fetch_news_links(soup):
            kind = detect_kind(title)
            date = parse_date(title) or datetime.now() + timedelta(days=1)

            body = fetch_article_body(href) if href.startswith("http") else ""
            body = body if body else title

            body_date = parse_date(body)
            if body_date is not None:
                date = body_date

            from_t, to_t, until = extract_times(body)
            note = href
            events.append({
                "kind": kind,
                "title": clean_title(title, kind)[:120],
                "place": extract_places(body),
                "from": f"{date:%Y-%m-%dT}{from_t}:00",
                "to": f"{date:%Y-%m-%dT}{to_t or '23:59'}:00",
                "source": "Администрация АМР",
                "note": note,
                **({"until": True} if until else {}),
            })
    except Exception as e:
        print(f"admin news: {e}")
    return events


def main():
    try:
        with open("events.json", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {"updated": "", "events": []}

    fresh = []
    for name, url in TG_SOURCES:
        got = fetch_telegram_channel(name, url)
        print(f"{name}: {len(got)} событий")
        fresh += got

    adm = fetch_admin_news()
    print(f"Администрация: {len(adm)} событий")
    fresh += adm

    for e in fresh:
        print("-", e["title"], "|", e["place"])

    # чистим протухшее: события, закончившиеся больше 3 дней назад, удаляем
    cutoff = (datetime.now() - timedelta(days=3)).date()
    data["events"] = [e for e in data["events"]
                      if datetime.fromisoformat(e["to"][:10]).date() >= cutoff]

    known = {e["title"] for e in data["events"]}
    new_items = [e for e in fresh if e["title"] not in known]

    if new_items:
        data["events"] = (data["events"] + new_items)[-150:]
        data["updated"] = datetime.now().isoformat(timespec="seconds")
        print(f"Добавлено {len(new_items)} событий")
    elif not data["events"]:
        print("Событий не найдено, создаём пустой файл")

    # файл пишем всегда — чтобы он существовал даже при пустой выборке
    with open("events.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("events.json сохранён, событий в файле:", len(data["events"]))


if __name__ == "__main__":
    main()
