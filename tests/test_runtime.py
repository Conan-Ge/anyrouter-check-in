import os
import platform

from utils.runtime import prepare_browser_runtime


def test_missing_windows_architecture_is_restored(monkeypatch):
	monkeypatch.setattr('utils.runtime.sys.platform', 'win32')
	monkeypatch.setattr(platform, 'machine', lambda: '')
	monkeypatch.setattr('utils.runtime.sysconfig.get_platform', lambda: 'win-amd64')
	monkeypatch.setattr(platform, '_uname_cache', None)
	monkeypatch.delenv('PROCESSOR_ARCHITECTURE', raising=False)
	prepare_browser_runtime()
	assert os.environ['PROCESSOR_ARCHITECTURE'] == 'AMD64'


def test_existing_architecture_is_preserved(monkeypatch):
	monkeypatch.setattr('utils.runtime.sys.platform', 'win32')
	monkeypatch.setattr(platform, 'machine', lambda: 'ARM64')
	monkeypatch.setenv('PROCESSOR_ARCHITECTURE', 'ARM64')
	prepare_browser_runtime()
	assert os.environ['PROCESSOR_ARCHITECTURE'] == 'ARM64'


def test_linux_environment_is_unchanged(monkeypatch):
	monkeypatch.setattr('utils.runtime.sys.platform', 'linux')
	monkeypatch.delenv('PROCESSOR_ARCHITECTURE', raising=False)
	prepare_browser_runtime()
	assert 'PROCESSOR_ARCHITECTURE' not in os.environ
