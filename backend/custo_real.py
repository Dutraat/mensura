"""Cálculo determinístico do custo real de cotações e compras do Mensura.

Porta fiel, em Python puro, das "Regras de cálculo" e da "Classificação" do
frontend (frontend/index.html). Os nomes dos campos são os mesmos do app:

Linha (item da cotação)
    q      quantidade
    p      preço unitário
    d      desconto (R$ por unidade se scope == "unit"; R$ na linha toda caso contrário)
    scope  "unit" ou "line"
    x      custo extra da linha (R$)
    t      imposto em % sobre (valor líquido + custo extra); 0 se o preço já inclui impostos

Cotação / compra
    lines     lista de linhas
    freight   frete (R$)
    freeIncl  True quando o frete já está embutido nos preços (é ignorado)
    other     outras despesas (R$)
    disc      desconto global (R$)
    pay       condição de pagamento ("à vista", "28 dias", "30/60/90"...)
    days      prazo de entrega em dias

Não há aleatoriedade nem relógio: a mesma entrada produz sempre a mesma saída.
O teste de paridade em tests/test_main.py roda a versão JavaScript do app e
compara com esta, para que as duas nunca divirjam.
"""
from __future__ import annotations

import math
import re
import sys
from typing import Any, Iterable, Mapping, Optional

Linha = Mapping[str, Any]
Cotacao = Mapping[str, Any]

_EPS = sys.float_info.epsilon  # Number.EPSILON
_A_VISTA = re.compile(r"vista|antecip|pix|imediat")
_NUMEROS = re.compile(r"[0-9]+")  # \d do JavaScript: só dígitos ASCII


def _num(v: Any) -> float:
    """Equivale ao `v || 0` do JavaScript para campos numéricos opcionais."""
    return float(v) if v else 0.0


def _soma(valores: Iterable[float]) -> float:
    """Soma na mesma ordem e com o mesmo arredondamento de `Array.reduce`.

    O `sum()` do Python 3.12+ usa soma compensada e pode diferir no último bit.
    """
    total = 0.0
    for v in valores:
        total += v
    return total


def r2(v: float) -> float:
    """Arredonda para centavos como `Math.round((v + Number.EPSILON) * 100) / 100`.

    Empates sobem em direção a +infinito, como `Math.round` (2,5 -> 3; -2,5 -> -2).
    """
    x = (v + _EPS) * 100
    piso = math.floor(x)
    return (piso + 1 if x - piso >= 0.5 else piso) / 100


def linha_liquida(l: Linha) -> float:
    """Valor da linha depois do desconto (lineNet)."""
    q, p, d = _num(l.get("q")), _num(l.get("p")), _num(l.get("d"))
    return q * p - q * d if l.get("scope") == "unit" else q * p - d


def imposto_linha(l: Linha) -> float:
    """Imposto da linha: incide sobre o valor líquido + custo extra (lineTax)."""
    return r2((linha_liquida(l) + _num(l.get("x"))) * _num(l.get("t")) / 100)


def total_linha(l: Linha) -> float:
    """Líquido + custo extra + imposto, em centavos (lineTotal)."""
    return r2(linha_liquida(l) + _num(l.get("x")) + imposto_linha(l))


def _adicionais(o: Cotacao) -> float:
    """Frete (se não incluso) + outras despesas - desconto global."""
    frete = 0.0 if o.get("freeIncl") else _num(o.get("freight"))
    return frete + _num(o.get("other")) - _num(o.get("disc"))


def custo_total(o: Cotacao) -> float:
    """Custo total da cotação/compra (costOf)."""
    return r2(_soma(total_linha(l) for l in o["lines"]) + _adicionais(o))


def impostos(o: Cotacao) -> float:
    """Soma dos impostos das linhas (taxOf)."""
    return r2(_soma(imposto_linha(l) for l in o["lines"]))


def mercadorias(o: Cotacao) -> float:
    """Valor dos produtos sem impostos: líquido + custo extra (goodsOf)."""
    return r2(_soma(linha_liquida(l) + _num(l.get("x")) for l in o["lines"]))


def preco_unitario_efetivo(l: Linha) -> float:
    """Preço unitário após desconto e imposto, sem frete (effUnit).

    É o número comparável entre fornecedores e ao longo do tempo.
    """
    q = _num(l.get("q"))
    return linha_liquida(l) * (1 + _num(l.get("t")) / 100) / q if q > 0 else 0.0


def custo_real_unitario(o: Cotacao, l: Linha) -> float:
    """Custo real (landed) por unidade (landedUnit).

    Total da linha + rateio proporcional ao valor de frete, outras despesas e
    desconto global, dividido pela quantidade.
    """
    q = _num(l.get("q"))
    if q <= 0:
        return 0.0
    s = _soma(total_linha(x) for x in o["lines"])
    tl = total_linha(l)
    return (tl + (tl / s * _adicionais(o) if s > 0 else 0.0)) / q


def prazo_pagamento_dias(condicao: Any) -> Optional[float]:
    """Prazo médio de pagamento em dias (payDays).

    "à vista"/"pix"/"antecipado"/"imediato" = 0; "30/60/90" = 60;
    sem número reconhecível = None (desconhecido).
    """
    s = str(condicao or "").lower()
    if _A_VISTA.search(s):
        return 0
    n = [int(x) for x in _NUMEROS.findall(s)]
    return _soma(n) / len(n) if n else None


def valor_presente(o: Cotacao, taxa_mensal: float = 1.5) -> float:
    """Custo total trazido a valor presente pelo prazo de pagamento (pvOf).

    Prazo desconhecido é tratado como pagamento à vista.
    """
    d = prazo_pagamento_dias(o.get("pay"))
    c = custo_total(o)
    return c if d is None else r2(c / math.pow(1 + taxa_mensal / 100, d / 30))


def variacao_pct(atual: float, referencia: float) -> Optional[float]:
    """Variação percentual de `atual` sobre `referencia` (variation)."""
    return r2((atual - referencia) / referencia * 100) if referencia > 0 else None


def prazo_entrega(o: Cotacao) -> Optional[float]:
    """Prazo de entrega em dias; 0 conta como 1; vazio/inválido = None (daysOf)."""
    v = o.get("days")
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(n) else max(1.0, n)


def classificar(cotacoes: list[Cotacao], peso_custo: float,
                taxa_mensal: Optional[float] = 1.5) -> dict[str, Any]:
    """Ranking de fornecedores por custo e prazo de entrega (rankQuotes).

    Nota de custo = menor custo ÷ custo do fornecedor × 100
    Nota de prazo = menor prazo ÷ prazo do fornecedor × 100 (prazo 0 conta como 1 dia)
    Nota final    = (peso_custo × nota de custo + (100 - peso_custo) × nota de prazo) / 100

    `taxa_mensal=None` desliga o valor presente e compara pelo custo nominal.
    Quem não informou prazo recebe a pior nota de prazo entre os demais.
    Empate na nota final: vence o menor custo comparado.
    """
    if not cotacoes:
        raise ValueError("informe ao menos uma cotação")

    def comparado(o: Cotacao) -> float:
        return custo_total(o) if taxa_mensal is None else valor_presente(o, taxa_mensal)

    tot = [comparado(o) for o in cotacoes]
    min_t = min(tot)
    prazos = [prazo_entrega(o) for o in cotacoes]
    conhecidos = [d for d in prazos if d is not None]
    min_d = min(conhecidos) if conhecidos else None
    usa_prazo = min_d is not None and peso_custo < 100

    linhas = []
    for o, t, d in zip(cotacoes, tot, prazos):
        linhas.append({
            "id": o.get("id"),
            "nominal": custo_total(o),
            "comparado": t,
            "prazo": d,
            "nota_custo": min_t / t * 100 if t > 0 else 100.0,
            "nota_prazo": min_d / d * 100 if d is not None else None,
        })
    pior = 100.0
    for r in linhas:
        if r["nota_prazo"] is not None:
            pior = min(pior, r["nota_prazo"])
    for r in linhas:
        r["nota_prazo_usada"] = (r["nota_prazo"] if r["nota_prazo"] is not None
                                 else (pior if min_d is not None else None))
        r["nota_final"] = ((peso_custo * r["nota_custo"] + (100 - peso_custo) * r["nota_prazo_usada"]) / 100
                           if usa_prazo else r["nota_custo"])
    linhas.sort(key=lambda r: (-r["nota_final"], r["comparado"]))  # sorted é estável, como Array.sort
    return {
        "linhas": linhas,
        "menor_custo": min_t,
        "menor_prazo": min_d,
        "sem_prazo": [o.get("id") for o, d in zip(cotacoes, prazos) if d is None],
        "usa_prazo": usa_prazo,
        "peso_custo": peso_custo,
    }
