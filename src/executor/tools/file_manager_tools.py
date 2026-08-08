import hashlib
import mimetypes
import os
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

from langchain_core.tools import tool
from send2trash import send2trash


PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = PROJECT_ROOT / "workspace"
WORKSPACE.mkdir(exist_ok=True)

FILE_CATEGORIES = {
    "Documents": {
        ".pdf",
        ".doc",
        ".docx",
        ".txt",
        ".md",
        ".rtf",
        ".odt",
    },
    "Images": {
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".bmp",
        ".svg",
        ".webp",
    },
    "Videos": {
        ".mp4",
        ".mov",
        ".avi",
        ".mkv",
        ".wmv",
        ".webm",
    },
    "Audio": {
        ".mp3",
        ".wav",
        ".aac",
        ".flac",
        ".m4a",
    },
    "Archives": {
        ".zip",
        ".rar",
        ".7z",
        ".tar",
        ".gz",
    },
    "Code": {
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".html",
        ".css",
        ".json",
        ".yaml",
        ".yml",
        ".java",
        ".cpp",
        ".c",
    },
    "Spreadsheets": {
        ".csv",
        ".xls",
        ".xlsx",
    },
}

APP_COMMANDS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
}


def _workspace_path(relative_path: str = ".") -> Path:
    path = (WORKSPACE / relative_path).resolve()
    if path != WORKSPACE and WORKSPACE not in path.parents:
        raise ValueError("Path must stay inside the workspace folder.")
    return path


def _format_path(path: Path) -> str:
    return str(path.relative_to(WORKSPACE))


def _category_for(path: Path) -> str:
    suffix = path.suffix.lower()
    for category, extensions in FILE_CATEGORIES.items():
        if suffix in extensions:
            return category
    return "Other"


def _unique_destination(destination: Path) -> Path:
    if not destination.exists():
        return destination

    stem = destination.stem
    suffix = destination.suffix
    parent = destination.parent
    counter = 1

    while True:
        candidate = parent / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@tool
def list_files(folder: str = ".") -> str:
    """
    List files and folders inside a workspace folder.
    """
    try:
        folder_path = _workspace_path(folder)
        if not folder_path.exists():
            return f"Folder '{folder}' does not exist."
        if not folder_path.is_dir():
            return f"'{folder}' is not a folder."

        items = sorted(folder_path.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))
        if not items:
            return "Folder is empty."

        lines = []
        for item in items:
            item_type = "folder" if item.is_dir() else "file"
            lines.append(f"{item_type}: {_format_path(item)}")
        return "\n".join(lines)
    except Exception as exc:
        return f"Error listing files: {exc}"


@tool
def create_folder(folder_name: str) -> str:
    """
    Create a folder inside the workspace.
    """
    try:
        path = _workspace_path(folder_name)
        if path.exists():
            return f"Folder '{folder_name}' already exists."

        path.mkdir(parents=True)
        return f"Folder '{folder_name}' created successfully."
    except Exception as exc:
        return f"Error creating folder: {exc}"


@tool
def create_file(file_name: str, content: str = "") -> str:
    """
    Create a text file inside the workspace.
    """
    try:
        path = _workspace_path(file_name)
        if path.exists():
            return f"File '{file_name}' already exists."

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"File '{file_name}' created successfully."
    except Exception as exc:
        return f"Error creating file: {exc}"


@tool
def read_file(file_name: str) -> str:
    """
    Read a text file inside the workspace.
    """
    try:
        path = _workspace_path(file_name)
        if not path.exists():
            return f"File '{file_name}' does not exist."
        if not path.is_file():
            return f"'{file_name}' is not a file."

        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return f"File '{file_name}' is not a readable UTF-8 text file."
    except Exception as exc:
        return f"Error reading file: {exc}"


@tool
def rename_item(old_name: str, new_name: str) -> str:
    """
    Rename a file or folder inside the workspace.
    """
    try:
        old_path = _workspace_path(old_name)
        new_path = _workspace_path(new_name)

        if not old_path.exists():
            return f"'{old_name}' does not exist."
        if new_path.exists():
            return f"'{new_name}' already exists."

        new_path.parent.mkdir(parents=True, exist_ok=True)
        old_path.rename(new_path)
        return f"Renamed '{old_name}' to '{new_name}'."
    except Exception as exc:
        return f"Error renaming item: {exc}"


@tool
def move_file(source: str, destination_folder: str) -> str:
    """
    Move a file inside the workspace to another workspace folder.
    """
    try:
        source_path = _workspace_path(source)
        destination_path = _workspace_path(destination_folder)

        if not source_path.exists():
            return f"File '{source}' does not exist."
        if not source_path.is_file():
            return f"'{source}' is not a file."

        destination_path.mkdir(parents=True, exist_ok=True)
        final_path = _unique_destination(destination_path / source_path.name)
        shutil.move(str(source_path), str(final_path))
        return f"Moved '{source}' to '{_format_path(final_path)}'."
    except Exception as exc:
        return f"Error moving file: {exc}"


@tool
def open_application(app_name: str) -> str:
    """
    Open an approved Windows application by name: notepad, calculator, calc, paint, explorer.
    """
    app_key = app_name.strip().lower()
    if app_key not in APP_COMMANDS:
        allowed = ", ".join(sorted(APP_COMMANDS))
        return f"Application '{app_name}' is not approved. Approved apps: {allowed}."

    try:
        subprocess.Popen(APP_COMMANDS[app_key])
        return f"Application '{app_name}' opened successfully."
    except Exception as exc:
        return f"Error opening application: {exc}"


@tool
def open_file(file_name: str) -> str:
    """
    Open a workspace file with the default Windows application.
    """
    try:
        path = _workspace_path(file_name)
        if not path.exists():
            return f"File '{file_name}' does not exist."
        if not path.is_file():
            return f"'{file_name}' is not a file."

        os.startfile(path)
        return f"File '{file_name}' opened successfully."
    except Exception as exc:
        return f"Error opening file: {exc}"


@tool
def search_files(query: str, folder: str = ".", extension: str = "") -> str:
    """
    Search workspace files by filename and optional extension.
    """
    try:
        folder_path = _workspace_path(folder)
        if not folder_path.exists():
            return f"Folder '{folder}' does not exist."

        normalized_query = query.lower().strip()
        normalized_extension = extension.lower().strip()
        if normalized_extension and not normalized_extension.startswith("."):
            normalized_extension = f".{normalized_extension}"

        matches = []
        for path in folder_path.rglob("*"):
            if not path.is_file():
                continue
            if normalized_extension and path.suffix.lower() != normalized_extension:
                continue
            if normalized_query in path.name.lower():
                matches.append(_format_path(path))

        if not matches:
            return "No matching files found."
        return "\n".join(sorted(matches))
    except Exception as exc:
        return f"Error searching files: {exc}"


@tool
def get_file_metadata(file_name: str) -> dict[str, Any] | str:
    """
    Return metadata for a workspace file.
    """
    try:
        path = _workspace_path(file_name)
        if not path.exists():
            return f"File '{file_name}' does not exist."
        if not path.is_file():
            return f"'{file_name}' is not a file."

        stat = path.stat()
        mime_type, _ = mimetypes.guess_type(path.name)
        return {
            "path": _format_path(path),
            "name": path.name,
            "extension": path.suffix.lower(),
            "category": _category_for(path),
            "mime_type": mime_type or "unknown",
            "size_bytes": stat.st_size,
            "modified_timestamp": stat.st_mtime,
        }
    except Exception as exc:
        return f"Error reading metadata: {exc}"


@tool
def organize_files_by_type(folder: str = ".", dry_run: bool = True) -> str:
    """
    Organize files in a workspace folder into type-based category folders.
    Use dry_run=True to preview and dry_run=False to move files.
    """
    try:
        folder_path = _workspace_path(folder)
        if not folder_path.exists():
            return f"Folder '{folder}' does not exist."
        if not folder_path.is_dir():
            return f"'{folder}' is not a folder."

        planned_moves = []
        for path in folder_path.iterdir():
            if not path.is_file():
                continue

            category = _category_for(path)
            destination_folder = folder_path / category
            destination = _unique_destination(destination_folder / path.name)
            planned_moves.append((path, destination))

        if not planned_moves:
            return "No files found to organize."

        if dry_run:
            lines = ["Dry run: planned file organization:"]
            lines.extend(
                f"{_format_path(source)} -> {_format_path(destination)}"
                for source, destination in planned_moves
            )
            return "\n".join(lines)

        moved = []
        for source, destination in planned_moves:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
            moved.append(f"{_format_path(source)} -> {_format_path(destination)}")

        return "Organized files:\n" + "\n".join(moved)
    except Exception as exc:
        return f"Error organizing files: {exc}"


@tool
def find_duplicates(folder: str = ".") -> str:
    """
    Find duplicate files in the workspace by size and SHA-256 hash.
    """
    try:
        folder_path = _workspace_path(folder)
        if not folder_path.exists():
            return f"Folder '{folder}' does not exist."
        if not folder_path.is_dir():
            return f"'{folder}' is not a folder."

        files_by_size = defaultdict(list)
        for path in folder_path.rglob("*"):
            if path.is_file():
                files_by_size[path.stat().st_size].append(path)

        duplicates = []
        for same_size_files in files_by_size.values():
            if len(same_size_files) < 2:
                continue

            files_by_hash = defaultdict(list)
            for path in same_size_files:
                files_by_hash[_file_hash(path)].append(path)

            for same_hash_files in files_by_hash.values():
                if len(same_hash_files) > 1:
                    duplicates.append([_format_path(path) for path in same_hash_files])

        if not duplicates:
            return "No duplicate files found."

        lines = ["Duplicate groups:"]
        for index, group in enumerate(duplicates, start=1):
            lines.append(f"Group {index}:")
            lines.extend(f"- {file_name}" for file_name in group)
        return "\n".join(lines)
    except Exception as exc:
        return f"Error finding duplicates: {exc}"


@tool
def delete_file(file_name: str) -> str:
    """
    Soft-delete a workspace file by moving it to the system Recycle Bin/Trash.
    """
    try:
        path = _workspace_path(file_name)
        if not path.exists():
            return f"File '{file_name}' does not exist."
        if not path.is_file():
            return f"'{file_name}' is not a file."

        send2trash(str(path))
        return f"File '{file_name}' moved to Trash successfully."
    except Exception as exc:
        return f"Error deleting file: {exc}"


FILE_TOOLS = [
    list_files,
    create_folder,
    create_file,
    read_file,
    rename_item,
    move_file,
    open_application,
    open_file,
    search_files,
    get_file_metadata,
    organize_files_by_type,
    find_duplicates,
    delete_file,
]
