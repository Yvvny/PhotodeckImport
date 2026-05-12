from dataclasses import dataclass
import re

from .email_parser import html_to_text_basic


ORDER_TOKEN_PATTERN = re.compile(r"\b(P\d{8})(?:\s*_\s*[A-Za-z0-9.\-]+){3,}", re.IGNORECASE)
ORDER_ID_PATTERN = re.compile(r"\bO-(\d+)\b", re.IGNORECASE)
TOTAL_BEFORE_SHIPPING_PATTERN = re.compile(
    r"Total\s*before\s*shipping(?:\s*\(US\s*\$\))?\s*[:\-]?\s*\$?\s*([0-9][0-9,]*(?:\.[0-9]{2})?)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class OrderEntry:
    pid: str
    image_key: str
    full_image_id: str
    variant_suffix: str | None
    raw_token: str


def _extract_image_id_from_parts(parts: list[str]) -> tuple[str, str, int] | None:
    # Preferred token shape: ..._<YY>_<KEY>_<NUMBER>_...
    for idx in range(1, len(parts) - 2):
        if (
            re.fullmatch(r"\d{2}", parts[idx])
            and re.fullmatch(r"[A-Za-z0-9]+", parts[idx + 1])
            and re.fullmatch(r"\d+", parts[idx + 2])
        ):
            full_id = "_".join(parts[idx:idx + 3])
            image_key = "_".join(parts[idx + 1:idx + 3])
            return full_id, image_key, idx + 3

    # Fallback shape: ..._<KEY_WITH_DIGIT>_<NUMBER>_...
    for idx in range(1, len(parts) - 1):
        if (
            re.fullmatch(r"[A-Za-z0-9]+", parts[idx])
            and re.search(r"\d", parts[idx])
            and re.fullmatch(r"\d+", parts[idx + 1])
        ):
            full_id = "_".join(parts[idx:idx + 2])
            image_key = full_id
            return full_id, image_key, idx + 2

    return None


def extract_order_entries(
    subject: str | None,
    plain_text: str | None,
    html_text: str | None,
) -> list[OrderEntry]:
    candidates = []
    if subject:
        candidates.append(subject)
    if plain_text:
        candidates.append(plain_text)
    if html_text:
        candidates.append(html_to_text_basic(html_text))

    entries: list[OrderEntry] = []
    seen: set[tuple[str, str]] = set()

    for text in candidates:
        for match in ORDER_TOKEN_PATTERN.finditer(text):
            token = match.group(0)
            normalized = re.sub(r"\s*_\s*", "_", token).strip("_")
            parts = [part for part in normalized.split("_") if part]
            if len(parts) < 4:
                continue

            pid = parts[0].upper()
            image_info = _extract_image_id_from_parts(parts)
            if not image_info:
                continue

            full_image_id, image_key, tail_idx = image_info
            variant_suffix = "_".join(parts[tail_idx:]).strip("_") or None
            key = (pid, image_key.casefold(), (variant_suffix or "").casefold())
            if key in seen:
                continue
            seen.add(key)
            entries.append(
                OrderEntry(
                    pid=pid,
                    image_key=image_key,
                    full_image_id=full_image_id,
                    variant_suffix=variant_suffix,
                    raw_token=normalized,
                )
            )

    return entries


def extract_order_id(subject: str | None) -> str | None:
    if not subject:
        return None
    match = ORDER_ID_PATTERN.search(subject)
    if not match:
        return None
    return f"O-{int(match.group(1))}"


def extract_total_before_shipping(
    plain_text: str | None,
    html_text: str | None,
) -> float | None:
    candidates = []
    if plain_text:
        candidates.append(plain_text)
    if html_text:
        candidates.append(html_to_text_basic(html_text))

    for text in candidates:
        normalized = text.replace("\xa0", " ")
        match = TOTAL_BEFORE_SHIPPING_PATTERN.search(normalized)
        if not match:
            continue
        raw = match.group(1).replace(",", "").strip()
        try:
            return float(raw)
        except Exception:
            continue

    return None
