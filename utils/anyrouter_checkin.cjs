const fs = require('node:fs');

const anyRouterOrigin = 'https://anyrouter.top';
const timeout = 12000;
const cardName = /^(?:Daily Check-in|每日签到)/i;
const actionName = /^(?:Check[ -]in(?: now| today)?|签到|立即签到|今日签到)$/i;

function readCheckIn(text) {
	const label = text.replace(/\s+/g, ' ').trim();
	const pending = /not (?:yet )?checked in|haven.t checked in|未签到/i.test(label);
	const checked = !pending && /checked in|已签到/i.test(label);
	const amount = label.match(/(?:Today|今日)\s*\+\s*\$([\d,]+(?:\.\d{1,2})?)(?![\d.])/i);
	return { checked, pending, reward: checked && amount ? amount[1].replace(/,/g, '') : null };
}

async function requireUnrestricted(page, response, origin = anyRouterOrigin) {
	const verification = page.locator([
		'iframe[src*="turnstile"]:visible', 'iframe[src*="recaptcha"]:visible',
		'iframe[src*="hcaptcha"]:visible', 'input[name*="captcha" i]:visible',
		'input[autocomplete="one-time-code"]:visible', 'input[placeholder*="验证码"]:visible',
	].join(','));
	if (response && (response.status() >= 400 || response.headers()['cf-mitigated'] === 'challenge')) {
		throw new Error('页面访问受限');
	}
	if (new URL(page.url()).origin !== origin || await verification.count() || await page.getByText(
		/verify (that )?you are human|checking your browser|人机验证|安全验证/i,
	).first().isVisible()) {
		throw new Error('页面跳转或需要人工验证');
	}
}

async function login(page, { email, password, loginPath, provider, origin }) {
	await requireUnrestricted(page, await page.goto(origin + loginPath, { waitUntil: 'domcontentloaded' }), origin);
	const passwordInput = page.locator('input[type="password"]:visible');
	if (provider === 'agentrouter') {
		const emailChoice = page.locator('button:visible,a:visible,[role="tab"]:visible').filter({ hasText: /邮箱|email/i });
		await emailChoice.or(passwordInput).first().waitFor();
		if (!await passwordInput.count()) {
			await requireUnrestricted(page, null, origin);
			await emailChoice.click();
		}
	}
	await passwordInput.waitFor();
	const form = page.locator('form').filter({ has: passwordInput });
	const emailInput = form.locator('input:is([type="email"],[name="email"],[name="username"],[id="username"],[id="email"],[autocomplete="email"],[autocomplete="username"],[placeholder*="邮箱"],[placeholder*="用户名"],[placeholder*="email" i]):visible');
	const submit = form.locator('button[type="submit"]:visible,input[type="submit"]:visible');
	if (await form.count() !== 1 || await emailInput.count() !== 1 || await submit.count() !== 1) {
		throw new Error('无法唯一识别登录表单');
	}
	if (!await form.evaluate(e => new URL(e.action).origin === location.origin) ||
		!await submit.evaluate(e => !e.hasAttribute('formaction') || new URL(e.formAction).origin === location.origin)) {
		throw new Error('登录表单目标不匹配');
	}
	await requireUnrestricted(page, null, origin);
	await emailInput.fill(email);
	await passwordInput.fill(password);
	await requireUnrestricted(page, null, origin);
	const [response] = await Promise.all([
		page.waitForResponse(res => res.request().method() === 'POST' && new URL(res.url()).origin === origin &&
			/\/(?:login|signin|sign-in)\/?$/i.test(new URL(res.url()).pathname)),
		submit.click(),
	]);
	await requireUnrestricted(page, response, origin);
	if ((await response.json()).success !== true) throw new Error('登录未成功');
	await passwordInput.waitFor({ state: 'hidden' });
}

async function checkAgentRouter(page, origin) {
	const credited = page.getByText(/签到成功[，,。\s]*新增额度已到账|check.in successful.{0,30}credited/i).first();
	const already = page.getByText(/^今日已签到[！!。]?$/).first();
	await credited.or(already).first().waitFor();
	await requireUnrestricted(page, null, origin);
	if (await credited.isVisible()) return { status: 'credited', reward: null };
	if (await already.isVisible()) return { status: 'already_checked', reward: null };
	throw new Error('页面未确认签到状态');
}

async function readCard(card) {
	return readCheckIn(await card.textContent() || '');
}

async function checkProfile(page) {
	await requireUnrestricted(page, await page.goto(anyRouterOrigin + '/profile', { waitUntil: 'domcontentloaded' }));
	if (new URL(page.url()).pathname !== '/profile') throw new Error('未能打开已登录的个人页面');
	const card = page.getByRole('button', { name: cardName });
	await card.waitFor();
	const action = page.getByRole('button', { name: actionName, exact: true });
	const limit = Date.now() + timeout;
	let expanded = false;
	while (Date.now() < limit) {
		await requireUnrestricted(page);
		const before = await readCard(card);
		if (before.checked) return { status: 'already_checked', reward: before.reward };
		if (await action.count() === 1 && await action.isVisible() && await action.isEnabled()) {
			await action.click();
			const checkedCard = page.getByRole('button', { name: /^(?:Daily Check-in|每日签到)(?!.*(?:not (?:yet )?checked in|未签到)).*(?:Checked in|已签到)/i });
			await checkedCard.waitFor({ timeout });
			await requireUnrestricted(page);
			const after = await readCard(checkedCard);
			if (after.checked) return { status: 'checked', reward: after.reward };
			throw new Error('提交后未确认签到成功');
		}
		if (!expanded && await card.getAttribute('aria-expanded') === 'false') {
			await card.click();
			expanded = true;
		}
		await new Promise(resolve => setTimeout(resolve, 250));
	}
	throw new Error('个人页面没有显示明确的签到状态或可用按钮');
}

async function main() {
	const { chromium } = require(process.argv[2]);
	const settings = JSON.parse(fs.readFileSync(0, 'utf8'));
	const { provider, session, proxy } = settings;
	const origin = provider === 'agentrouter' ? settings.origin : anyRouterOrigin;
	const browser = await chromium.launch({ headless: true, chromiumSandbox: true, ...(proxy ? { proxy: { server: proxy } } : {}) });
	try {
		const context = await browser.newContext({ serviceWorkers: 'block', acceptDownloads: false });
		await context.route('**/*', route => {
			const request = route.request();
			return new URL(request.url()).origin !== origin &&
				(request.isNavigationRequest() || !['GET', 'HEAD', 'OPTIONS'].includes(request.method()))
				? route.abort() : route.continue();
		});
		const page = await context.newPage();
		page.setDefaultTimeout(timeout);
		if (session) await context.addCookies([{ name: 'session', value: session, url: origin, secure: true, httpOnly: true }]);
		else await login(page, { ...settings, origin });
		return provider === 'agentrouter' ? await checkAgentRouter(page, origin) : await checkProfile(page);
	} finally {
		await browser.close();
	}
}

if (require.main === module) {
	main().then(result => console.log(JSON.stringify(result))).catch(error => {
		const safeMessage = /^[\p{Script=Han} AnyRouter]+$/u.test(error.message) ? error.message : null;
		console.log(JSON.stringify({ error: safeMessage || '普通浏览器未能完成签到，请检查代理和 Chromium' }));
		process.exitCode = 1;
	});
}

module.exports = { readCheckIn, checkProfile };
