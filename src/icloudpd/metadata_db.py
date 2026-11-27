"""
--metadata-db: a SQLite mirror of how the library is organised in iCloud (albums, smart
albums such as Favorites or Screenshots, media type, deletion state), linked to the
downloaded files, which only carry the date in their path.
"""

import datetime
import logging
import os
import sqlite3
from typing import Any, Callable, Iterable, Mapping, Sequence

SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,           -- iCloud record name, stable across runs
    filename TEXT,
    created TEXT,                  -- ISO 8601
    added TEXT,
    item_type TEXT,                -- image | movie
    favorite INTEGER,
    width INTEGER,
    height INTEGER,
    size INTEGER,                  -- bytes of the original
    in_icloud INTEGER NOT NULL,    -- 1 while listed in the library
    deleted_at TEXT,               -- first run that saw it in Recently Deleted
    last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,         -- relative to --directory
    asset_id TEXT NOT NULL REFERENCES assets(id)
);
CREATE INDEX IF NOT EXISTS files_asset ON files(asset_id);
"""

# rewritten in full on each run, so recreated rather than migrated
ALBUM_SCHEMA = """
DROP TABLE IF EXISTS album_assets;
DROP TABLE IF EXISTS albums;
CREATE TABLE albums (
    id TEXT PRIMARY KEY,           -- iCloud id, kept when the album is renamed
    name TEXT NOT NULL,            -- "Folder/Album" for albums in folders
    kind TEXT NOT NULL             -- smart | user
);
CREATE TABLE album_assets (
    album_id TEXT NOT NULL REFERENCES albums(id),
    asset_id TEXT NOT NULL,
    PRIMARY KEY (album_id, asset_id)
);
CREATE INDEX album_assets_asset ON album_assets(asset_id);
"""

# ponytail: hidden photos are never downloaded, so they are not mirrored either
SKIPPED_ALBUMS = {"Hidden", "Recently Deleted"}


def _field(record: Mapping[str, Any], name: str) -> Any:
    return record.get("fields", {}).get(name, {}).get("value")


def _or_none(get: Callable[[], Any]) -> Any:
    """iCloud leaves some fields out for damaged or partial assets"""
    try:
        return get()
    except (KeyError, TypeError, ValueError, OSError):
        return None


def _asset_row(asset: Any, now: str) -> tuple[Any, ...]:
    dimensions = _or_none(lambda: asset.dimensions) or (None, None)
    return (
        asset.id,
        _or_none(lambda: asset.filename),
        _or_none(lambda: asset.created.isoformat()),
        _or_none(lambda: asset.added_date.isoformat()),
        _or_none(lambda: asset.item_type.value),
        1 if _field(asset._asset_record, "isFavorite") == 1 else 0,
        dimensions[0],
        dimensions[1],
        _or_none(lambda: asset.size),
        now,
    )


def _own_files(asset: Any, candidates: Iterable[str]) -> list[str]:
    """Existing candidates that belong to this asset. Candidates include the plain name and
    the size-suffixed one used when another asset has the same name: like the downloader,
    a file only matches when its size is the size of one of the asset's versions."""
    sizes = _or_none(lambda: {version.size for version in asset.versions.values()})
    return [
        path
        for path in dict.fromkeys(candidates)
        if os.path.isfile(path) and (not sizes or os.path.getsize(path) in sizes)
    ]


def sync_metadata_db(
    logger: logging.Logger,
    db_path: str,
    library: Any,
    directory: str,
    local_paths: Callable[[Any], Iterable[str]],
    smart_album_names: Sequence[str],
) -> None:
    """Mirror the library organisation into db_path, in one transaction: a failed or
    interrupted sync leaves the previous state untouched.
    local_paths(asset) gives the candidate local files; only existing ones are recorded."""
    logger.info("Updating metadata database %s...", db_path)
    now = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
    if os.path.dirname(db_path):
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
    con = sqlite3.connect(db_path)
    try:
        con.executescript(SCHEMA)
        with con:
            # whatever the library no longer lists (deleted for good, or hidden since) stays at 0
            con.execute("UPDATE assets SET in_icloud = 0")
            for asset in library.all:
                con.execute(
                    "INSERT INTO assets (id, filename, created, added, item_type, favorite,"
                    " width, height, size, in_icloud, deleted_at, last_seen)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, NULL, ?)"
                    " ON CONFLICT(id) DO UPDATE SET filename=excluded.filename,"
                    " created=excluded.created, added=excluded.added,"
                    " item_type=excluded.item_type, favorite=excluded.favorite,"
                    " width=excluded.width, height=excluded.height, size=excluded.size,"
                    " in_icloud=1, deleted_at=NULL, last_seen=excluded.last_seen",
                    _asset_row(asset, now),
                )
                con.execute("DELETE FROM files WHERE asset_id = ?", (asset.id,))
                con.executemany(
                    "INSERT OR REPLACE INTO files (path, asset_id) VALUES (?, ?)",
                    [
                        (os.path.relpath(path, directory), asset.id)
                        for path in _own_files(asset, local_paths(asset))
                    ],
                )
            for asset in library.recently_deleted:
                con.execute(
                    "UPDATE assets SET in_icloud = 0, deleted_at = COALESCE(deleted_at, ?)"
                    " WHERE id = ?",
                    (now, asset.id),
                )
                # --auto-delete just removed or moved its files: keep only what is still there
                # ponytail: copies moved by --deleted-directory are not tracked, add if needed
                con.execute("DELETE FROM files WHERE asset_id = ?", (asset.id,))
                con.executemany(
                    "INSERT OR REPLACE INTO files (path, asset_id) VALUES (?, ?)",
                    [
                        (os.path.relpath(path, directory), asset.id)
                        for path in _own_files(asset, local_paths(asset))
                    ],
                )

            for statement in ALBUM_SCHEMA.split(";"):
                if statement.strip():
                    con.execute(statement)
            for name, album in library.albums.items():
                if name in SKIPPED_ALBUMS:
                    continue
                kind = "smart" if name in smart_album_names else "user"
                # obj_type ends with the album's record name: stable across renames
                album_id = album.obj_type
                con.execute(
                    "INSERT INTO albums (id, name, kind) VALUES (?, ?, ?)", (album_id, name, kind)
                )
                con.executemany(
                    "INSERT OR IGNORE INTO album_assets (album_id, asset_id) VALUES (?, ?)",
                    [(album_id, asset.id) for asset in album],
                )
        counts = con.execute(
            "SELECT (SELECT COUNT(*) FROM assets WHERE in_icloud = 1),"
            " (SELECT COUNT(*) FROM files), (SELECT COUNT(*) FROM albums)"
        ).fetchone()
        logger.info(
            "Metadata database updated: %d assets in iCloud, %d local files, %d albums", *counts
        )
    finally:
        con.close()
