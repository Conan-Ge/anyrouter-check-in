import json

from utils.config import AppConfig, ProviderConfig, load_accounts_config


def test_partial_builtin_override_inherits_domain(monkeypatch):
	monkeypatch.setenv('PROVIDERS', json.dumps({'anyrouter': {'use_proxy': True}}))
	provider = AppConfig.load_from_env().providers['anyrouter']
	assert provider.domain == 'https://anyrouter.top'
	assert provider.use_proxy is True
	assert provider.sign_in_path is None
	assert not provider.needs_waf_cookies()


def test_xingchi_builtin_defaults_to_direct_official_origin(monkeypatch):
	monkeypatch.delenv('PROVIDERS', raising=False)

	provider = AppConfig.load_from_env().providers['xingchi']

	assert provider.domain == 'https://api.xingchiapi.com'
	assert provider.use_proxy is False
	assert not provider.needs_waf_cookies()


def test_xingchi_accounts_load_without_legacy_api_user_or_cookies(monkeypatch):
	monkeypatch.setenv(
		'ANYROUTER_ACCOUNTS',
		json.dumps(
			[
				{'provider': 'xingchi', 'access_token': 'fixture.access.token'},
				{'provider': 'xingchi', 'token_file': '/private/xingchi.json'},
				{'provider': 'agentrouter', 'email': 'fixture@example.test', 'password': 'fixture'},
			]
		),
	)

	accounts = load_accounts_config()

	assert accounts is not None
	assert accounts[0].access_token == 'fixture.access.token'
	assert 'fixture.access.token' not in repr(accounts[0])
	assert accounts[1].token_file == '/private/xingchi.json'
	assert accounts[2].has_login_credentials()


def test_builtin_provider_profile_persistence_defaults(monkeypatch):
	monkeypatch.delenv('PROVIDERS', raising=False)

	config = AppConfig.load_from_env()

	assert config.providers['anyrouter'].persist_profile is True
	assert config.providers['agentrouter'].persist_profile is False


def test_provider_profile_persistence_can_override_builtin(monkeypatch):
	monkeypatch.setenv(
		'PROVIDERS',
		json.dumps(
			{
				'anyrouter': {'domain': 'https://anyrouter.top', 'persist_profile': False},
				'agentrouter': {'domain': 'https://agentrouter.org', 'persist_profile': True},
			}
		),
	)

	config = AppConfig.load_from_env()

	assert config.providers['anyrouter'].persist_profile is False
	assert config.providers['agentrouter'].persist_profile is True


def test_custom_provider_profile_persistence_defaults_to_false(monkeypatch):
	monkeypatch.setenv('PROVIDERS', json.dumps({'custom': {'domain': 'https://custom.example.com'}}))

	config = AppConfig.load_from_env()

	assert config.providers['custom'].persist_profile is False


def test_provider_from_dict_inherits_profile_persistence_from_defaults():
	defaults = ProviderConfig(name='custom', domain='https://old.example.com', persist_profile=True)

	provider = ProviderConfig.from_dict(
		'custom',
		{'domain': 'https://new.example.com'},
		defaults=defaults,
	)

	assert provider.persist_profile is True
