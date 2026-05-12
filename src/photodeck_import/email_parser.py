import base64
import html as html_lib
import re
from html.parser import HTMLParser


def html_to_text_basic(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?>.*?</\1>", "", html)
    text = re.sub(r"(?s)<.*?>", "", html)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return text.strip()


class _HtmlToSegments(HTMLParser):
    def __init__(self):
        super().__init__()
        self.segments = []
        self._text_buf = []
        self._ignore_tag_depth = 0

    def _flush_text(self):
        if not self._text_buf:
            return
        text = "".join(self._text_buf)
        self._text_buf = []
        text = html_lib.unescape(text)
        text = text.replace("\r", "")
        if text.strip():
            self.segments.append({"type": "text", "text": text})

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in ("style", "script"):
            self._ignore_tag_depth += 1
            return
        if self._ignore_tag_depth > 0:
            return
        if tag == "img":
            attrs_dict = {k.lower(): v for k, v in (attrs or [])}
            src = attrs_dict.get("src", "")
            alt = attrs_dict.get("alt", "")
            self._flush_text()
            self.segments.append({"type": "image", "src": src, "alt": alt})
            return
        if tag == "li":
            self._text_buf.append("\n- ")
            return
        if tag in ("br", "p", "div", "tr", "table", "ul", "ol", "hr"):
            self._text_buf.append("\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("style", "script"):
            self._ignore_tag_depth = max(0, self._ignore_tag_depth - 1)
            return
        if self._ignore_tag_depth > 0:
            return
        if tag in ("p", "div", "li", "tr", "table", "ul", "ol"):
            self._text_buf.append("\n")

    def handle_data(self, data):
        if self._ignore_tag_depth > 0:
            return
        self._text_buf.append(data)

    def close(self):
        self._flush_text()
        super().close()


def html_to_segments(html: str) -> list[dict]:
    parser = _HtmlToSegments()
    parser.feed(html or "")
    parser.close()
    if not parser.segments:
        return [{"type": "text", "text": html_to_text_basic(html or "")}]
    return parser.segments


def get_header(headers, name: str) -> str:
    name_lower = name.lower()
    for h in headers or []:
        if h.get("name", "").lower() == name_lower:
            return h.get("value", "")
    return ""


def decode_base64url_bytes(data: str) -> bytes | None:
    if not data:
        return None
    try:
        return base64.urlsafe_b64decode(data.encode("utf-8"))
    except Exception:
        return None


def decode_body_data(data: str) -> str | None:
    raw = decode_base64url_bytes(data)
    if raw is None:
        return None
    return raw.decode("utf-8", errors="replace")


def extract_body_parts(payload: dict) -> tuple[str | None, str | None]:
    best_plain = None
    best_html = None

    def walk(part: dict):
        nonlocal best_plain, best_html
        mime = part.get("mimeType", "")
        body = part.get("body", {}) or {}
        decoded = decode_body_data(body.get("data"))

        if mime == "text/plain" and decoded and not best_plain:
            best_plain = decoded
        elif mime == "text/html" and decoded and not best_html:
            best_html = decoded

        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(payload or {})
    return best_plain, best_html


def parse_data_image(src: str) -> tuple[bytes | None, str | None]:
    if not src:
        return None, None
    match = re.match(r"^data:(image/[^;]+);base64,(.+)$", src, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return None, None
    mime = match.group(1).lower()
    data = match.group(2).strip()
    try:
        return base64.b64decode(data), mime
    except Exception:
        return None, None


def normalize_cid(cid: str) -> str:
    if not cid:
        return ""
    cid = cid.strip()
    if cid.startswith("<") and cid.endswith(">"):
        cid = cid[1:-1]
    return cid.strip().lower()


def collect_image_parts(service, msg_id: str, payload: dict) -> tuple[list[dict], dict]:
    images = []
    cid_map = {}

    def walk(part: dict):
        mime = (part.get("mimeType") or "").lower()
        body = part.get("body", {}) or {}
        headers = part.get("headers", []) or []

        if mime.startswith("image/"):
            content_id = normalize_cid(get_header(headers, "Content-ID"))
            filename = part.get("filename", "") or ""

            image_bytes = None
            if body.get("data"):
                image_bytes = decode_base64url_bytes(body.get("data"))
            elif body.get("attachmentId"):
                attachment = service.users().messages().attachments().get(
                    userId="me",
                    messageId=msg_id,
                    id=body.get("attachmentId"),
                ).execute()
                image_bytes = decode_base64url_bytes(attachment.get("data"))

            if image_bytes:
                image_info = {
                    "cid": content_id,
                    "bytes": image_bytes,
                    "mime": mime,
                    "filename": filename,
                }
                images.append(image_info)
                if content_id:
                    cid_map[content_id] = image_info

        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(payload or {})
    return images, cid_map


def inline_cid_images(html: str, cid_map: dict) -> str:
    if not html:
        return html or ""

    def replace(match):
        cid = normalize_cid(match.group(1))
        info = cid_map.get(cid)
        if not info or not info.get("bytes"):
            return match.group(0)
        mime = info.get("mime") or "image/png"
        encoded = base64.b64encode(info["bytes"]).decode("ascii")
        return f'src="data:{mime};base64,{encoded}"'

    return re.sub(r"src=[\"']cid:([^\"']+)[\"']", replace, html, flags=re.IGNORECASE)


def insert_after_body(html: str, insert_html: str) -> str:
    match = re.search(r"<body[^>]*>", html or "", flags=re.IGNORECASE)
    if not match:
        return insert_html + (html or "")
    idx = match.end()
    return (html or "")[:idx] + insert_html + (html or "")[idx:]


def build_meta_block(meta_lines: list[str]) -> str:
    if not meta_lines:
        return ""
    safe_lines = "<br/>".join(html_lib.escape(line) for line in meta_lines)
    return (
        '<div style="font-family:Helvetica,Arial,sans-serif;font-size:10pt;margin:0 0 12pt 0;">'
        f"{safe_lines}</div>"
    )


def build_html_document(
    html: str,
    title: str,
    meta_lines: list[str],
    include_meta: bool,
    cid_map: dict,
) -> str:
    html = inline_cid_images(html or "", cid_map)
    meta_block = build_meta_block(meta_lines) if include_meta else ""

    if re.search(r"<html", html, flags=re.IGNORECASE):
        if meta_block:
            html = insert_after_body(html, meta_block)
        return html

    safe_title = html_lib.escape(title or "")
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        f"<title>{safe_title}</title></head><body>"
        f"{meta_block}{html}</body></html>"
    )
