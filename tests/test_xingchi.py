import json
import os

import httpx
import pytest

from utils.config import AccountConfig, AppConfig
from utils.xingchi import check_in_xingchi

ORIGIN = 'https://api.xingchiapi.com'
CHECKIN_PATH = '/api/v1/user/checkin'
REFRESH_PATH = '/api/v1/auth/refresh'
PENDING = {'enabled': True, 'claimed_today': False, 'amount': 10}
CLAIMED = {**PENDING, 'claimed_today': True}
TOKEN = 'fixture.access.token'
REFRESH = 'fixture.refresh.token'


@pytest.fixture
def mock_panel(monkeypatch):
	monkeypatch.delenv('PROVIDERS', raising=False)
	client_class = httpx.AsyncClient

	def install(*responses):
		requests = []

		def handle(request):
			requests.append(request)
			assert str(request.url) in (ORIGIN + CHECKIN_PATH, ORIGIN + REFRESH_PATH)
			assert 'cookie' not in request.headers
			assert request.headers['accept'] == 'application/json'
			response = responses[len(requests) - 1]
			if isinstance(response, Exception):
				raise response
			return response

		def client(**kwargs):
			assert not kwargs['follow_redirects']
			assert not kwargs['trust_env']
			kwargs.pop('proxy')
			return client_class(transport=httpx.MockTransport(handle), **kwargs)

		monkeypatch.setattr('utils.xingchi.httpx.AsyncClient', client)
		return requests

	return install


@pytest.fixture
def token_file(tmp_path):
	path = tmp_path / 'tokens.json'
	path.write_text(json.dumps({'access_token': TOKEN, 'refresh_token': REFRESH}), encoding='utf-8')
	path.chmod(0o600)
	return path


async def run_check_in(token=TOKEN, token_file=None, *, domain=None, proxy=False):
	account = AccountConfig(cookies=None, provider='xingchi', access_token=token, token_file=token_file)
	provider = AppConfig.load_from_env().providers['xingchi']
	if domain is not None:
		provider.domain = domain
	provider.use_proxy = proxy
	return await check_in_xingchi(account, provider)


def envelope(data):
	return httpx.Response(200, json={'code': 0, 'data': data})


async def test_xingchi_claim_requests_use_dashboard_token_and_no_body(mock_panel):
	requests = mock_panel(envelope(PENDING), envelope({'status': CLAIMED, 'amount': 2.5}))

	assert await run_check_in() == (True, None, {'xingchi_status': 'checked', 'reward': 2.5})
	assert [request.method for request in requests] == ['GET', 'POST']
	assert all(request.headers['authorization'] == f'Bearer {TOKEN}' for request in requests)
	assert all(request.content == b'' for request in requests)


async def test_xingchi_already_claimed_does_not_submit_or_assume_reward(mock_panel):
	requests = mock_panel(httpx.Response(200, json=CLAIMED))

	assert await run_check_in() == (True, None, {'xingchi_status': 'already_checked', 'reward': None})
	assert [request.method for request in requests] == ['GET']


@pytest.mark.parametrize(
	('response', 'error'),
	[
		(httpx.Response(401), '登录令牌已失效'),
		(httpx.Response(302, headers={'Location': 'https://outside.example.test'}), 'HTTP 302'),
		(httpx.Response(200, text='success'), '未确认'),
		(httpx.Response(200, json={'code': 7, 'data': PENDING, 'message': TOKEN}), '未确认'),
		(envelope({'enabled': True, 'claimed_today': 'false'}), '未确认'),
		(envelope({'enabled': False}), '未开放签到'),
	],
)
async def test_xingchi_status_failure_does_not_submit(mock_panel, response, error):
	requests = mock_panel(response)

	success, _, detail = await run_check_in()

	assert not success
	assert detail is not None and error in detail['error']
	assert TOKEN not in detail['error']
	assert [request.method for request in requests] == ['GET']


@pytest.mark.parametrize('http_status', [200, 409])
async def test_xingchi_duplicate_claim_race_is_confirmed_without_an_amount(mock_panel, http_status):
	requests = mock_panel(
		envelope(PENDING), httpx.Response(http_status, json={'code': 409, 'reason': 'CHECKIN_ALREADY_CLAIMED'})
	)

	assert await run_check_in() == (True, None, {'xingchi_status': 'already_checked', 'reward': None})
	assert [request.method for request in requests] == ['GET', 'POST']


@pytest.mark.parametrize(
	'response',
	[
		httpx.Response(200, json={'code': 7, 'data': {'status': CLAIMED, 'amount': 99}, 'message': TOKEN}),
		httpx.Response(200, text='success'),
		envelope({'status': PENDING, 'amount': 99}),
		httpx.ReadTimeout(f'sensitive fixture: {TOKEN}'),
	],
)
async def test_xingchi_unconfirmed_claim_is_not_retried(mock_panel, response):
	requests = mock_panel(envelope(PENDING), response)

	success, _, detail = await run_check_in()

	assert not success
	assert detail is not None and TOKEN not in detail['error']
	assert [request.method for request in requests] == ['GET', 'POST']


@pytest.mark.parametrize('rotation', [{}, {'refresh_token': 'new.refresh.token'}])
async def test_xingchi_file_session_refreshes_once_and_persists_tokens(mock_panel, token_file, rotation):
	requests = mock_panel(
		httpx.Response(401),
		envelope({'access_token': 'new.access.token', **rotation}),
		envelope(PENDING),
		envelope({'status': CLAIMED, 'amount': 10}),
	)

	assert await run_check_in(token=None, token_file=str(token_file)) == (
		True,
		None,
		{'xingchi_status': 'checked', 'reward': 10},
	)
	assert [(r.method, r.url.path, r.headers.get('authorization')) for r in requests] == [
		('GET', CHECKIN_PATH, f'Bearer {TOKEN}'),
		('POST', REFRESH_PATH, None),
		('GET', CHECKIN_PATH, 'Bearer new.access.token'),
		('POST', CHECKIN_PATH, 'Bearer new.access.token'),
	]
	assert json.loads(requests[1].content) == {'refresh_token': REFRESH}
	assert json.loads(token_file.read_text(encoding='utf-8')) == {
		'access_token': 'new.access.token',
		'refresh_token': rotation.get('refresh_token', REFRESH),
	}
	if os.name == 'posix':
		assert token_file.stat().st_mode & 0o077 == 0


async def test_xingchi_invalid_refresh_keeps_previous_tokens_and_does_not_submit(mock_panel, token_file):
	before = token_file.read_text(encoding='utf-8')
	requests = mock_panel(httpx.Response(401), envelope({'access_token': '', 'refresh_token': 'invalid'}))

	success, _, detail = await run_check_in(token=None, token_file=str(token_file))

	assert not success
	assert detail is not None and '续期失败' in detail['error']
	assert [request.url.path for request in requests] == [CHECKIN_PATH, REFRESH_PATH]
	assert token_file.read_text(encoding='utf-8') == before


async def test_xingchi_does_not_refresh_or_retry_after_claim_401(mock_panel, token_file):
	before = token_file.read_text(encoding='utf-8')
	requests = mock_panel(envelope(PENDING), httpx.Response(401))

	success, _, detail = await run_check_in(token=None, token_file=str(token_file))

	assert not success and detail is not None and '登录令牌已失效' in detail['error']
	assert [(request.method, request.url.path) for request in requests] == [
		('GET', CHECKIN_PATH),
		('POST', CHECKIN_PATH),
	]
	assert token_file.read_text(encoding='utf-8') == before


async def test_xingchi_handles_token_save_failure_without_attempting_a_claim(monkeypatch, mock_panel, token_file):
	def fail_replace(*args):
		raise PermissionError('fixture')

	monkeypatch.setattr('utils.xingchi.os.replace', fail_replace)
	before = token_file.read_text(encoding='utf-8')
	requests = mock_panel(httpx.Response(401), envelope({'access_token': 'new.access.token'}))

	success, _, detail = await run_check_in(token=None, token_file=str(token_file))

	assert not success and detail is not None and '无法保存令牌' in detail['error']
	assert [request.url.path for request in requests] == [CHECKIN_PATH, REFRESH_PATH]
	assert token_file.read_text(encoding='utf-8') == before
	assert list(token_file.parent.iterdir()) == [token_file]


@pytest.mark.skipif(os.name != 'posix', reason='POSIX permission bits are not Windows ACLs')
async def test_xingchi_rejects_public_token_file_before_sending_any_credentials(mock_panel, token_file):
	token_file.chmod(0o644)
	requests = mock_panel()

	success, _, detail = await run_check_in(token=None, token_file=str(token_file))

	assert not success
	assert detail is not None and '600' in detail['error']
	assert requests == []


@pytest.mark.parametrize('token', [None, 'sk-gateway-key', 'token\r\nOther: value'])
async def test_xingchi_rejects_missing_or_invalid_token_without_request(mock_panel, token):
	requests = mock_panel()

	success, _, detail = await run_check_in(token)

	assert not success
	assert detail is not None and '网页登录' in detail['error']
	assert requests == []


async def test_xingchi_never_sends_credentials_to_domain_override(mock_panel):
	requests = mock_panel()

	success, _, detail = await run_check_in(domain='https://outside.example.test')

	assert not success
	assert detail is not None and '固定域名' in detail['error']
	assert requests == []


async def test_xingchi_requires_explicit_proxy_when_selected(monkeypatch, mock_panel):
	monkeypatch.delenv('CHECKIN_PROXY_URL', raising=False)
	requests = mock_panel()

	success, _, detail = await run_check_in(proxy=True)

	assert not success
	assert detail is not None and 'CHECKIN_PROXY_URL' in detail['error']
	assert requests == []
