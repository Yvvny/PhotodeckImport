import io
import os
from pathlib import Path

from reportlab.lib.pagesizes import LETTER
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from .config import CHROMIUM_EXECUTABLE, CHROMIUM_PDF_MARGIN_IN, INCLUDE_META_IN_PDF
from .email_parser import (
    build_html_document,
    html_to_segments,
    normalize_cid,
    parse_data_image,
)
from .utils import get_logger


LOGGER = get_logger()


def _candidate_browser_paths() -> list[Path]:
    candidates: list[Path] = []

    if CHROMIUM_EXECUTABLE:
        candidates.append(Path(CHROMIUM_EXECUTABLE))

    candidates.extend(
        [
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        ]
    )
    seen: set[str] = set()
    deduped: list[Path] = []
    for path in candidates:
        key = str(path).casefold()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(path)
    return deduped


def _render_with_browser(browser, pdf_path: str, html: str) -> None:
    page = browser.new_page()
    page.set_content(html, wait_until="networkidle")
    page.pdf(
        path=pdf_path,
        format="Letter",
        print_background=True,
        margin={
            "top": f"{CHROMIUM_PDF_MARGIN_IN}in",
            "right": f"{CHROMIUM_PDF_MARGIN_IN}in",
            "bottom": f"{CHROMIUM_PDF_MARGIN_IN}in",
            "left": f"{CHROMIUM_PDF_MARGIN_IN}in",
        },
    )
    browser.close()


def write_pdf_from_html(
    pdf_path: str,
    title: str,
    meta_lines: list[str],
    html: str,
    cid_map: dict,
) -> bool:
    try:
        from weasyprint import HTML
    except Exception:
        return False

    doc_html = build_html_document(html, title, meta_lines, INCLUDE_META_IN_PDF, cid_map)
    try:
        HTML(string=doc_html, base_url=os.getcwd()).write_pdf(pdf_path)
        return True
    except Exception as exc:
        LOGGER.warning("HTML renderer failed, fallback to next renderer: %s", exc)
        return False


def write_pdf_from_chromium(pdf_path: str, html: str) -> bool:
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return False

    launch_errors: list[str] = []

    try:
        with sync_playwright() as p:
            for exe_path in _candidate_browser_paths():
                if not exe_path.exists():
                    continue
                try:
                    browser = p.chromium.launch(executable_path=str(exe_path), headless=True)
                    _render_with_browser(browser, pdf_path, html)
                    return True
                except Exception as exc:
                    launch_errors.append(f"executable_path={exe_path}: {exc}")

            for channel in ("chrome", "msedge"):
                try:
                    browser = p.chromium.launch(channel=channel, headless=True)
                    _render_with_browser(browser, pdf_path, html)
                    return True
                except Exception as exc:
                    launch_errors.append(f"channel={channel}: {exc}")

            try:
                browser = p.chromium.launch(headless=True)
                _render_with_browser(browser, pdf_path, html)
                return True
            except Exception as exc:
                launch_errors.append(f"playwright-bundled-chromium: {exc}")
    except Exception as exc:
        launch_errors.append(str(exc))

    if launch_errors:
        LOGGER.warning("Chromium renderer failed: %s", " | ".join(launch_errors[:3]))
    else:
        LOGGER.warning("Chromium renderer failed.")
    return False


def build_segments(plain: str | None, html: str | None) -> list[dict]:
    if html:
        return html_to_segments(html)
    if plain:
        return [{"type": "text", "text": plain}]
    return [{"type": "text", "text": "(No readable body found.)"}]


def write_pdf(
    pdf_path: str,
    title: str,
    meta_lines: list[str],
    segments: list[dict],
    cid_map: dict,
) -> None:
    os.makedirs(os.path.dirname(pdf_path), exist_ok=True)

    c = canvas.Canvas(pdf_path, pagesize=LETTER)
    width, height = LETTER

    left = 0.75 * inch
    top = height - 0.75 * inch
    bottom = 0.75 * inch
    content_width = width - (2 * left)
    line_h = 14
    y = top

    c.setFont("Helvetica-Bold", 14)
    c.drawString(left, y, title if title else "(No Subject)")
    y -= line_h * 1.5

    c.setFont("Helvetica", 10)
    for line in meta_lines:
        if y < bottom:
            c.showPage()
            y = top
            c.setFont("Helvetica", 10)
        c.drawString(left, y, line)
        y -= line_h

    y -= line_h * 0.5
    c.setFont("Helvetica", 10)
    max_chars = 105

    def ensure_space(min_height: float):
        nonlocal y
        if y - min_height < bottom:
            c.showPage()
            y = top
            c.setFont("Helvetica", 10)

    def draw_text_block(text: str):
        nonlocal y
        for paragraph in (text or "").splitlines():
            paragraph = paragraph.rstrip()
            if not paragraph:
                y -= line_h
                continue

            while paragraph:
                ensure_space(line_h)
                line = paragraph[:max_chars]
                paragraph = paragraph[max_chars:]
                c.drawString(left, y, line)
                y -= line_h

    for seg in segments or []:
        if seg.get("type") == "text":
            draw_text_block(seg.get("text", ""))
            continue

        if seg.get("type") == "image":
            image_bytes = None
            src = seg.get("src", "")
            if src.lower().startswith("cid:"):
                cid_key = normalize_cid(src[4:])
                if cid_key in cid_map:
                    image_bytes = cid_map[cid_key].get("bytes")
            elif src.lower().startswith("data:image/"):
                image_bytes, _ = parse_data_image(src)
            elif seg.get("image"):
                image_bytes = seg["image"].get("bytes")

            if not image_bytes:
                continue

            try:
                reader = ImageReader(io.BytesIO(image_bytes))
                iw, ih = reader.getSize()
            except Exception:
                continue

            scale = min(1.0, content_width / float(iw))
            draw_w = iw * scale
            draw_h = ih * scale
            if draw_h > (top - bottom):
                scale = (top - bottom) / float(ih)
                draw_w = iw * scale
                draw_h = ih * scale

            ensure_space(draw_h)
            c.drawImage(
                reader,
                left,
                y - draw_h,
                width=draw_w,
                height=draw_h,
                preserveAspectRatio=True,
                mask="auto",
            )
            y -= draw_h + line_h

    c.save()
