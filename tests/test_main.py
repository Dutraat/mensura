"""Suíte principal do backend do Mensura.

Cobre três frentes:
1. Healthcheck: a rota que o Render usa para saber se o serviço está no ar.
2. Validação de parâmetros: entradas inválidas viram 422 antes de qualquer busca.
3. Algoritmo determinístico de custo real (backend/custo_real.py), incluindo um
   teste de paridade que executa as regras JavaScript do próprio frontend no Node
   e exige o mesmo resultado, para que app e backend nunca divirjam.

Rodar:  .venv\\Scripts\\python -m pytest tests -q
"""
from __future__ import annotations

import copy
import importlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import custo_real as cr  # noqa: E402


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #
@pytest.fixture()
def app_mod(tmp_path, monkeypatch):
    """Carrega a API sem chave do Serper e com o cache SQLite numa pasta temporária."""
    monkeypatch.setenv("RENDER", "1")
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    monkeypatch.delenv("SERPER_API_KEY", raising=False)
    monkeypatch.delenv("MENSURA_ADMIN_TOKEN", raising=False)
    for m in ("backend.main", "backend.mensura_cache_jsonld"):
        sys.modules.pop(m, None)
    return importlib.import_module("backend.main")


@pytest.fixture()
def client(app_mod):
    return TestClient(app_mod.app)


@pytest.fixture()
def sem_rede(monkeypatch):
    """Falha o teste se alguma rota tentar sair para a internet."""
    import httpx

    def proibido(*_a, **_k):
        raise AssertionError("o teste tentou acessar a rede")

    # O backend usa httpx.AsyncClient (o TestClient é um httpx.Client síncrono e continua livre).
    monkeypatch.setattr(httpx.AsyncClient, "send", proibido)


# --------------------------------------------------------------------------- #
# 1. Healthcheck
# --------------------------------------------------------------------------- #
class TestHealthcheck:
    def test_status_responde_online(self, client, sem_rede):
        r = client.get("/api/status")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/json")
        corpo = r.json()
        assert corpo["status"] == "online"
        assert corpo["servico"] == "Mensura Buscador"
        assert re.fullmatch(r"\d+\.\d+\.\d+", corpo["versao"])

    def test_status_nao_depende_da_chave_do_serper(self, client, sem_rede):
        # Sem SERPER_API_KEY o serviço continua saudável: o Render não deve reiniciá-lo.
        assert client.get("/api/status").status_code == 200

    def test_status_nao_expoe_segredos(self, client, monkeypatch):
        monkeypatch.setenv("SERPER_API_KEY", "chave-super-secreta")
        monkeypatch.setenv("MENSURA_ADMIN_TOKEN", "token-super-secreto")
        texto = client.get("/api/status").text
        assert "super-secret" not in texto

    def test_status_nao_passa_pelo_cache_de_busca(self, client):
        a = client.get("/api/status")
        b = client.get("/api/status")
        assert b.status_code == 200
        assert a.json() == b.json()
        assert b.headers.get("X-Cache") != "HIT"

    def test_render_aponta_para_a_rota_de_healthcheck(self, client):
        # Se alguém renomear a rota, o deploy no Render passaria a falhar.
        yaml = (ROOT / "render.yaml").read_text(encoding="utf-8")
        caminho = re.search(r"healthCheckPath:\s*(\S+)", yaml).group(1)
        assert client.get(caminho).status_code == 200

    def test_status_do_cache_responde(self, client):
        r = client.get("/api/cache/status")
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_metodo_nao_permitido(self, client):
        assert client.post("/api/status").status_code == 405

    def test_rota_inexistente_da_404(self, client):
        assert client.get("/api/nao-existe").status_code == 404


# --------------------------------------------------------------------------- #
# 2. Validação de parâmetros
# --------------------------------------------------------------------------- #
BUSCA = "/api/ml/buscar"


class TestValidacaoBusca:
    @pytest.mark.parametrize(
        "params, campo",
        [
            ({}, "q"),
            ({"q": ""}, "q"),
            ({"q": "a"}, "q"),
            ({"q": "soja", "limite": 0}, "limite"),
            ({"q": "soja", "limite": 51}, "limite"),
            ({"q": "soja", "limite": -3}, "limite"),
            ({"q": "soja", "limite": "dez"}, "limite"),
            ({"q": "soja", "limite": "2.5"}, "limite"),
            ({"q": "soja", "permitir_contingencia": "talvez"}, "permitir_contingencia"),
        ],
    )
    def test_parametro_invalido_retorna_422(self, client, sem_rede, params, campo):
        r = client.get(BUSCA, params=params)
        assert r.status_code == 422
        campos = [e["loc"][-1] for e in r.json()["detail"]]
        assert campo in campos

    @pytest.mark.parametrize(
        "params",
        [
            {"q": "ab"},
            {"q": "soja", "limite": 1},
            {"q": "soja", "limite": 50},
            {"q": "soja", "regiao": "Recife, PE"},
            {"q": "soja", "regiao": ""},
            {"q": "soja", "permitir_contingencia": "true"},
            {"q": "soja", "permitir_contingencia": "0"},
            {"q": "álcool 70% <script>"},
        ],
    )
    def test_limites_validos_sao_aceitos(self, client, sem_rede, params):
        r = client.get(BUSCA, params=params)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_sem_chave_e_sem_contingencia_retorna_lista_vazia(self, client, sem_rede):
        r = client.get(BUSCA, params={"q": "soja"})
        assert r.status_code == 200
        assert r.json() == []

    def test_limite_corta_a_contingencia(self, client, sem_rede):
        r = client.get(BUSCA, params={"q": "soja", "limite": 2, "permitir_contingencia": True})
        assert len(r.json()) == 2

    def test_contingencia_e_deterministica_e_ordenada(self, client, sem_rede):
        p = {"q": "Soja em grão", "permitir_contingencia": True}
        a, b = client.get(BUSCA, params=p).json(), client.get(BUSCA, params=p).json()
        assert a == b
        assert [o["preco"] for o in a] == [3.94, 4.1, 4.3]  # 4,10 × 0,96 / 1,00 / 1,05
        assert all(o["link_compra"].startswith("https://") for o in a)

    def test_extrair_url_exige_parametro(self, client):
        r = client.get("/api/extrair-url")
        assert r.status_code == 422
        assert r.json()["detail"][0]["loc"][-1] == "url"



# --------------------------------------------------------------------------- #
# 3. Algoritmo de custo real
# --------------------------------------------------------------------------- #
def linha(q=1, p=0, d=0, scope="line", x=0, t=0, **extra):
    return {"q": q, "p": p, "d": d, "scope": scope, "x": x, "t": t, **extra}


def cotacao(lines, freight=0, other=0, disc=0, freeIncl=False, pay="", days=None, id=None):
    return {"id": id, "lines": lines, "freight": freight, "other": other, "disc": disc,
            "freeIncl": freeIncl, "pay": pay, "days": days}


class TestArredondamento:
    @pytest.mark.parametrize(
        "valor, esperado",
        [(1.005, 1.01), (2.675, 2.68), (0.125, 0.13), (10.0, 10.0), (0.0, 0.0),
         (1.004, 1.0), (1234.5678, 1234.57), (-1.006, -1.01)],
    )
    def test_r2_igual_ao_app(self, valor, esperado):
        assert cr.r2(valor) == esperado

    def test_empate_sobe_como_math_round(self):
        # Math.round(-250.0) = -250 → -2,50 vira -2,5 (não -2,51)
        assert cr.r2(-2.5) == -2.5
        assert cr.r2(0.005) == 0.01


class TestLinha:
    def test_linha_simples(self):
        assert cr.total_linha(linha(q=10, p=5)) == 50

    def test_desconto_na_linha_toda_x_por_unidade(self):
        assert cr.linha_liquida(linha(q=10, p=5, d=2, scope="line")) == 48
        assert cr.linha_liquida(linha(q=10, p=5, d=2, scope="unit")) == 30

    def test_imposto_incide_sobre_liquido_mais_custo_extra(self):
        l = linha(q=10, p=10, x=20, t=10)
        assert cr.imposto_linha(l) == 12  # (100 + 20) × 10%
        assert cr.total_linha(l) == 132

    def test_imposto_zero_quando_preco_ja_inclui(self):
        assert cr.imposto_linha(linha(q=3, p=9.99)) == 0
        assert cr.total_linha(linha(q=3, p=9.99)) == 29.97

    def test_campos_opcionais_ausentes_valem_zero(self):
        assert cr.total_linha({"q": 4, "p": 2.5}) == 10

    def test_preco_unitario_efetivo_ignora_frete_e_extra(self):
        l = linha(q=10, p=10, d=1, scope="unit", x=50, t=10)
        assert cr.preco_unitario_efetivo(l) == pytest.approx(9.9)  # (100 - 10) × 1,10 / 10

    def test_quantidade_zero_nao_divide_por_zero(self):
        o = cotacao([linha(q=0, p=10)], freight=10)
        assert cr.preco_unitario_efetivo(o["lines"][0]) == 0
        assert cr.custo_real_unitario(o, o["lines"][0]) == 0


class TestCotacao:
    def base(self, **kw):
        return cotacao([linha(q=10, p=10, t=10), linha(q=5, p=20)], **kw)

    def test_custo_total_soma_frete_outras_e_desconto(self):
        o = self.base(freight=30, other=5, disc=10)
        assert cr.mercadorias(o) == 200
        assert cr.impostos(o) == 10
        assert cr.custo_total(o) == 235  # 110 + 100 + 30 + 5 - 10

    def test_frete_incluso_e_ignorado(self):
        assert cr.custo_total(self.base(freight=30, freeIncl=True)) == 210

    def test_custo_real_unitario_rateia_pelo_valor(self):
        o = self.base(freight=42)  # linhas valem 110 e 100 → 22 e 20 de frete
        a, b = o["lines"]
        assert cr.custo_real_unitario(o, a) == pytest.approx((110 + 22) / 10)
        assert cr.custo_real_unitario(o, b) == pytest.approx((100 + 20) / 5)

    def test_rateio_fecha_com_o_custo_total(self):
        o = self.base(freight=37.33, other=12.1, disc=8.77)
        soma = sum(cr.custo_real_unitario(o, l) * l["q"] for l in o["lines"])
        assert soma == pytest.approx(cr.custo_total(o), abs=0.005)

    def test_cotacao_sem_valor_nao_divide_por_zero(self):
        o = cotacao([linha(q=2, p=0)], freight=10)
        assert cr.custo_real_unitario(o, o["lines"][0]) == 0
        assert cr.custo_total(o) == 10

    def test_desconto_global_maior_que_tudo_gera_custo_negativo(self):
        # O algoritmo não esconde erro de digitação: o app avisa, o cálculo é fiel.
        assert cr.custo_total(cotacao([linha(q=1, p=10)], disc=15)) == -5


class TestPrazoEValorPresente:
    @pytest.mark.parametrize(
        "condicao, dias",
        [("À vista", 0), ("a vista", 0), ("PIX", 0), ("Antecipado", 0), ("Imediato", 0),
         ("28 dias", 28), ("30/60/90", 60), ("30/60", 45), ("30 / 45 dd", 37.5),
         ("", None), (None, None), ("boleto", None), ("٣٠ dias", None)],
    )
    def test_prazo_pagamento(self, condicao, dias):
        assert cr.prazo_pagamento_dias(condicao) == dias

    def test_valor_presente(self):
        mil = cotacao([linha(q=1, p=1000)], pay="28 dias")
        assert cr.valor_presente(mil, 1.5) == 986.2
        assert cr.valor_presente({**mil, "pay": "30/90"}, 1.5) == 970.66

    @pytest.mark.parametrize("pay", ["À vista", "", "combinar"])
    def test_sem_prazo_vale_o_custo_nominal(self, pay):
        o = cotacao([linha(q=1, p=1000)], pay=pay)
        assert cr.valor_presente(o) == 1000

    def test_taxa_zero_nao_desconta(self):
        assert cr.valor_presente(cotacao([linha(q=1, p=500)], pay="60 dias"), 0) == 500

    @pytest.mark.parametrize("atual, ref, esperado", [(110, 100, 10.0), (90, 100, -10.0), (5, 0, None), (5, -1, None)])
    def test_variacao(self, atual, ref, esperado):
        assert cr.variacao_pct(atual, ref) == esperado

    @pytest.mark.parametrize("dias, esperado", [(0, 1), ("0", 1), (5, 5), ("7", 7), ("", None),
                                                (None, None), ("abc", None), (float("nan"), None)])
    def test_prazo_entrega(self, dias, esperado):
        assert cr.prazo_entrega({"days": dias}) == esperado


class TestClassificacao:
    def cot(self, id, preco, dias, pay="À vista"):
        return cotacao([linha(q=1, p=preco)], id=id, days=dias, pay=pay)

    def test_so_custo_vence_o_mais_barato(self):
        r = cr.classificar([self.cot("A", 120, 1), self.cot("B", 100, 10)], peso_custo=100)
        assert [x["id"] for x in r["linhas"]] == ["B", "A"]
        assert r["usa_prazo"] is False
        assert r["linhas"][0]["nota_final"] == 100

    def test_prazo_pode_compensar_preco(self):
        r = cr.classificar([self.cot("caro_rapido", 105, 1), self.cot("barato_lento", 100, 10)], peso_custo=50)
        assert r["linhas"][0]["id"] == "caro_rapido"
        assert r["menor_prazo"] == 1

    def test_notas(self):
        r = cr.classificar([self.cot("A", 100, 2), self.cot("B", 200, 4)], peso_custo=70)
        b = next(x for x in r["linhas"] if x["id"] == "B")
        assert b["nota_custo"] == 50 and b["nota_prazo"] == 50
        assert b["nota_final"] == pytest.approx(50)

    def test_empate_vence_o_menor_custo(self):
        # Mesma nota final (100 × 0 + ...): desempata pelo custo comparado.
        r = cr.classificar([self.cot("A", 101, 1), self.cot("B", 100, 1)], peso_custo=0)
        assert [x["id"] for x in r["linhas"]] == ["B", "A"]

    def test_sem_prazo_recebe_a_pior_nota_de_prazo(self):
        r = cr.classificar([self.cot("A", 100, 2), self.cot("B", 100, 8), self.cot("C", 100, None)], peso_custo=50)
        c = next(x for x in r["linhas"] if x["id"] == "C")
        assert c["nota_prazo"] is None and c["nota_prazo_usada"] == 25
        assert r["sem_prazo"] == ["C"]

    def test_ninguem_com_prazo_classifica_so_por_custo(self):
        r = cr.classificar([self.cot("A", 90, None), self.cot("B", 100, "")], peso_custo=50)
        assert r["usa_prazo"] is False
        assert r["linhas"][0]["id"] == "A"

    def test_valor_presente_pode_inverter_o_ranking(self):
        vista, prazo = self.cot("vista", 100, 3), self.cot("prazo", 102, 3, pay="90 dias")
        assert cr.classificar([vista, prazo], 100, taxa_mensal=None)["linhas"][0]["id"] == "vista"
        assert cr.classificar([vista, prazo], 100, taxa_mensal=1.5)["linhas"][0]["id"] == "prazo"

    def test_lista_vazia_e_erro(self):
        with pytest.raises(ValueError):
            cr.classificar([], 50)


def _cotacao_aleatoria(rnd: random.Random, id_: str):
    lines = [
        linha(q=rnd.choice([0, 1, 3, 12, 250, rnd.randint(1, 5000)]),
              p=round(rnd.uniform(0, 500), rnd.choice([2, 3])),
              d=round(rnd.uniform(0, 5), 2) if rnd.random() < 0.4 else 0,
              scope=rnd.choice(["unit", "line"]),
              x=round(rnd.uniform(0, 80), 2) if rnd.random() < 0.3 else 0,
              t=rnd.choice([0, 0, 4, 7.6, 12, 18]))
        for _ in range(rnd.randint(1, 6))
    ]
    return cotacao(lines, id=id_,
                   freight=round(rnd.uniform(0, 300), 2), other=round(rnd.uniform(0, 50), 2),
                   disc=round(rnd.uniform(0, 40), 2), freeIncl=rnd.random() < 0.25,
                   pay=rnd.choice(["À vista", "28 dias", "30/60/90", "14 dias", "", "pix", "a combinar"]),
                   days=rnd.choice([0, 1, 2, 5, 10, "", None]))


CASOS = [[_cotacao_aleatoria(random.Random(semente), f"S{semente}-{i}") for i in range(random.Random(semente).randint(1, 5))]
         for semente in range(150)]


class TestDeterminismo:
    def test_mesma_entrada_mesma_saida_e_sem_efeito_colateral(self):
        for grupo in CASOS[:40]:
            original = copy.deepcopy(grupo)
            a = cr.classificar(grupo, 60)
            b = cr.classificar(copy.deepcopy(grupo), 60)
            assert a == b
            assert grupo == original  # não altera os dados do usuário

    @pytest.mark.parametrize("grupo", CASOS, ids=[f"semente{i}" for i in range(len(CASOS))])
    def test_invariantes(self, grupo):
        for o in grupo:
            total = cr.custo_total(o)
            assert total == cr.r2(total)  # sempre em centavos
            if all(cr.linha_liquida(l) + l["x"] >= 0 for l in o["lines"]):
                assert cr.impostos(o) >= 0  # imposto só fica negativo se a linha tem valor negativo
            if sum(cr.total_linha(l) for l in o["lines"]) > 0:
                rateado = sum(cr.custo_real_unitario(o, l) * l["q"] for l in o["lines"] if l["q"] > 0)
                if all(l["q"] > 0 for l in o["lines"]):
                    assert rateado == pytest.approx(total, abs=0.006)
        r = cr.classificar(grupo, 70)
        notas = [x["nota_final"] for x in r["linhas"]]
        assert notas == sorted(notas, reverse=True)
        assert all(0 <= x["nota_custo"] <= 100 or x["comparado"] <= 0 for x in r["linhas"])


# --------------------------------------------------------------------------- #
# 4. Paridade com o frontend (as regras JavaScript reais do index.html)
# --------------------------------------------------------------------------- #
NODE = shutil.which("node")
INDEX = ROOT / "frontend" / "index.html"


def _exigir_node():
    """Sem Node: no CI o teste FALHA (para nunca passar verde sem conferir); local, só pula.

    O GitHub Actions define CI=true. Para exigir Node também localmente: MENSURA_EXIGIR_NODE=1.
    """
    if NODE:
        return NODE
    msg = "Node.js não encontrado no PATH: a paridade com o frontend não foi verificada."
    if os.getenv("CI") or os.getenv("MENSURA_EXIGIR_NODE"):
        pytest.fail(msg)
    pytest.skip(msg)


def test_javascript_do_frontend_sem_erro_de_sintaxe(tmp_path):
    """O index.html é publicado direto pelo Netlify: um erro de sintaxe derruba o app inteiro."""
    node = _exigir_node()
    html = INDEX.read_text(encoding="utf-8")
    blocos = [m.group(2) for m in re.finditer(r"<script(?![^>]*src=)([^>]*)>(.*?)</script>", html, re.S | re.I)
              if "json" not in m.group(1).lower()]
    assert blocos, "nenhum <script> inline encontrado"
    for i, js in enumerate(blocos):
        arq = tmp_path / f"bloco{i}.js"
        arq.write_text(js, encoding="utf-8")
        proc = subprocess.run([node, "--check", str(arq)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert proc.returncode == 0, f"<script> #{i}: {proc.stderr}"


def _regras_js() -> str:
    """Recorta do index.html apenas as funções puras de cálculo."""
    src = INDEX.read_text(encoding="utf-8")
    r2 = re.search(r"^const r2=.*$", src, re.M).group(0)
    ini = src.index("/* ================= Regras de cálculo")
    fim = src.index("/* ================= Armazenamento")
    rank_ini = src.index("const daysOf=")
    rank_fim = src.index("function whyFirst")
    return "\n".join([r2, src[ini:fim], src[rank_ini:rank_fim]])


JS_RUNNER = r"""
const fs = require('fs');
const casos = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
let DB = {fin: {on: true, rate: 1.5}};
%REGRAS%
const out = casos.map(c => {
  DB = {fin: {on: c.taxa !== null, rate: c.taxa === null ? 1.5 : c.taxa}};
  const porCot = c.cotacoes.map(o => ({
    custo: costOf(o), impostos: taxOf(o), mercadorias: goodsOf(o), vp: pvOf(o),
    prazoPgto: payDays(o.pay), prazo: daysOf(o),
    linhas: o.lines.map(l => ({liq: lineNet(l), imp: lineTax(l), tot: lineTotal(l), efet: effUnit(l), real: landedUnit(o, l)})),
  }));
  const R = rankQuotes(c.cotacoes, c.peso);
  return {porCot, rank: R.rows.map(r => ({id: r.q.id, nominal: r.nom, comparado: r.tot, prazo: r.d,
    nota_custo: r.sp, nota_prazo: r.sd, nota_prazo_usada: r.sdUsed, nota_final: r.score})),
    menor_custo: R.minT, menor_prazo: R.minD, usa_prazo: R.useDays};
});
process.stdout.write(JSON.stringify(out));
"""


def _python(c):
    taxa = c["taxa"]
    por_cot = []
    for o in c["cotacoes"]:
        por_cot.append({
            "custo": cr.custo_total(o), "impostos": cr.impostos(o), "mercadorias": cr.mercadorias(o),
            "vp": cr.valor_presente(o, 1.5 if taxa is None else taxa), "prazoPgto": cr.prazo_pagamento_dias(o["pay"]),
            "prazo": cr.prazo_entrega(o),
            "linhas": [{"liq": cr.linha_liquida(l), "imp": cr.imposto_linha(l), "tot": cr.total_linha(l),
                        "efet": cr.preco_unitario_efetivo(l), "real": cr.custo_real_unitario(o, l)}
                       for l in o["lines"]],
        })
    r = cr.classificar(c["cotacoes"], c["peso"], taxa)
    chaves = ("id", "nominal", "comparado", "prazo", "nota_custo", "nota_prazo", "nota_prazo_usada", "nota_final")
    return {"porCot": por_cot, "rank": [{k: x[k] for k in chaves} for x in r["linhas"]],
            "menor_custo": r["menor_custo"], "menor_prazo": r["menor_prazo"], "usa_prazo": r["usa_prazo"]}


def _iguais(a, b, caminho="$"):
    if isinstance(a, dict):
        assert a.keys() == b.keys(), caminho
        for k in a:
            _iguais(a[k], b[k], f"{caminho}.{k}")
    elif isinstance(a, list):
        assert len(a) == len(b), caminho
        for i, (x, y) in enumerate(zip(a, b)):
            _iguais(x, y, f"{caminho}[{i}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert a is not None and b is not None, f"{caminho}: {a!r} != {b!r}"
        assert math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-9), f"{caminho}: python={a!r} js={b!r}"
    else:
        assert a == b, f"{caminho}: python={a!r} js={b!r}"


def test_paridade_com_as_regras_do_frontend(tmp_path):
    node = _exigir_node()
    casos = [{"cotacoes": g, "peso": [100, 70, 50, 0][i % 4], "taxa": [1.5, None, 0, 3.2][i % 4]}
             for i, g in enumerate(CASOS)]
    casos.append({"cotacoes": [cotacao([linha(q=1, p=1.005)], id="arred", days=0)], "peso": 60, "taxa": 1.5})

    entrada = tmp_path / "casos.json"
    entrada.write_text(json.dumps(casos), encoding="utf-8")
    script = tmp_path / "regras.js"
    script.write_text(JS_RUNNER.replace("%REGRAS%", _regras_js()), encoding="utf-8")

    proc = subprocess.run([node, str(script), str(entrada)], capture_output=True, text=True,
                          encoding="utf-8", timeout=60)
    assert proc.returncode == 0, proc.stderr
    js = json.loads(proc.stdout)
    assert len(js) == len(casos)
    for i, (c, esperado) in enumerate(zip(casos, js)):
        _iguais(_python(c), esperado, f"caso{i}")
