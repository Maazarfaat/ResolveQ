"""DOM inspection is read-only: no clicks, submissions, or input values."""
from pathlib import Path
from urllib.parse import urljoin
from .schemas import Element, Form, ImageRecord, Link
from .policies import redact, safe_url, same_origin, selectors

SCRIPT = Path(__file__).with_name("inspect.js").read_text(encoding="utf-8-sig")


def resolve_href(base, href):
    try:
        return urljoin(base, href or "")
    except ValueError:
        return "invalid:"


def element(data):
    candidates = selectors(data)
    return Element(**{key: ([redact(x, 500) for x in value] if isinstance(value, list) else
                            redact(value, 500) if isinstance(value, str) else value)
                      for key, value in data.items() if key not in {"test_id", "css"}}, selectors=candidates)


async def inspect_page(page, record, base_url, limit):
    result = await page.evaluate(SCRIPT, limit)
    record.title = redact(await page.title(), 500)
    record.links = [Link(href=safe_url(resolve_href(page.url, item["href"])), text=redact(item["text"],500),
                        source_page=record.url, internal=same_origin(resolve_href(page.url,item["href"]),base_url))
                    for item in result["links"][:limit]]
    record.buttons = [element(item) for item in result["buttons"][:limit]]
    record.inputs = [element(item) for item in result["inputs"][:limit]]
    record.forms = [Form(identifier=redact(item["identifier"],500), action=safe_url(resolve_href(page.url,item["action"])),
                         method=item["method"], controls=[element(x) for x in item["controls"][:limit]],
                         buttons=[element(x) for x in item["buttons"][:limit]]) for item in result["forms"][:25]]
    record.images = [ImageRecord(
        src=safe_url(resolve_href(page.url, img.get("src", ""))) if img.get("src") else "",
        alt=redact(img.get("alt", ""), 200),
        natural_width=int(img.get("natural_width") or 0),
        natural_height=int(img.get("natural_height") or 0),
        broken=bool(img.get("broken")),
        interactive=bool(img.get("interactive")),
        selector=str(img.get("selector") or "")[:300],
    ) for img in (result.get("images") or [])[:60]]
    sk = result.get("storage_keys") or {}
    record.storage_keys = {
        "local": [redact(str(k), 100) for k in (sk.get("local") or [])[:50]],
        "session": [redact(str(k), 100) for k in (sk.get("session") or [])[:50]],
    }
    record.headings = [
        {"tag": str(h.get("tag") or "h1")[:10], "text": redact(str(h.get("text") or ""), 200), "selector": str(h.get("selector") or "")[:200]}
        for h in (result.get("headings") or [])[:20]
    ]
    record.numeric_containers = [
        {
            "text": redact(str(nc.get("text") or ""), 120),
            "class_name": str(nc.get("class_name") or "")[:120],
            "selector": str(nc.get("selector") or "")[:200],
            "is_leaf": bool(nc.get("is_leaf", True)),
        }
        for nc in (result.get("numeric_containers") or [])[:24]
    ]
    record.viewport_overflow = {"desktop": bool(result.get("overflow"))}
    return result["links"][:limit]
