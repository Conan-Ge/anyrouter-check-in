"""Xingchi dashboard check-in with an existing web login."""

import json
import math
import os
import re
import stat
import tempfile
from pathlib import Path

import httpx

from utils.config import XINGCHI_ORIGIN, AccountConfig, ProviderConfig
from utils.proxy import get_proxy_server

_CHECKIN_URL = f'{XINGCHI_ORIGIN}/api/v1/user/checkin'
_REFRESH_URL = f'{XINGCHI_ORIGIN}/api/v1/auth/refresh'


def _access_token(value: object) -> str | None:
	if isinstance(value, str) and not value.startswith('sk-') and re.fullmatch(r'[A-Za-z0-9._~+/-]+=*', value):
		return value
	return None


def _refresh_token(value: object) -> str | None:
	return value if isinstance(value, str) and value.strip() else None


def _read_tokens(path: Path) -> tuple[str, str]:
	mode = path.lstat().st_mode
	if not stat.S_ISREG(mode) or (os.name == 'posix' and mode & 0o077):
		raise ValueError
	data = json.loads(path.read_text(encoding='utf-8'))
	if isinstance(data, dict):
		access_token = _access_token(data.get('access_token'))
		refresh_token = _refresh_token(data.get('refresh_token'))
		if access_token and refresh_token:
			return access_token, refresh_token
	raise ValueError


def _save_tokens(path: Path, access_token: str, refresh_token: str) -> None:
	pending = None
	try:
		# A temporary file starts private on POSIX and must be closed before replacement on Windows.
		with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as file:
			pending = Path(file.name)
			json.dump({'access_token': access_token, 'refresh_token': refresh_token}, file)
		os.replace(pending, path)
	except OSError:
		if pending is not None:
			pending.unlink(missing_ok=True)
		raise


def _json_object(response: httpx.Response) -> dict:
	try:
		data = response.json()
	except ValueError:
		return {}
	return data if isinstance(data, dict) else {}


def _payload(data: dict) -> dict:
	if 'code' not in data:
		return data
	code = data['code']
	payload = data.get('data')
	return payload if type(code) is int and code == 0 and isinstance(payload, dict) else {}


def _authorization(access_token: str) -> dict[str, str]:
	return {'Authorization': f'Bearer {access_token}'}


def _failure(error: str) -> tuple[bool, None, dict]:
	return False, None, {'error': error}


def _confirmed(status: str, reward: int | float | None = None) -> tuple[bool, None, dict]:
	return True, None, {'xingchi_status': status, 'reward': reward}


def _confirmed_amount(value: object) -> int | float | None:
	if type(value) is int and value >= 0:
		return value
	if type(value) is float and math.isfinite(value) and value >= 0:
		return value
	return None


async def check_in_xingchi(account: AccountConfig, provider: ProviderConfig) -> tuple[bool, None, dict]:
	if provider.domain not in (XINGCHI_ORIGIN, XINGCHI_ORIGIN + '/'):
		return _failure('星驰签到只支持固定域名 api.xingchiapi.com')
	proxy = get_proxy_server(use_proxy=provider.use_proxy)
	if provider.use_proxy and not proxy:
		return _failure('星驰已配置使用代理，但 CHECKIN_PROXY_URL 未设置')

	access_token: str | None
	path, refresh_token = None, None
	if account.token_file is not None:
		if (
			account.access_token is not None
			or not isinstance(account.token_file, str)
			or not account.token_file.strip()
		):
			return _failure('星驰账号只能配置有效的 token_file 或 access_token，不能同时配置')
		try:
			path = Path(account.token_file).expanduser()
			access_token, refresh_token = _read_tokens(path)
		except (OSError, RuntimeError, ValueError):
			return _failure('无法读取星驰令牌文件，请检查 JSON 格式、令牌及文件权限（Linux 建议 600）')
	else:
		access_token = _access_token(account.access_token)
		if access_token is None:
			return _failure('星驰需要网页登录令牌 access_token，不能使用 sk- API 密钥')

	try:
		async with httpx.AsyncClient(
			timeout=15.0,
			proxy=proxy,
			trust_env=False,
			follow_redirects=False,
			headers={'Accept': 'application/json'},
		) as client:
			response = await client.get(_CHECKIN_URL, headers=_authorization(access_token))
			if response.status_code == 401 and path is not None and refresh_token is not None:
				refresh = await client.post(_REFRESH_URL, json={'refresh_token': refresh_token})
				updated = _payload(_json_object(refresh)) if refresh.is_success else {}
				new_access = _access_token(updated.get('access_token'))
				new_refresh = _refresh_token(updated.get('refresh_token', refresh_token))
				if not new_access or not new_refresh:
					return _failure('星驰登录令牌续期失败，请重新网页登录并更新令牌文件')
				try:
					_save_tokens(path, new_access, new_refresh)
				except OSError:
					return _failure('星驰续期后无法保存令牌，请检查文件所在目录权限并重新获取网页登录令牌')
				access_token = new_access
				response = await client.get(_CHECKIN_URL, headers=_authorization(access_token))

			if response.status_code == 401:
				return _failure('星驰登录令牌已失效，请重新网页登录并更新令牌')
			if not response.is_success:
				return _failure(f'无法查询星驰签到状态：HTTP {response.status_code}')
			status = _payload(_json_object(response))
			if status.get('enabled') is False:
				return _failure('星驰当前未开放签到')
			if status.get('enabled') is not True or type(status.get('claimed_today')) is not bool:
				return _failure('星驰接口未确认今日签到状态')
			if status['claimed_today']:
				return _confirmed('already_checked')

			claim = await client.post(_CHECKIN_URL, headers=_authorization(access_token))
			if claim.status_code == 401:
				return _failure('星驰登录令牌已失效，未确认签到结果')
			result = _json_object(claim)
			if (claim.is_success or claim.status_code == 409) and result.get('reason') == 'CHECKIN_ALREADY_CLAIMED':
				return _confirmed('already_checked')
			if not claim.is_success:
				return _failure(f'星驰签到请求失败：HTTP {claim.status_code}')
			data = _payload(result)
			confirmed_status = data.get('status')
			if not isinstance(confirmed_status, dict) or confirmed_status.get('claimed_today') is not True:
				return _failure('星驰接口未确认签到成功')
			return _confirmed('checked', _confirmed_amount(data.get('amount')))
	except (httpx.HTTPError, httpx.InvalidURL, ValueError, ImportError):
		return _failure('星驰网络请求失败，未确认签到结果，请检查网络或代理配置')


def format_xingchi_notification(name: str, result: dict) -> str:
	status = '本次签到成功' if result['xingchi_status'] == 'checked' else '今日已签到，本次未重复领取'
	amount = result['reward']
	reward = '接口未确认金额' if amount is None else f'+{amount}'
	return f'[CHECK-IN] {name}\n  ━━━━━━━━━━━━━━━━━━━━\n  {status}\n  今日签到奖励: {reward}'
