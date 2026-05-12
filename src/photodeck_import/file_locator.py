from pathlib import Path
import os
import re
import shutil

from .utils import get_logger


IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".heic", ".heif"
}
PID_PATTERN = re.compile(r"P\d{8}", re.IGNORECASE)
SKIP_DIR_NAMES = {"orders", "selected", ".git", "__pycache__"}
_DUP_SUFFIX_PATTERN = re.compile(r"_dup\d*$", re.IGNORECASE)

LOGGER = get_logger()
_PID_INDEX_MEMO: dict[str, dict[str, list[str]]] = {}


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    seen = set()
    deduped = []
    for path in sorted(paths, key=lambda p: str(p).lower()):
        key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(path)
    return deduped


def _normalize_root(root: Path) -> str:
    return str(root.resolve()).casefold()


def _scan_root_level_pid_index(root: Path) -> dict[str, list[str]]:
    pid_to_paths: dict[str, list[str]] = {}
    if not root.exists() or not root.is_dir():
        return pid_to_paths

    for child in root.iterdir():
        if not child.is_dir():
            continue
        if child.name.casefold() in SKIP_DIR_NAMES:
            continue
        pids = {match.group(0).upper() for match in PID_PATTERN.finditer(child.name)}
        if not pids:
            continue
        child_str = str(child)
        for pid in pids:
            pid_to_paths.setdefault(pid, []).append(child_str)

    for pid, paths in list(pid_to_paths.items()):
        deduped = []
        seen = set()
        for path in paths:
            key = path.casefold()
            if key in seen:
                continue
            seen.add(key)
            deduped.append(path)
        pid_to_paths[pid] = deduped
    return pid_to_paths


def _get_pid_index(root: Path) -> dict[str, list[str]]:
    root_key = _normalize_root(root)
    if root_key in _PID_INDEX_MEMO:
        return _PID_INDEX_MEMO[root_key]

    LOGGER.info("Building PID map from DAMY root-level folders: %s", root)
    pid_to_paths = _scan_root_level_pid_index(root)
    LOGGER.info("PID map ready: %s PID entries", len(pid_to_paths))
    _PID_INDEX_MEMO[root_key] = pid_to_paths
    return pid_to_paths


def _refresh_pid_index(root: Path) -> dict[str, list[str]]:
    root_key = _normalize_root(root)
    pid_to_paths = _scan_root_level_pid_index(root)
    _PID_INDEX_MEMO[root_key] = pid_to_paths
    return pid_to_paths


def find_pid_folder(search_root: str, pid: str) -> tuple[Path | None, str | None]:
    root = Path(search_root)
    if not root.exists():
        return None, f"Search root not found: {search_root}"

    pid_upper = pid.upper()
    pid_index = _get_pid_index(root)

    def _pick(index_map: dict[str, list[str]]) -> list[Path]:
        matches = [Path(path) for path in index_map.get(pid_upper, [])]
        matches = [path for path in matches if path.exists() and path.is_dir()]
        return _dedupe_paths(matches)

    indexed = _pick(pid_index)
    if len(indexed) == 1:
        return indexed[0], None
    if len(indexed) > 1:
        return None, f"Multiple root-level PID folders for {pid}: {len(indexed)}"

    # Root-level folders may have changed after this run started. Refresh once.
    refreshed = _pick(_refresh_pid_index(root))
    if len(refreshed) == 1:
        return refreshed[0], None
    if len(refreshed) > 1:
        return None, f"Multiple root-level PID folders for {pid}: {len(refreshed)}"
    return None, f"No root-level PID folder found for {pid}"


def _stem_match(stem: str, key: str) -> bool:
    if not key:
        return False
    stem_lower = stem.casefold()
    key_lower = key.strip("_").casefold()
    if not key_lower:
        return False
    if stem_lower == key_lower:
        return True
    if stem_lower.startswith(f"{key_lower}_"):
        return True
    if stem_lower.endswith(f"_{key_lower}"):
        return True
    if f"_{key_lower}_" in stem_lower:
        return True
    return False


def _strip_dup_suffix(stem: str) -> str:
    return _DUP_SUFFIX_PATTERN.sub("", stem.casefold())


def _tokenize(stem: str) -> list[str]:
    return [tok for tok in re.split(r"[^a-z0-9]+", stem.casefold()) if tok]


def _compact(stem: str) -> str:
    return "".join(_tokenize(stem))


def _is_base_core_match(core_stem: str, base_target: str) -> bool:
    # Fuzzy-safe for separators (single/double underscores, hyphens, spaces),
    # but strict on semantic tokens so *_v_B_* won't be mistaken as base.
    return _tokenize(core_stem) == _tokenize(base_target)


def _is_variant_core_match(core_stem: str, variant_target: str) -> bool:
    # Very fuzzy: compare compact alnum form and allow trailing noise.
    # Example: 26_0106T_16599_v_B__CityNight matches _v_B_CityNight.
    core_compact = _compact(core_stem)
    variant_compact = _compact(variant_target)
    return bool(variant_compact) and core_compact.startswith(variant_compact)


def _pick_single_best(candidates: list[Path], target_text: str) -> Path | None:
    if not candidates:
        return None

    target_lower = target_text.casefold()
    target_compact = _compact(target_text)

    def sort_key(path: Path):
        stem_lower = path.stem.casefold()
        core = _strip_dup_suffix(stem_lower)
        core_compact = _compact(core)

        # Prefer exact form, then compact exact, then prefix, then non-dup.
        exact_rank = 0 if core == target_lower else 1
        compact_rank = 0 if core_compact == target_compact else 1
        prefix_rank = 0 if core_compact.startswith(target_compact) else 1
        dup_rank = 1 if stem_lower != core else 0
        return (exact_rank, compact_rank, prefix_rank, dup_rank, str(path).casefold())

    return sorted(candidates, key=sort_key)[0]


def find_images_for_entry(
    pid_folder: Path,
    image_key: str,
    full_image_id: str,
    variant_suffix: str | None,
    orders_dir_name: str,
    exclude_dirs: list[Path] | None = None,
) -> list[Path]:
    base_candidates: list[Path] = []
    variant_candidates: list[Path] = []
    excluded: set[str] = set()
    for path in exclude_dirs or []:
        try:
            excluded.add(str(path.resolve()).casefold())
        except Exception:
            excluded.add(str(path).casefold())
    base_target = full_image_id.strip("_").casefold()
    variant_target = None
    if variant_suffix:
        variant_target = f"{base_target}_{variant_suffix.strip('_').casefold()}"

    for dirpath, dirnames, filenames in os.walk(pid_folder):
        current = Path(dirpath)
        try:
            current_key = str(current.resolve()).casefold()
        except Exception:
            current_key = str(current).casefold()
        if current_key in excluded:
            dirnames[:] = []
            continue

        kept_dirnames: list[str] = []
        for dirname in dirnames:
            next_path = current / dirname
            try:
                next_key = str(next_path.resolve()).casefold()
            except Exception:
                next_key = str(next_path).casefold()
            if next_key in excluded:
                continue
            kept_dirnames.append(dirname)
        dirnames[:] = kept_dirnames

        for filename in filenames:
            path = Path(dirpath) / filename
            if path.suffix.casefold() not in IMAGE_EXTENSIONS:
                continue

            core = _strip_dup_suffix(path.stem)
            if _is_base_core_match(core, base_target):
                base_candidates.append(path)

            if variant_target and _is_variant_core_match(core, variant_target):
                variant_candidates.append(path)

    selected: list[Path] = []
    base_pick = _pick_single_best(_dedupe_paths(base_candidates), base_target)
    if base_pick is not None:
        selected.append(base_pick)

    if variant_target:
        dedup_variant = [path for path in _dedupe_paths(variant_candidates) if path != base_pick]
        variant_pick = _pick_single_best(dedup_variant, variant_target)
        if variant_pick is not None:
            selected.append(variant_pick)

    return selected


def _next_available_path(base_dir: Path, file_name: str) -> Path:
    candidate = base_dir / file_name
    if not candidate.exists():
        return candidate

    stem = candidate.stem
    suffix = candidate.suffix
    idx = 1
    while True:
        alt = base_dir / f"{stem}__dup{idx}{suffix}"
        if not alt.exists():
            return alt
        idx += 1


def copy_images_to_orders(files: list[Path], orders_dir: Path) -> list[Path]:
    orders_dir.mkdir(parents=True, exist_ok=True)

    copied: list[Path] = []
    for src in files:
        dest = orders_dir / src.name
        if dest.exists():
            try:
                if dest.stat().st_size == src.stat().st_size:
                    copied.append(dest)
                    continue
            except Exception:
                pass
            dest = _next_available_path(orders_dir, src.name)

        shutil.copy2(src, dest)
        copied.append(dest)

    return copied
