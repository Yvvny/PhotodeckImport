from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
import os
from pathlib import Path

from .config import (
    APPEND_UNREFERENCED_IMAGES,
    DEST_LABEL_NAME,
    ENABLE_PID_RESOLUTION_UI,
    ENABLE_MOVING,
    EXACT_PDF_LAYOUT,
    GMAIL_QUERY,
    INCLUDE_META_IN_PDF,
    LOG_FILE,
    ORDERS_DIR_NAME,
    ORDERS_EXCEL_NAME,
    PID_UI_PREVIEW_DIR,
    PHOTODECK_ROOT,
    SOURCE_LABEL_NAME,
    USE_HTML_RENDERER,
)
from .email_parser import (
    build_html_document,
    collect_image_parts,
    extract_body_parts,
    get_header,
    normalize_cid,
)
from .file_locator import copy_images_to_orders, find_images_for_entry, find_pid_folder
from .gmail_client import build_gmail_service, get_label_id
from .order_parser import (
    OrderEntry,
    extract_order_entries,
    extract_order_id,
    extract_total_before_shipping,
)
from .pid_resolution_ui import resolve_order_id_missing_with_ui, resolve_pid_with_ui
from .orders_excel import upsert_order_summary
from .pdf_renderer import (
    build_segments,
    write_pdf,
    write_pdf_from_chromium,
    write_pdf_from_html,
)
from .utils import get_logger, sanitize_filename, setup_logging


LOGGER = get_logger()


@dataclass
class MessageFailure:
    message_id: str
    subject: str
    stage: str
    detail: str


@dataclass
class RunReport:
    processed: int = 0
    moved: int = 0
    pdf_written: int = 0
    copied_images: int = 0
    failures: list[MessageFailure] = field(default_factory=list)


def _list_messages(service, source_label_id: str, gmail_query: str, max_messages: int = 0) -> list[dict]:
    messages: list[dict] = []
    page_token = None

    while True:
        req = service.users().messages().list(
            userId="me",
            labelIds=[source_label_id],
            q=gmail_query,
            pageToken=page_token,
            maxResults=100,
        )
        resp = req.execute()
        messages.extend(resp.get("messages", []))

        if max_messages > 0 and len(messages) >= max_messages:
            return messages[:max_messages]

        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    return messages


def _group_entries_by_pid(entries: list[OrderEntry]) -> dict[str, list[OrderEntry]]:
    grouped: dict[str, list[OrderEntry]] = defaultdict(list)
    for entry in entries:
        grouped[entry.pid].append(entry)
    return grouped


def _render_email_pdf(
    *,
    output_dir: Path,
    msg_id: str,
    subject: str,
    order_no: str,
    pid: str,
    html_text: str | None,
    plain_text: str | None,
    meta_lines: list[str],
    cid_map: dict,
    images: list[dict],
) -> tuple[bool, Path]:
    base_name = sanitize_filename(f"{order_no}-{pid}-{msg_id}")
    pdf_path = output_dir / f"{base_name}.pdf"

    pdf_written = False

    doc_html = None
    if html_text:
        doc_html = build_html_document(html_text, subject, meta_lines, INCLUDE_META_IN_PDF, cid_map)

    if doc_html:
        pdf_written = write_pdf_from_chromium(str(pdf_path), doc_html)
        if not pdf_written and EXACT_PDF_LAYOUT:
            return False, pdf_path

    if (not pdf_written) and USE_HTML_RENDERER and html_text:
        pdf_written = write_pdf_from_html(str(pdf_path), subject, meta_lines, html_text, cid_map)
        if not pdf_written and EXACT_PDF_LAYOUT:
            return False, pdf_path

    if not pdf_written:
        segments = build_segments(plain_text, html_text)

        if APPEND_UNREFERENCED_IMAGES:
            used_cids = set()
            for seg in segments:
                src = seg.get("src", "")
                if seg.get("type") == "image" and src.lower().startswith("cid:"):
                    used_cids.add(normalize_cid(src[4:]))

            unused_images = [
                img for img in images
                if not img.get("cid") or img.get("cid") not in used_cids
            ]
            if unused_images:
                segments.append({"type": "text", "text": "\nImage attachments:\n"})
                for img in unused_images:
                    segments.append({"type": "image", "image": img})

        try:
            write_pdf(str(pdf_path), subject, meta_lines, segments, cid_map)
            pdf_written = True
        except Exception as exc:
            LOGGER.warning("ReportLab renderer failed for %s: %s", msg_id, exc)

    return pdf_written, pdf_path


def _build_preview_pdf_for_pid_ui(
    *,
    msg_id: str,
    subject: str,
    order_no: str,
    html_text: str | None,
    plain_text: str | None,
    cid_map: dict,
    images: list[dict],
) -> Path | None:
    preview_dir = Path(PID_UI_PREVIEW_DIR)
    os.makedirs(preview_dir, exist_ok=True)
    meta_lines = [
        f"Subject: {subject}",
        f"Gmail Message ID: {msg_id}",
        f"Order No.: {order_no}",
        "Preview for PID resolution",
    ]
    ok, path = _render_email_pdf(
        output_dir=preview_dir,
        msg_id=msg_id,
        subject=subject,
        order_no=f"{order_no}-preview",
        pid="PID_NOT_FOUND",
        html_text=html_text,
        plain_text=plain_text,
        meta_lines=meta_lines,
        cid_map=cid_map,
        images=images,
    )
    return path if ok else None


def run_import(
    source_label_name: str | None = None,
    dest_label_name: str | None = None,
    gmail_query: str | None = None,
    photodeck_root: str | None = None,
    enable_moving: bool | None = None,
    max_messages: int = 0,
) -> RunReport:
    setup_logging(LOG_FILE)

    source_label_name = SOURCE_LABEL_NAME if source_label_name is None else source_label_name
    dest_label_name = DEST_LABEL_NAME if dest_label_name is None else dest_label_name
    gmail_query = GMAIL_QUERY if gmail_query is None else gmail_query
    photodeck_root = PHOTODECK_ROOT if photodeck_root is None else photodeck_root
    enable_moving = ENABLE_MOVING if enable_moving is None else enable_moving
    max_messages = max(0, int(max_messages))

    report = RunReport()

    LOGGER.info("=== Photodeck Import ===")
    LOGGER.info('Source label: "%s"', source_label_name)
    LOGGER.info('Dest label  : "%s"', dest_label_name)
    LOGGER.info('Query       : "%s"', gmail_query)
    LOGGER.info("Photo root  : %s", photodeck_root)
    LOGGER.info("PID search  : root-level only (single scan per run)")
    LOGGER.info("PDF layout  : %s", "exact (chromium/installed browser)" if EXACT_PDF_LAYOUT else "fallback allowed")
    LOGGER.info("Orders dir  : %s", ORDERS_DIR_NAME)
    LOGGER.info("Moving      : %s", enable_moving)
    LOGGER.info("Limit       : %s", max_messages if max_messages > 0 else "all")

    try:
        service = build_gmail_service()
        source_label_id = get_label_id(service, source_label_name)
        dest_label_id = get_label_id(service, dest_label_name) if enable_moving else None
        msgs = _list_messages(service, source_label_id, gmail_query, max_messages=max_messages)
    except Exception as exc:
        report.failures.append(MessageFailure("", "", "RUN_FAILED", str(exc)))
        LOGGER.error("Run failed before processing: %s", exc)
        return report

    if not msgs:
        LOGGER.info("No messages found.")
        return report

    LOGGER.info("Found %s message(s)", len(msgs))

    for idx, msg in enumerate(msgs, start=1):
        msg_id = msg.get("id", "")
        report.processed += 1

        try:
            full = service.users().messages().get(userId="me", id=msg_id, format="full").execute()
            payload = full.get("payload", {}) or {}
            headers = payload.get("headers", []) or []

            subject = get_header(headers, "Subject") or "(No Subject)"
            from_ = get_header(headers, "From")
            date_ = get_header(headers, "Date")
            order_id = extract_order_id(subject)
            order_label = order_id or "N/A"

            LOGGER.info("[%s/%s] message=%s | ORDER=%s", idx, len(msgs), msg_id, order_label)

            plain_text, html_text = extract_body_parts(payload)
            images, cid_map = collect_image_parts(service, msg_id, payload)
            entries = extract_order_entries(subject, plain_text, html_text)
            total_before_shipping = extract_total_before_shipping(plain_text, html_text)

            if not order_id:
                if ENABLE_PID_RESOLUTION_UI:
                    preview_pdf = _build_preview_pdf_for_pid_ui(
                        msg_id=msg_id,
                        subject=subject,
                        order_no="N/A",
                        html_text=html_text,
                        plain_text=plain_text,
                        cid_map=cid_map,
                        images=images,
                    )
                    decision = resolve_order_id_missing_with_ui(
                        preview_pdf=preview_pdf,
                        subject=subject,
                    )
                    if decision is not None and decision.action == "move_only":
                        if enable_moving and dest_label_id:
                            service.users().messages().modify(
                                userId="me",
                                id=msg_id,
                                body={
                                    "addLabelIds": [dest_label_id],
                                    "removeLabelIds": [source_label_id],
                                },
                            ).execute()
                            report.moved += 1
                            LOGGER.info(
                                "[%s/%s] ORDER=N/A | %s -> user chose move only, moved to %s",
                                idx,
                                len(msgs),
                                msg_id,
                                dest_label_name,
                            )
                        else:
                            LOGGER.info(
                                "[%s/%s] ORDER=N/A | %s -> user chose move only (ENABLE_MOVING=False)",
                                idx,
                                len(msgs),
                                msg_id,
                            )
                        continue

                    report.failures.append(
                        MessageFailure(
                            msg_id,
                            subject,
                            "USER_CANCELLED",
                            "User cancelled on missing ORDER ID.",
                        )
                    )
                    LOGGER.warning("[%s/%s] ORDER=N/A | %s -> user cancelled", idx, len(msgs), msg_id)
                    return report

                report.failures.append(
                    MessageFailure(msg_id, subject, "ORDER_ID_NOT_FOUND", "Order ID not found in subject.")
                )
                LOGGER.warning("[%s/%s] ORDER=N/A | %s -> order id not found", idx, len(msgs), msg_id)
                continue

            if not entries:
                report.failures.append(
                    MessageFailure(msg_id, subject, "ORDER_PARSE_EMPTY", "No PID/image entries found in email.")
                )
                LOGGER.warning("[%s/%s] ORDER=%s | %s -> no PID/image entries", idx, len(msgs), order_id, msg_id)
                continue

            grouped = _group_entries_by_pid(entries)
            total_missing = total_before_shipping is None
            if total_missing:
                report.failures.append(
                    MessageFailure(
                        msg_id,
                        subject,
                        "TOTAL_NOT_FOUND",
                        "Total before shipping not found in email body.",
                    )
                )
                LOGGER.warning(
                    "[%s/%s] ORDER=%s | %s -> total before shipping not found",
                    idx,
                    len(msgs),
                    order_id,
                    msg_id,
                )

            message_ok = not total_missing
            processed_pids = 0
            force_move_without_parse = False
            preview_pdf: Path | None = None

            for pid, pid_entries in grouped.items():
                pid_folder, folder_error = find_pid_folder(photodeck_root, pid)
                if not pid_folder:
                    if ENABLE_PID_RESOLUTION_UI:
                        if preview_pdf is None:
                            preview_pdf = _build_preview_pdf_for_pid_ui(
                                msg_id=msg_id,
                                subject=subject,
                                order_no=order_id,
                                html_text=html_text,
                                plain_text=plain_text,
                                cid_map=cid_map,
                                images=images,
                            )
                        decision = resolve_pid_with_ui(
                            pid=pid,
                            order_no=order_id,
                            preview_pdf=preview_pdf,
                            search_root=photodeck_root,
                        )
                        if decision is not None:
                            if decision.action == "use_folder" and decision.folder_path:
                                pid_folder = decision.folder_path
                                LOGGER.info(
                                    "[%s/%s] ORDER=%s | PID=%s -> using manual folder: %s",
                                    idx,
                                    len(msgs),
                                    order_id,
                                    pid,
                                    decision.folder_path,
                                )
                            elif decision.action == "move_only":
                                force_move_without_parse = True
                                LOGGER.warning(
                                    "[%s/%s] ORDER=%s | PID=%s -> user chose move only, skip parsing",
                                    idx,
                                    len(msgs),
                                    order_id,
                                    pid,
                                )
                                break
                            else:
                                report.failures.append(
                                    MessageFailure(
                                        msg_id,
                                        subject,
                                        "USER_CANCELLED",
                                        f"User cancelled on PID {pid}.",
                                    )
                                )
                                LOGGER.warning(
                                    "[%s/%s] ORDER=%s | PID=%s -> user cancelled run",
                                    idx,
                                    len(msgs),
                                    order_id,
                                    pid,
                                )
                                return report

                if force_move_without_parse:
                    break

                if not pid_folder:
                    message_ok = False
                    report.failures.append(
                        MessageFailure(msg_id, subject, "PID_FOLDER_NOT_FOUND", f"{pid}: {folder_error}")
                    )
                    LOGGER.warning("[%s/%s] ORDER=%s | PID=%s -> %s", idx, len(msgs), order_id, pid, folder_error)
                    continue

                orders_root_dir = pid_folder / ORDERS_DIR_NAME
                order_dir = orders_root_dir / sanitize_filename(order_id)
                os.makedirs(order_dir, exist_ok=True)
                processed_pids += 1

                copied_for_pid = 0
                missed_keys: list[str] = []
                for entry in pid_entries:
                    matches = find_images_for_entry(
                        pid_folder=pid_folder,
                        image_key=entry.image_key,
                        full_image_id=entry.full_image_id,
                        variant_suffix=entry.variant_suffix,
                        orders_dir_name=ORDERS_DIR_NAME,
                        exclude_dirs=[order_dir],
                    )
                    if not matches:
                        descriptor = entry.full_image_id
                        need_base = entry.full_image_id
                        need_variant = (
                            f"{entry.full_image_id}_{entry.variant_suffix}"
                            if entry.variant_suffix
                            else "(none)"
                        )
                        if entry.variant_suffix:
                            descriptor = f"{descriptor} (+{entry.variant_suffix})"
                        missed_keys.append(descriptor)
                        message_ok = False
                        report.failures.append(
                            MessageFailure(
                                msg_id,
                                subject,
                                "IMAGE_NOT_FOUND",
                                f"{pid} -> {descriptor}",
                            )
                        )
                        LOGGER.warning(
                            "[%s/%s] ORDER=%s | PID=%s | image missing | need_base=%s | need_variant=%s",
                            idx,
                            len(msgs),
                            order_id,
                            pid,
                            need_base,
                            need_variant,
                        )
                        continue

                    copied = copy_images_to_orders(matches, order_dir)
                    copied_for_pid += len(copied)
                    report.copied_images += len(copied)

                meta_lines = [
                    f"From: {from_}",
                    f"Date: {date_}",
                    f"Subject: {subject}",
                    f"Gmail Message ID: {msg_id}",
                    f"Label: {source_label_name}",
                    f"Order No.: {order_id}",
                    f"PID: {pid}",
                    f"Total before shipping: {total_before_shipping if total_before_shipping is not None else 'N/A'}",
                    "Image Keys: " + ", ".join(
                        f"{e.full_image_id}{'_' + e.variant_suffix if e.variant_suffix else ''}"
                        for e in pid_entries
                    ),
                ]

                pdf_written, pdf_path = _render_email_pdf(
                    output_dir=order_dir,
                    msg_id=msg_id,
                    subject=subject,
                    order_no=order_id,
                    pid=pid,
                    html_text=html_text,
                    plain_text=plain_text,
                    meta_lines=meta_lines,
                    cid_map=cid_map,
                    images=images,
                )
                if pdf_written:
                    report.pdf_written += 1
                else:
                    message_ok = False
                    report.failures.append(
                        MessageFailure(msg_id, subject, "PDF_WRITE_FAILED", f"{pid} -> {pdf_path}")
                    )

                try:
                    upsert_order_summary(
                        orders_dir=orders_root_dir,
                        excel_name=ORDERS_EXCEL_NAME,
                        pid=pid,
                        order_no=order_id,
                        total_before_shipping=total_before_shipping,
                    )
                except Exception as exc:
                    message_ok = False
                    report.failures.append(
                        MessageFailure(msg_id, subject, "EXCEL_WRITE_FAILED", f"{pid}: {exc}")
                    )
                    LOGGER.warning(
                        "[%s/%s] ORDER=%s | PID=%s -> excel write failed: %s",
                        idx,
                        len(msgs),
                        order_id,
                        pid,
                        exc,
                    )

                LOGGER.info(
                    "[%s/%s] %s | ORDER=%s | PID=%s | copied=%s | missing=%s | pdf=%s | total=%s",
                    idx,
                    len(msgs),
                    msg_id,
                    order_id,
                    pid,
                    copied_for_pid,
                    len(missed_keys),
                    "ok" if pdf_written else "failed",
                    total_before_shipping if total_before_shipping is not None else "N/A",
                )

            if force_move_without_parse:
                message_ok = True
            elif processed_pids == 0:
                message_ok = False

            if enable_moving and message_ok and dest_label_id:
                service.users().messages().modify(
                    userId="me",
                    id=msg_id,
                    body={
                        "addLabelIds": [dest_label_id],
                        "removeLabelIds": [source_label_id],
                    },
                ).execute()
                report.moved += 1
                LOGGER.info("[%s/%s] ORDER=%s | moved -> %s", idx, len(msgs), order_id, dest_label_name)
            elif enable_moving and not message_ok:
                LOGGER.info("[%s/%s] ORDER=%s | move skipped (not fully successful)", idx, len(msgs), order_id)
            else:
                LOGGER.info("[%s/%s] ORDER=%s | move skipped (ENABLE_MOVING=False)", idx, len(msgs), order_id)

        except Exception as exc:
            report.failures.append(MessageFailure(msg_id, "", "MESSAGE_FAILED", str(exc)))
            LOGGER.error("[%s/%s] message failed: %s", idx, len(msgs), exc)

    LOGGER.info(
        "Done. processed=%s moved=%s copied_images=%s pdf_written=%s failures=%s",
        report.processed,
        report.moved,
        report.copied_images,
        report.pdf_written,
        len(report.failures),
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Photodeck import runner")
    parser.add_argument("--max-messages", type=int, default=0, help="0 means all")
    parser.add_argument("--query", default=None, help="Override Gmail query")
    parser.add_argument("--root", default=None, help="Override photo search root")
    parser.add_argument("--no-move", action="store_true", help="Do not move labels")
    args = parser.parse_args()

    run_import(
        gmail_query=args.query,
        photodeck_root=args.root,
        enable_moving=False if args.no_move else None,
        max_messages=args.max_messages,
    )


if __name__ == "__main__":
    main()
