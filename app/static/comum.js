// Usado pelas três telas (inicio, listas e equipe). Carregar antes do script da tela.

const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const num = (v, casas = 0) => v == null || v === "" ? "" : Number(v).toLocaleString("pt-BR", {maximumFractionDigits: casas});
const semAcento = s => String(s ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const MINUSC = new Set(["de","da","do","das","dos","e","em","para","com"]);
const SIGLAS = new Set(["ltda","s/a","sa","me","epp","eireli","spe","s.a.","s.a","pr","sc","sp","ms","cia"]);
const titulo = s => String(s ?? "").toLowerCase().split(" ").map((p, i) =>
  SIGLAS.has(p) ? p.toUpperCase() : (i > 0 && MINUSC.has(p)) ? p :
  p.replace(/(^|[/(-])(\p{L})/gu, (m, a, b) => a + b.toUpperCase())).join(" ");
const PORTE = { Micro: "Micro", Pequeno: "Pequeno", Demais: "Médio ou grande" };
const OPER = { R1:"combustível/energia", R2:"solventes", R3:"reciclagem de orgânicos", R4:"reciclagem de metais",
  R5:"reciclagem de inorgânicos", R6:"ácidos e bases", R7:"componentes", R8:"catalisadores", R9:"re-refino de óleo",
  R10:"aplicação no solo", R11:"outros reaproveitamentos", R12:"repasse", R13:"armazenamento" };
const comoUsa = ops => [...new Set(String(ops || "").split(",").filter(o => OPER[o]))].map(o => OPER[o]).join(", ");
const local = v => { const [m, uf] = String(v || "").split("/"); return titulo(m) + (uf ? "/" + uf.toUpperCase() : ""); };
const cnpjFmt = c => String(c || "").replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
const juntar = (...p) => p.filter(Boolean).join(" · ");
const plural = (n, um, varios) => `${num(n)} ${n === 1 ? um : varios}`;

const soOk = x => { if (x.status === 401) location.href = "/equipe?ir=/listas";     // a sessão da equipe acabou
  if (!x.ok) throw Error(x.status); return x.json(); };
const buscar = (rota, params) => fetch(rota + "?" + new URLSearchParams(params)).then(soOk);

// Tema: sem escolha, segue o sistema; a escolha fica guardada neste navegador
const sistemaEscuro = matchMedia("(prefers-color-scheme: dark)");
const temaAtual = () => document.documentElement.dataset.theme || (sistemaEscuro.matches ? "dark" : "light");
const desenharTema = () => { $("tema").textContent = temaAtual() === "dark" ? "☀\uFE0E Tema claro" : "☾ Tema escuro"; };
$("tema").onclick = () => {
  const novo = temaAtual() === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = novo;
  try { localStorage.setItem("tema", novo); } catch {}
  desenharTema();
};
sistemaEscuro.addEventListener("change", desenharTema);
desenharTema();

// ---------------------------------------------------------------------------
// Lista com busca: troca um <select> longo por um campo em que se digita ou se
// escolhe. O <select> continua existindo, escondido: guarda o valor e dispara
// "change", então o resto da tela não muda. Usado só onde a lista é longa.
// Acha pelo começo de cada palavra, sem acento ("sao jo", "pinhais").
// ---------------------------------------------------------------------------
// Opções de <optgroup> ganham título; data-busca acrescenta palavras que também acham.
function comBusca(sel, dica, { vazio = "Todos (digite ou escolha)", maximo = 500 } = {}) {
  const caixaTudo = document.createElement("div"), campo = document.createElement("input"), lista = document.createElement("div");
  caixaTudo.className = "relative";
  Object.assign(campo, { type: "text", className: "select w-full cursor-text", autocomplete: "off", id: sel.id + "-busca" });
  Object.assign(lista, { id: sel.id + "-lista", hidden: true,
    className: "absolute top-full left-0 right-0 z-30 mt-1 max-h-72 overflow-auto rounded-box border border-linha bg-base-100 shadow-lg py-1" });
  for (const [k, v] of Object.entries({ role: "combobox", "aria-expanded": "false", "aria-controls": lista.id, "aria-autocomplete": "list" })) campo.setAttribute(k, v);
  lista.setAttribute("role", "listbox"); lista.setAttribute("aria-label", dica);
  sel.before(caixaTudo); caixaTudo.append(campo, lista, sel); sel.hidden = true;

  let achados = [], atual = -1;
  const textoAtual = () => sel.value ? sel.selectedOptions[0]?.text ?? "" : "";
  const mostrarValor = () => {
    if (document.activeElement !== campo || lista.hidden) campo.value = textoAtual();
    campo.disabled = sel.disabled;
    campo.placeholder = sel.disabled ? sel.options[0]?.text ?? "" : vazio;
  };
  const desenhar = () => {
    const termo = semAcento(campo.value).trim(), palavras = campo.value === textoAtual() ? [] : termo.split(/\s+/).filter(Boolean);
    const bate = o => { const t = " " + semAcento(o.text + " " + (o.dataset.busca || "")).replace(/[^a-z0-9]+/g, " "); return palavras.every(p => t.includes(" " + p)); };
    achados = [...sel.options].filter(o => o.value ? bate(o) : o.text && !palavras.length);
    // Quem começa pelo que foi digitado vem antes ("campo" -> Campo Largo, depois Balsa do Campo)
    if (palavras.length) achados.sort((a, b) => semAcento(b.text).startsWith(termo) - semAcento(a.text).startsWith(termo));
    atual = palavras.length ? Math.min(Math.max(atual, 0), achados.length - 1) : atual;
    const sobra = achados.length - maximo;
    if (sobra > 0) achados.length = maximo;
    let grupo = "";
    lista.innerHTML = achados.map((o, i) => {
      const g = !palavras.length && o.parentElement.label || "", cap = g && g !== grupo ? `<div class="menu-cap">${esc(g)}</div>` : "";
      grupo = g;
      return cap + `<div class="menu-op pl-3!" role="option" id="${lista.id}-${i}" data-i="${i}"
      aria-selected="${i === atual}"><span class="${o.value === sel.value ? "font-semibold" : ""}">${esc(o.text)}</span></div>`; }).join("")
      + (sobra > 0 ? `<div class="px-3 py-2 text-xs text-base-content/70">Digite para ver mais ${num(sobra)}.</div>` : "")
      || `<div class="px-3 py-2 text-sm text-base-content/70">Nada com “${esc(campo.value)}”.</div>`;
    campo.setAttribute("aria-activedescendant", atual >= 0 ? `${lista.id}-${atual}` : "");
    lista.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  };
  const abrir = () => { atual = -1; lista.hidden = false; campo.setAttribute("aria-expanded", "true"); desenhar(); };
  const fechar = () => { lista.hidden = true; campo.setAttribute("aria-expanded", "false"); campo.removeAttribute("aria-activedescendant"); mostrarValor(); };
  const escolher = valor => {
    const mudou = sel.value !== valor;
    sel.value = valor; fechar();
    if (mudou) sel.dispatchEvent(new Event("change"));
  };
  campo.addEventListener("focus", () => { campo.select(); abrir(); });
  campo.addEventListener("click", () => { if (lista.hidden) abrir(); });
  campo.addEventListener("input", () => { atual = 0; lista.hidden = false; campo.setAttribute("aria-expanded", "true"); desenhar(); });
  campo.addEventListener("keydown", e => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault(); if (lista.hidden) return abrir();
      atual = Math.max(0, Math.min(achados.length - 1, atual + (e.key === "ArrowDown" ? 1 : -1))); desenhar();
    } else if (e.key === "Enter" && !lista.hidden) {
      e.preventDefault(); if (!campo.value.trim()) escolher(""); else if (achados[atual]) escolher(achados[atual].value); else if (campo.value === textoAtual()) fechar();
    } else if (e.key === "Escape") fechar();
  });
  campo.addEventListener("blur", () => { if (lista.hidden) return; if (!campo.value.trim()) escolher(""); else fechar(); });
  lista.addEventListener("mousedown", e => { e.preventDefault(); const op = e.target.closest("[data-i]"); if (op) escolher(achados[op.dataset.i].value); });
  lista.addEventListener("click", e => e.preventDefault());       // está dentro do <label>: não reabrir

  // Valor posto pelo código (link, Voltar, Limpar) e opções que chegam depois
  const nativo = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
  Object.defineProperty(sel, "value", { get() { return nativo.get.call(sel); }, set(v) { nativo.set.call(sel, v); mostrarValor(); } });
  new MutationObserver(() => { mostrarValor(); if (!lista.hidden) desenhar(); }).observe(sel, { childList: true, attributes: true, attributeFilter: ["disabled"] });
  mostrarValor();
}
