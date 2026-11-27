import contextlib
import datetime
import logging
import os
import sqlite3
import tempfile
from types import SimpleNamespace
from typing import Any

from icloudpd.metadata_db import sync_metadata_db
from pyicloud_ipd.item_type import AssetItemType

SMART = ["Favorites", "Hidden", "Recently Deleted"]


class Album(list[Any]):
    def __init__(self, obj_type: str, *assets: Any) -> None:
        super().__init__(assets)
        self.obj_type = obj_type


def asset(asset_id: str, *sizes: int, favorite: bool = False) -> Any:
    return SimpleNamespace(
        id=asset_id,
        filename=f"{asset_id}.HEIC",
        created=datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC),
        added_date=datetime.datetime(2024, 1, 2, tzinfo=datetime.UTC),
        item_type=AssetItemType.IMAGE,
        dimensions=(4032, 3024),
        size=sizes[0],
        versions={i: SimpleNamespace(size=s) for i, s in enumerate(sizes)},
        _asset_record={"fields": {"isFavorite": {"value": 1 if favorite else 0}}},
    )


def test_sync_metadata_db() -> None:
    with tempfile.TemporaryDirectory() as data:
        files = {"d/A.HEIC": 3, "d/A_HEVC.MOV": 5, "d/lp.HEIC": 4, "d/lp-7.HEIC": 7}
        for rel, size in files.items():
            os.makedirs(os.path.join(data, "d"), exist_ok=True)
            with open(os.path.join(data, rel), "wb") as f:
                f.write(b"x" * size)
        a, b, c, d = asset("A", 3, 5, favorite=True), asset("B", 4), asset("C", 7), asset("D", 9)
        # B and C share the name lp.HEIC: C was downloaded with the size suffix
        candidates = {
            "A": ["d/A.HEIC", "d/A_HEVC.MOV"],
            "B": ["d/lp.HEIC", "d/lp-4.HEIC"],
            "C": ["d/lp.HEIC", "d/lp-7.HEIC"],
            "D": ["d/D.HEIC"],
        }
        db = os.path.join(data, "meta", "icloud.sqlite")

        def run(
            all_: list[Any], deleted: list[Any], albums: dict[str, list[Any]]
        ) -> sqlite3.Connection:
            library = SimpleNamespace(all=all_, recently_deleted=deleted, albums=albums)
            sync_metadata_db(
                logging.getLogger("test"),
                db,
                library,
                data,
                lambda x: [os.path.join(data, p) for p in candidates[x.id]],
                SMART,
            )
            return sqlite3.connect(db)

        fav = Album("Fav", a)
        con = run(
            [a, b, c, d],
            [],
            {"Favorites": fav, "Hidden": Album("Hid", d), "Vacances/Été": Album("X:r1", a, c)},
        )
        assert dict(con.execute("SELECT path, asset_id FROM files")) == {
            "d/A.HEIC": "A",
            "d/A_HEVC.MOV": "A",
            "d/lp.HEIC": "B",  # not C: its size is not C's
            "d/lp-7.HEIC": "C",
        }
        assert sorted(con.execute("SELECT id, name, kind FROM albums")) == [
            ("Fav", "Favorites", "smart"),
            ("X:r1", "Vacances/Été", "user"),
        ]  # Hidden is not mirrored
        assert sorted(con.execute("SELECT album_id, asset_id FROM album_assets")) == [
            ("Fav", "A"),
            ("X:r1", "A"),
            ("X:r1", "C"),
        ]
        assert con.execute("SELECT favorite, item_type FROM assets WHERE id='A'").fetchone() == (
            1,
            "image",
        )

        # C deleted on the phone (--auto-delete removed its file), D gone for good, album removed
        os.remove(os.path.join(data, "d/lp-7.HEIC"))
        con = run([a, b], [c], {"Favorites": fav})
        assert con.execute("SELECT COUNT(*) FROM files WHERE asset_id='C'").fetchone() == (0,)
        state = {
            r[0]: r[1:]
            for r in con.execute("SELECT id, in_icloud, deleted_at IS NOT NULL FROM assets")
        }
        assert state == {"A": (1, 0), "B": (1, 0), "C": (0, 1), "D": (0, 0)}
        first_deleted = con.execute("SELECT deleted_at FROM assets WHERE id='C'").fetchone()
        assert [r[0] for r in con.execute("SELECT name FROM albums")] == ["Favorites"]

        # still in Recently Deleted: the first deletion date is kept; album renamed, same id
        con = run([a, b], [c], {"Favorites": fav, "Été 2024": Album("X:r1", a)})
        assert con.execute("SELECT name FROM albums WHERE id='X:r1'").fetchone() == ("Été 2024",)
        assert con.execute("SELECT deleted_at FROM assets WHERE id='C'").fetchone() == first_deleted

        # restored in iCloud
        con = run([a, b, c], [], {"Favorites": fav})
        assert con.execute("SELECT in_icloud, deleted_at FROM assets WHERE id='C'").fetchone() == (
            1,
            None,
        )
        con.close()


def test_failed_sync_keeps_previous_state() -> None:
    with tempfile.TemporaryDirectory() as data:
        db = os.path.join(data, "icloud.sqlite")
        ok = SimpleNamespace(
            all=[asset("A", 3)],
            recently_deleted=[],
            albums={"Favorites": Album("Fav", asset("A", 3))},
        )
        sync_metadata_db(logging.getLogger("test"), db, ok, data, lambda x: [], SMART)

        def broken() -> Any:
            yield asset("B", 3)
            raise RuntimeError("network")

        class BrokenAlbum(Album):
            def __iter__(self) -> Any:
                return broken()

        # failing while listing the library, then while listing an album (after the album
        # tables were recreated)
        for bad in (
            SimpleNamespace(all=broken(), recently_deleted=[], albums={}),
            SimpleNamespace(
                all=[asset("A", 3)], recently_deleted=[], albums={"Favorites": BrokenAlbum("Fav")}
            ),
        ):
            with contextlib.suppress(RuntimeError):
                sync_metadata_db(logging.getLogger("test"), db, bad, data, lambda x: [], SMART)
        con = sqlite3.connect(db)
        assert list(con.execute("SELECT id, in_icloud FROM assets")) == [("A", 1)]
        assert list(con.execute("SELECT album_id, asset_id FROM album_assets")) == [("Fav", "A")]
        con.close()
