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
            href = "https://almetyevsk.tatarstan.ru" + href
        links.append((href, title))
    return links


def fetch_article_body(url):
    """Тянет текст новости — оттуда берём адреса."""
    try:
        resp = requests.get(url, timeout=15,
                            headers={"User-Agent": "Mozilla/5.0 (alm-today-bot)"})
        resp.raise_for_status()
        resp.encoding = "utf-8"
        soup = BeautifulSoup(resp.text, "html.parser")
        # берём самый большой текстовый блок на странице — это статья
        texts = [p.get_text(" ", strip=True) for p in soup.select("p")]
        body = "\n".join(t for t in texts if len(t) > 20)
        return body[:3000]
    except Exception as e:
        print(f"article {url}: {e}")
        return ""


ADDRESS_RE = re.compile(
    r"((?:ул\.?|улица|пр\.?|проспект|ул)\s*\.?\s*[А-ЯЁа-яё\-]+"
    r"(?:\s*,?\s*\d+[а-я]?(?:\s*[-–—]\s*\d+[а-я]?)?)?)"
)


def extract_places(body):
    """Ищет в тексте перечни адресов."""
    found = ADDRESS_RE.findall(body)
    # склеиваем и чистим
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
        resp = requests.get(NEWS_URL, timeout=15,
                            headers={"User-Agent": "Mozilla/5.0 (alm-today-bot)"})
        resp.raise_for_status()
        resp.encoding = "utf-8"
        soup = BeautifulSoup(resp.text, "html.parser")

        for href, title in fetch_news_links(soup):
            kind = detect_kind(title)
            date = parse_date(title) or datetime.now() + timedelta(days=1)

            body = fetch_article_body(href) if href.startswith("http") else ""
            body = body if body else title

            # если в теле есть другая дата — она точнее заголовка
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
