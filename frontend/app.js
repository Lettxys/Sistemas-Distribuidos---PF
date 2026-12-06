// Frontend da academia
// So conversa com o API Gateway (HTTP/REST), mandando o token JWT em cada requisicao.
const API = "http://localhost:8000";

let token = localStorage.getItem("token");

// funcao generica para chamar a API
async function chamarApi(metodo, rota, corpo) {
  const opcoes = { method: metodo, headers: { "Content-Type": "application/json" } };
  if (token) opcoes.headers["Authorization"] = "Bearer " + token;
  if (corpo) opcoes.body = JSON.stringify(corpo);

  const resposta = await fetch(API + rota, opcoes);
  const dados = await resposta.json();
  if (!resposta.ok) throw new Error(dados.detail || "Erro na requisição");
  return dados;
}

function mostrarMensagem(texto, tipo) {
  const div = document.getElementById("mensagem");
  div.textContent = texto;
  div.className = tipo;
  setTimeout(() => div.classList.add("escondido"), 4000);
}

// transforma "2026-12-08 18:00" em "08/12/2026 18:00"
function formatarData(texto) {
  const [data, hora] = texto.split(" ");
  const [ano, mes, dia] = data.split("-");
  return `${dia}/${mes}/${ano}` + (hora ? ` ${hora}` : "");
}

function mostrarTela(id) {
  ["tela-login", "tela-aluno", "tela-recepcao"].forEach(t =>
    document.getElementById(t).classList.add("escondido"));
  document.getElementById(id).classList.remove("escondido");
}

// ---------- login / cadastro ----------
async function cadastrar() {
  try {
    await chamarApi("POST", "/cadastro", {
      nome: document.getElementById("cad-nome").value,
      email: document.getElementById("cad-email").value,
      senha: document.getElementById("cad-senha").value,
    });
    mostrarMensagem("Cadastro feito! Agora é só entrar.", "sucesso");
  } catch (e) {
    mostrarMensagem(e.message, "erro");
  }
}

async function fazerLogin() {
  try {
    const dados = await chamarApi("POST", "/login", {
      email: document.getElementById("login-email").value,
      senha: document.getElementById("login-senha").value,
    });
    token = dados.token;
    localStorage.setItem("token", token);
    iniciar();
  } catch (e) {
    mostrarMensagem(e.message, "erro");
  }
}

function sair() {
  token = null;
  localStorage.removeItem("token");
  document.getElementById("usuario-info").classList.add("escondido");
  mostrarTela("tela-login");
}

// ---------- aluno ----------
async function carregarMatricula() {
  const m = await chamarApi("GET", "/matriculas/minha");
  const p = document.getElementById("status-matricula");
  if (m.status === "sem_matricula") {
    p.textContent = "Parece que você ainda não tem matrícula. Escolha um plano ao lado!";
  } else {
    p.innerHTML = `<span class="selo ${m.status}">${m.status}</span> Plano ${m.plano} · vence em ${formatarData(m.vencimento)}`;
  }
}

async function carregarPlanos() {
  const planos = await chamarApi("GET", "/planos");
  let html = "";
  planos.forEach(p => {
    html += `<div class="cartao">
               <h3>${p.nome}</h3>
               <div class="preco">R$ ${p.preco.toFixed(2)}</div>
               <div class="info">${p.duracao_dias} dias de acesso</div>
               <button onclick="matricular(${p.id})">Escolher</button>
             </div>`;
  });
  document.getElementById("lista-planos").innerHTML = html;
}

async function carregarAulas(idLista, comBotao) {
  const aulas = await chamarApi("GET", "/aulas");
  let html = "";
  if (aulas.length === 0) html = "<p class='vazio'>Nenhuma aula com vaga no momento.</p>";
  aulas.forEach(a => {
    const botao = comBotao ? `<button onclick="reservar(${a.id})">Reservar</button>` : "";
    html += `<div class="cartao">
               <h3>${a.nome}</h3>
               <div class="info">📅 ${formatarData(a.horario)}</div>
               <span class="vagas">${a.vagas} vaga(s)</span>
               ${botao}
             </div>`;
  });
  document.getElementById(idLista).innerHTML = html;
}

async function matricular(planoId) {
  try {
    const r = await chamarApi("POST", "/matriculas", { plano_id: planoId });
    mostrarMensagem(`Matrícula feita no plano ${r.plano}! Vence em ${formatarData(r.vencimento)}.`, "sucesso");
    carregarMatricula();
  } catch (e) {
    mostrarMensagem(e.message, "erro");
  }
}

async function reservar(aulaId) {
  try {
    const r = await chamarApi("POST", `/aulas/${aulaId}/reservar`);
    mostrarMensagem(r.mensagem + " (você vai receber um e-mail)", "sucesso");
    carregarAulas("lista-aulas-aluno", true);
  } catch (e) {
    mostrarMensagem(e.message, "erro");
  }
}

async function fazerCheckin() {
  try {
    const r = await chamarApi("POST", "/checkin");
    mostrarMensagem(`${r.mensagem} (${r.data_hora})`, "sucesso");
  } catch (e) {
    mostrarMensagem(e.message, "erro");
  }
}

// ---------- recepcao ----------
async function criarPlano() {
  try {
    await chamarApi("POST", "/planos", {
      nome: document.getElementById("plano-nome").value,
      duracao_dias: parseInt(document.getElementById("plano-dias").value),
      preco: parseFloat(document.getElementById("plano-preco").value),
    });
    mostrarMensagem("Plano cadastrado!", "sucesso");
  } catch (e) {
    mostrarMensagem(e.message, "erro");
  }
}

async function criarAula() {
  try {
    const horario = document.getElementById("aula-horario").value.replace("T", " ");
    await chamarApi("POST", "/aulas", {
      nome: document.getElementById("aula-nome").value,
      horario: horario,
      vagas: parseInt(document.getElementById("aula-vagas").value),
    });
    mostrarMensagem("Aula cadastrada!", "sucesso");
    carregarAulas("lista-aulas-recepcao", false);
  } catch (e) {
    mostrarMensagem(e.message, "erro");
  }
}

// ---------- inicio ----------
async function iniciar() {
  if (!token) return mostrarTela("tela-login");
  try {
    const usuario = await chamarApi("GET", "/me");
    document.getElementById("nome-usuario").textContent = `${usuario.nome} (${usuario.perfil})`;
    document.getElementById("ola-aluno").innerHTML = `Olá, <span>${usuario.nome}</span>!`;
    document.getElementById("usuario-info").classList.remove("escondido");

    if (usuario.perfil === "aluno") {
      mostrarTela("tela-aluno");
      carregarMatricula();
      carregarPlanos();
      carregarAulas("lista-aulas-aluno", true);
    } else {
      mostrarTela("tela-recepcao");
      carregarAulas("lista-aulas-recepcao", false);
    }
  } catch (e) {
    sair();
  }
}

iniciar();
