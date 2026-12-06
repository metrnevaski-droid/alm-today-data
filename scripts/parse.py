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
        texts = [p.get_text(" ", strip=True) for p in soup.select("p")]
        body = "\n".join(t for t in texts if len(t) > 20)
        return body[:3000]
    except Exception as e:
        print(f"article {url}: {e}")
        return ""


ADDRESS_RE = re.compile(
    r"((?:ул\.?|улица|пр\.?|проспект)\s*\.?\s*[А-ЯЁа-яё\-]+"
    r"(?:\s*,?\s*\d+[а-я]?(?:\s*[-–—]\s*\d+[а-я]?)?)?)"
)


def extract_places(body):
    """Ищет в тексте перечни адресов."""
    found = ADDRESS_RE.findall(body)
    places = sorted(set(f.strip(" .,-–—") for f in found if len(f.strip()) > 4))
    return "Адреса: " + ", ".join(places) if places else "см. текст новости"


def extract_times(body):
    """Ищет «с 9 до 20» и похожие конструкции."""
    m = re.search(r"с\s+(\d{1,2})\s*(?:ч|:|час)?\s*до\s+(\d{1,2})", body.lower())
    if m:
        return int(m.group(1)), int(m.group(2))
    return 9, 20  # разумное умолчание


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

            h_from, h_to = extract_times(body)
            events.append({
                "kind": kind,
                "title": title[:120],
                "place": extract_places(body),
                "from": date.strftime(f"%Y-%m-%dT{h_from:02d}:00:00"),
                "to": date.strftime(f"%Y-%m-%dT{h_to:02d}:00:00"),
                "source": "Администрация АМР",
                "note": href,
            })
    except Exception as e:
        print(f"admin news: {e}")
    return events

def fetch_telegram_news():
    """Посты Водоканала из открытой страницы Telegram-канала."""
    events = []
    try:
        resp = requests.get(TG_URL, timeout=20,
                            headers={"User-Agent": "Mozilla/5.0 (alm-today-bot)"})
        resp.raise_for_status()
        resp.encoding = "utf-8"
        soup = BeautifulSoup(resp.text, "html.parser")

        for post in soup.select("div.tgme_widget_message"):
            text_el = post.select_one("div.tgme_widget_message_text")
            time_el = post.select_one("time")
            if not text_el:
                continue
            text = text_el.get_text(" ", strip=True)
            low = text.lower()
            # только отключения, не дни рождения сотрудников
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
            # посты старше вчерашнего дня не нужны — не захламляем ленту
            if date.date() < (datetime.now() - timedelta(days=365)).date():
                continue

            h_from, h_to = extract_times(text)
            events.append({
                "kind": detect_kind(text),
                "title": text.split("\n")[0][:120],
                "place": extract_places(text),
                "from": date.strftime(f"%Y-%m-%dT{h_from:02d}:00:00"),
                "to": date.strftime(f"%Y-%m-%dT{h_to:02d}:00:00"),
                "source": "Водоканал (Telegram)",
                "note": "https://t.me/almetyevsk_vodokanal",
            })
    except Exception as e:
        print(f"telegram: {e}")
    return events


def main():
    try:
        with open("events.json", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        data = {"updated": "", "events": []}
        
    fresh = fetch_telegram_news() + fetch_admin_news()

    print("Всего найдено ссылок:", len(fresh))
    for e in fresh:
        print("-", e["title"])

    known_titles = {e["title"] for e in data["events"]}
    new_items = [e for e in fresh if e["title"] not in known_titles]

    if new_items:
        data["events"] = (data["events"] + new_items)[-150:]
        data["updated"] = datetime.now().isoformat(timespec="seconds")
        with open("events.json", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"Добавлено {len(new_items)} событий")
    else:
        print("Новых событий нет")


if __name__ == "__main__":
    main()
