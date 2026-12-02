import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import playwright
import pytest

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from checkin import generate_balance_hash


def test_balance_hash_changes_when_quota_changes():
	before = {'account_1': {'quota': 100.0, 'used': 20.0}}
	after = {'account_1': {'quota': 125.0, 'used': 20.0}}

	assert generate_balance_hash(before) != generate_balance_hash(after)


def test_balance_hash_changes_when_used_quota_changes():
	before = {'account_1': {'quota': 100.0, 'used': 20.0}}
	after = {'account_1': {'quota': 100.0, 'used': 21.0}}

	assert generate_balance_hash(before) != generate_balance_hash(after)


def test_balance_hash_is_stable_for_equivalent_balances():
	left = {
		'account_2': {'quota': 50.0, 'used': 1.0},
		'account_1': {'quota': 100.0, 'used': 20.0},
	}
	right = {
		'account_1': {'used': 20.0, 'quota': 100.0},
		'account_2': {'used': 1.0, 'quota': 50.0},
	}

	assert generate_balance_hash(left) == generate_balance_hash(right)


@pytest.mark.parametrize(
	('label', 'expected'),
	[
		('Daily Check-inChecked inToday +$25', {'checked': True, 'pending': False, 'reward': '25'}),
		('Daily Check-inNot checked in today', {'checked': False, 'pending': True, 'reward': None}),
		('Daily Check-in Checked in', {'checked': True, 'pending': False, 'reward': None}),
		('Daily Check-in', {'checked': False, 'pending': False, 'reward': None}),
	],
)
def test_anyrouter_profile_status(label, expected):
	driver = Path(playwright.__file__).resolve().parent / 'driver'
	worker = project_root / 'utils' / 'anyrouter_checkin.cjs'
	result = subprocess.run(
		[
			str(driver / ('node.exe' if sys.platform == 'win32' else 'node')),
			'-e',
			'console.log(JSON.stringify(require(process.argv[1]).readCheckIn(process.argv[2])))',
			str(worker),
			label,
		],
		capture_output=True,
		check=True,
		timeout=10,
	)
	assert json.loads(result.stdout) == expected


@pytest.mark.parametrize(('provider', 'use_proxy'), [('anyrouter', True), ('agentrouter', False)])
async def test_builtin_providers_dispatch_to_browser_flow(monkeypatch, provider, use_proxy):
	from checkin import check_in_account
	from utils.config import AccountConfig, AppConfig

	monkeypatch.setenv('PROVIDERS', json.dumps({'anyrouter': {'use_proxy': True}}))
	account = AccountConfig(cookies=None, provider=provider, email='test@example.test', password='fixture')
	profile_checkin = AsyncMock(return_value=(True, None, {'profile_status': 'already_checked', 'reward': '25'}))
	monkeypatch.setattr('checkin.check_in_browser_profile', profile_checkin)
	config = AppConfig.load_from_env()
	assert config.providers[provider].use_proxy is use_proxy
	assert not config.providers[provider].needs_waf_cookies()
	assert await check_in_account(account, 0, config) == profile_checkin.return_value
	profile_checkin.assert_awaited_once_with(account, config.providers[provider])


async def test_main_reports_xingchi_alongside_browser_accounts(monkeypatch):
	from checkin import main

	monkeypatch.delenv('PROVIDERS', raising=False)
	monkeypatch.setenv(
		'ANYROUTER_ACCOUNTS',
		json.dumps(
			[
				{'provider': 'xingchi', 'name': '星驰主账号', 'access_token': 'fixture.access.token'},
				{'provider': 'xingchi', 'name': '星驰旧账号'},
				{'name': 'AnyRouter', 'email': 'fixture@example.test', 'password': 'fixture'},
			]
		),
	)
	xingchi = AsyncMock(
		side_effect=[
			(True, None, {'xingchi_status': 'checked', 'reward': 2.5}),
			(False, None, {'error': '星驰登录令牌已失效'}),
		]
	)
	browser = AsyncMock(return_value=(True, None, {'profile_status': 'already_checked', 'reward': None}))
	messages = []
	monkeypatch.setattr('checkin.check_in_xingchi', xingchi, raising=False)
	monkeypatch.setattr('checkin.check_in_browser_profile', browser)
	monkeypatch.setattr('checkin.load_balance_hash', lambda: None)
	monkeypatch.setattr('checkin.is_debug_enabled', lambda: False)
	monkeypatch.setattr('checkin.notify.push_message', lambda title, text, **kwargs: messages.append(text))

	with pytest.raises(SystemExit) as exit_info:
		await main()

	assert exit_info.value.code == 0
	assert xingchi.await_count == 2
	assert xingchi.await_args_list[0].args[0].access_token == 'fixture.access.token'
	browser.assert_awaited_once()
	assert len(messages) == 1
	assert '星驰主账号' in messages[0] and '今日签到奖励: +2.5' in messages[0]
	assert '[FAIL] 星驰旧账号\n星驰登录令牌已失效' in messages[0]
	assert '今日已签到，本次未重复领取' in messages[0]
	assert 'Success: 2/3' in messages[0]
	assert '余额' not in messages[0] and 'fixture.access.token' not in messages[0]


@pytest.mark.parametrize(
	('status', 'phrase'),
	[
		('already_checked', '今日已签到，本次未重复领取'),
		('checked', '本次签到成功'),
		('credited', '平台显示签到奖励已到账'),
	],
)
def test_profile_notification_reports_only_verified_reward(status, phrase):
	from checkin import format_profile_notification

	text = format_profile_notification('AnyRouter 主账号', {'profile_status': status, 'reward': '25'})
	assert phrase in text
	assert '今日签到奖励: +$25' in text
	assert '签到前' not in text
