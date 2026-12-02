#!/usr/bin/env python3
"""Apply persistent, domain-scoped check-in routing to a Mihomo subscription."""

import sys
from pathlib import Path

import yaml

GROUP = 'CHECKIN-FAILOVER'
DOMAINS = ('anyrouter.top', 'ps.air-outer.com', 'agentrouter.org')


def configure(path: Path) -> None:
	config = yaml.safe_load(path.read_text(encoding='utf-8'))
	nodes = [p['name'] for p in config['proxies'] if p.get('type') == 'vless']
	if not nodes:
		raise ValueError('No VLESS subscription nodes available; leaving configuration unchanged')
	groups = [g for g in config['proxy-groups'] if g['name'] != GROUP]
	groups.append(
		{
			'name': GROUP,
			'type': 'fallback',
			'proxies': nodes,
			'url': 'https://anyrouter.top/api/status',
			'interval': 300,
			'lazy': False,
		}
	)
	config['proxy-groups'] = groups
	rules = [f'DOMAIN-SUFFIX,{domain},{GROUP}' for domain in DOMAINS]
	config['rules'] = rules + [r for r in config.get('rules', []) if r not in rules]
	config['allow-lan'] = False
	config['bind-address'] = '127.0.0.1'
	path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding='utf-8')


if __name__ == '__main__':
	configure(Path(sys.argv[1]))
