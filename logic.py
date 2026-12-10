"""
Módulo de Lógica de Negócio e Regras Financeiras — Projeto Aria.
Inclui:
- Compras Parceladas (loop de parcelas Pendentes + abate imediato no limite_total do cartão)
- Salto de Fatura (compras no dia ou após dia_fechamento saltam para o mês seguinte)
- Algoritmo Preditivo (Burn Rate de pequenos gastos < R$ 30)
- Oxigénio Financeiro (HP do Mês)
- Os 3 Potes (Regra 50/30/20)
- Mapa de Carga (Comprometimento de Renda Futura de 6 a 12 meses)
- Parser Mágico ("25 uber" -> Valor, Descrição, Categoria e Emoji)
"""

import calendar
import csv
import io
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from db_setup import (
    create_transacao,
    get_assinaturas,
    get_configuracoes,
    get_conta_by_id,
    get_contas,
    get_despesas_fixas,
    get_dividas,
    get_investimentos,
    get_transacoes,
    is_virada_mes_aplicada,
    marcar_virada_mes_aplicada,
    update_conta_limite,
)


# =====================================================================
# AUXILIARES DE DATA E CATEGORIZAÇÃO INTELIGENTE
# =====================================================================

MESES_PT = {
    1: "Jan",
    2: "Fev",
    3: "Mar",
    4: "Abr",
    5: "Mai",
    6: "Jun",
    7: "Jul",
    8: "Ago",
    9: "Set",
    10: "Out",
    11: "Nov",
    12: "Dez",
}


def adicionar_meses(data_base: date, meses: int) -> date:
    """Adiciona `meses` a uma data mantendo um dia válido do mês."""
    mes_total = (data_base.year * 12 + (data_base.month - 1)) + meses
    novo_ano = mes_total // 12
    novo_mes = (mes_total % 12) + 1
    ultimo_dia = calendar.monthrange(novo_ano, novo_mes)[1]
    novo_dia = min(data_base.day, ultimo_dia)
    return date(novo_ano, novo_mes, novo_dia)


def formatar_ano_mes_pt(ano_mes: str) -> str:
    """Converte '2026-11' para 'Nov/2026'."""
    try:
        ano, mes = map(int, ano_mes.split("-"))
        return f"{MESES_PT.get(mes, str(mes))}/{ano}"
    except Exception:
        return ano_mes


def status_fechamento_cartao(conta: Dict[str, Any], data_ref: Optional[date] = None) -> Dict[str, Any]:
    """
    Informa de forma intuitiva se o cartão já fechou neste mês (Salto de Fatura ativo)
    ou quantos dias faltam para fechar.
    """
    if data_ref is None:
        data_ref = date.today()

    if conta.get("tipo_conta") != "Crédito":
        return {
            "salto_ativo": False,
            "badge": "Débito / Pix (Sai na hora)",
            "cor_bg": "rgba(148, 163, 184, 0.14)",
            "cor_txt": "#CBD5E1",
            "dica": "Desconta diretamente do saldo do mês atual.",
        }

    dia_fecho = int(conta.get("dia_fechamento", 1))
    if data_ref.day >= dia_fecho:
        prox_mes = adicionar_meses(data_ref.replace(day=1), 1)
        nome_prox = MESES_PT.get(prox_mes.month, "")
        return {
            "salto_ativo": True,
            "badge": f"✨ Bom dia de compra! Vai p/ {nome_prox}",
            "cor_bg": "rgba(16, 185, 129, 0.16)",
            "cor_txt": "#34D399",
            "dica": f"Fatura fechou dia {dia_fecho}. Compras hoje só entram no próximo mês!",
        }
    else:
        faltam = dia_fecho - data_ref.day
        return {
            "salto_ativo": False,
            "badge": f"Fatura aberta (fecha em {faltam}d)",
            "cor_bg": "rgba(245, 158, 11, 0.16)",
            "cor_txt": "#FBBF24",
            "dica": f"Fecha dia {dia_fecho}. Compras hoje ainda caem na fatura deste mês.",
        }


def classificar_pote_automatico(descricao: str) -> Tuple[str, str]:
    """
    Mapeia automaticamente uma descrição para um dos 3 Potes (50/30/20)
    e adiciona um emoji fofo caso não tenha.
    Retorna: (categoria_pote, descricao_enriquecida)
    """
    texto = descricao.lower().strip()

    regras_essenciais = {
        "mercado": "🛒",
        "supermercado": "🛒",
        "aluguer": "🏠",
        "aluguel": "🏠",
        "condominio": "🏢",
        "condomínio": "🏢",
        "luz": "⚡",
        "energia": "⚡",
        "agua": "💧",
        "água": "💧",
        "internet": "🌐",
        "farmacia": "💊",
        "farmácia": "💊",
        "remedio": "💊",
        "remédio": "💊",
        "gasolina": "⛽",
        "combustivel": "⛽",
        "onibus": "🚌",
        "metro": "🚇",
        "metrô": "🚇",
        "faculdade": "🎓",
        "escola": "📚",
        "saude": "🩺",
        "saúde": "🩺",
        "conta": "📄",
        "boleto": "📄",
    }

    regras_futuro = {
        "investimento": "✨",
        "poupanca": "🐷",
        "poupança": "🐷",
        "cofrinho": "🌸",
        "caixinha": "🌸",
        "tesouro": "💎",
        "reserva": "🛡️",
        "meta": "🎯",
        "sonho": "🌈",
    }

    regras_lazer = {
        "uber": "🚗",
        "99": "🚕",
        "ifood": "🍔",
        "lanche": "🍟",
        "pizza": "🍕",
        "sushi": "🍣",
        "cafe": "☕",
        "café": "☕",
        "padaria": "🥐",
        "acai": "🍨",
        "açaí": "🍨",
        "doce": "🧁",
        "chocolate": "🍫",
        "cinema": "🍿",
        "netflix": "🎬",
        "spotify": "🎵",
        "jogo": "🎮",
        "steam": "🎮",
        "roupa": "👗",
        "tenis": "👟",
        "ténis": "👟",
        "sapato": "👟",
        "bar": "🍹",
        "cerveja": "🍺",
        "jantar": "🍝",
        "almoco": "🍱",
        "almoço": "🍱",
        "shopping": "🛍️",
        "presente": "🎁",
        "mimo": "🎀",
        "shein": "🛍️",
        "shopee": "📦",
        "amazon": "📦",
    }

    # Verifica Futuro (20%)
    for palavra, emoji in regras_futuro.items():
        if palavra in texto:
            desc_final = descricao if emoji in descricao else f"{descricao.strip().capitalize()} {emoji}"
            return "Futuro", desc_final

    # Verifica Essenciais (50%)
    for palavra, emoji in regras_essenciais.items():
        if palavra in texto:
            desc_final = descricao if emoji in descricao else f"{descricao.strip().capitalize()} {emoji}"
            return "Essenciais", desc_final

    # Verifica Lazer (30%)
    for palavra, emoji in regras_lazer.items():
        if palavra in texto:
            desc_final = descricao if emoji in descricao else f"{descricao.strip().capitalize()} {emoji}"
            return "Lazer", desc_final

    # Default: Lazer (onde mora o dinheiro invisível)
    desc_final = descricao.strip().capitalize()
    return "Lazer", desc_final


def interpretar_input_magico(texto_input: str) -> Optional[Dict[str, Any]]:
    """
    Interpreta entradas rápidas como:
    - "25 uber" -> valor=25.0, parcelas=1, descricao="Uber 🚗", pote="Lazer"
    - "45,90 ifood" -> valor=45.9, parcelas=1, descricao="Ifood 🍔", pote="Lazer"
    - "300 3x tenis novo" -> valor=300.0, parcelas=3, descricao="Tenis novo 👟", pote="Lazer"
    - "150 mercado" -> valor=150.0, parcelas=1, descricao="Mercado 🛒", pote="Essenciais"
    """
    if not texto_input or not texto_input.strip():
        return None

    limpo = texto_input.strip()

    # Procura o primeiro número decimal/inteiro (ex: 25, 25.50, 25,50, R$ 25)
    match_valor = re.search(r"(?:r\$\s*)?(\d+(?:[.,]\d{1,2})?)", limpo, re.IGNORECASE)
    if not match_valor:
        return None

    valor_str = match_valor.group(1).replace(",", ".")
    valor = float(valor_str)
    if valor <= 0:
        return None

    # Remove o valor encontrado do texto
    resto = (limpo[: match_valor.start()] + " " + limpo[match_valor.end() :]).strip()

    # Verifica se há indicação de parcelas (ex: "3x", "10x")
    parcelas = 1
    match_parcelas = re.search(r"\b(\d{1,2})x\b", resto, re.IGNORECASE)
    if match_parcelas:
        parcelas = max(1, min(24, int(match_parcelas.group(1))))
        resto = (resto[: match_parcelas.start()] + " " + resto[match_parcelas.end() :]).strip()

    if not resto:
        resto = "Mimo do dia"

    categoria_pote, descricao_fofa = classificar_pote_automatico(resto)

    return {
        "valor": valor,
        "parcelas": parcelas,
        "descricao": descricao_fofa,
        "categoria_pote": categoria_pote,
    }


def interpretar_lote_magico(texto_input: str) -> List[Dict[str, Any]]:
    """
    Suporta múltiplos gastos num único texto (separados por ';', quebra de linha,
    ' + ' ou vírgula entre itens, ex: '25 uber, 18.50 cafe, 120 mercado').
    """
    if not texto_input or not texto_input.strip():
        return []

    # Protege decimais com vírgula (ex: 18,50 -> 18.50) antes de separar itens por vírgula
    texto_norm = re.sub(r"(\d),(\d{1,2})\b", r"\1.\2", texto_input.strip())
    partes = re.split(r"[\n;]+|\s+\+\s+|,\s*(?=[a-zA-ZÀ-ÿ]*\s*\d|\d)", texto_norm)

    itens: List[Dict[str, Any]] = []
    for p in partes:
        parsed = interpretar_input_magico(p)
        if parsed:
            itens.append(parsed)

    if not itens:
        unico = interpretar_input_magico(texto_input)
        if unico:
            itens.append(unico)

    return itens


# =====================================================================
# 1. COMPRAS PARCELADAS & 2. SALTO DE FATURA
# =====================================================================

def registar_despesa(
    valor_total: float,
    descricao: str,
    conta_id: int,
    parcelas: int = 1,
    data_compra: Optional[date] = None,
    categoria_pote: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Regista uma despesa aplicando todas as regras financeiras:
    - Se a conta for 'Crédito':
      1. Salto de Fatura: Se data_compra.day >= dia_fechamento, aloca o início para o mês seguinte.
      2. Compras Parceladas: Cria um loop com N linhas em `transacoes` (status = 'Pendente'),
         uma para cada mês subsequente.
      3. Abate Imediato no Limite: Subtrai `valor_total` imediatamente do `limite_total` do cartão.
    - Se a conta for 'Corrente':
      1. Regista transação única na data da compra com status = 'Pago'.
    """
    if data_compra is None:
        data_compra = date.today()

    conta = get_conta_by_id(conta_id)
    if not conta:
        raise ValueError("Conta/Cartão não encontrado na base de dados.")

    if not categoria_pote:
        categoria_pote, descricao = classificar_pote_automatico(descricao)

    parcelas = max(1, int(parcelas))
    ids_criados: List[int] = []
    salto_fatura_aplicado = False

    if conta["tipo_conta"] == "Crédito":
        dia_fechamento = int(conta["dia_fechamento"])
        # Regra Salto de Fatura: compras feitas no dia ou após o dia_fechamento vão para o mês seguinte
        offset_inicial = 1 if data_compra.day >= dia_fechamento else 0
        salto_fatura_aplicado = offset_inicial == 1

        valor_parcela_base = round(valor_total / parcelas, 2)
        diferenca_arredondamento = round(valor_total - (valor_parcela_base * parcelas), 2)

        for i in range(parcelas):
            valor_desta_parcela = (
                round(valor_parcela_base + diferenca_arredondamento, 2)
                if i == 0
                else valor_parcela_base
            )
            data_parcela = adicionar_meses(data_compra, offset_inicial + i)
            desc_parcela = (
                f"{descricao} ({i + 1}/{parcelas})" if parcelas > 1 else descricao
            )
            t_id = create_transacao(
                data=data_parcela.strftime("%Y-%m-%d"),
                valor=valor_desta_parcela,
                descricao=desc_parcela,
                metodo_pagamento="Crédito",
                conta_id=conta_id,
                status="Pendente",
                categoria_pote=categoria_pote,
            )
            ids_criados.append(t_id)

        # Subtrai o valor TOTAL da compra do limite_total do cartão imediatamente
        novo_limite = round(float(conta["limite_total"]) - float(valor_total), 2)
        update_conta_limite(conta_id, novo_limite)

    else:
        # Conta Corrente (Débito / Pix) -> Pago imediatamente
        t_id = create_transacao(
            data=data_compra.strftime("%Y-%m-%d"),
            valor=round(float(valor_total), 2),
            descricao=descricao,
            metodo_pagamento="Débito/Pix",
            conta_id=conta_id,
            status="Pago",
            categoria_pote=categoria_pote,
        )
        ids_criados.append(t_id)

    return {
        "ids_criados": ids_criados,
        "parcelas": parcelas,
        "salto_fatura_aplicado": salto_fatura_aplicado,
        "categoria_pote": categoria_pote,
        "conta_nome": conta["nome_banco"],
        "tipo_conta": conta["tipo_conta"],
    }


# =====================================================================
# 3. ALGORITMO PREDITIVO (BURN RATE DE PEQUENOS GASTOS < R$ 30)
# =====================================================================

def calcular_burn_rate_pequenos_gastos(ano_mes: Optional[str] = None) -> Dict[str, Any]:
    """
    Calcula a média diária de 'pequenos gastos' (transações < R$ 30) do mês atual
    e multiplica pelos dias do mês.
    Se o valor projetado superar o limite seguro estipulado pelo utilizador,
    gera uma flag de alerta ('Amarelo' ou 'Vermelho').
    """
    hoje = date.today()
    if not ano_mes:
        ano_mes = hoje.strftime("%Y-%m")

    ano, mes = map(int, ano_mes.split("-"))
    dias_no_mes = calendar.monthrange(ano, mes)[1]

    # Se estivermos no mês atual, usamos o dia de hoje (mínimo 1 para evitar divisão por zero)
    if ano == hoje.year and mes == hoje.month:
        dias_decorridos = max(1, hoje.day)
    else:
        dias_decorridos = dias_no_mes

    cfg = get_configuracoes()
    limite_seguro = float(cfg.get("limite_pequenos_gastos", 350.0))
    if limite_seguro <= 0:
        limite_seguro = round(float(cfg.get("renda_mensal", 3500.0)) * 0.10, 2)

    transacoes_mes = get_transacoes(ano_mes=ano_mes)
    pequenos_gastos = [
        t for t in transacoes_mes
        if float(t["valor"]) < 30.0 and t.get("categoria_pote") != "Futuro"
    ]

    total_acumulado = round(sum(float(t["valor"]) for t in pequenos_gastos), 2)
    qtd_pequenos = len(pequenos_gastos)

    media_diaria = round(total_acumulado / dias_decorridos, 2)
    projecao_mensal = round(media_diaria * dias_no_mes, 2)

    percentual_projecao = round((projecao_mensal / limite_seguro) * 100, 1) if limite_seguro > 0 else 0.0
    alerta_burn_rate = projecao_mensal > limite_seguro

    if projecao_mensal > limite_seguro * 1.15 or total_acumulado > limite_seguro:
        nivel_radar = "Vermelho"
    elif projecao_mensal > limite_seguro * 0.85:
        nivel_radar = "Amarelo"
    else:
        nivel_radar = "Verde"

    # Agrupador de "Vilões Invisíveis" por hábito (Uber, Café/Doces, Delivery, etc.)
    grupos_habitos: Dict[str, Dict[str, Any]] = {
        "🚗 Transporte (Uber/99)": {"icone": "🚗", "total": 0.0, "qtd": 0},
        "☕ Cafés, Açaí & Doces": {"icone": "☕", "total": 0.0, "qtd": 0},
        "🍔 Delivery & Lanches": {"icone": "🍔", "total": 0.0, "qtd": 0},
        "🛍️ Outros Mimos Rápidos": {"icone": "🛍️", "total": 0.0, "qtd": 0},
    }

    for pg in pequenos_gastos:
        desc_l = str(pg["descricao"]).lower()
        v = float(pg["valor"])
        if any(k in desc_l for k in ("uber", "99", "taxi", "táxi", "corrida")):
            chave_g = "🚗 Transporte (Uber/99)"
        elif any(k in desc_l for k in ("cafe", "café", "acai", "açaí", "doce", "docinho", "padaria", "chocolate", "bolo", "sorvete")):
            chave_g = "☕ Cafés, Açaí & Doces"
        elif any(k in desc_l for k in ("ifood", "lanche", "pizza", "burger", "hamburguer", "sushi", "jantar", "almoço", "almoco", "bar")):
            chave_g = "🍔 Delivery & Lanches"
        else:
            chave_g = "🛍️ Outros Mimos Rápidos"

        grupos_habitos[chave_g]["total"] = round(grupos_habitos[chave_g]["total"] + v, 2)
        grupos_habitos[chave_g]["qtd"] += 1

    viloes_ordenados = sorted(
        [
            {"nome": nome, **dados}
            for nome, dados in grupos_habitos.items()
            if dados["qtd"] > 0
        ],
        key=lambda x: x["total"],
        reverse=True,
    )

    # Cálculo de Ofensiva ("Dias Zero Gasto Invisível" no mês)
    dias_com_gasto_pequeno = {str(pg["data"])[:10] for pg in pequenos_gastos}
    dias_sem_gasto_invisivel = max(0, dias_decorridos - len(dias_com_gasto_pequeno))

    return {
        "ano_mes": ano_mes,
        "total_acumulado": total_acumulado,
        "qtd_pequenos": qtd_pequenos,
        "dias_decorridos": dias_decorridos,
        "dias_no_mes": dias_no_mes,
        "media_diaria": media_diaria,
        "projecao_mensal": projecao_mensal,
        "limite_seguro": limite_seguro,
        "percentual_projecao": percentual_projecao,
        "alerta_burn_rate": alerta_burn_rate,
        "nivel_radar": nivel_radar,
        "transacoes_pequenas": pequenos_gastos,
        "viloes_habitos": viloes_ordenados,
        "dias_sem_gasto_invisivel": dias_sem_gasto_invisivel,
    }


# =====================================================================
# 4. BARRA DE ENERGIA (HP DO MÊS / OXIGÉNIO FINANCEIRO)
# =====================================================================

def calcular_oxigenio_financeiro(ano_mes: Optional[str] = None) -> Dict[str, Any]:
    """
    Calcula o 'Oxigénio Financeiro' (HP do Mês):
    Oxigénio = Renda Disponível - Total Gasto (Pago) - Faturas Pendentes do Mês.
    """
    hoje = date.today()
    if not ano_mes:
        ano_mes = hoje.strftime("%Y-%m")

    cfg = get_configuracoes()
    renda_mensal = float(cfg.get("renda_mensal", 3500.0))

    transacoes_mes = get_transacoes(ano_mes=ano_mes)

    total_pago = round(
        sum(float(t["valor"]) for t in transacoes_mes if t["status"] == "Pago"), 2
    )
    faturas_pendentes = round(
        sum(float(t["valor"]) for t in transacoes_mes if t["status"] == "Pendente"), 2
    )
    total_comprometido = round(total_pago + faturas_pendentes, 2)

    oxigenio_restante = round(renda_mensal - total_comprometido, 2)

    ano, mes = map(int, ano_mes.split("-"))
    dias_no_mes = calendar.monthrange(ano, mes)[1]
    if ano == hoje.year and mes == hoje.month:
        dias_restantes = max(1, (dias_no_mes - hoje.day) + 1)
    else:
        dias_restantes = dias_no_mes

    orcamento_diario_livre = round(max(0.0, oxigenio_restante) / dias_restantes, 2)

    if renda_mensal > 0:
        hp_percent = max(0.0, min(100.0, round((oxigenio_restante / renda_mensal) * 100, 1)))
        consumo_percent = max(0.0, min(100.0, round((total_comprometido / renda_mensal) * 100, 1)))
    else:
        hp_percent = 0.0
        consumo_percent = 100.0

    # Cores da Barra de Energia (Verde, Amarelo, Vermelho modernos e suaves)
    if hp_percent >= 40.0:
        cor_status = "Verde"
        cor_hex = "#10B981"
        cor_fundo = "#ECFDF5"
    elif hp_percent >= 18.0:
        cor_status = "Amarelo"
        cor_hex = "#F59E0B"
        cor_fundo = "#FFFBEB"
    else:
        cor_status = "Vermelho"
        cor_hex = "#EF4444"
        cor_fundo = "#FEF2F2"

    return {
        "ano_mes": ano_mes,
        "renda_mensal": renda_mensal,
        "total_pago": total_pago,
        "faturas_pendentes": faturas_pendentes,
        "total_comprometido": total_comprometido,
        "oxigenio_restante": oxigenio_restante,
        "dias_restantes": dias_restantes,
        "orcamento_diario_livre": orcamento_diario_livre,
        "hp_percent": hp_percent,
        "consumo_percent": consumo_percent,
        "cor_status": cor_status,
        "cor_hex": cor_hex,
        "cor_fundo": cor_fundo,
    }


# =====================================================================
# 5. OS 3 POTES (REGRA 50/30/20)
# =====================================================================

def calcular_potes_50_30_20(ano_mes: Optional[str] = None) -> Dict[str, Any]:
    """
    Mapeia as despesas e investimentos do mês nos 3 grandes potes:
    - Pote Azul (Essenciais - 50% da Renda): "A Casa e as Contas"
    - Pote Rosa (Lazer/Flexível - 30% da Renda): "A Diversão e os Mimos"
    - Pote Dourado (Futuro - 20% da Renda): "Os Teus Sonhos"
    """
    hoje = date.today()
    if not ano_mes:
        ano_mes = hoje.strftime("%Y-%m")

    cfg = get_configuracoes()
    renda = float(cfg.get("renda_mensal", 3500.0))
    meta_futuro_pct = float(cfg.get("meta_economia", 20.0))

    # Metas em R$ (50 / 30 / 20 ajustável se o utilizador mudar a meta)
    orcamento_essenciais = round(renda * 0.50, 2)
    orcamento_lazer = round(renda * 0.30, 2)
    orcamento_futuro = round(renda * (meta_futuro_pct / 100.0), 2)

    transacoes_mes = get_transacoes(ano_mes=ano_mes)
    investimentos_mes = get_investimentos(ano_mes=ano_mes)

    gasto_essenciais = round(
        sum(float(t["valor"]) for t in transacoes_mes if t.get("categoria_pote") == "Essenciais"),
        2,
    )
    gasto_lazer = round(
        sum(float(t["valor"]) for t in transacoes_mes if t.get("categoria_pote") == "Lazer"),
        2,
    )
    gasto_futuro_trans = round(
        sum(float(t["valor"]) for t in transacoes_mes if t.get("categoria_pote") == "Futuro"),
        2,
    )
    total_investimentos = round(
        sum(float(i["valor"]) for i in investimentos_mes),
        2,
    )
    total_futuro = round(gasto_futuro_trans + total_investimentos, 2)

    def calc_metricas_pote(atual: float, teto: float, renda_total: float) -> Dict[str, Any]:
        enchimento_pct = round((atual / teto) * 100, 1) if teto > 0 else 0.0
        fatia_renda_pct = round((atual / renda_total) * 100, 1) if renda_total > 0 else 0.0
        disponivel = round(teto - atual, 2)
        return {
            "atual": atual,
            "teto": teto,
            "disponivel": disponivel,
            "enchimento_pct": enchimento_pct,
            "enchimento_visual": max(4.0, min(100.0, enchimento_pct)),
            "fatia_renda_pct": fatia_renda_pct,
            "transbordando": atual > teto,
            "quase_cheio": enchimento_pct >= 80.0,
        }

    return {
        "Essenciais": calc_metricas_pote(gasto_essenciais, orcamento_essenciais, renda),
        "Lazer": calc_metricas_pote(gasto_lazer, orcamento_lazer, renda),
        "Futuro": calc_metricas_pote(total_futuro, orcamento_futuro, renda),
    }


# =====================================================================
# 6. MAPA DE CARGA (COMPROMETIMENTO DE RENDA FUTURA 6 A 12 MESES)
# =====================================================================

def calcular_mapa_carga_futura(meses_horizonte: int = 8) -> List[Dict[str, Any]]:
    """
    Soma todas as transações com status = 'Pendente' agrupadas por mês
    para os próximos `meses_horizonte` meses (6 a 12 meses), calculando
    a percentagem da renda mensal já comprometida por faturas e parcelas.
    """
    hoje = date.today().replace(day=1)
    cfg = get_configuracoes()
    renda = float(cfg.get("renda_mensal", 3500.0))

    todas_pendentes = get_transacoes(status="Pendente")

    mapa_por_mes: Dict[str, float] = {}
    for t in todas_pendentes:
        ym = str(t["data"])[:7]
        mapa_por_mes[ym] = round(mapa_por_mes.get(ym, 0.0) + float(t["valor"]), 2)

    resultado: List[Dict[str, Any]] = []
    for i in range(meses_horizonte):
        dt_mes = adicionar_meses(hoje, i)
        ym = dt_mes.strftime("%Y-%m")
        total_pendente = mapa_por_mes.get(ym, 0.0)
        pct_renda = round((total_pendente / renda) * 100, 1) if renda > 0 else 0.0

        resultado.append(
            {
                "ano_mes": ym,
                "label_mes": formatar_ano_mes_pt(ym),
                "total_pendente": total_pendente,
                "pct_renda": pct_renda,
                "status_carga": (
                    "Alta 🚨" if pct_renda >= 35.0 else ("Moderada ⚠️" if pct_renda >= 20.0 else "Leve 🌸")
                ),
            }
        )

    return resultado


def calcular_parcelamentos_ativos() -> List[Dict[str, Any]]:
    """
    Agrupa todas as compras parceladas com status = 'Pendente' (ex: 'Ténis de Corrida (1/4)')
    para mostrar quanto falta quitar de cada compra, quanto de Oxigénio Mensal ela liberta
    e o desconto estimado ao antecipar parcelas (estilo Nubank ~0.65% ao mês).
    """
    pendentes = get_transacoes(status="Pendente")
    grupos: Dict[str, Dict[str, Any]] = {}

    for t in pendentes:
        desc = str(t["descricao"])
        # Deteta padrão "(1/4)" no texto
        match_p = re.search(r"\((\d+)/(\d+)\)", desc)
        if not match_p:
            continue

        total_p = int(match_p.group(2))
        nome_base = (desc[: match_p.start()] + desc[match_p.end() :]).strip()
        chave = f"{nome_base}_{t.get('conta_id')}"

        if chave not in grupos:
            grupos[chave] = {
                "nome_base": nome_base,
                "nome_banco": t.get("nome_banco") or t["metodo_pagamento"],
                "total_parcelas_original": total_p,
                "parcelas_restantes": 0,
                "valor_parcela": float(t["valor"]),
                "saldo_restante": 0.0,
                "ids_pendentes": [],
            }

        grupos[chave]["parcelas_restantes"] += 1
        grupos[chave]["saldo_restante"] = round(grupos[chave]["saldo_restante"] + float(t["valor"]), 2)
        grupos[chave]["ids_pendentes"].append(t["id"])

    lista_planos: List[Dict[str, Any]] = []
    for g in grupos.values():
        n_rest = g["parcelas_restantes"]
        # Desconto progressivo estimado por antecipação (~0.65% por mês antecipado)
        desconto_est = round(g["saldo_restante"] * min(0.12, n_rest * 0.007), 2)
        lista_planos.append(
            {
                **g,
                "desconto_antecipacao": desconto_est,
                "valor_com_desconto": round(g["saldo_restante"] - desconto_est, 2),
            }
        )

    return sorted(lista_planos, key=lambda x: x["saldo_restante"], reverse=True)


# =====================================================================
# 7. ESTADO EMOCIONAL DO GUARDIÃO FINANCEIRO (MASCOTE KAWAII)
# =====================================================================

def obter_estado_guardiao(
    oxigenio: Dict[str, Any],
    burn_rate: Dict[str, Any],
    potes: Dict[str, Any],
    mascote_base: str = "🐱",
) -> Dict[str, Any]:
    """
    Determina a reação visual e a mensagem do Guardião Financeiro
    com base no Burn Rate preditivo, no Pote de Lazer e no HP do mês.
    """
    pote_lazer = potes["Lazer"]
    hp_pct = oxigenio["hp_percent"]
    nivel_radar = burn_rate["nivel_radar"]

    if hp_pct < 18.0 or pote_lazer["transbordando"] or nivel_radar == "Vermelho":
        estado = "Vermelho"
        expressao = f"{mascote_base}"
        badge_status = "Alerta de Ritmo"
        cor_borda = "rgba(239, 68, 68, 0.4)"
        cor_fundo = "rgba(239, 68, 68, 0.14)"
        cor_texto = "#F87171"

        if burn_rate["alerta_burn_rate"]:
            fala = (
                f"Os pequenos gastos (< R$ 30) estão numa média de R$ {burn_rate['media_diaria']:.2f}/dia. "
                f"Nesse ritmo, a projeção fecha o mês em R$ {burn_rate['projecao_mensal']:.0f} "
                f"(acima do limite seguro de R$ {burn_rate['limite_seguro']:.0f}). Vale segurar entregas e transporte por uns dias."
            )
        elif pote_lazer["transbordando"]:
            fala = (
                f"O pote de Lazer atingiu {pote_lazer['enchimento_pct']:.0f}% do orçamento do mês "
                f"({pote_lazer['fatia_renda_pct']:.0f}% da renda). Evite novas compras no cartão para manter o saldo positivo."
            )
        else:
            fala = (
                f"O Oxigénio Financeiro está baixo ({hp_pct:.0f}%). "
                f"Restam R$ {oxigenio['oxigenio_restante']:.2f} livres neste mês — priorize apenas gastos essenciais."
            )

    elif hp_pct < 40.0 or pote_lazer["quase_cheio"] or nivel_radar == "Amarelo":
        estado = "Amarelo"
        expressao = f"{mascote_base}"
        badge_status = "Atenção Moderada"
        cor_borda = "rgba(245, 158, 11, 0.4)"
        cor_fundo = "rgba(245, 158, 11, 0.14)"
        cor_texto = "#FBBF24"

        fala = (
            f"O pote de Lazer está em {pote_lazer['enchimento_pct']:.0f}% e a projeção de pequenos gastos "
            f"aponta para R$ {burn_rate['projecao_mensal']:.0f} no mês. "
            f"Ainda tens R$ {pote_lazer['disponivel']:.2f} disponíveis no Lazer."
        )

    else:
        estado = "Verde"
        expressao = f"{mascote_base}"
        badge_status = "Ritmo Saudável"
        cor_borda = "rgba(16, 185, 129, 0.4)"
        cor_fundo = "rgba(16, 185, 129, 0.14)"
        cor_texto = "#34D399"

        fala = (
            f"Tudo sob controlo: tens {hp_pct:.0f}% de Oxigénio Financeiro livre "
            f"e os pequenos gastos estão contidos (média de R$ {burn_rate['media_diaria']:.2f}/dia)."
        )

    return {
        "estado": estado,
        "expressao": expressao,
        "titulo_humor": badge_status,
        "fala": fala,
        "cor_borda": cor_borda,
        "cor_fundo": cor_fundo,
        "cor_texto": cor_texto,
    }


# =====================================================================
# 8. MOTOR INTELIGENTE DA ARIA (NLP + DECISÃO DE COMPRA + INSIGHTS)
# =====================================================================

def detetar_conta_no_texto(texto: str, contas: List[Dict[str, Any]], conta_padrao_id: Optional[int] = None) -> Tuple[Optional[int], str]:
    """
    Deteta automaticamente se o utilizador mencionou um cartão ou Pix/Débito na frase
    (ex: '45 ifood no nubank', '120 mercado no pix', '300 3x tenis no inter')
    e limpa a menção da descrição.
    """
    texto_limpo = texto.strip()
    texto_lower = texto_limpo.lower()
    conta_escolhida_id = conta_padrao_id

    # 1. Procura por palavras-chave de Pix / Débito / Conta Corrente
    if re.search(r"\b(pix|d[ée]bito|dinheiro|corrente)\b", texto_lower):
        for c in contas:
            if c["tipo_conta"] == "Corrente":
                conta_escolhida_id = c["id"]
                break
        texto_limpo = re.sub(r"\b(no|na|via|por|pelo|pela|com)?\s*(pix|d[ée]bito|dinheiro|conta corrente|corrente)\b", "", texto_limpo, flags=re.IGNORECASE).strip()
        return conta_escolhida_id, texto_limpo

    # 2. Procura pelo nome de cada banco cadastrado
    for c in contas:
        nome_banco_limpo = re.sub(r"[^\w\s]", "", str(c["nome_banco"])).lower().strip()
        palavras_banco = [p for p in nome_banco_limpo.split() if len(p) >= 3 and p not in ("banco", "conta", "cartao", "cartão", "credito", "crédito", "principal")]
        # Apelidos comuns
        if "nubank" in nome_banco_limpo:
            palavras_banco.extend(["nubank", "roxinho", "nu"])
        if "inter" in nome_banco_limpo:
            palavras_banco.append("inter")

        for kw in palavras_banco:
            if re.search(rf"\b{re.escape(kw)}\b", texto_lower):
                conta_escolhida_id = c["id"]
                texto_limpo = re.sub(rf"\b(no|na|via|pelo|pela|com|cart[ãa]o)?\s*{re.escape(kw)}\b", "", texto_limpo, flags=re.IGNORECASE).strip()
                return conta_escolhida_id, texto_limpo

    return conta_escolhida_id, texto_limpo


def sugerir_melhor_cartao_hoje(contas: List[Dict[str, Any]], valor: float = 0.0) -> Optional[Dict[str, Any]]:
    """
    Analisa os cartões de crédito e indica qual é o mais inteligente para usar hoje
    (priorizando quem está com Salto de Fatura ativo e tem limite disponível).
    """
    hoje = date.today()
    candidatos = []
    for c in contas:
        if c["tipo_conta"] != "Crédito":
            continue
        if valor > 0 and float(c["limite_total"]) < valor:
            continue
        info = status_fechamento_cartao(c, hoje)
        candidatos.append({**c, "fechamento_info": info})

    if not candidatos:
        return None

    # Prioriza Salto de Fatura ativo (mais tempo para pagar), depois maior limite
    candidatos.sort(key=lambda x: (1 if x["fechamento_info"]["salto_ativo"] else 0, float(x["limite_total"])), reverse=True)
    return candidatos[0]


def avaliar_decisao_compra(
    valor: float,
    descricao: str = "essa compra",
    parcelas: int = 1,
    conta_id: Optional[int] = None,
    ano_mes: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Motor de Decisão Inteligente: responde 'Posso comprar?' analisando:
    1. Oxigénio Financeiro (HP) e Orçamento Diário
    2. Pote 50/30/20 correspondente
    3. Melhor cartão disponível (Salto de Fatura)
    4. Comprometimento de renda futura (Mapa de Carga)
    """
    hoje = date.today()
    if not ano_mes:
        ano_mes = hoje.strftime("%Y-%m")

    contas = get_contas()
    ox = calcular_oxigenio_financeiro(ano_mes)
    potes = calcular_potes_50_30_20(ano_mes)
    mapa = calcular_mapa_carga_futura(meses_horizonte=6)

    pote_alvo, desc_limpa = classificar_pote_automatico(descricao)
    parcelas = max(1, int(parcelas))
    valor_parcela = round(valor / parcelas, 2)

    conta_alvo = get_conta_by_id(conta_id) if conta_id else None
    melhor_cartao = sugerir_melhor_cartao_hoje(contas, valor)
    if not conta_alvo and melhor_cartao:
        conta_alvo = melhor_cartao

    salto_ativo = False
    nome_conta = "Pix / Débito"
    sem_limite = False

    if conta_alvo:
        nome_conta = conta_alvo["nome_banco"]
        if conta_alvo["tipo_conta"] == "Crédito":
            info_c = status_fechamento_cartao(conta_alvo, hoje)
            salto_ativo = info_c["salto_ativo"]
            if float(conta_alvo["limite_total"]) < valor:
                sem_limite = True

    novo_oxigenio = ox["oxigenio_restante"] if salto_ativo else round(ox["oxigenio_restante"] - valor_parcela, 2)
    novo_hp = round((novo_oxigenio / ox["renda_mensal"]) * 100, 1) if ox["renda_mensal"] > 0 else 0.0
    novo_diario = round(max(0.0, novo_oxigenio) / max(1, ox["dias_restantes"]), 2)

    pote_info = potes[pote_alvo]
    novo_disp_pote = round(pote_info["disponivel"] - (0.0 if salto_ativo else valor_parcela), 2)

    # Pico de comprometimento futuro
    offset = 1 if salto_ativo else 0
    pico_pct_futuro = 0.0
    for idx, m in enumerate(mapa):
        add = valor_parcela if (offset <= idx < offset + parcelas) else 0.0
        pct = round(((m["total_pendente"] + add) / ox["renda_mensal"]) * 100, 1) if ox["renda_mensal"] > 0 else 0.0
        pico_pct_futuro = max(pico_pct_futuro, pct)

    # Decisão Final
    if sem_limite:
        veredito = "SEGURA"
        cor = "#F87171"
        titulo = "🔴 Melhor segurar — Limite insuficiente"
        motivo = f"O cartão {nome_conta} tem apenas R$ {float(conta_alvo['limite_total']):,.2f} livres para uma compra de R$ {valor:,.2f}."
    elif novo_oxigenio < 0 or novo_hp < 15.0 or pico_pct_futuro >= 40.0:
        veredito = "SEGURA"
        cor = "#F87171"
        titulo = "🔴 Segura a onda! Vai apertar o mês"
        motivo = (
            f"Essa compra derrubaria o teu fôlego para R$ {novo_diario:,.2f}/dia (HP em {novo_hp:.0f}%) "
            f"e comprometeria até {pico_pct_futuro:.0f}% da tua renda futura."
        )
    elif novo_disp_pote < 0 or novo_hp < 32.0 or pico_pct_futuro >= 28.0:
        veredito = "ATENCAO"
        cor = "#FBBF24"
        titulo = "🟡 Dá para comprar, mas com cautela"
        motivo = (
            f"Cabe no orçamento (sobram R$ {novo_diario:,.2f}/dia), mas o Pote {pote_alvo} ficaria "
            + (f"estourado em R$ {abs(novo_disp_pote):,.0f}." if novo_disp_pote < 0 else f"bem perto do limite.")
        )
    else:
        veredito = "PODE"
        cor = "#34D399"
        titulo = "🟢 Pode comprar tranquilo!"
        motivo = (
            f"Cabe com folga! O teu HP fica em {novo_hp:.0f}% e ainda te sobram R$ {novo_diario:,.2f}/dia "
            f"até ao fim do mês."
        )

    dica = ""
    if melhor_cartao and melhor_cartao["fechamento_info"]["salto_ativo"]:
        dica = f"💡 Dica inteligente: se usares o **{melhor_cartao['nome_banco']}**, a fatura já fechou e a 1.ª parcela só cai no próximo mês!"
    elif parcelas == 1 and valor > ox["orcamento_diario_livre"] * 3:
        dica = f"💡 Dica inteligente: se dividires em 3x de R$ {valor/3:,.2f} sem juros, proteges o teu fôlego diário deste mês."
    elif veredito == "SEGURA":
        dica = "💡 Dica inteligente: espera 48 horas antes de decidir ou quita um parcelamento antigo antes."

    return {
        "veredito": veredito,
        "cor": cor,
        "titulo": titulo,
        "motivo": motivo,
        "dica": dica,
        "valor": valor,
        "parcelas": parcelas,
        "valor_parcela": valor_parcela,
        "descricao": desc_limpa,
        "pote": pote_alvo,
        "conta_sugerida_id": melhor_cartao["id"] if melhor_cartao else (conta_alvo["id"] if conta_alvo else None),
        "conta_sugerida_nome": melhor_cartao["nome_banco"] if melhor_cartao else nome_conta,
        "salto_ativo": salto_ativo,
        "novo_hp": novo_hp,
        "novo_diario": novo_diario,
    }


def gerar_insights_inteligentes(ano_mes: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Gera até 3 insights práticos e personalizados para aparecerem no ecrã principal.
    """
    hoje = date.today()
    if not ano_mes:
        ano_mes = hoje.strftime("%Y-%m")

    contas = get_contas()
    burn = calcular_burn_rate_pequenos_gastos(ano_mes)
    ox = calcular_oxigenio_financeiro(ano_mes)
    parcelamentos = calcular_parcelamentos_ativos()
    insights: List[Dict[str, Any]] = []

    # 1. Melhor cartão hoje (Salto de Fatura)
    melhor = sugerir_melhor_cartao_hoje(contas)
    if melhor and melhor["fechamento_info"]["salto_ativo"]:
        insights.append({
            "icone": "💳",
            "titulo": f"Melhor cartão hoje: {melhor['nome_banco']}",
            "texto": f"A fatura já fechou (dia {melhor['dia_fechamento']}). Compras hoje só vencem no próximo mês!",
            "cor": "#34D399",
        })

    # 2. Maior Vilão Invisível (< R$ 30)
    viloes = burn.get("viloes_habitos") or []
    if viloes:
        top = viloes[0]
        economia_metade = round((top["total"] / max(1, burn["dias_decorridos"])) * burn["dias_no_mes"] * 0.5, 0)
        insights.append({
            "icone": top["icone"],
            "titulo": f"Maior vilão: {top['nome']}",
            "texto": f"Já foram R$ {top['total']:.0f} ({top['qtd']}x). Reduzindo pela metade, poupas ~R$ {economia_metade:.0f}/mês.",
            "cor": "#F472B6",
        })

    # 3. Alívio rápido de parcela ou fôlego diário
    if parcelamentos:
        menor = min(parcelamentos, key=lambda p: p["saldo_restante"])
        insights.append({
            "icone": "⚡",
            "titulo": f"Alívio rápido: {menor['nome_base']}",
            "texto": f"Faltam {menor['parcelas_restantes']}x (R$ {menor['saldo_restante']:.0f}). Quitar liberta +R$ {menor['valor_parcela']:.0f}/mês.",
            "cor": "#818CF8",
        })
    else:
        insights.append({
            "icone": "🛡️",
            "titulo": "Zero parcelamentos pendentes",
            "texto": f"A tua renda futura está livre! Tens R$ {ox['orcamento_diario_livre']:.0f}/dia para usar com paz.",
            "cor": "#34D399",
        })

    return insights[:3]


def processar_mensagem_aria(
    mensagem: str,
    conta_padrao_id: Optional[int] = None,
    ano_mes: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Assistente Conversacional da Aria:
    - Responde perguntas de decisão ('posso comprar um tenis de 400 em 4x?')
    - Regista gastos em linguagem natural ('gastei 25 de uber no nubank', '18 cafe, 35 ifood')
    - Faz diagnóstico completo ('como estou?', 'onde estou gastando mais?', 'qual cartão usar?')
    """
    hoje = date.today()
    if not ano_mes:
        ano_mes = hoje.strftime("%Y-%m")

    txt = (mensagem or "").strip()
    txt_l = txt.lower()
    contas = get_contas()
    if not conta_padrao_id and contas:
        conta_padrao_id = contas[0]["id"]

    # 1. Intenção: PERGUNTA DE COMPRA ("posso comprar...", "dá pra comprar...", "vale a pena...")
    if any(k in txt_l for k in ("posso comprar", "da pra comprar", "dá pra comprar", "consigo comprar", "posso gastar", "vale a pena", "simula", "simular")):
        cid, limpo = detetar_conta_no_texto(txt, contas, conta_padrao_id)
        limpo_sem_verbo = re.sub(
            r"\b(posso|comprar|gastar|d[áa]|pra|para|consigo|vale|a|pena|simula|simular|um|uma|o|a|de|em|se|eu)\b",
            " ",
            limpo,
            flags=re.IGNORECASE,
        ).strip()
        parsed = interpretar_input_magico(limpo_sem_verbo)
        if parsed:
            decisao = avaliar_decisao_compra(
                valor=parsed["valor"],
                descricao=parsed["descricao"],
                parcelas=parsed["parcelas"],
                conta_id=cid,
                ano_mes=ano_mes,
            )
            resposta = f"{decisao['titulo']}\n\n{decisao['motivo']}"
            if decisao["dica"]:
                resposta += f"\n\n{decisao['dica']}"
            return {
                "tipo": "decisao",
                "resposta": resposta,
                "acao_executada": False,
                "decisao": decisao,
            }
        return {
            "tipo": "ajuda",
            "resposta": "Me diz o valor e o item! Exemplo: **'Posso comprar um tênis de 400 em 4x?'** que eu calculo na hora se cabe no teu mês.",
            "acao_executada": False,
        }

    # 2. Intenção: QUAL CARTÃO USAR HOJE?
    if any(k in txt_l for k in ("qual cartao", "qual cartão", "melhor cartao", "melhor cartão", "fatura fechou")):
        melhor = sugerir_melhor_cartao_hoje(contas)
        if melhor:
            info = melhor["fechamento_info"]
            return {
                "tipo": "info",
                "resposta": f"💳 O melhor cartão para usar hoje é o **{melhor['nome_banco']}** (limite livre: R$ {float(melhor['limite_total']):,.2f}).\n\n📌 {info['badge']} — {info['dica']}",
                "acao_executada": False,
            }
        return {
            "tipo": "info",
            "resposta": "Não encontrei nenhum cartão de crédito cadastrado com limite livre no momento.",
            "acao_executada": False,
        }

    # 3. Intenção: DIAGNÓSTICO / COMO ESTOU / ONDE ESTOU GASTANDO
    if any(k in txt_l for k in ("como estou", "resumo", "diagnostico", "diagnóstico", "vilao", "vilão", "viloes", "vilões", "onde estou gastando", "economizar", "quanto posso gastar", "fôlego", "folego")):
        ox = calcular_oxigenio_financeiro(ano_mes)
        burn = calcular_burn_rate_pequenos_gastos(ano_mes)
        potes = calcular_potes_50_30_20(ano_mes)
        viloes = burn.get("viloes_habitos") or []
        top_vilao = f"{viloes[0]['nome']} (R$ {viloes[0]['total']:.2f})" if viloes else "nenhum vilão detetado"

        resposta = (
            f"📊 **Raio-X de {formatar_ano_mes_pt(ano_mes)}**:\n"
            f"• **Fôlego diário**: podes gastar até **R$ {ox['orcamento_diario_livre']:,.2f}/dia** (total livre: R$ {ox['oxigenio_restante']:,.2f} · HP {ox['hp_percent']:.0f}%).\n"
            f"• **Pote Lazer**: {potes['Lazer']['enchimento_pct']:.0f}% usado (R$ {potes['Lazer']['atual']:,.0f} de R$ {potes['Lazer']['teto']:,.0f}).\n"
            f"• **Maior vilão invisível (< R$ 30)**: {top_vilao} — projeção de R$ {burn['projecao_mensal']:,.0f} no mês.\n\n"
            f"💡 **Conselho prático**: mantendo os gastos abaixo de R$ {ox['orcamento_diario_livre']:,.0f}/dia, terminas o mês no verde!"
        )
        return {
            "tipo": "diagnostico",
            "resposta": resposta,
            "acao_executada": False,
        }

    # 4. Intenção: REGISTAR GASTO EM LINGUAGEM NATURAL (tem número na frase!)
    if re.search(r"\d", txt):
        cid, limpo = detetar_conta_no_texto(txt, contas, conta_padrao_id)
        limpo_limpo = re.sub(
            r"\b(gastei|paguei|comprei|lancei|anota|anotar|registar|registrar|de|com|em|um|uma)\b",
            " ",
            limpo,
            flags=re.IGNORECASE,
        ).strip()
        lote = interpretar_lote_magico(limpo_limpo)
        if lote and cid:
            conta_usada = get_conta_by_id(cid)
            nome_conta = conta_usada["nome_banco"] if conta_usada else "Conta"
            saltou = False
            for item in lote:
                res = registar_despesa(
                    valor_total=item["valor"],
                    descricao=item["descricao"],
                    conta_id=cid,
                    parcelas=item["parcelas"],
                    data_compra=hoje,
                    categoria_pote=item["categoria_pote"],
                )
                if res["salto_fatura_aplicado"]:
                    saltou = True

            ox_novo = calcular_oxigenio_financeiro(ano_mes)
            resumo_itens = ", ".join(
                f"**{i['descricao']}** (R$ {i['valor']:.2f}" + (f" em {i['parcelas']}x" if i["parcelas"] > 1 else "") + f" → {i['categoria_pote']})"
                for i in lote
            )
            aviso_salto = "\n🦘 **Salto de Fatura**: entrou direto na fatura do próximo mês!" if saltou else ""
            return {
                "tipo": "lancamento",
                "resposta": (
                    f"✅ Anotei no **{nome_conta}**: {resumo_itens}.{aviso_salto}\n\n"
                    f"🫁 Teu fôlego atualizado: **R$ {ox_novo['orcamento_diario_livre']:,.2f}/dia** (HP {ox_novo['hp_percent']:.0f}%)."
                ),
                "acao_executada": True,
            }

    # 5. Fallback amigável com sugestões clicáveis
    return {
        "tipo": "ajuda",
        "resposta": (
            "Sou a **Aria**, tua assistente financeira! Podes falar comigo de forma natural:\n"
            "• **Anotar gasto**: *'Gastei 25 no uber no nubank'* ou *'18 cafe, 120 mercado no pix'*\n"
            "• **Decidir compra**: *'Posso comprar um tênis de 400 em 4x?'*\n"
            "• **Diagnóstico**: *'Como estou esse mês?'* ou *'Qual o melhor cartão hoje?'*"
        ),
        "acao_executada": False,
    }


# =====================================================================
# 9. CONTAS FIXAS AUTOMÁTICAS (VIRADA DO MÊS)
# =====================================================================

def status_virada_mes(ano_mes: Optional[str] = None) -> Dict[str, Any]:
    """Verifica se o mês já teve as contas fixas aplicadas e soma o total."""
    if not ano_mes:
        ano_mes = date.today().strftime("%Y-%m")

    fixas = get_despesas_fixas()
    assinaturas = get_assinaturas()
    total_fixas = round(sum(float(f["valor"]) for f in fixas), 2)
    total_ass = round(sum(float(a["valor"]) for a in assinaturas), 2)

    # Também considera aplicada se já existem transações essenciais com os mesmos nomes no mês
    ja_aplicada = is_virada_mes_aplicada(ano_mes)
    if not ja_aplicada and fixas:
        trans_mes = get_transacoes(ano_mes=ano_mes)
        nomes_mes = {str(t["descricao"]).strip().lower() for t in trans_mes}
        coincidencias = sum(1 for f in fixas if str(f["nome"]).strip().lower() in nomes_mes)
        if coincidencias >= max(1, len(fixas) - 1):
            ja_aplicada = True

    return {
        "ano_mes": ano_mes,
        "label_mes": formatar_ano_mes_pt(ano_mes),
        "aplicada": ja_aplicada,
        "despesas_fixas": fixas,
        "qtd_fixas": len(fixas),
        "total_fixas": total_fixas,
        "total_assinaturas": total_ass,
    }


def aplicar_virada_mes(ano_mes: str, incluir_assinaturas: bool = True) -> Dict[str, Any]:
    """
    Lança automaticamente todas as contas fixas (e opcionalmente assinaturas)
    no mês `ano_mes`, evitando a falsa sensação de 'dinheiro sobrando' na virada do mês.
    """
    ano, mes = map(int, ano_mes.split("-"))
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    contas = get_contas()

    conta_corrente = next((c for c in contas if c["tipo_conta"] == "Corrente"), contas[0] if contas else None)
    conta_credito = next((c for c in contas if c["tipo_conta"] == "Crédito"), conta_corrente)

    fixas = get_despesas_fixas()
    trans_existentes = get_transacoes(ano_mes=ano_mes)
    nomes_existentes = {str(t["descricao"]).strip().lower() for t in trans_existentes}

    criadas = 0
    total_lancado = 0.0

    for f in fixas:
        if str(f["nome"]).strip().lower() in nomes_existentes:
            continue
        dia = min(int(f["dia_vencimento"]), ultimo_dia)
        dt_str = f"{ano:04d}-{mes:02d}-{dia:02d}"
        create_transacao(
            data=dt_str,
            valor=float(f["valor"]),
            descricao=str(f["nome"]),
            metodo_pagamento="Débito/Pix",
            conta_id=conta_corrente["id"] if conta_corrente else None,
            status="Pago",
            categoria_pote=str(f["categoria_pote"]),
        )
        criadas += 1
        total_lancado = round(total_lancado + float(f["valor"]), 2)

    if incluir_assinaturas:
        for a in get_assinaturas():
            if str(a["nome"]).strip().lower() in nomes_existentes:
                continue
            dia = min(int(a["dia_cobranca"]), ultimo_dia)
            dt_str = f"{ano:04d}-{mes:02d}-{dia:02d}"
            create_transacao(
                data=dt_str,
                valor=float(a["valor"]),
                descricao=str(a["nome"]),
                metodo_pagamento="Crédito" if (conta_credito and conta_credito["tipo_conta"] == "Crédito") else "Débito/Pix",
                conta_id=conta_credito["id"] if conta_credito else None,
                status="Pendente" if (conta_credito and conta_credito["tipo_conta"] == "Crédito") else "Pago",
                categoria_pote=str(a["categoria_pote"]),
            )
            criadas += 1
            total_lancado = round(total_lancado + float(a["valor"]), 2)

    marcar_virada_mes_aplicada(ano_mes)
    return {
        "ano_mes": ano_mes,
        "itens_lancados": criadas,
        "total_lancado": total_lancado,
    }


# =====================================================================
# 10. MODO RESGATE DE DÍVIDAS (BOLA DE NEVE vs AVALANCHE)
# =====================================================================

def _executar_simulacao_dividas(
    dividas_ativas: List[Dict[str, Any]],
    orcamento_mensal: float,
    estrategia: str,
) -> Dict[str, Any]:
    """Simula mês a mês a quitação de dívidas até 60 meses."""
    if not dividas_ativas:
        return {
            "meses": 0,
            "juros_totais": 0.0,
            "mes_quitacao_por_id": {},
            "estourou_limite": False,
        }

    # Copia estado para simulação
    saldos = []
    for d in dividas_ativas:
        restante = max(0.0, round(float(d["valor_total"]) - float(d["valor_pago"]), 2))
        if restante > 0.01:
            saldos.append({
                "id": d["id"],
                "saldo": restante,
                "juros": float(d["juros_mensal"]) / 100.0,
                "minimo": float(d["parcela_minima"]),
            })

    if not saldos:
        return {
            "meses": 0,
            "juros_totais": 0.0,
            "mes_quitacao_por_id": {},
            "estourou_limite": False,
        }

    # Ordenação pela estratégia
    if estrategia == "bola_de_neve":
        # Menor saldo primeiro (vitórias rápidas)
        saldos.sort(key=lambda x: x["saldo"])
    else:
        # Avalanche: maior taxa de juro primeiro (menor custo total)
        saldos.sort(key=lambda x: x["juros"], reverse=True)

    soma_minimos = sum(s["minimo"] for s in saldos)
    orcamento_efetivo = max(orcamento_mensal, soma_minimos)

    mes = 0
    juros_acumulados = 0.0
    mes_quitacao_por_id: Dict[int, int] = {}

    while any(s["saldo"] > 0.01 for s in saldos) and mes < 60:
        mes += 1
        # 1. Aplica juros mensais
        for s in saldos:
            if s["saldo"] > 0.01:
                j = round(s["saldo"] * s["juros"], 2)
                s["saldo"] = round(s["saldo"] + j, 2)
                juros_acumulados = round(juros_acumulados + j, 2)

        disponivel = orcamento_efetivo

        # 2. Paga parcelas mínimas primeiro
        for s in saldos:
            if s["saldo"] > 0.01 and disponivel > 0:
                pg = min(s["saldo"], s["minimo"], disponivel)
                s["saldo"] = round(s["saldo"] - pg, 2)
                disponivel = round(disponivel - pg, 2)
                if s["saldo"] <= 0.01 and s["id"] not in mes_quitacao_por_id:
                    s["saldo"] = 0.0
                    mes_quitacao_por_id[s["id"]] = mes

        # 3. Joga toda a sobra no alvo prioritário da estratégia
        for s in saldos:
            if s["saldo"] > 0.01 and disponivel > 0:
                pg = min(s["saldo"], disponivel)
                s["saldo"] = round(s["saldo"] - pg, 2)
                disponivel = round(disponivel - pg, 2)
                if s["saldo"] <= 0.01 and s["id"] not in mes_quitacao_por_id:
                    s["saldo"] = 0.0
                    mes_quitacao_por_id[s["id"]] = mes

    return {
        "meses": mes,
        "juros_totais": round(juros_acumulados, 2),
        "mes_quitacao_por_id": mes_quitacao_por_id,
        "estourou_limite": any(s["saldo"] > 0.01 for s in saldos),
    }


def simular_resgate_dividas(
    orcamento_mensal: float = 800.0,
    estrategia: str = "avalanche",
) -> Dict[str, Any]:
    """
    Gera o Plano de Resgate de Dívidas completo (Avalanche ou Bola de Neve),
    comparando juros economizados e indicando a dívida #1 a atacar agora.
    """
    todas = get_dividas(apenas_ativas=False)
    ativas = [d for d in todas if d["status"] == "Ativa" and (float(d["valor_total"]) - float(d["valor_pago"])) > 0.01]

    total_original = round(sum(float(d["valor_total"]) for d in todas), 2)
    total_pago = round(sum(float(d["valor_pago"]) for d in todas), 2)
    total_restante = round(sum(max(0.0, float(d["valor_total"]) - float(d["valor_pago"])) for d in ativas), 2)
    soma_minimos = round(sum(float(d["parcela_minima"]) for d in ativas), 2)
    progresso_pct = round((total_pago / total_original) * 100, 1) if total_original > 0 else 100.0

    orcamento_usado = max(float(orcamento_mensal), soma_minimos)
    sim_atual = _executar_simulacao_dividas(ativas, orcamento_usado, estrategia)
    sim_outra = _executar_simulacao_dividas(
        ativas,
        orcamento_usado,
        "bola_de_neve" if estrategia == "avalanche" else "avalanche",
    )

    hoje = date.today().replace(day=1)
    mes_liberdade = (
        formatar_ano_mes_pt(adicionar_meses(hoje, sim_atual["meses"]).strftime("%Y-%m"))
        if sim_atual["meses"] > 0
        else "Livre agora! 🎉"
    )

    # Ordena dívidas ativas pela estratégia escolhida
    if estrategia == "bola_de_neve":
        ativas_ord = sorted(ativas, key=lambda d: float(d["valor_total"]) - float(d["valor_pago"]))
    else:
        ativas_ord = sorted(ativas, key=lambda d: float(d["juros_mensal"]), reverse=True)

    plano_ordenado = []
    for idx, d in enumerate(ativas_ord):
        restante = round(max(0.0, float(d["valor_total"]) - float(d["valor_pago"])), 2)
        m_quit = sim_atual["mes_quitacao_por_id"].get(d["id"])
        data_quit = (
            formatar_ano_mes_pt(adicionar_meses(hoje, m_quit).strftime("%Y-%m"))
            if m_quit
            else "> 5 anos"
        )
        plano_ordenado.append({
            **d,
            "restante": restante,
            "progresso_pct": round((float(d["valor_pago"]) / float(d["valor_total"])) * 100, 1) if float(d["valor_total"]) > 0 else 100.0,
            "prioridade": idx + 1,
            "mes_quitacao_estimado": data_quit,
        })

    quitadas = [d for d in todas if d["status"] == "Quitada"]
    economia_juros = round(max(0.0, sim_outra["juros_totais"] - sim_atual["juros_totais"]), 2)

    return {
        "estrategia": estrategia,
        "orcamento_mensal": orcamento_usado,
        "soma_minimos": soma_minimos,
        "total_original": total_original,
        "total_pago": total_pago,
        "total_restante": total_restante,
        "progresso_pct": progresso_pct,
        "meses_para_liberdade": sim_atual["meses"],
        "mes_liberdade": mes_liberdade,
        "juros_totais_estimados": sim_atual["juros_totais"],
        "economia_juros_vs_outra": economia_juros,
        "estourou_limite": sim_atual["estourou_limite"],
        "dividas_ordenadas": plano_ordenado,
        "dividas_quitadas": quitadas,
        "alvo_prioritario": plano_ordenado[0] if plano_ordenado else None,
    }


# =====================================================================
# 11. IMPORTADOR INTELIGENTE DE FATURA CSV (NUBANK / INTER / ITAÚ)
# =====================================================================

def _parse_valor_br(raw: str) -> Optional[float]:
    if not raw:
        return None
    limpo = re.sub(r"[rR]\$|\s", "", str(raw)).strip()
    if not limpo:
        return None
    # Formato BR com milhar e vírgula (ex: 1.250,90)
    if "," in limpo and "." in limpo:
        if limpo.rfind(",") > limpo.rfind("."):
            limpo = limpo.replace(".", "").replace(",", ".")
        else:
            limpo = limpo.replace(",", "")
    elif "," in limpo:
        limpo = limpo.replace(",", ".")
    try:
        return float(limpo)
    except ValueError:
        return None


def _parse_data_csv(raw: str) -> str:
    s = str(raw or "").strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d/%m/%y"):
        try:
            return datetime.strptime(s[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return date.today().strftime("%Y-%m-%d")


def importar_fatura_csv(conteudo_csv: str, conta_id: int) -> Dict[str, Any]:
    """
    Lê CSV de fatura (Nubank, Inter, Itaú, C6 ou genérico),
    classifica cada item nos 3 Potes e insere no banco do usuário.
    """
    if not conteudo_csv or not conteudo_csv.strip():
        raise ValueError("O arquivo CSV está vazio.")

    texto = conteudo_csv.lstrip("\ufeff").strip()
    primeira_linha = texto.splitlines()[0] if texto.splitlines() else ""
    delimitador = ";" if primeira_linha.count(";") >= primeira_linha.count(",") else ","

    reader = csv.DictReader(io.StringIO(texto), delimiter=delimitador)
    if not reader.fieldnames:
        raise ValueError("Não foi possível identificar o cabeçalho do CSV.")

    # Mapeia colunas flexíveis (Nubank: date,title,amount | Inter/Itaú: Data,Lançamento/Descrição,Valor)
    cols_lower = {c.strip().lower(): c for c in reader.fieldnames if c}
    col_data = next((cols_lower[k] for k in ("date", "data", "dt") if k in cols_lower), None)
    col_desc = next(
        (cols_lower[k] for k in ("title", "descricao", "descrição", "lancamento", "lançamento", "estabelecimento", "historico", "histórico", "nome") if k in cols_lower),
        None,
    )
    col_val = next((cols_lower[k] for k in ("amount", "valor", "value", "total") if k in cols_lower), None)

    if not col_desc or not col_val:
        raise ValueError("O CSV precisa ter colunas de descrição (ex: title/descricao) e valor (ex: amount/valor).")

    conta = get_conta_by_id(conta_id)
    if not conta:
        raise ValueError("Cartão/conta não encontrado.")

    eh_credito = conta["tipo_conta"] == "Crédito"
    metodo = "Crédito" if eh_credito else "Débito/Pix"
    status_padrao = "Pendente" if eh_credito else "Pago"

    importadas = 0
    total_importado = 0.0
    pequenos_detetados = 0
    resumo_potes = {"Essenciais": 0, "Lazer": 0, "Futuro": 0}

    for row in reader:
        desc_raw = str(row.get(col_desc) or "").strip()
        val_num = _parse_valor_br(str(row.get(col_val) or ""))
        if not desc_raw or val_num is None or val_num <= 0:
            continue
        # Ignora linhas de pagamento de fatura/crédito
        if any(p in desc_raw.lower() for p in ("pagamento recebido", "pagamento de fatura", "estorno")):
            continue

        dt_str = _parse_data_csv(str(row.get(col_data) or "")) if col_data else date.today().strftime("%Y-%m-%d")
        pote, desc_fofa = classificar_pote_automatico(desc_raw)
        create_transacao(
            data=dt_str,
            valor=round(val_num, 2),
            descricao=desc_fofa,
            metodo_pagamento=metodo,
            conta_id=conta_id,
            status=status_padrao,
            categoria_pote=pote,
        )
        importadas += 1
        total_importado = round(total_importado + val_num, 2)
        resumo_potes[pote] = resumo_potes.get(pote, 0) + 1
        if val_num < 30.0:
            pequenos_detetados += 1

    if eh_credito and total_importado > 0:
        novo_lim = round(float(conta["limite_total"]) - total_importado, 2)
        update_conta_limite(conta_id, novo_lim)

    return {
        "importadas": importadas,
        "total_importado": total_importado,
        "pequenos_detetados": pequenos_detetados,
        "resumo_potes": resumo_potes,
    }
