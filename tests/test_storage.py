"""Тесты SQLite-хранилища."""
import pytest

from stats import digit_counts
from storage import Storage


@pytest.fixture
def store(tmp_path):
    return Storage(str(tmp_path / "test.db"))


def test_meta_roundtrip(store):
    assert store.get_meta("candidate_id") is None
    assert store.get_meta("candidate_id", "fallback") == "fallback"
    store.set_meta("candidate_id", "abc123")
    assert store.get_meta("candidate_id") == "abc123"


def test_meta_upsert_overwrites(store):
    store.set_meta("k", "v1")
    store.set_meta("k", "v2")
    assert store.get_meta("k") == "v2"


def test_save_and_has_file(store):
    assert store.has_file("f1.txt") is False
    store.save_file("f1.txt", "123", digit_counts("123"))
    assert store.has_file("f1.txt") is True
    assert store.count_files() == 1


def test_save_file_is_idempotent(store):
    store.save_file("f1.txt", "111", digit_counts("111"))
    store.save_file("f1.txt", "222", digit_counts("222"))  # INSERT OR REPLACE
    assert store.count_files() == 1
    files = store.list_files()
    assert files[0]["counts"]["2"] == 3
    assert files[0]["counts"]["1"] == 0


def test_list_files_sorted_and_no_content(store):
    store.save_file("b.txt", "22", digit_counts("22"))
    store.save_file("a.txt", "1", digit_counts("1"))
    files = store.list_files()
    assert [f["name"] for f in files] == ["a.txt", "b.txt"]
    assert files[0]["length"] == 1
    assert "content" not in files[0]  # тяжёлое поле не выгружается


def test_get_files_by_names(store):
    store.save_file("a.txt", "11", digit_counts("11"))
    store.save_file("b.txt", "22", digit_counts("22"))
    store.save_file("c.txt", "33", digit_counts("33"))
    rows = store.get_files(["a.txt", "c.txt"])
    assert [r["name"] for r in rows] == ["a.txt", "c.txt"]


def test_get_files_none_returns_all(store):
    store.save_file("a.txt", "11", digit_counts("11"))
    store.save_file("b.txt", "22", digit_counts("22"))
    rows = store.get_files(None)
    assert len(rows) == 2


def test_get_files_empty_list_returns_nothing(store):
    store.save_file("a.txt", "11", digit_counts("11"))
    assert store.get_files([]) == []


def test_persists_across_reopen(tmp_path):
    path = str(tmp_path / "persist.db")
    s1 = Storage(path)
    s1.save_file("a.txt", "123", digit_counts("123"))
    s1.set_meta("candidate_id", "keep-me")
    s2 = Storage(path)
    assert s2.count_files() == 1
    assert s2.has_file("a.txt") is True
    assert s2.get_meta("candidate_id") == "keep-me"