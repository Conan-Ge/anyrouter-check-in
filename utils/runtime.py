"""Compatibility for Windows processes started with a reduced environment."""

import os
import platform
import sys
import sysconfig


def prepare_browser_runtime() -> None:
	if sys.platform != 'win32' or platform.machine():
		return

	architecture = {'win-amd64': 'AMD64', 'win-arm64': 'ARM64', 'win32': 'x86'}.get(sysconfig.get_platform())
	if architecture:
		os.environ['PROCESSOR_ARCHITECTURE'] = architecture
		# Python 3.11 caches uname(), including an empty machine value.
		platform._uname_cache = None  # type: ignore[attr-defined]
