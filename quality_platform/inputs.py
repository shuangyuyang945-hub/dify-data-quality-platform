"""Input validation; no arbitrary server paths or archive member execution."""
from __future__ import annotations

import re
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath


class InputError(ValueError):
    pass


def shared_path(roots: dict[str, str], root_id: str, relative: str) -> Path:
    if root_id not in roots:
        raise InputError("UNKNOWN_ROOT")
    # Use portable relative names; reject Windows drive, UNC, ADS and traversal on Linux too.
    if not relative or "\\" in relative or ":" in relative or "\x00" in relative:
        raise InputError("UNSAFE_PATH")
    parts = PurePosixPath(relative)
    if parts.is_absolute() or any(p in {".", ".."} for p in relative.split("/")):
        raise InputError("UNSAFE_PATH")
    try:
        root = Path(roots[root_id]).resolve(strict=True)
        candidate = (root / relative).resolve(strict=True)
        candidate.relative_to(root)
        if candidate.suffix.lower() != ".gdb" or not candidate.is_dir():
            raise InputError("GDB_REQUIRED")
        # Reject reparse points/symlinks even if their current target stays inside root.
        for node in [root / Path(*parts.parts[:i]) for i in range(1, len(parts.parts) + 1)]:
            if node.is_symlink() or (hasattr(node, "is_junction") and node.is_junction()):
                raise InputError("UNSAFE_PATH")
        for node in candidate.rglob("*"):
            if node.is_symlink() or (hasattr(node, "is_junction") and node.is_junction()):
                raise InputError("UNSAFE_PATH")
            node.resolve(strict=True).relative_to(root)
        with __import__("os").scandir(candidate) as entries:
            if not any(entries):
                raise InputError("EMPTY_GDB")
        return candidate
    except (OSError, ValueError) as exc:
        if isinstance(exc, InputError):
            raise
        raise InputError("PATH_UNAVAILABLE_OR_OUTSIDE_ROOT") from exc


def extract_gdb(archive: Path, destination: Path, *, max_bytes: int,
                max_entries: int = 20000, max_ratio: int = 1000) -> Path:
    """Preflight whole archive, then bounded extraction into a new private directory."""
    if destination.exists():
        raise InputError("DESTINATION_EXISTS")
    try:
        with zipfile.ZipFile(archive) as zipped:
            members = zipped.infolist()
            if not members or len(members) > max_entries:
                raise InputError("ZIP_ENTRY_LIMIT")
            total, seen, gdb_names = 0, set(), set()
            for item in members:
                name = item.filename
                p = PurePosixPath(name)
                if (not name or "\\" in name or ":" in name or "\x00" in name or p.is_absolute()
                        or any(part in {".", "..", ""} for part in name.rstrip("/").split("/"))
                        or any(part.endswith((".", " ")) for part in p.parts)):
                    raise InputError("ZIP_UNSAFE_PATH")
                mode = item.external_attr >> 16
                if stat.S_ISLNK(mode) or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)):
                    raise InputError("ZIP_SPECIAL_FILE")
                if item.flag_bits & 1:
                    raise InputError("ZIP_ENCRYPTED")
                normalized = name.rstrip("/").casefold()
                if normalized in seen:
                    raise InputError("ZIP_DUPLICATE")
                seen.add(normalized)
                total += item.file_size
                if total > max_bytes or item.file_size > max_ratio * max(item.compress_size, 1):
                    raise InputError("ZIP_SIZE_LIMIT")
                gdb_parts = [i for i, part in enumerate(p.parts) if part.lower().endswith(".gdb")]
                if len(gdb_parts) != 1:
                    if item.is_dir() and not gdb_parts:
                        continue
                    raise InputError("ZIP_GDB_ONLY")
                at = gdb_parts[0]
                gdb_names.add("/".join(p.parts[:at + 1]))
                if not item.is_dir() and (len(p.parts) != at + 2 or not re.fullmatch(
                        r"(?:gdb|timestamps|a[0-9a-f]+\.(?:gdbtable|gdbtablx|gdbindexes|freelist|spx|atx|horizon)|a[0-9a-f]+\.[\w-]+\.atx)",
                        p.name, re.IGNORECASE)):
                    raise InputError("ZIP_GDB_MEMBER_INVALID")
            if len(gdb_names) != 1 or not any(not m.is_dir() for m in members):
                raise InputError("ZIP_ONE_GDB_REQUIRED")
            destination.mkdir(parents=True)
            written = 0
            for item in members:
                target = destination.joinpath(*PurePosixPath(item.filename).parts)
                target.resolve().relative_to(destination.resolve())
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zipped.open(item) as source, target.open("xb") as output:
                    while chunk := source.read(1024 * 1024):
                        written += len(chunk)
                        if written > max_bytes:
                            raise InputError("ZIP_SIZE_LIMIT")
                        output.write(chunk)
            return destination / next(iter(gdb_names))
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError, NotImplementedError) as exc:
        if destination.exists():
            shutil.rmtree(destination)
        if isinstance(exc, InputError):
            raise
        raise InputError("ZIP_INVALID") from exc
