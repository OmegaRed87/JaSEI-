#!/usr/bin/env python3
"""
Lê o uso do plano do Claude (o que aparece em claude.ai → Configurações → Uso), pelo mesmo Chrome do SEI
(porta 9222), numa aba própria que é fechada no fim. Não mexe na aba do SEI. Lê os dados que a página consulta
(/api/organizations/<organização do Claude Code>/usage), sem desenhar a tela.

Precisa: a conta do Claude Code (a mesma do plano) logada no claude.ai nesse Chrome.

Saída (stdout, uma linha JSON):
  {"ok": true, "sessao_pct": 0.23, "sessao_reinicia": "2026-10-08T14:10", "semana_pct": 0.41,
   "semana_reinicia": "2026-10-09T09:00", "lido_em": "..."}
  {"ok": false, "motivo": "..."}
Códigos: 0 = lido; 1 = sem os números (login? dados em outro formato?); 4 = Chrome fechado.
Grava os dados lidos em logs/plano_pagina.txt (para ajustar a leitura se o formato mudar).

Uso: python sei_plano.py           ·   python sei_plano.py --texto arquivo.txt  (só testa a leitura)
     python sei_plano.py --login EMAIL [email|google]   entra no claude.ai (código por e-mail ou conta Google)
     python sei_plano.py --codigo                        lê do stdin o código que chegou por e-mail
     python sei_plano.py --sair                          sai da conta do claude.ai (troca de conta)
Login: 0 = logado; 5 = esperando o código do e-mail (a aba fica aberta); 1 = não deu (motivo no JSON).
Leitura: 6 = o claude.ai está em outra conta, não na do Claude Code (claude.json); "outra_conta" no JSON.
"""
import asyncio
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path.home() / "sei_coleta"
CDP = "http://127.0.0.1:9222"
URL = "https://claude.ai"
URL_USO = "https://claude.ai/settings/usage"
URL_LOGIN = "https://claude.ai/login"
ARQ_CLAUDE = Path.home() / ".config" / "sei_coleta" / "claude.json"   # e-mail da conta do Claude Code (o robô atualiza)


def email_esperado():
    try:
        return json.loads(ARQ_CLAUDE.read_text(encoding="utf-8")).get("email", "").strip().lower()
    except Exception:
        return ""
CAMPO_CODIGO = ("input[autocomplete='one-time-code'], input[name='code'], input[inputmode='numeric'], "
                "input[placeholder*='code' i], input[placeholder*='código' i]")

DIAS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
        "seg": 0, "ter": 1, "qua": 2, "qui": 3, "sex": 4, "sab": 5, "sáb": 5, "dom": 6}
MESES = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                     "dec"], 1)}
MESES.update({"fev": 2, "abr": 4, "mai": 5, "ago": 8, "set": 9, "out": 10, "dez": 12})


def quando(txt, agora):
    """'Resets in 3 hr 12 min' · 'Reinicia em 45 min' · 'Resets Fri 9:00 AM' · 'Reinicia sex., 09:00' ·
    'Resets Oct 10, 9:00 AM' → datetime (ou None)."""
    t = txt.lower().replace(" ", " ").replace("\xa0", " ")
    m = re.search(r"\b(?:in|em)\s+(?:(\d+)\s*(?:d|dia|dias|day|days)\b\s*)?(?:(\d+)\s*(?:h|hr|hrs|hora|horas|hour|hours)\b\s*)?"
                  r"(?:(\d+)\s*(?:m|min|mins|minuto|minutos|minute|minutes)\b)?", t)
    if m and any(m.groups()):
        d, h, mi = (int(x or 0) for x in m.groups())
        return (agora + timedelta(days=d, hours=h, minutes=mi)).replace(second=0, microsecond=0)
    hm = re.search(r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m\b", t) or re.search(r"(\d{1,2})[:h](\d{2})()", t)
    if not hm:
        return None
    h, mi, ap = int(hm.group(1)), int(hm.group(2) or 0), hm.group(3)
    if ap == "p" and h < 12:
        h += 12
    elif ap == "a" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return None
    md = re.search(r"\b(jan|feb|fev|mar|apr|abr|may|mai|jun|jul|aug|ago|sep|set|oct|out|nov|dec|dez)[a-z]*\.?\s+(\d{1,2})\b", t) \
        or re.search(r"\b(\d{1,2})\s+(?:de\s+)?(jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez)[a-z]*\.?", t)
    if md:
        a, b = md.groups()
        mes, dia = (MESES[a[:3]], int(b)) if not a.isdigit() else (MESES[b[:3]], int(a))
        try:
            alvo = datetime(agora.year, mes, dia, h, mi)
        except ValueError:
            return None
        return alvo if alvo > agora - timedelta(days=1) else alvo.replace(year=agora.year + 1)
    ds = re.search(r"\b(mon|tue|wed|thu|fri|sat|sun|seg|ter|qua|qui|sex|s[aá]b|dom)[a-z]*\.?", t)
    base = agora.replace(hour=h, minute=mi, second=0, microsecond=0)
    if ds:
        alvo = base + timedelta(days=(DIAS[ds.group(1).replace("á", "a")] - agora.weekday()) % 7)
        return alvo if alvo > agora else alvo + timedelta(days=7)
    return base if base > agora else base + timedelta(days=1)


SESSAO = re.compile(r"sess(ion|ão|ao)\b", re.I)
SEMANA = re.compile(r"week|seman", re.I)
SO_MODELO = re.compile(r"\b(opus|sonnet|haiku)\b", re.I)
REINICIO = re.compile(r"reset|reinicia|redefin|renova|zera", re.I)
PCT = re.compile(r"(\d{1,3}(?:[.,]\d+)?)\s*%")


def ler_texto(texto, agora=None):
    """Acha, no texto da página, o bloco da sessão atual e o do limite semanal de todos os modelos."""
    agora = agora or datetime.now()
    linhas = [l.strip() for l in texto.splitlines() if l.strip()]
    r = {}
    i = 0
    while i < len(linhas):
        l = linhas[i]
        qual = "sessao" if SESSAO.search(l) and len(l) < 60 else ("semana" if SEMANA.search(l) and len(l) < 60 else "")
        if not qual:
            i += 1
            continue
        pct, reinicio, j = None, None, i
        while j < min(len(linhas), i + 12):
            lj = linhas[j]
            if j > i and (((SESSAO.search(lj) or SEMANA.search(lj)) and len(lj) < 60 and not REINICIO.search(lj))
                          or (qual == "semana" and SO_MODELO.search(lj) and len(lj) < 40)):
                break                              # começou outro bloco (ou o semanal só de um modelo)
            if pct is None and PCT.search(lj):
                pct = float(PCT.search(lj).group(1).replace(",", ".")) / 100
            if reinicio is None and REINICIO.search(lj):
                reinicio = quando(lj, agora)
            j += 1
        if pct is not None and qual + "_pct" not in r:
            r[qual + "_pct"] = round(min(1.0, pct), 4)
            if reinicio:
                r[qual + "_reinicia"] = reinicio.isoformat(timespec="minutes")
        i = j if j > i else i + 1
    return r


async def conectar(pw, espera=20):
    """Conecta no Chrome do SEI; logo depois de trocar de modo a porta 9222 pode demorar a responder."""
    erro = None
    for _ in range(max(1, espera // 2)):
        try:
            return await pw.chromium.connect_over_cdp(CDP)
        except Exception as e:
            erro = e
            await asyncio.sleep(2)
    raise erro


PRAZO_LEITURA = 100                               # o robô mata este script aos 120 s: antes disso, fecha a aba e desiste


def abas_sobrando(paginas):
    """Abas do claude.ai que sobraram de uma leitura morta no meio (ficavam abertas, gastando processador). A aba
    de login que espera o código do e-mail não entra."""
    return [p for p in paginas if p.url.startswith(URL + "/api/") and p.url.endswith("#jasei-plano")]


def ler_dados(d):
    """Leitura a partir dos dados de uso do claude.ai (/api/organizations/<id>/usage): sessão = five_hour, semana =
    seven_day (todos os modelos). Os horários vêm em UTC e saem no horário daqui, no minuto mais próximo."""
    r = {}
    for nome, chave in (("sessao", "five_hour"), ("semana", "seven_day")):
        b = (d.get(chave) if isinstance(d, dict) else None) or {}
        if not isinstance(b.get("utilization"), (int, float)):
            continue
        r[nome + "_pct"] = round(min(1.0, b["utilization"] / 100), 4)
        try:
            reinicia = datetime.fromisoformat(b.get("resets_at") or "").astimezone().replace(tzinfo=None)
        except ValueError:
            continue
        r[nome + "_reinicia"] = (reinicia + timedelta(seconds=30)).isoformat(timespec="minutes")
    return r


def org_do_claude_code():
    """Organização em que o Claude Code está, a do plano que o robô gasta. O mesmo e-mail pode ter mais de uma no
    claude.ai: em 11/11/2026 eram três, uma delas a antiga, desativada, com os percentuais parados."""
    if os.environ.get("JASEI_ORG_DO_NAVEGADOR") == "1":
        return ""
    try:
        pasta = Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") else Path.home()
        org = json.loads((pasta / ".claude.json").read_text(encoding="utf-8"))["oauthAccount"]["organizationUuid"]
    except Exception:
        return ""
    return org if re.fullmatch(r"[0-9a-f-]{36}", org or "") else ""


async def dados_de(page, caminho):
    """(dados, preso na verificação?) de um endereço de dados do claude.ai, aberto na aba com a sessão do navegador.
    Não desenha a tela do claude.ai: desde 10/11/2026 ela trava o Chrome em segundo plano antes de mostrar os números."""
    r = await page.goto(URL + caminho + "#jasei-plano", wait_until="domcontentloaded", timeout=45000)
    if r and "json" in (r.headers.get("content-type") or ""):
        texto = await r.text()
    elif await passar_verificacao(page):          # tela de verificação: passada, ela recarrega os dados na aba
        texto = await page.evaluate("() => document.body ? document.body.innerText : ''")
    else:
        return None, True
    try:
        return json.loads(texto), False
    except ValueError:
        return None, False


async def ler_pagina():
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        try:
            browser = await conectar(pw)
        except Exception:
            return 4, {"ok": False, "motivo": "Chrome fechado ou sem a porta 9222"}
        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        for velha in abas_sobrando(ctx.pages):
            try:
                await velha.close()
            except Exception:
                pass
        page = await nova_aba(ctx)
        preso, tela, conta, org, dados, demorou = False, "", "", "", None, False
        esperado = email_esperado()

        async def ler():
            nonlocal preso, tela, conta, org, dados
            d, preso = await dados_de(page, "/api/account")
            d = d if isinstance(d, dict) else {}
            conta = (d.get("email_address") or (d.get("account") or {}).get("email_address") or "").strip().lower()
            if conta and conta == (esperado or conta):
                org = org_do_claude_code() or next((c["value"] for c in await ctx.cookies(URL)
                                                    if c["name"] == "lastActiveOrg"), "")
                if org:
                    dados, preso = await dados_de(page, f"/api/organizations/{org}/usage")
            if preso:
                tela = await guardar_tela(page, "plano_pagina")

        try:
            await asyncio.wait_for(ler(), PRAZO_LEITURA)
        except asyncio.TimeoutError:
            demorou = True
        finally:
            try:
                await page.close()
            except Exception:
                pass
    try:
        (BASE / "logs").mkdir(parents=True, exist_ok=True)
        (BASE / "logs" / "plano_pagina.txt").write_text(
            f"{datetime.now():%d/%m/%Y %H:%M} · dados de uso do claude.ai\n\n{json.dumps(dados, ensure_ascii=False)}",
            encoding="utf-8")
    except Exception:
        pass
    if demorou:
        return 1, {"ok": False, "motivo": "a página de uso do claude.ai demorou demais para carregar"}
    if preso:
        return 1, {"ok": False, "motivo": MSG_VERIFICACAO, "verificacao": True, "print": tela}
    if not conta:
        return 1, {"ok": False, "motivo": "o claude.ai não está logado no Chrome do computador do Já SEI!"}
    if conta != (esperado or conta):               # outra conta: os números seriam de outro plano
        return 6, {"ok": False, "outra_conta": conta,
                   "motivo": f"o claude.ai do navegador do SEI está na conta {conta}, não na do Claude Code ({esperado})"}
    if not org:
        return 1, {"ok": False, "motivo": "não achei a organização ativa do Claude"}
    r = ler_dados(dados)
    if not r:
        return 1, {"ok": False, "motivo": "não achei os percentuais nos dados de uso do claude.ai"}
    return 0, {"ok": True, **r, "conta": conta, "organizacao": org}


async def sair():
    """Sai da conta do claude.ai no Chrome do robô (troca de conta). Ir para claude.ai/logout esbarra na
    verificação da Cloudflare; o POST em /api/auth/logout, de dentro de uma página já verificada, funciona."""
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        try:
            browser = await conectar(pw)
        except Exception:
            return 4, {"ok": False, "motivo": "Chrome fechado ou sem a porta 9222"}
        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await nova_aba(ctx)
        try:
            await page.goto("https://claude.ai/new", wait_until="domcontentloaded", timeout=45000)
            if not await passar_verificacao(page):
                return 1, {"ok": False, "motivo": MSG_VERIFICACAO, "verificacao": True}
            if not fora_do_login(page.url):
                return 0, {"ok": True, "motivo": "já estava fora da conta"}
            status = await page.evaluate("""async () => (await fetch('/api/auth/logout',
                {method: 'POST', credentials: 'include'})).status""")
            await page.goto(URL_USO, wait_until="domcontentloaded", timeout=45000)
            await passar_verificacao(page)
            await asyncio.sleep(3)
            if fora_do_login(page.url):
                return 1, {"ok": False, "motivo": f"o claude.ai não saiu da conta (resposta {status})"}
            return 0, {"ok": True, "motivo": "saí da conta do claude.ai"}
        finally:
            try:
                await page.close()
            except Exception:
                pass


VERIFICACAO = re.compile(r"just a moment|um momento|verify you are human|verifique se voc[eê] [eé] humano|"
                         r"checking your browser|verificando (o|seu) navegador|cf-chl|challenge-platform", re.I)


async def nova_aba(ctx):
    """Aba nova. No Chrome em segundo plano (headless), o navegador se apresenta como "HeadlessChrome" e o
    claude.ai (Cloudflare) segura a página na verificação de humano: a aba passa a se apresentar como o
    Chrome normal (user agent e client hints)."""
    page = await ctx.new_page()
    try:
        ua = await page.evaluate("navigator.userAgent")
        if "Headless" in ua:
            ua = ua.replace("HeadlessChrome", "Chrome")
            maj = (re.search(r"Chrome/(\d+)", ua) or re.search(r"(\d+)", "130")).group(1)
            cdp = await ctx.new_cdp_session(page)
            await cdp.send("Network.setUserAgentOverride", {
                "userAgent": ua, "acceptLanguage": "pt-BR,pt;q=0.9,en;q=0.8", "platform": "Linux x86_64",
                "userAgentMetadata": {"brands": [{"brand": "Google Chrome", "version": maj},
                                                 {"brand": "Chromium", "version": maj},
                                                 {"brand": "Not?A_Brand", "version": "99"}],
                                      "fullVersion": f"{maj}.0.0.0", "platform": "Linux", "platformVersion": "",
                                      "architecture": "x86", "model": "", "mobile": False}})
            await page.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => false});")
    except Exception as e:
        print(f"(não ajustei o user agent: {e})", file=sys.stderr)
    return page


async def texto_da(page):
    try:
        return (await page.title() or "") + "\n" + await page.evaluate("() => document.body ? document.body.innerText : ''")
    except Exception:
        return ""


async def passar_verificacao(page, segundos=40):
    """Espera a verificação de humano do Cloudflare passar sozinha. False se continuar presa."""
    for _ in range(int(segundos / 2)):
        if not VERIFICACAO.search(await texto_da(page)):
            return True
        await asyncio.sleep(2)
    return False


async def guardar_tela(page, nome):
    """Print e texto da aba em logs/ para diagnóstico."""
    try:
        (BASE / "logs").mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(BASE / "logs" / f"{nome}.png"), mask=[page.locator("input, textarea")])
        (BASE / "logs" / f"{nome}.txt").write_text(f"{datetime.now():%d/%m/%Y %H:%M} · {page.url}\n\n"
                                                   + await texto_da(page), encoding="utf-8")
        return str(BASE / "logs" / f"{nome}.png")
    except Exception:
        return ""


MSG_VERIFICACAO = ("o claude.ai ficou parado na verificação de humano (Cloudflare) no Chrome em segundo plano; "
                   "use 🔑 Entrar no SEI com a janela visível uma vez")


def fora_do_login(url):
    return "claude.ai" in url and not re.search(r"/login|/verify|/magic-link|/logout", url)


async def esperar(cond, segundos):
    for _ in range(int(segundos * 2)):
        if await cond():
            return True
        await asyncio.sleep(0.5)
    return False


async def entrar(email, metodo="email"):
    """Entra no claude.ai numa aba própria. E-mail: digita o e-mail e para no campo do código (5).
    Google: clica em 'Continuar com o Google' e escolhe a conta já logada no Chrome."""
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        try:
            browser = await conectar(pw)
        except Exception:
            return 4, {"ok": False, "motivo": "Chrome fechado ou sem a porta 9222"}
        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await nova_aba(ctx)
        manter = False                       # só a aba que espera o código do e-mail (5) fica aberta
        try:
            await page.goto(URL_LOGIN, wait_until="domcontentloaded", timeout=45000)
            if not await passar_verificacao(page):
                return 1, {"ok": False, "motivo": MSG_VERIFICACAO, "verificacao": True,
                           "print": await guardar_tela(page, "claude_login")}
            campo = page.locator("input[type='email'], input#email, input[name='email']")

            async def pronta():
                return fora_do_login(page.url) or await campo.count() > 0 or (
                    metodo == "google" and await page.locator("button:has-text('Google')").count() > 0)
            await esperar(pronta, 25)
            if fora_do_login(page.url):
                await page.close()
                return 0, {"ok": True, "motivo": "o claude.ai já estava logado"}
            if metodo == "google":
                botao = page.get_by_role("button", name=re.compile(r"google", re.I))
                if not await botao.count():
                    botao = page.locator("a:has-text('Google'), button:has-text('Google')")
                if not await botao.count():
                    return 1, {"ok": False, "motivo": "não achei o botão do Google na tela de login",
                               "print": await guardar_tela(page, "claude_login")}
                await botao.first.click()
                await asyncio.sleep(4)
                g = next((p for p in ctx.pages if "accounts.google.com" in p.url), None)
                if g:
                    conta = g.locator(f"[data-email='{email}' i], [data-identifier='{email}' i]")
                    if not await conta.count():
                        conta = g.get_by_text(email, exact=False)
                    if await conta.count():
                        await conta.first.click()
                        await asyncio.sleep(4)
                    for nome in ("Continuar", "Continue", "Permitir", "Allow"):
                        b = g.get_by_role("button", name=nome)
                        if not g.is_closed() and await b.count():
                            await b.first.click()
                            await asyncio.sleep(3)

                async def logou():
                    return any(fora_do_login(p.url) for p in ctx.pages if not p.is_closed())
                if await esperar(logou, 40):
                    if not page.is_closed():
                        await page.close()
                    return 0, {"ok": True, "motivo": "entrei no claude.ai pela conta Google"}
                g = next((p for p in ctx.pages if "accounts.google.com" in p.url and not p.is_closed()), None)
                tela = await guardar_tela(g or page, "claude_login")
                if g and re.search(r"n[aã]o (é|e) seguro|may not be secure|couldn.t sign you in|n[aã]o foi poss[ií]vel fazer login",
                                   await texto_da(g), re.I):
                    return 1, {"ok": False, "print": tela, "motivo": "o Google recusa login em Chrome controlado por automação "
                                                                     "(\"navegador não seguro\"); use o login por e-mail"}
                manter = True                    # a pessoa termina o login nesta tela
                return 1, {"ok": False, "print": tela,
                           "motivo": "o Google pediu senha ou confirmação; termine o login pela tela do computador do Já SEI!"}
            if not await campo.count():
                return 1, {"ok": False, "motivo": "não achei o campo de e-mail na tela de login",
                           "print": await guardar_tela(page, "claude_login")}
            await campo.first.fill(email)
            botao = page.get_by_role("button", name=re.compile(r"e-?mail", re.I))
            if await botao.count():
                await botao.first.click()
            else:
                await campo.first.press("Enter")

            async def pede_codigo():
                return await page.locator(CAMPO_CODIGO).count() > 0
            if await esperar(pede_codigo, 25):
                manter = True
                return 5, {"ok": False, "codigo": True, "motivo": f"o claude.ai mandou um código para {email}"}
            tela = await guardar_tela(page, "claude_login")
            if VERIFICACAO.search(await texto_da(page)):
                return 1, {"ok": False, "motivo": MSG_VERIFICACAO, "verificacao": True, "print": tela}
            return 1, {"ok": False, "print": tela, "motivo": "a tela do código não apareceu depois do e-mail (veja o print)"}
        finally:
            if not manter and not page.is_closed():
                try:
                    await page.close()
                except Exception:                    # Chrome caiu: não esconde o erro de verdade
                    pass


async def digitar_codigo(codigo):
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        try:
            browser = await conectar(pw)
        except Exception:
            return 4, {"ok": False, "motivo": "Chrome fechado ou sem a porta 9222"}
        paginas = [p for c in browser.contexts for p in c.pages if URL_LOGIN.split("/")[2] in p.url and not fora_do_login(p.url)]
        page = None
        for p in paginas:
            if await p.locator(CAMPO_CODIGO).count():
                page = p
        if not page:
            return 1, {"ok": False, "motivo": "não achei a aba do claude.ai esperando o código; peça o login de novo"}
        campo = page.locator(CAMPO_CODIGO).first
        await campo.click()
        if await page.locator(CAMPO_CODIGO).count() > 1:  # um quadrinho por dígito
            await page.keyboard.type(codigo, delay=80)
        else:
            await campo.fill(codigo)
        botao = page.get_by_role("button", name=re.compile(r"verif|continu|entrar|confirm", re.I))
        if await botao.count() and await botao.first.is_enabled():
            await botao.first.click()
        else:
            await campo.press("Enter")

        async def logou():
            return fora_do_login(page.url)
        if await esperar(logou, 30):
            await page.close()
            return 0, {"ok": True, "motivo": "entrei no claude.ai"}
        return 1, {"ok": False, "motivo": "o código não foi aceito (errado ou vencido?)",
                   "print": await guardar_tela(page, "claude_login")}


async def abrir_login():
    """Abre o claude.ai/login numa aba e a deixa aberta (para você entrar pela janela do Chrome, no computador do Já SEI!)."""
    from playwright.async_api import async_playwright
    async with async_playwright() as pw:
        try:
            browser = await conectar(pw)
        except Exception:
            return 4, {"ok": False, "motivo": "Chrome fechado ou sem a porta 9222"}
        ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        page = await ctx.new_page()
        await page.goto(URL_LOGIN, wait_until="domcontentloaded", timeout=45000)
        await page.bring_to_front()
        return 0, {"ok": True, "motivo": "aba do claude.ai aberta"}


def main():
    args = sys.argv[1:]
    for flag in ("--login", "--texto"):
        if flag in args:
            i = args.index(flag) + 1
            if i == len(args) or args[i].startswith("--"):
                print(json.dumps({"ok": False, "motivo": f"{flag} precisa de um argumento"}, ensure_ascii=False))
                return 1
    if "--codigo" in args:
        i = args.index("--codigo") + 1
        entrada = args[i] if i < len(args) and not args[i].startswith("--") else sys.stdin.readline()
        codigo_login = re.sub(r"\D", "", entrada)
        if not codigo_login:
            print(json.dumps({"ok": False, "motivo": "informe o código de login"}, ensure_ascii=False))
            return 1
    if "--texto" not in args:                   # offline; o resto usa o Chrome: mesma trava do sei_caixa.py
        import sei_caixa
        if not sei_caixa.travar():
            print(json.dumps({"ok": False, "ocupado": True, "motivo": "Chrome em uso por outra execução"}, ensure_ascii=False))
            return 6
    if "--abrir-login" in args:
        codigo, r = asyncio.run(abrir_login())
        print(json.dumps(r, ensure_ascii=False))
        return codigo
    if "--login" in args:
        resto = args[args.index("--login") + 1:]
        codigo, r = asyncio.run(entrar(resto[0], resto[1] if len(resto) > 1 else "email"))
        print(json.dumps(r, ensure_ascii=False))
        return codigo
    if "--sair" in args:
        codigo, r = asyncio.run(sair())
        print(json.dumps(r, ensure_ascii=False))
        return codigo
    if "--codigo" in args:
        codigo, r = asyncio.run(digitar_codigo(codigo_login))
        print(json.dumps(r, ensure_ascii=False))
        return codigo
    if "--texto" in args:
        r = ler_texto(Path(args[args.index("--texto") + 1]).read_text(encoding="utf-8"))
        print(json.dumps(r, ensure_ascii=False))
        return 0
    codigo, r = asyncio.run(ler_pagina())
    r["lido_em"] = datetime.now().isoformat(timespec="seconds")
    print(json.dumps(r, ensure_ascii=False))
    return codigo


if __name__ == "__main__":
    sys.exit(main())
