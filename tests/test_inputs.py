import io
import stat
import zipfile

import pytest

from quality_platform.inputs import InputError, extract_gdb, shared_path


def archive(tmp_path, members):
    path = tmp_path / "input.zip"
    with zipfile.ZipFile(path, "w") as z:
        for name, value in members:
            z.writestr(name, value)
    return path


@pytest.mark.parametrize("name", ["../evil", "/evil", "C:/evil", "g.gdb/../evil", "g.gdb\\evil",
    "g.gdb/evil.exe", "g.gdb/a00001.gdbtable:ads", "g.gdb/a00001.gdbtable.", "g.gdb/a00001.gdbtable "])
def test_zip_rejects_unsafe_members(tmp_path, name):
    with pytest.raises(InputError):
        extract_gdb(archive(tmp_path, [(name, b"x")]), tmp_path / "out", max_bytes=1000)
    assert not (tmp_path / "out").exists()


def test_zip_valid_limits_and_multiple_gdb(tmp_path):
    path = archive(tmp_path, [("folder/test.gdb/gdb", b"header"), ("folder/test.gdb/a00000001.gdbtable", b"table")])
    result = extract_gdb(path, tmp_path / "out", max_bytes=1000)
    assert result.name == "test.gdb"
    assert (result / "gdb").read_bytes() == b"header"
    with pytest.raises(InputError, match="SIZE_LIMIT"):
        extract_gdb(path, tmp_path / "small", max_bytes=2)
    with pytest.raises(InputError, match="ENTRY_LIMIT"):
        extract_gdb(path, tmp_path / "many", max_bytes=1000, max_entries=1)
    path = archive(tmp_path, [("a.gdb/gdb", b"a"), ("b.gdb/gdb", b"b")])
    with pytest.raises(InputError, match="ONE_GDB"):
        extract_gdb(path, tmp_path / "two", max_bytes=1000)


@pytest.mark.parametrize("name,accepted", [
    ("sample.gdb/a0000000a.horizon", True),
    ("sample.gdb/readme.horizon", False),
    ("sample.gdb/a0000000a.horizon.exe", False),
])
def test_zip_native_horizon_member(tmp_path, name, accepted):
    path = archive(tmp_path, [("sample.gdb/gdb", b"header"), (name, b"native-component")])
    if accepted:
        result = extract_gdb(path, tmp_path / "out", max_bytes=1000)
        assert (result / "a0000000a.horizon").read_bytes() == b"native-component"
    else:
        with pytest.raises(InputError, match="ZIP_GDB_MEMBER_INVALID"):
            extract_gdb(path, tmp_path / "out", max_bytes=1000)


def test_zip_symlink_duplicate_and_bomb(tmp_path):
    special = zipfile.ZipInfo("a.gdb/a00000001.gdbtable")
    special.create_system = 3
    special.external_attr = (stat.S_IFLNK | 0o777) << 16
    path = archive(tmp_path, [(special, b"/etc/passwd")])
    with pytest.raises(InputError, match="SPECIAL_FILE"):
        extract_gdb(path, tmp_path / "symlink", max_bytes=1000)
    path = archive(tmp_path, [("a.gdb/gdb", b"x"), ("a.gdb/GDB", b"y")])
    with pytest.raises(InputError, match="DUPLICATE"):
        extract_gdb(path, tmp_path / "duplicate", max_bytes=1000)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.gdb/gdb", b"0" * 10000)
    with pytest.raises(InputError, match="SIZE_LIMIT"):
        extract_gdb(path, tmp_path / "bomb", max_bytes=20000, max_ratio=2)


@pytest.mark.parametrize("relative", ["../outside.gdb", "/outside.gdb", "C:/outside.gdb", "a\\b.gdb", "//host/share.gdb", "./a.gdb"])
def test_shared_rejects_traversal(tmp_path, relative):
    with pytest.raises(InputError):
        shared_path({"a": str(tmp_path)}, "a", relative)


def test_shared_valid_unknown_and_permission(tmp_path, monkeypatch):
    path = tmp_path / "county.gdb"
    path.mkdir()
    (path / "gdb").write_bytes(b"gdb")
    assert shared_path({"a": str(tmp_path)}, "a", "county.gdb") == path
    with pytest.raises(InputError, match="UNKNOWN_ROOT"):
        shared_path({}, "a", "county.gdb")
    import os
    monkeypatch.setattr(os, "scandir", lambda _: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(InputError, match="PATH_UNAVAILABLE"):
        shared_path({"a": str(tmp_path)}, "a", "county.gdb")
