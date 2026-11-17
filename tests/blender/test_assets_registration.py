# SPDX-FileCopyrightText: 2026 The Painterly Authors
# SPDX-License-Identifier: GPL-3.0-or-later
"""The demo asset library's registration in the preferences (V1X-EXACT-10). Fast: no Blender run.

``painterly.assets`` adds one library entry to ``preferences.filepaths.asset_libraries`` and removes
only that entry. The preferences here are a stand-in with the same two methods (``new``, ``remove``)
and the attributes the module reads (``name``, ``path``), so the rules are checked without Blender.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from painterly import assets


class FakeLibrary:
    """One user asset library: a name and a directory, as ``UserAssetLibrary`` has them."""

    def __init__(self, name: str, path: str) -> None:
        self.name = name
        self.path = path
        self.import_method = "FOLLOW_PREFS"  # the UserAssetLibrary default


class FakeLibraries(list):
    """The ``asset_libraries`` collection: ``new(name=..., directory=...)`` and ``remove``."""

    def new(self, name: str, directory: str) -> FakeLibrary:
        library = FakeLibrary(name, directory)
        self.append(library)
        return library

    def remove(self, library: FakeLibrary) -> None:
        for index, item in enumerate(self):
            if item is library:
                del self[index]
                return
        raise ValueError("not in the collection")


def fake_preferences(*libraries: FakeLibrary) -> SimpleNamespace:
    """Preferences whose asset libraries are ``libraries``, in order."""
    return SimpleNamespace(filepaths=SimpleNamespace(asset_libraries=FakeLibraries(libraries)))


@pytest.fixture(autouse=True)
def _clean_module_state():
    """Each test starts with no registration of ours recorded."""
    assets.unregister(fake_preferences())
    yield
    assets.unregister(fake_preferences())


def _ours(prefs: SimpleNamespace) -> list[FakeLibrary]:
    return [lib for lib in prefs.filepaths.asset_libraries if lib.name == assets.LIBRARY_NAME]


def test_registering_twice_adds_one_entry() -> None:
    prefs = fake_preferences()
    assets.register(prefs)
    assets.register(prefs)
    entries = _ours(prefs)
    assert len(entries) == 1
    assert entries[0].path == str(assets.ASSETS_DIR)
    assert entries[0].import_method == "APPEND"
    assert len(prefs.filepaths.asset_libraries) == 1


def test_the_demo_library_imports_by_append() -> None:
    prefs = fake_preferences()
    assets.register(prefs)
    (entry,) = _ours(prefs)
    assert entry.import_method == "APPEND" == assets.IMPORT_METHOD


def test_an_existing_user_library_with_another_directory_is_kept() -> None:
    user = FakeLibrary("Studio", "/data/studio-assets")
    prefs = fake_preferences(user)
    assets.register(prefs)
    assets.unregister(prefs)
    assert list(prefs.filepaths.asset_libraries) == [user]
    assert user.path == "/data/studio-assets"


def test_unregister_removes_only_our_entry() -> None:
    user = FakeLibrary("Studio", "/data/studio-assets")
    prefs = fake_preferences(user)
    assets.register(prefs)
    assert len(prefs.filepaths.asset_libraries) == 2
    assets.unregister(prefs)
    assert list(prefs.filepaths.asset_libraries) == [user]


def test_a_user_library_with_our_directory_made_before_registering_is_not_removed() -> None:
    user = FakeLibrary("My copy", str(assets.ASSETS_DIR))
    prefs = fake_preferences(user)
    assets.register(prefs)
    assert list(prefs.filepaths.asset_libraries) == [user]
    assets.unregister(prefs)
    assert list(prefs.filepaths.asset_libraries) == [user]


def test_unregister_without_a_registration_changes_nothing() -> None:
    user = FakeLibrary("Studio", "/data/studio-assets")
    prefs = fake_preferences(user)
    assets.unregister(prefs)
    assert list(prefs.filepaths.asset_libraries) == [user]


def test_registering_again_after_unregister_adds_the_entry_again() -> None:
    prefs = fake_preferences()
    assets.register(prefs)
    assets.unregister(prefs)
    assert list(prefs.filepaths.asset_libraries) == []
    assets.register(prefs)
    assert len(_ours(prefs)) == 1
