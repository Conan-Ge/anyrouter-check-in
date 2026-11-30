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


async def test_anyrouter_dispatches_to_profile_flow(monkeypatch):
	from checkin import check_in_account
	from utils.config import AccountConfig, AppConfig

	monkeypatch.setenv('PROVIDERS', json.dumps({'anyrouter': {'use_proxy': True}}))
	account = AccountConfig(cookies=None, name='AnyRouter 主账号', email='test@example.test', password='fixture')
	profile_checkin = AsyncMock(return_value=(True, None, {'profile_status': 'already_checked', 'reward': '25'}))
	monkeypatch.setattr('checkin.check_in_anyrouter', profile_checkin)
	assert await check_in_account(account, 0, AppConfig.load_from_env()) == profile_checkin.return_value
	profile_checkin.assert_awaited_once_with(account, '/login', use_proxy=True)


@pytest.mark.parametrize(
	('status', 'phrase'), [('already_checked', '今日已签到，本次未重复领取'), ('checked', '本次签到成功')]
)
def test_anyrouter_notification_reports_only_verified_reward(status, phrase):
	from checkin import format_anyrouter_notification

	text = format_anyrouter_notification('AnyRouter 主账号', {'profile_status': status, 'reward': '25'})
	assert phrase in text
	assert '今日签到奖励: +$25' in text
	assert '签到前' not in text
