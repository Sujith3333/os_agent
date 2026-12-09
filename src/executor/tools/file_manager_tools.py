from __future__ import annotations

import difflib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from langchain_core.tools import tool
from send2trash import send2trash

from ._workspace import get_workspace_root, workspace_path

_ALLOWED_APPS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"] if sys.platform == "win32" else ["gedit"],
    "calc": ["calc.exe"] if sys.platform == "win32" else ["gnome-calculator"],
    "paint": ["mspaint.exe"] if sys.platform == "win32" else ["kolourpaint"],
}

_CATEGORY_BY_EXT: dict[str, str] = {
    ".txt": "Documents", ".md": "Documents", ".rst": "Documents", ".adoc": "Documents",
    ".doc": "Documents", ".docx": "Documents", ".pdf": "Documents",

    ".png": "Images", ".jpg": "Images", ".jpeg": "Images", ".gif": "Images", ".svg": "Images",
    ".mp3": "Audio", ".wav": "Audio",
    ".mp4": "Video", ".mov": "Video",

    ".zip": "Archives", ".tar": "Archives", ".gz": "Archives", ".7z": "Archives",

    ".py": "Code", ".js": "Code", ".ts": "Code", ".tsx": "Code", ".jsx": "Code",
    ".html": "Code", ".css": "Code", ".scss": "Code", ".sass": "Code", ".less": "Code",
    ".go": "Code", ".rs": "Code", ".java": "Code", ".kt": "Code", ".kts": "Code",
    ".c": "Code", ".cpp": "Code", ".h": "Code", ".hpp": "Code", ".cs": "Code",
    ".rb": "Code", ".php": "Code", ".sh": "Code", ".bash": "Code", ".zsh": "Code",
    ".ps1": "Code", ".bat": "Code", ".cmd": "Code", ".scala": "Code", ".swift": "Code",
    ".dart": "Code", ".r": "Code", ".vue": "Code", ".svelte": "Code",

    ".json": "Data", ".jsonl": "Data", ".ndjson": "Data", ".yaml": "Data", ".yml": "Data",
    ".toml": "Data", ".ini": "Data", ".cfg": "Data", ".conf": "Data", ".env": "Data",
    ".xml": "Data", ".sql": "Data", ".prisma": "Data", ".csv": "Data", ".tsv": "Data",
    ".ipynb": "Data", ".tf": "Data", ".tfvars": "Data", ".proto": "Data",
    ".graphql": "Data", ".gql": "Data",

    ".log": "Logs", ".out": "Logs", ".err": "Logs",
}

@tool(response_format="content_and_artifact")
def list_files(path: str = ".") -> tuple[str, dict]:
    """Lists all files and folders in a specified workspace directory."""
    try:
        folder_path = path if path and path != "." else "."
        p = workspace_path(folder_path)
        items = [
            {"name": item.name, "type": "folder" if item.is_dir() else "file"}
            for item in sorted(p.iterdir())
        ]
        if not items:
            msg = f"No files or folders found in '{folder_path}'." if folder_path != "." else "No files or folders found."
            return msg, {"success": True, "items": []}

        item_lines = [
            f"[Folder] {item['name']}/" if item["type"] == "folder" else f"[File] {item['name']}"
            for item in items
        ]
        header = f"Found {len(items)} item(s) in '{folder_path}':" if folder_path != "." else f"Found {len(items)} item(s):"
        msg = f"{header}\n" + "\n".join(f"  {line}" for line in item_lines)
        return msg, {"success": True, "items": items}
    except Exception as exc:
        return f"Error listing files: {exc}", {"success": False, "error": str(exc)}

def _validate_entry_name(name: str) -> None:
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError(f"Invalid entry name '{name}': must be a single file or folder name")
@tool(response_format="content_and_artifact")
def create_folder(name: str, path: str = ".") -> tuple[str, dict]:
    """Creates a new folder inside the workspace root (or inside subfolder if path is provided)."""
    try:
        _validate_entry_name(name)
        folder_path = path if path and path != "." else "."
        workspace_path(folder_path)
        target = workspace_path(str(Path(folder_path) / name))
        target.mkdir(parents=True, exist_ok=True)
        rel = str(target.relative_to(Path(get_workspace_root()).resolve()))
        msg = f"Folder '{name}' created in '{folder_path}'." if folder_path != "." else f"Folder '{name}' created successfully."
        return msg, {"success": True, "path": rel}
    except Exception as exc:
        return f"Error creating folder: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def create_file(name: str, path: str = ".", content: str = "") -> tuple[str, dict]:
    """Creates a new text-based file in the workspace root (or inside subfolder if path is provided)."""
    try:
        _validate_entry_name(name)
        folder_path = path if path and path != "." else "."
        parent = workspace_path(folder_path)
        target = workspace_path(str(Path(folder_path) / name))
        if target.exists():
            return f"File '{name}' already exists.", {"success": False, "error": "already_exists"}
        parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        rel = str(target.relative_to(Path(get_workspace_root()).resolve()))
        msg = f"File '{name}' created in '{folder_path}'." if folder_path != "." else f"File '{name}' created successfully."
        return msg, {"success": True, "path": rel}
    except Exception as exc:
        return f"Error creating file: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def write_file(path: str, content: str = "", append: bool = False, new_line: bool = False) -> tuple[str, dict]:
    """Writes, overwrites, or appends text content to a file inside the workspace."""
    try:
        target = workspace_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        separator = ""
        if append and new_line and target.exists():
            with target.open("rb") as f:
                f.seek(0, os.SEEK_END)
                if f.tell() > 0:
                    f.seek(-1, os.SEEK_END)
                    if f.read(1) != b"\n":
                        separator = "\n"
        mode = "a" if append else "w"
        with target.open(mode, encoding="utf-8") as f:
            f.write(separator + content)
        rel = str(target.relative_to(Path(get_workspace_root()).resolve()))
        action = "appended to" if append else "written to"
        msg = f"Content {action} '{rel}'."
        return msg, {"success": True, "path": rel, "bytes_written": len(content.encode("utf-8")), "appended": append}
    except Exception as exc:
        return f"Error writing to file: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def read_file(path: str) -> tuple[str, dict]:
    """Reads and returns the content of a file inside the workspace."""
    try:
        p = workspace_path(path)
        text = p.read_text(encoding="utf-8", errors="replace")
        return text, {"success": True, "content": text}
    except Exception as exc:
        return f"Error reading file: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def rename_item(path: str, new_name: str) -> tuple[str, dict]:
    """Renames a file or folder inside the workspace."""
    try:
        p = workspace_path(path)
        new_path = p.with_name(new_name)
        p.rename(new_path)
        rel = str(new_path.relative_to(Path(get_workspace_root()).resolve()))
        return f"'{path}' renamed to '{new_name}'.", {"success": True, "path": rel}
    except Exception as exc:
        return f"Error renaming item: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def move_file(src: str, dst: str) -> tuple[str, dict]:
    """Moves a file from one folder to another."""
    try:
        source = workspace_path(src)
        root = Path(get_workspace_root()).resolve()
        dest = workspace_path(dst)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(dest))
        rel = str(dest.relative_to(root))
        return f"Moved '{src}' to '{dst}'.", {"success": True, "path": rel}
    except Exception as exc:
        return f"Error moving file: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def open_application(app_name: str) -> tuple[str, dict]:
    """Launches pre-defined system desktop applications (notepad, calc, paint)."""
    try:
        app = app_name.lower()
        if app not in _ALLOWED_APPS:
            raise ValueError(f"'{app_name}' is not a whitelisted application")
        subprocess.Popen(_ALLOWED_APPS[app])  # noqa: S603 -- fixed whitelist
        return f"Launched '{app_name}'.", {"success": True, "launched": app}
    except Exception as exc:
        return f"Error opening application: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def open_file(path: str) -> tuple[str, dict]:
    """Opens a file using the host operating system's default program."""
    try:
        p = workspace_path(path)
        if sys.platform == "win32":
            os.startfile(p)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
        return f"Opened '{path}'.", {"success": True, "opened": str(p)}
    except Exception as exc:
        return f"Error opening file: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def search_files(query: str, extension: str = "") -> tuple[str, dict]:
    """Searches for files matching a text query and/or file extension."""
    try:
        root = Path(get_workspace_root()).resolve()
        q = query.lower()
        items = []
        for dirpath, _dirs, files in os.walk(root):
            for fname in files:
                if extension and not fname.endswith(extension):
                    continue
                if q and q not in fname.lower():
                    continue
                items.append({"path": str(Path(dirpath, fname).relative_to(root))})
        if not items:
            return "No matching files found.", {"success": True, "items": []}
        item_lines = [f"  - {it['path']}" for it in items]
        msg = f"Found {len(items)} matching file(s):\n" + "\n".join(item_lines)
        return msg, {"success": True, "items": items}
    except Exception as exc:
        return f"Error searching files: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def get_file_metadata(path: str) -> tuple[str, dict]:
    """Retrieves details like file size, modified time, extension, and category."""
    try:
        p = workspace_path(path)
        stat = p.stat()
        ext = p.suffix.lower()
        data = {
            "size_bytes": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            "extension": ext,
            "category": _CATEGORY_BY_EXT.get(ext, "Other"),
        }
        return f"Metadata for '{path}': {data['size_bytes']} bytes, {data['category']}.", {"success": True, **data}
    except Exception as exc:
        return f"Error getting file metadata: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def organize_files_by_type(path: str = ".") -> tuple[str, dict]:
    """Sorts and moves files into organized subfolders (e.g. Documents, Images)."""
    try:
        folder_path = path if path and path != "." else "."
        p = workspace_path(folder_path)
        root = Path(get_workspace_root()).resolve()
        moved = []
        for item in list(p.iterdir()):
            if item.is_dir():
                continue
            category = _CATEGORY_BY_EXT.get(item.suffix.lower(), "Other")
            dest_dir = p / category
            dest_dir.mkdir(exist_ok=True)
            dest = dest_dir / item.name
            counter = 1
            while dest.exists():
                dest = dest_dir / f"{item.stem}_{counter}{item.suffix}"
                counter += 1
            shutil.move(str(item), str(dest))
            moved.append(str(dest.relative_to(root)))
        msg = f"Organized {len(moved)} file(s) in '{folder_path}'." if folder_path != "." else f"Organized {len(moved)} file(s) successfully."
        return msg, {"success": True, "moved": moved}
    except Exception as exc:
        return f"Error organizing files: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def find_duplicates(path: str = ".") -> tuple[str, dict]:
    """Identifies duplicate files in a folder using MD5 hash matching."""
    try:
        folder_path = path if path and path != "." else "."
        p = workspace_path(folder_path)
        root = Path(get_workspace_root()).resolve()
        by_size: dict[int, list[Path]] = {}
        for dirpath, _dirs, files in os.walk(p):
            for fname in files:
                fpath = Path(dirpath, fname)
                by_size.setdefault(fpath.stat().st_size, []).append(fpath)

        hashes: dict[str, list[str]] = {}
        for size_group in by_size.values():
            if len(size_group) < 2:
                continue
            for fpath in size_group:
                h = hashlib.md5()
                with fpath.open("rb") as f:
                    for chunk in iter(lambda: f.read(65536), b""):
                        h.update(chunk)
                hashes.setdefault(h.hexdigest(), []).append(str(fpath.relative_to(root)))
        groups = [g for g in hashes.values() if len(g) > 1]
        if not groups:
            msg = f"No duplicate files found in '{folder_path}'." if folder_path != "." else "No duplicate files found."
            return msg, {"success": True, "duplicate_groups": []}

        group_lines = []
        for i, group in enumerate(groups, 1):
            group_lines.append(f"  Group {i}:\n" + "\n".join(f"    - {f}" for f in group))
        header = f"Found {len(groups)} duplicate group(s) in '{folder_path}':" if folder_path != "." else f"Found {len(groups)} duplicate group(s):"
        msg = f"{header}\n" + "\n".join(group_lines)
        return msg, {"success": True, "duplicate_groups": groups}
    except Exception as exc:
        return f"Error finding duplicates: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def copy_file(src: str, dst: str) -> tuple[str, dict]:
    """Copies a file or folder to a new destination within the workspace."""
    try:
        source = workspace_path(src)
        root = Path(get_workspace_root()).resolve()
        dest = workspace_path(dst)

        if not source.exists():
            return f"Source '{src}' does not exist.", {"success": False, "error": "not_found"}

        if source.is_dir():
            shutil.copytree(str(source), str(dest), dirs_exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.is_dir():
                dest = dest / source.name
            shutil.copy2(str(source), str(dest))

        rel = str(dest.relative_to(root))
        return f"Copied '{src}' to '{dst}'.", {"success": True, "path": rel}
    except Exception as exc:
        return f"Error copying file: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def zip_files(paths: list[str], output_zip: str) -> tuple[str, dict]:
    """Compresses specified files and folders into a zip archive inside the workspace."""
    try:
        root = Path(get_workspace_root()).resolve()
        zip_target = workspace_path(output_zip)
        zip_target.parent.mkdir(parents=True, exist_ok=True)

        count = 0
        with zipfile.ZipFile(zip_target, "w", zipfile.ZIP_DEFLATED) as zf:
            for p_str in paths:
                p = workspace_path(p_str)
                if not p.exists():
                    continue
                if p.is_file():
                    arcname = p.name
                    zf.write(p, arcname=arcname)
                    count += 1
                elif p.is_dir():
                    for root_dir, _, files in os.walk(p):
                        for f in files:
                            file_path = Path(root_dir, f)
                            arcname = str(file_path.relative_to(p.parent))
                            zf.write(file_path, arcname=arcname)
                            count += 1

        rel = str(zip_target.relative_to(root))
        return f"Compressed {count} item(s) into '{rel}'.", {"success": True, "path": rel, "files_count": count}
    except Exception as exc:
        return f"Error creating zip archive: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def unzip_file(zip_path: str, extract_to: str = ".") -> tuple[str, dict]:
    """Extracts a zip archive into a workspace folder with Zip-Slip path traversal protection."""
    try:
        source = workspace_path(zip_path)
        dest_folder = extract_to if extract_to and extract_to != "." else "."
        dest_dir = workspace_path(dest_folder)
        dest_dir.mkdir(parents=True, exist_ok=True)
        root = Path(get_workspace_root()).resolve()

        if not source.exists():
            return f"Zip file '{zip_path}' does not exist.", {"success": False, "error": "not_found"}

        extracted = []
        with zipfile.ZipFile(source, "r") as zf:
            for member in zf.infolist():
                target_path = (dest_dir / member.filename).resolve()
                try:
                    target_path.relative_to(dest_dir)
                    target_path.relative_to(root)
                except ValueError as exc:
                    raise ValueError(f"Zip member '{member.filename}' attempts path traversal outside workspace") from exc

                if member.is_dir():
                    target_path.mkdir(parents=True, exist_ok=True)
                else:
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as source_file, target_path.open("wb") as target_file:
                        shutil.copyfileobj(source_file, target_file)
                    extracted.append(str(target_path.relative_to(root)))

        msg = f"Extracted {len(extracted)} file(s) into '{dest_folder}'." if dest_folder != "." else f"Extracted {len(extracted)} file(s) successfully."
        return msg, {"success": True, "extracted_files": extracted, "dest": str(dest_dir.relative_to(root))}
    except Exception as exc:
        return f"Error extracting zip file: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def search_file_content(query: str, path: str = ".", extension: str = "") -> tuple[str, dict]:
    """Searches for text content (grep) inside text-based files in the workspace using ripgrep."""
    try:
        folder_path = path if path and path != "." else "."
        start_dir = Path(workspace_path(folder_path)).resolve()
        root = Path(get_workspace_root()).resolve()

        rg_bin = shutil.which("rg") or shutil.which("rg.exe")
        if not rg_bin:
            candidate = Path(sys.prefix) / "Scripts" / "rg.exe"
            rg_bin = str(candidate) if candidate.exists() else "rg"

        cmd = [
            rg_bin,
            "--json",
            "--ignore-case",
            "--hidden",             # Search hidden text/config files (.env, .github, etc.)
            "--no-ignore-vcs",      # Search gitignored text files (.env, logs, local configs)
            "--glob", "!.git/*",    # Skip internal .git repository objects
            "--follow",             # Follow directory symlinks
        ]
        if extension:
            glob_pat = f"*{extension}" if extension.startswith(".") else f"*.{extension}"
            cmd.extend(["--glob", glob_pat])

        cmd.extend(["--", query, str(start_dir)])

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )

        matches = []
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except Exception:
                continue

            if data.get("type") == "match":
                payload = data.get("data", {})
                file_text = payload.get("path", {}).get("text", "")
                if not file_text:
                    continue

                file_path = Path(file_text)
                try:
                    rel_file = str(file_path.relative_to(root))
                except ValueError:
                    rel_file = str(file_path)

                line_no = payload.get("line_number", 0)
                matched_line = payload.get("lines", {}).get("text", "").strip()
                snippet = matched_line[:117] + "..." if len(matched_line) > 120 else matched_line

                matches.append({
                    "file": rel_file,
                    "line": line_no,
                    "content": snippet,
                })

        if not matches:
            return f"No matches found for '{query}'.", {"success": True, "query": query, "matches": []}

        match_lines = [f"  - {m['file']}:L{m['line']}: {m['content']}" for m in matches[:20]]
        if len(matches) > 20:
            match_lines.append(f"  ... and {len(matches) - 20} more match(es).")

        msg = f"Found {len(matches)} match(es) for '{query}':\n" + "\n".join(match_lines)
        return msg, {"success": True, "query": query, "matches": matches}
    except Exception as exc:
        return f"Error searching file content: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def count_lines_and_words(path: str) -> tuple[str, dict]:
    """Counts total lines, words, and characters in a text or code file."""
    try:
        target = workspace_path(path)
        if not target.exists():
            return f"File '{path}' does not exist.", {"success": False, "error": "not_found"}
        if not target.is_file():
            return f"'{path}' is not a file.", {"success": False, "error": "not_a_file"}

        text = target.read_text(encoding="utf-8", errors="replace")
        lines = len(text.splitlines())
        words = len(text.split())
        chars = len(text)
        rel = str(target.relative_to(Path(get_workspace_root()).resolve()))

        msg = f"'{path}': {lines} lines, {words} words, {chars} characters."
        return msg, {"success": True, "lines": lines, "words": words, "characters": chars, "path": rel}
    except Exception as exc:
        return f"Error counting lines and words: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def compare_files(path1: str, path2: str) -> tuple[str, dict]:
    """Compares two text files and returns their unified diff."""
    try:
        p1 = workspace_path(path1)
        p2 = workspace_path(path2)

        if not p1.exists():
            return f"File '{path1}' does not exist.", {"success": False, "error": "not_found"}
        if not p2.exists():
            return f"File '{path2}' does not exist.", {"success": False, "error": "not_found"}

        lines1 = p1.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        lines2 = p2.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)

        diff = list(difflib.unified_diff(lines1, lines2, fromfile=path1, tofile=path2))
        if not diff:
            return f"Files '{path1}' and '{path2}' are identical.", {"success": True, "identical": True, "diff": ""}

        diff_text = "".join(diff)
        msg = f"Differences between '{path1}' and '{path2}':\n{diff_text}"
        return msg, {"success": True, "identical": False, "diff": diff_text}
    except Exception as exc:
        return f"Error comparing files: {exc}", {"success": False, "error": str(exc)}

@tool(response_format="content_and_artifact")
def delete_file(file_name: str) -> tuple[str, dict]:
    """
    Soft-delete a workspace file by moving it to the system Recycle Bin/Trash.
    """
    try:
        path = workspace_path(file_name)
        if not path.exists():
            return f"File '{file_name}' does not exist.", {"success": False, "error": "not_found"}
        if not path.is_file():
            return f"'{file_name}' is not a file.", {"success": False, "error": "not_a_file"}

        send2trash(str(path))
        return f"File '{file_name}' moved to Trash successfully.", {"success": True, "deleted": str(path)}
    except Exception as exc:
        return f"Error deleting file: {exc}", {"success": False, "error": str(exc)}

FILE_TOOLS = [
    list_files,
    create_folder,
    create_file,
    write_file,
    read_file,
    copy_file,
    rename_item,
    move_file,
    zip_files,
    unzip_file,
    search_files,
    search_file_content,
    count_lines_and_words,
    compare_files,
    open_application,
    open_file,
    get_file_metadata,
    organize_files_by_type,
    find_duplicates,
    delete_file,
]
