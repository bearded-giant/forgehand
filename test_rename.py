import os
import subprocess
import sys
from pathlib import Path

import pytest

from forgehand.config import Config, adopt_legacy_dir


def test_config_adopts_old_dirs_and_leaves_links(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    old_config, old_cache = tmp_path / '.config' / 'gitlab-monitor', tmp_path / '.cache' / 'glmon'
    for d in (old_config, old_cache):
        d.mkdir(parents=True)
    (old_config / 'favorites.json').write_text('["a/b"]')
    (old_cache / 'jirad-state.json').write_text('{"mrs": {}}')
    for _ in range(2):
        assert Config().favorites.list() == ['a/b']
        assert (tmp_path / '.cache' / 'forgehand' / 'jirad-state.json').exists()
        assert old_config.is_symlink() and (old_config / 'favorites.json').exists()
        assert old_cache.is_symlink() and (old_cache / 'jirad-state.json').exists()


def test_adopt_never_touches_an_existing_new_dir(tmp_path):
    old, new = tmp_path / 'glmon', tmp_path / 'forgehand'
    old.mkdir(), new.mkdir()
    (new / 'keep').write_text('x')
    adopt_legacy_dir(old, new)
    assert (new / 'keep').exists() and old.is_dir() and not old.is_symlink()


def test_adopt_stops_when_the_move_fails(tmp_path, monkeypatch):
    old, new = tmp_path / 'glmon', tmp_path / 'forgehand'
    old.mkdir()

    def denied(self, target):
        raise PermissionError(target)

    monkeypatch.setattr(Path, 'rename', denied)
    with pytest.raises(PermissionError):
        adopt_legacy_dir(old, new)


def test_old_env_names_still_apply_and_new_ones_win():
    code = 'from forgehand import constants as c; print(c.JOB_REFRESH_INTERVAL, c.MR_REFRESH_INTERVAL)'
    clean = {k: v for k, v in os.environ.items() if not k.startswith(('GLMON_', 'FORGEHAND_'))}
    env = {**clean, 'GLMON_JOB_REFRESH_INTERVAL': '7', 'GLMON_MR_REFRESH_INTERVAL': '8', 'FORGEHAND_MR_REFRESH_INTERVAL': '9'}
    out = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True, check=True)
    assert out.stdout.split() == ['7', '9']
