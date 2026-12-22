// Painel do gestor do Já SEI! — página única, sem biblioteca.
// Todo texto que vem do servidor entra por textContent (função el/texto); não há innerHTML neste arquivo.
// Gráficos em SVG desenhados aqui. A CSP do serviço só aceita arquivos do próprio painel.
"use strict";

const API = "/painel/api/";
const ETAPAS = {
  novo: "Novo", triagem: "Em triagem", docs: "Aguardando documentos", analise: "Em análise técnica",
  assinatura: "Aguardando assinatura", chefia: "Aguardando decisão da chefia", outra: "Aguardando outra unidade",
  concluido: "Concluído", arquivado: "Arquivado"
};
const TITULOS = {
  1: ["Visão geral", "O que é o Já SEI! e os números das unidades que ele acompanha."],
  2: ["Unidades lado a lado", "Cada unidade com a sua função e o seu período de dados."],
  3: ["Unidade em detalhe", "Pendências, processos prioritários, gargalos e evolução da caixa."]
};
const HISTORICO_CURTO = 30;  // dias: abaixo disto a tendência leva o aviso do período

let eu = null;          // {nome, permissoes}
let pedido = null;      // pedido de código em andamento
let espera = null;      // temporizador da espera pelo link (um pedido por vez: o próximo só sai depois da resposta)
let esperaAte = 0;      // hora (ms) em que o pedido vence: a espera para mesmo sem internet
const ESPERA_MAX = 5 * 60 * 1000 + 10000;  // o pedido vale 5 min; folga para o relógio
let geracao = 0;        // descarta resposta atrasada de uma camada que já foi trocada

const $ = (id) => document.getElementById(id);

// ---------- montagem segura ----------
function el(tag, classe, texto) {
  const e = document.createElement(tag);
  if (classe) e.className = classe;
  if (texto !== undefined && texto !== null) e.textContent = String(texto);
  return e;
}
function svg(tag, attrs, texto) {
  // o espaço de nomes vem do <svg> molde do index.html: nenhum endereço escrito neste arquivo
  const e = document.createElementNS($("molde-svg").namespaceURI, tag);
  for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
  if (texto !== undefined) e.textContent = String(texto);
  return e;
}

// ---------- formatos brasileiros ----------
function num(n, casas) {
  if (n === null || n === undefined) return "sem dado";
  return Number(n).toLocaleString("pt-BR", { maximumFractionDigits: casas || 0 });
}
function plural(n, um, varios) { return num(n) + " " + (Number(n) === 1 ? um : (varios || um + "s")); }
function dias(n) { return n === null || n === undefined ? "sem dado" : num(n, 1) + (Number(n) === 1 ? " dia" : " dias"); }
function data(iso) {
  if (!iso) return "";
  const [a, m, d] = iso.slice(0, 10).split("-");
  return d + "/" + m + "/" + a;
}
function dataHora(iso) {
  if (!iso) return "";
  // ano corrente fica de fora (docs/LINGUAGEM.md: 09/11 quando o ano é o corrente)
  const dia = iso.slice(0, 4) === String(new Date().getFullYear()) ? data(iso).slice(0, 5) : data(iso);
  return iso.length > 10 ? dia + ", às " + iso.slice(11, 16) : dia;
}
function diasDesde(iso) {
  const [a, m, d] = iso.slice(0, 10).split("-").map(Number);
  const hoje = new Date();
  return Math.round((new Date(hoje.getFullYear(), hoje.getMonth(), hoje.getDate()) - new Date(a, m - 1, d)) / 864e5) + 1;
}

// ---------- conversa com o serviço ----------
class Sessao extends Error {}

async function api(caminho, opcoes) {
  opcoes = opcoes || {};
  const init = { credentials: "same-origin", cache: "no-store", headers: {} };
  if (window.AbortSignal && AbortSignal.timeout) init.signal = AbortSignal.timeout(20000);  // rede presa não segura a tela
  if (opcoes.corpo !== undefined) {
    init.method = "POST";
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(opcoes.corpo);
  }
  let r;
  try {
    r = await fetch(API + caminho, init);
  } catch (e) {
    return { status: 0, dados: { erro: "Não consegui falar com o painel. Confira a internet e tente de novo." } };
  }
  let dados = {};
  try { dados = await r.json(); } catch (e) { dados = {}; }
  if (r.status === 401 && !opcoes.aceita401) {
    voltarEntrada("Sua sessão terminou. Entre de novo.");
    throw new Sessao();
  }
  return { status: r.status, dados: dados };
}

function mensagemDeErro(r) {
  if (r.status === 403) return "Você não tem acesso a esta parte.";
  if (r.status === 500) return "Não consegui montar estes números agora. Tente de novo em alguns minutos; o resto da página continua valendo.";
  if (r.status === 503) return r.dados.erro || "O painel está atendendo muitas pessoas agora. Tente de novo em alguns segundos.";
  return (r.dados && r.dados.erro) || "Não consegui carregar esta parte. Tente de novo em alguns minutos.";
}
function falha(caixa, r) {
  caixa.replaceChildren(el("p", "aviso erro", mensagemDeErro(r)));
}

// ---------- entrada ----------
function mostrar(id) {
  for (const s of ["entrada", "espera", "falha", "c1", "c2", "c3"]) $(s).hidden = s !== id;
}

function voltarEntrada(msg) {
  pararEspera();
  pedido = null;   // resposta atrasada da espera não rearma nada na entrada
  eu = null;
  $("abas").hidden = true;
  $("pessoa").hidden = true;
  titulo("Painel do gestor do Já SEI!", "Acompanhamento das unidades da SEINFRA atendidas pelo Já SEI!");
  mostrar("entrada");
  const m = $("entrada-msg");
  m.textContent = msg || "";
  m.className = "mensagem" + (msg ? " ruim" : "");
  $("form-matricula").querySelector("button").disabled = false;
  if (location.hash) history.replaceState(null, "", location.pathname);
}

function pararEspera() {
  if (espera) clearTimeout(espera);
  espera = null;
}
function proximaEspera() {
  pararEspera();
  espera = setTimeout(conferirEspera, 2000);
}

async function pedirCodigo(ev) {
  ev.preventDefault();
  const campo = $("matricula");
  const msg = $("entrada-msg");
  const botao = ev.target.querySelector("button");
  const matricula = campo.value.trim();
  if (!matricula) {
    msg.textContent = "Digite a sua matrícula.";
    msg.className = "mensagem ruim";
    campo.focus();
    return;
  }
  botao.disabled = true;
  msg.textContent = "Pedindo o código…";
  msg.className = "mensagem";
  const r = await api("pedir", { corpo: { matricula: matricula }, aceita401: true });
  botao.disabled = false;
  const sit = r.dados && r.dados.situacao;
  if (r.status === 200 && sit === "enviado") {
    pedido = r.dados.pedido;
    $("codigo").value = "";
    $("espera-msg").textContent = "";
    mostrar("espera");
    $("codigo").focus();
    esperaAte = Date.now() + ESPERA_MAX;
    proximaEspera();
    return;
  }
  msg.className = "mensagem ruim";
  msg.textContent = "❌ " + mensagemDeErro(r);
}

async function conferirEspera() {
  espera = null;
  if (!pedido) return;
  const meu = pedido;
  const r = await api("espera?pedido=" + encodeURIComponent(meu), { aceita401: true });
  if (pedido !== meu) return;  // a pessoa entrou pelo código ou pediu outro enquanto esperava a resposta
  const sit = r.dados && r.dados.situacao;
  if (sit === "vencido" || (sit !== "autorizado" && Date.now() > esperaAte)) {
    pedido = null;
    voltarEntrada("⏳ O pedido venceu (vale 5 minutos). Peça um novo código.");
  } else if (sit === "autorizado") {
    pararEspera();
    pedido = null;
    carregar();
  } else {
    proximaEspera();
  }
}

async function enviarCodigo(ev) {
  ev.preventDefault();
  const msg = $("espera-msg");
  const codigo = $("codigo").value.replace(/\D/g, "");
  if (codigo.length !== 6) {
    msg.textContent = "O código tem 6 números. Confira no Telegram e digite de novo.";
    msg.className = "mensagem ruim";
    $("codigo").focus();
    return;
  }
  const botao = ev.target.querySelector("button");
  botao.disabled = true;
  const r = await api("codigo", { corpo: { pedido: pedido, codigo: codigo }, aceita401: true });
  botao.disabled = false;
  if (r.status === 200) {
    pararEspera();
    pedido = null;
    carregar();
    return;
  }
  msg.className = "mensagem ruim";
  msg.textContent = r.status === 401
    ? "❌ Código errado ou vencido. Confira os 6 números e tente de novo; depois de 5 erros, peça outro código."
    : "❌ " + mensagemDeErro(r);
  $("codigo").select();
}

async function sair() {
  voltarEntrada("Encerrando a sessão…");
  const r = await api("sair", { corpo: {}, aceita401: true });
  if (r.status !== 200 || !r.dados || r.dados.ok !== true) {
    voltarEntrada("Não consegui confirmar a saída. A sessão pode continuar ativa. Tente sair de novo.");
    const tentar = el("button", "botao secundario", "Tentar sair de novo");
    tentar.type = "button";
    tentar.addEventListener("click", sair);
    $("entrada-msg").append(tentar);
    return;
  }
  voltarEntrada("Você saiu do painel.");
  $("entrada-msg").className = "mensagem";
}

// ---------- painel ----------
async function carregar() {
  let r;
  try { r = await api("eu", { aceita401: true }); } catch (e) { return; }
  if (r.status === 401) return voltarEntrada("");
  if (r.status !== 200) {  // erro do serviço ou sem internet: a sessão pode estar boa, então não volta à entrada
    mostrar("falha");
    $("falha-msg").textContent = r.status === 0 ? "❌ " + r.dados.erro : "❌ Não consegui carregar o painel agora. Tente de novo em alguns minutos.";
    $("tentar").focus();
    return;
  }
  eu = r.dados;
  $("pessoa-nome").textContent = eu.nome + (eu.papel ? " · " + eu.papel : "");
  $("pessoa").hidden = false;
  const camadas = eu.permissoes.camadas || [];
  for (const a of document.querySelectorAll("#abas a")) a.hidden = !camadas.includes(Number(a.dataset.camada));
  for (const a of document.querySelectorAll("a[data-descer]")) {
    const proxima = camadas.find((c) => c > Number(a.dataset.descer));
    a.hidden = !proxima;
    if (proxima) a.href = "#c" + proxima;
  }
  $("abas").hidden = camadas.length < 2;
  const baixar = $("baixar-apresentacao");  // o endereço só entra para o administrador (index.html só aponta para arquivos estáticos)
  baixar.hidden = !eu.permissoes.admin;
  if (eu.permissoes.admin) baixar.href = API + "apresentacao";
  const sel = $("c3-unidade");
  const nomes = eu.nomes || {};
  sel.replaceChildren(...(eu.permissoes.unidades || []).map((s) => {
    const o = el("option", "", nomes[s] ? s + " — " + nomes[s] : s);
    o.value = s;
    return o;
  }));
  if (!camadas.length) {
    mostrar(null);
    titulo("Sem acesso", "");
    return;
  }
  rota();
}

function titulo(t, sub) {
  $("titulo").textContent = t;
  $("subtitulo").textContent = sub;
  document.title = t === "Painel do gestor do Já SEI!" ? "Painel do Já SEI!" : t + " · Painel do Já SEI!";
}

function rota() {
  if (!eu) return;
  const camadas = eu.permissoes.camadas;
  const m = /^#c([123])(?:-([A-Z]+))?$/.exec(location.hash);
  let c = m ? Number(m[1]) : camadas[0];
  if (!camadas.includes(c)) c = camadas[0];
  const unidades = eu.permissoes.unidades || [];
  const sigla = m && m[2] && unidades.includes(m[2]) ? m[2] : unidades[0];
  abrir(c, sigla);
}

function abrir(c, sigla) {
  geracao++;
  mostrar("c" + c);
  titulo(TITULOS[c][0], TITULOS[c][1]);
  for (const a of document.querySelectorAll("#abas a")) {
    if (Number(a.dataset.camada) === c) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  const g = geracao;
  const pega = (p) => p.catch((e) => { if (!(e instanceof Sessao)) throw e; });
  if (c === 1) pega(camada1(g));
  if (c === 2) pega(camada2(g));
  if (c === 3) {
    $("c3-unidade").value = sigla;
    pega(camada3(g, sigla));
  }
}

// número grande com a origem ao passar o cursor (title) ou ao tocar (abre o quadro)
function numero(valor, rotulo, origem, quando) {
  const caixa = el("div", "numero");
  const explica = origem + " " + quando;
  const b = el("button", "valor", valor);
  b.type = "button";
  b.title = explica;
  b.setAttribute("aria-expanded", "false");
  const nota = el("p", "origem", explica);
  nota.hidden = true;
  nota.id = "origem-" + Math.random().toString(36).slice(2);
  b.setAttribute("aria-controls", nota.id);
  b.setAttribute("aria-label", valor + " " + rotulo + ". Toque para ver a origem.");
  b.addEventListener("click", () => {
    nota.hidden = !nota.hidden;
    b.setAttribute("aria-expanded", String(!nota.hidden));
  });
  caixa.append(b, el("div", "rotulo", rotulo), nota);
  return caixa;
}

function carregando(caixa) { caixa.replaceChildren(el("p", "carregando", "Carregando os números…")); }

function avisoPeriodo(dias) {
  if (dias >= HISTORICO_CURTO) return el("p", "nota", "Dados de " + plural(dias, "dia") + " de leitura.");
  return el("p", "aviso leve", "⚠️ Há só " + plural(dias, "dia") + " de dados desta unidade: a tendência cobre apenas esse período.");
}

// ---------- camada 1 ----------
async function camada1(g) {
  const caixa = $("c1-numeros");
  carregando(caixa);
  $("c1-desde").replaceChildren();
  const r = await api("geral");
  if (g !== geracao) return;
  if (r.status !== 200) return falha(caixa, r);
  const d = r.dados;
  const quando = d.lido_em ? "Última leitura no SEI: " + dataHora(d.lido_em) + "." : "";
  const siglas = Object.keys(d.desde || {});
  $("c1-alcance").textContent = siglas.length
    ? "Números das unidades acompanhadas pelo Já SEI! (" + siglas.join(", ") + "), não da Prefeitura inteira. Sem nomes de pessoas. " + quando
    : "";
  if (!d.unidades) {
    caixa.replaceChildren(el("p", "aviso leve", "Sem leitura ainda: nenhuma unidade teve a varredura completa da caixa."));
    return;
  }
  const itens = [
    [num(d.processos_acompanhados), "processos na caixa das unidades", "Soma dos processos na caixa de cada unidade, na última varredura completa."],
    [num(d.unidades), "unidades acompanhadas", "Unidades com pelo menos uma varredura completa da caixa."],
    [num(d.documentos_lidos), "documentos lidos", "Documentos lidos na última varredura completa de cada unidade."],
    [num(d.analises_feitas), "análises feitas", "Processos com análise pronta na última varredura completa de cada unidade."],
    [num(d.minutas_preparadas), "minutas preparadas", "Minutas de documento preparadas pelo Já SEI! para revisão do servidor."],
    [num(d.prioridade_alta), "processos de prioridade alta", "Processos com prioridade alta (MP, controle ou decisão com prazo, multa diária, cobrança, licitação com prazo ou prazo em até 5 dias úteis) na caixa de cada unidade."],
    [num(d.entradas_mes), "entradas no mês", "Chegadas às unidades registradas nos andamentos do SEI desde o dia 1º deste mês."],
    [num(d.saidas_mes), "saídas no mês", "Saídas das unidades registradas nos andamentos do SEI desde o dia 1º deste mês."],
    [dias(d.dias_medianos_na_unidade), "tempo mediano na unidade",
      "Mediana dos dias que os processos da caixa estão na unidade: metade está há menos tempo, metade há mais."]
  ];
  const grade = el("div", "numeros");
  for (const [v, rot, origem] of itens) grade.append(numero(v, rot, origem, quando));
  caixa.replaceChildren(grade);
  const lista = el("ul", "desde");
  for (const s of siglas) {
    const dias = diasDesde(d.desde[s]);
    const li = el("li");
    li.append(el("strong", "", s), el("span", "", "desde " + data(d.desde[s]) + " · " + plural(dias, "dia")));
    if (dias < HISTORICO_CURTO) li.append(el("div", "nota", "⚠️ Histórico curto: a tendência cobre só esse período."));
    lista.append(li);
  }
  $("c1-desde").replaceChildren(lista);
}

// ---------- gráficos ----------
// barras horizontais: rótulo em cima, barra embaixo, valor no fim. Sem ordenar: a ordem é a recebida.
function barras(titulo, itens, sufixo) {
  const L = 400, alt = 50, topo = 6;
  const max = Math.max(1, ...itens.map((i) => i.valor || 0));
  const s = svg("svg", { viewBox: "0 0 " + L + " " + (topo + itens.length * alt), class: "grafico", role: "img" });
  s.setAttribute("aria-label", titulo + ": " + itens.map((i) => i.rotulo + " " + (i.valor === null ? i.vazio : num(i.valor))).join("; ") + ".");
  itens.forEach((i, k) => {
    const y = topo + k * alt;
    s.append(svg("text", { x: 0, y: y + 14, "font-size": 15, "font-weight": 600 }, i.rotulo));
    s.append(svg("rect", { x: 0, y: y + 22, width: L - 60, height: 18, rx: 3, class: "barra-fundo" }));
    if (i.valor === null) {
      s.append(svg("text", { x: 6, y: y + 36, "font-size": 14, class: "apagado" }, i.vazio));
      return;
    }
    const w = Math.max(i.valor ? 3 : 0, (L - 60) * i.valor / max);
    const r = svg("rect", { x: 0, y: y + 22, width: w.toFixed(1), height: 18, rx: 3, class: "barra" });
    r.append(svg("title", {}, i.rotulo + ": " + num(i.valor) + (sufixo || "") + (i.dica ? " · " + i.dica : "")));
    s.append(r, svg("text", { x: L - 52, y: y + 36, "font-size": 15, "font-weight": 700 }, num(i.valor) + (i.extra || "")));
  });
  return s;
}

// série da caixa: linha com a quantidade de processos por dia de leitura
function linha(serie) {
  const L = 400, A = 190, e = 34, d = 12, t = 14, b = 30;
  const valores = serie.map((p) => p[1]);
  // eixo do menor ao maior valor da série (com folga), para a variação aparecer; os dois extremos vão escritos
  const alto = Math.max(1, ...valores), baixo = Math.min(...valores);
  const min = Math.max(0, Math.floor(baixo - (alto - baixo) * 0.15 - 1)), max = alto;
  const x = (k) => e + (serie.length < 2 ? (L - e - d) / 2 : k * (L - e - d) / (serie.length - 1));
  const y = (v) => t + (A - t - b) * (1 - (v - min) / (max - min || 1));
  const s = svg("svg", { viewBox: "0 0 " + L + " " + A, class: "grafico", role: "img" });
  s.setAttribute("aria-label", "Evolução da caixa: " + serie.map((p) => data(p[0]).slice(0, 5) + " " + num(p[1])).join("; ") + ".");
  s.append(svg("line", { x1: e, y1: y(min), x2: L - d, y2: y(min), class: "eixo" }), svg("line", { x1: e, y1: y(max), x2: L - d, y2: y(max), class: "eixo" }));
  s.append(svg("text", { x: e - 6, y: y(min) + 4, "font-size": 13, "text-anchor": "end", class: "apagado" }, num(min)));
  s.append(svg("text", { x: e - 6, y: y(max) + 4, "font-size": 13, "text-anchor": "end", class: "apagado" }, num(max)));
  if (serie.length) {
    const pts = serie.map((p, k) => x(k).toFixed(1) + "," + y(p[1]).toFixed(1)).join(" ");
    s.append(svg("polygon", { points: x(0).toFixed(1) + "," + y(min) + " " + pts + " " + x(serie.length - 1).toFixed(1) + "," + y(min), class: "area" }));
    s.append(svg("polyline", { points: pts, class: "linha" }));
    serie.forEach((p, k) => {
      const c = svg("circle", { cx: x(k).toFixed(1), cy: y(p[1]).toFixed(1), r: serie.length > 40 ? 2 : 3.5, class: "ponto" });
      c.append(svg("title", {}, data(p[0]) + ": " + plural(p[1], "processo")));
      s.append(c);
    });
    s.append(svg("text", { x: e, y: A - 8, "font-size": 13, class: "apagado" }, data(serie[0][0]).slice(0, 5)));
    s.append(svg("text", { x: L - d, y: A - 8, "font-size": 13, "text-anchor": "end", class: "apagado" }, data(serie[serie.length - 1][0]).slice(0, 5)));
  }
  return s;
}

function tabela(legenda, cabecas, linhas, numericas) {
  const t = el("table");
  if (legenda) t.append(el("caption", "", legenda));
  const th = el("thead"), tr = el("tr");
  cabecas.forEach((c, k) => { const h = el("th", numericas && numericas.includes(k) ? "n" : "", c); h.scope = "col"; tr.append(h); });
  th.append(tr);
  const tb = el("tbody");
  for (const l of linhas) {
    const r = el("tr");
    l.forEach((v, k) => {
      const celula = v instanceof Node ? v : el("td", numericas && numericas.includes(k) ? "n" : "", v);
      if (!celula.dataset.rotulo) celula.dataset.rotulo = cabecas[k];  // no celular cada linha vira um bloco com o rótulo da coluna
      r.append(celula);
    });
    tb.append(r);
  }
  t.append(th, tb);
  const rol = el("div", "rolagem");
  rol.tabIndex = 0;  // rolagem lateral pelo teclado no celular
  rol.setAttribute("role", "region");
  rol.setAttribute("aria-label", legenda || cabecas.join(", "));
  rol.append(t);
  return rol;
}
function td(classe, texto, dica) {
  const c = el("td", classe, texto);
  if (dica) c.title = dica;
  return c;
}

// ---------- camada 2 ----------
async function camada2(g) {
  const caixa = $("c2-conteudo");
  carregando(caixa);
  $("c2-aviso").textContent = "";
  const r = await api("comparativo");
  if (g !== geracao) return;
  if (r.status !== 200) return falha(caixa, r);
  const d = r.dados;
  $("c2-aviso").textContent = d.aviso || "";
  const us = d.unidades || [];
  const fontes = {
    caixa: "Processos na caixa na última varredura completa.",
    alta: "Processos com prioridade alta na caixa.",
    prazo: "Processos com prazo já vencido.",
    entradas: "Chegadas nos últimos 7 dias, pelos andamentos do SEI.",
    saidas: "Saídas nos últimos 7 dias, pelos andamentos do SEI.",
    mediana: "Mediana dos dias na unidade dos processos da caixa.",
    parados: "Processos da caixa por tempo na unidade (dias)."
  };
  const lida = (u) => "Lida no SEI em " + dataHora(u.lido_em) + ".";
  const linhas = us.map((u) => {
    const nome = el("td", "unidade");
    nome.append(el("strong", "", u.sigla), el("div", "nota", u.nome));
    if (!u.sem_leitura) nome.append(el("div", "nota", lida(u)));
    const quando = u.sem_leitura ? "" : lida(u);
    if (u.sem_leitura) {
      const c = td("sem-leitura", "Sem leitura ainda: a varredura completa desta unidade ainda não rodou.");
      c.colSpan = 7;
      c.dataset.rotulo = "Situação";
      return [nome, c];
    }
    const p = u.parados || {};
    const per = td("n", plural(u.dias_de_dados, "dia") + (u.dias_de_dados < HISTORICO_CURTO ? " ⚠️" : ""),
      u.dias_de_dados < HISTORICO_CURTO ? "Histórico curto: tendência só desse período." : "");
    return [nome,
      td("n", num(u.caixa), fontes.caixa + " " + quando),
      td("n", num(u.prioridade_alta), fontes.alta + " " + quando),
      td("n", num(u.prazo_vencido), fontes.prazo + " " + quando),
      td("n", num(u.entradas_semana) + " / " + num(u.saidas_semana), fontes.entradas + " " + fontes.saidas + " " + quando),
      td("n", dias(u.dias_medianos_na_unidade), fontes.mediana + " " + quando),
      td("n", num(p["até 30"]) + " · " + num(p["31 a 90"]) + " · " + num(p["mais de 90"]), fontes.parados + " " + quando),
      per];
  });
  const tab = tabela("As unidades lado a lado",
    ["Unidade", "Caixa", "Prioridade alta", "Prazo vencido", "Entradas / saídas (7 dias)", "Tempo mediano", "Parados: até 30 · 31 a 90 · mais de 90 dias", "Período de dados"],
    linhas, [1, 2, 3, 4, 5, 6, 7]);
  const origem = el("details");
  origem.append(el("summary", "", "De onde vêm estes números"));
  const ul = el("ul");
  for (const k of ["caixa", "alta", "prazo", "entradas", "saidas", "mediana", "parados"]) ul.append(el("li", "", fontes[k]));
  ul.append(el("li", "", "Cada linha vale na data da última leitura da unidade, escrita abaixo do nome. As unidades aparecem sempre na mesma ordem, sem classificação."));
  origem.append(ul);

  const graficos = el("div", "graficos");
  const ind = [
    ["Processos na caixa", "caixa", fontes.caixa],
    ["Prioridade alta", "prioridade_alta", fontes.alta],
    ["Prazo vencido", "prazo_vencido", fontes.prazo],
    ["Entradas nos últimos 7 dias", "entradas_semana", fontes.entradas],
    ["Saídas nos últimos 7 dias", "saidas_semana", fontes.saidas]
  ];
  for (const [rot, chave, fonte] of ind) {
    const c = el("div", "cartao");
    c.append(el("h3", "", rot));
    c.append(barras(rot, us.map((u) => ({ rotulo: u.sigla, valor: u.sem_leitura ? null : u[chave], vazio: "sem leitura ainda", dica: fonte + (u.sem_leitura ? "" : " " + lida(u)) }))));
    graficos.append(c);
  }
  caixa.replaceChildren(tab, origem, graficos);
}

// ---------- camada 3 ----------
function tabelaProcessos(legenda, itens, vazio) {
  if (!itens.length) return el("p", "nota", vazio);
  const comResp = itens.some((i) => "responsavel" in i);
  const cab = ["Processo", "Assunto", "Dias na unidade", "Prazo", "Etapa"].concat(comResp ? ["Responsável"] : []);
  const linhas = itens.map((i) => {
    const l = [td("processo", i.processo), td("assunto", i.especificacao || "—"),
      i.dias_na_unidade === null ? "—" : num(i.dias_na_unidade), td("prazo", i.prazo || "—"), i.etapa || "—"];
    if (comResp) l.push(i.responsavel || "—");
    return l;
  });
  return tabela(legenda, cab, linhas, [2]);
}

async function camada3(g, sigla) {
  const caixa = $("c3-conteudo");
  if (!sigla) return caixa.replaceChildren(el("p", "aviso leve", "Nenhuma unidade ligada ao seu cadastro. Peça ao administrador para conferir."));
  carregando(caixa);
  const r = await api("unidade?sigla=" + encodeURIComponent(sigla));
  if (g !== geracao) return;
  if (r.status !== 200) return falha(caixa, r);
  const u = r.dados;
  const cabeca = el("div", "cabeca-unidade");
  cabeca.append(el("h3", "", u.sigla));
  if (u.nome) cabeca.append(el("span", "", u.nome));
  if (u.sem_leitura) {
    caixa.replaceChildren(cabeca, el("p", "aviso leve", "Sem leitura ainda: a varredura completa desta unidade ainda não rodou. Os números aparecem depois da primeira."));
    return;
  }
  const quando = "Lida no SEI em " + dataHora(u.lido_em) + ".";
  cabeca.append(el("span", "nota", quando));
  const partes = [cabeca, avisoPeriodo(u.dias_de_dados)];
  for (const a of u.avisos || []) partes.push(el("p", "aviso", "⚠️ " + a));

  // painel de pendências
  const pend = el("div", "cartao");
  pend.append(el("h3", "", "Painel de pendências"));
  const grade = el("div", "numeros");
  grade.append(numero(num(u.caixa), "processos na caixa", "Processos na caixa na última varredura completa.", quando),
    numero(num(u.prioritarios.length), "prioridade alta", "Processos com prioridade alta (MP, controle ou decisão com prazo, multa diária, cobrança, licitação com prazo ou prazo em até 5 dias úteis).", quando),
    numero(num(u.atrasados.length), "prazo vencido", "Processos com prazo já vencido.", quando));
  pend.append(grade);
  if (u.grupos && u.grupos.length) {
    const ul = el("ul", "grupos");
    for (const gr of u.grupos) { const li = el("li", "", gr.rotulo); li.append(el("strong", "", num(gr.quantidade))); li.title = "Contagem do painel de pendências do Telegram. " + quando; ul.append(li); }
    pend.append(ul);
  }
  partes.push(pend);

  // evolução da caixa e gargalos
  const duas = el("div", "duas");
  const evo = el("div", "cartao");
  evo.append(el("h3", "", "Evolução da caixa"));
  if (u.serie && u.serie.length) {
    evo.append(el("p", "nota", "Processos na caixa em cada dia de leitura (" + plural(u.serie.length, "dia") + ")."), linha(u.serie));
  } else {
    evo.append(el("p", "nota", "Sem série da caixa ainda."));
  }
  const gar = el("div", "cartao");
  gar.append(el("h3", "", "Gargalos por etapa"));
  if (u.gargalos && u.gargalos.length) {
    gar.append(el("p", "nota", "Processos em cada etapa interna e o tempo médio parado nela."));
    gar.append(barras("Processos por etapa", u.gargalos.map((x) => ({
      rotulo: (ETAPAS[x.etapa] || x.etapa) + (x.dias_medios === null ? "" : " · " + num(x.dias_medios) + " d em média"),
      valor: x.quantidade, dica: "Etapa marcada no Já SEI! (ou deduzida da leitura). " + quando
    }))));
  } else {
    gar.append(el("p", "nota", "Nenhum processo com etapa marcada."));
  }
  duas.append(evo, gar);
  partes.push(duas);

  partes.push(el("h3", "titulo-bloco", "Processos prioritários"),
    tabelaProcessos("Prioridade alta", u.prioritarios, "Nenhum processo de prioridade alta."),
    el("h3", "titulo-bloco", "Processos com prazo vencido"),
    tabelaProcessos("Prazo vencido", u.atrasados, "Nenhum processo com prazo vencido."));

  if (u.por_servidor) {
    partes.push(el("h3", "titulo-bloco", "Movimentação por servidor"));
    partes.push(u.por_servidor.length
      ? tabela("Saídas no mês e processos em carga", ["Servidor", "Saídas no mês", "Em carga"],
        u.por_servidor.map((p) => [p.nome, num(p.saidas), num(p.em_carga)]), [1, 2])
      : el("p", "nota", "Sem movimentação registrada no mês."));
  }
  if (u.afastamentos) {
    partes.push(el("h3", "titulo-bloco", "Afastamentos em curso e próximos"));
    if (u.afastamentos.length) {
      const ul = el("ul", "desde");
      for (const a of u.afastamentos) { const li = el("li"); li.append(el("strong", "", a.nome), el("span", "", "📅 afastado de " + data(a.de) + " a " + data(a.ate))); ul.append(li); }
      partes.push(ul);
    } else {
      partes.push(el("p", "nota", "Nenhum afastamento em curso nem nos próximos 30 dias."));
    }
  }
  caixa.replaceChildren(...partes);
}

// ---------- início ----------
document.addEventListener("DOMContentLoaded", () => {
  $("form-matricula").addEventListener("submit", pedirCodigo);
  $("form-codigo").addEventListener("submit", enviarCodigo);
  $("outro-codigo").addEventListener("click", () => voltarEntrada(""));
  $("sair").addEventListener("click", sair);
  $("tentar").addEventListener("click", carregar);
  $("c3-unidade").addEventListener("change", (ev) => { location.hash = "#c3-" + ev.target.value; });
  window.addEventListener("hashchange", rota);
  mostrar(null);
  carregar();
});
