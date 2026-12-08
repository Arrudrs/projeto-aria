"""
Projeto Aria — Assistente Financeiro Intuitivo & Gamificado (Modo Black & Claro)
Foco: Visibilidade imediata contra o "dinheiro invisível" do cartão de crédito, sem parecer uma planilha.
"""

from datetime import date
import importlib
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import db_setup
import logic

importlib.reload(db_setup)
importlib.reload(logic)

from db_setup import (
    create_conta,
    create_investimento,
    delete_conta,
    delete_investimento,
    delete_transacao,
    get_configuracoes,
    get_contas,
    get_investimentos,
    get_transacoes,
    init_db,
    update_transacao_status,
    upsert_configuracoes,
)
from logic import (
    adicionar_meses,
    calcular_burn_rate_pequenos_gastos,
    calcular_mapa_carga_futura,
    calcular_oxigenio_financeiro,
    calcular_potes_50_30_20,
    formatar_ano_mes_pt,
    interpretar_input_magico,
    obter_estado_guardiao,
    registar_despesa,
    status_fechamento_cartao,
)

# =====================================================================
# CONFIGURAÇÃO DA PÁGINA
# =====================================================================

st.set_page_config(
    page_title="Aria • O Teu Guia Financeiro",
    page_icon="🐱",
    layout="wide",
    initial_sidebar_state="collapsed",
)

init_db(seed_if_empty=True)

if "modo_black" not in st.session_state:
    st.session_state.modo_black = True

# =====================================================================
# TOPO DA PÁGINA: TÍTULO + SELETOR DE MÊS + MASCOTE + SELETOR BLACK/CLARO
# =====================================================================

cfg = get_configuracoes()
hoje = date.today()
opcoes_meses = [adicionar_meses(hoje.replace(day=1), offset).strftime("%Y-%m") for offset in range(-1, 7)]
ano_mes_padrao = hoje.strftime("%Y-%m")

head_col1, head_col2, head_col3, head_col4 = st.columns([2.3, 1.1, 0.85, 0.75])
with head_col1:
    st.markdown("### 🐱 Aria · Guia Financeiro Pessoal")
with head_col2:
    ano_mes_selecionado = st.selectbox(
        "Mês de visualização",
        options=opcoes_meses,
        format_func=lambda ym: f"📅 Mês: {formatar_ano_mes_pt(ym)}" + (" (Atual)" if ym == ano_mes_padrao else ""),
        index=opcoes_meses.index(ano_mes_padrao) if ano_mes_padrao in opcoes_meses else 1,
        label_visibility="collapsed",
    )
with head_col3:
    mascotes_opcoes = {"🐱": "🐱 Gato", "🐻": "🐻 Urso", "🐷": "🐷 Porquinho", "🐹": "🐹 Capivara"}
    mascote_atual = cfg.get("mascote_preferido", "🐱")
    if mascote_atual not in mascotes_opcoes:
        mascote_atual = "🐱"
    novo_mascote = st.selectbox(
        "Mascote",
        options=list(mascotes_opcoes.keys()),
        format_func=lambda k: mascotes_opcoes[k],
        index=list(mascotes_opcoes.keys()).index(mascote_atual),
        label_visibility="collapsed",
    )
    if novo_mascote != mascote_atual:
        upsert_configuracoes(
            renda_mensal=float(cfg["renda_mensal"]),
            meta_economia=float(cfg["meta_economia"]),
            banco_cofrinho=str(cfg["banco_cofrinho"]),
            limite_pequenos_gastos=float(cfg.get("limite_pequenos_gastos", 350.0)),
            mascote_preferido=novo_mascote,
        )
        st.rerun()
with head_col4:
    tema_label = "🌙 Modo Black" if st.session_state.modo_black else "☀️ Modo Claro"
    if st.button(tema_label, width="stretch", help="Alternar entre Modo Black e Modo Claro"):
        st.session_state.modo_black = not st.session_state.modo_black
        st.rerun()

is_black = st.session_state.modo_black

# Paleta dinâmica (Modo Black Spatial Glass vs Modo Claro Spatial Glass)
bg_app = (
    "radial-gradient(circle at 15% 10%, rgba(99, 102, 241, 0.14) 0%, transparent 40%), "
    "radial-gradient(circle at 85% 25%, rgba(236, 72, 153, 0.10) 0%, transparent 38%), "
    "radial-gradient(circle at 50% 90%, rgba(16, 185, 129, 0.08) 0%, transparent 45%), "
    "#060911"
    if is_black
    else "radial-gradient(circle at 15% 10%, rgba(99, 102, 241, 0.08) 0%, transparent 40%), "
    "radial-gradient(circle at 85% 25%, rgba(236, 72, 153, 0.07) 0%, transparent 38%), "
    "#F4F7FB"
)
bg_card = "rgba(17, 24, 39, 0.68)" if is_black else "rgba(255, 255, 255, 0.78)"
bg_subcard = "rgba(30, 41, 59, 0.55)" if is_black else "rgba(248, 250, 252, 0.85)"
border_col = "rgba(255, 255, 255, 0.08)" if is_black else "rgba(15, 23, 42, 0.08)"
border_highlight = "rgba(255, 255, 255, 0.18)" if is_black else "rgba(99, 102, 241, 0.25)"
txt_main = "#F8FAFC" if is_black else "#0F172A"
txt_muted = "#94A3B8" if is_black else "#64748B"
txt_body = "#CBD5E1" if is_black else "#334155"
track_bg = "rgba(51, 65, 85, 0.65)" if is_black else "#E2E8F0"
daily_badge_bg = "rgba(99, 102, 241, 0.18)" if is_black else "#EEF2FF"
daily_badge_txt = "#A5B4FC" if is_black else "#4338CA"
shadow_float = (
    "0 22px 44px -12px rgba(0, 0, 0, 0.55), inset 0 1px 0 0 rgba(255, 255, 255, 0.1)"
    if is_black
    else "0 20px 40px -12px rgba(15, 23, 42, 0.07), inset 0 1px 0 0 rgba(255, 255, 255, 0.9)"
)

# =====================================================================
# CSS DINÂMICO — ANTIGRAVITY SPATIAL & GLASSMORPHISM DESIGN
# =====================================================================

st.markdown(
    f"""
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

    html, body, [class*="css"] {{
        font-family: 'Plus Jakarta Sans', sans-serif !important;
        color: {txt_main} !important;
    }}

    .stApp {{
        background: {bg_app} !important;
        background-attachment: fixed !important;
        color: {txt_main} !important;
    }}

    .block-container {{
        padding-top: 1.6rem !important;
        padding-bottom: 3rem !important;
        max-width: 1180px !important;
        perspective: 1200px;
    }}

    /* Staggered Entrance Animations */
    @keyframes agyFloatIn {{
        0% {{
            opacity: 0;
            transform: translateY(18px) rotateX(4deg);
        }}
        100% {{
            opacity: 1;
            transform: translateY(0) rotateX(0deg);
        }}
    }}

    /* Estilizar containers nativos do Streamlit com Glassmorphism */
    div[data-testid="stVerticalBlockBorderWrapper"] {{
        background: {bg_card} !important;
        backdrop-filter: blur(16px) !important;
        -webkit-backdrop-filter: blur(16px) !important;
        border: 1px solid {border_col} !important;
        border-radius: 22px !important;
        box-shadow: {shadow_float} !important;
        transition: transform 0.35s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.3s ease !important;
    }}

    div[data-testid="stVerticalBlockBorderWrapper"]:hover {{
        border-color: {border_highlight} !important;
    }}

    /* Hero Card Spatial */
    .hero-card {{
        background: {bg_card};
        backdrop-filter: blur(18px);
        -webkit-backdrop-filter: blur(18px);
        border-radius: 24px;
        padding: 26px 30px;
        border: 1px solid {border_col};
        box-shadow: {shadow_float};
        margin-bottom: 20px;
        animation: agyFloatIn 0.5s cubic-bezier(0.22, 1, 0.36, 1) both;
        transition: transform 0.35s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.3s ease;
    }}

    .hero-card:hover {{
        transform: translateY(-3px) rotateX(1.5deg);
        border-color: {border_highlight};
    }}

    .hero-grid {{
        display: grid;
        grid-template-columns: 1.25fr 1fr;
        gap: 28px;
        align-items: center;
    }}

    @media (max-width: 900px) {{
        .hero-grid {{
            grid-template-columns: 1fr;
        }}
    }}

    .mascote-row {{
        display: flex;
        align-items: flex-start;
        gap: 18px;
    }}

    .mascote-avatar {{
        min-width: 68px;
        height: 68px;
        border-radius: 20px;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 2.1rem;
        flex-shrink: 0;
        box-shadow: 0 12px 24px -6px rgba(0, 0, 0, 0.35);
    }}

    .pill-badge {{
        display: inline-block;
        font-size: 0.75rem;
        font-weight: 700;
        padding: 3px 11px;
        border-radius: 999px;
        margin-left: 8px;
        letter-spacing: 0.02em;
    }}

    .hero-right {{
        background: {bg_subcard};
        backdrop-filter: blur(12px);
        border-radius: 20px;
        padding: 18px 22px;
        border: 1px solid {border_col};
    }}

    .daily-safe-badge {{
        display: inline-block;
        background: {daily_badge_bg};
        color: {daily_badge_txt};
        font-weight: 700;
        font-size: 0.84rem;
        padding: 5px 12px;
        border-radius: 999px;
        margin-top: 6px;
        margin-bottom: 12px;
        border: 1px solid rgba(99, 102, 241, 0.3);
    }}

    .hp-bar-track {{
        width: 100%;
        height: 16px;
        background: {track_bg};
        border-radius: 999px;
        overflow: hidden;
        margin: 8px 0 12px 0;
        box-shadow: inset 0 2px 4px rgba(0, 0, 0, 0.25);
    }}

    .hp-bar-fill {{
        height: 100%;
        border-radius: 999px;
        transition: width 0.6s cubic-bezier(0.22, 1, 0.36, 1);
        box-shadow: 0 0 16px rgba(16, 185, 129, 0.45);
    }}

    .hp-breakdown {{
        display: flex;
        justify-content: space-between;
        font-size: 0.8rem;
        color: {txt_muted};
        border-top: 1px dashed {border_col};
        padding-top: 10px;
    }}

    /* Os 3 Potes (50/30/20) com 3D Perspective Tilt & Stagger */
    .pot-box {{
        background: {bg_card};
        backdrop-filter: blur(16px);
        -webkit-backdrop-filter: blur(16px);
        border-radius: 22px;
        padding: 20px 22px;
        border: 1px solid {border_col};
        box-shadow: {shadow_float};
        height: 100%;
        animation: agyFloatIn 0.55s cubic-bezier(0.22, 1, 0.36, 1) both;
        transition: transform 0.35s cubic-bezier(0.22, 1, 0.36, 1), border-color 0.3s ease;
    }}

    .pot-box:hover {{
        transform: translateY(-6px) rotateX(4deg) rotateY(-2deg);
        border-color: {border_highlight};
    }}

    .pot-top-row {{
        display: flex;
        justify-content: space-between;
        align-items: center;
        margin-bottom: 14px;
    }}

    .pot-body {{
        display: flex;
        align-items: center;
        gap: 16px;
    }}

    .jar-illustration {{
        width: 48px;
        height: 68px;
        border: 2px solid rgba(148, 163, 184, 0.4);
        border-radius: 10px 10px 18px 18px;
        background: {bg_subcard};
        position: relative;
        overflow: hidden;
        flex-shrink: 0;
        box-shadow: inset 0 4px 10px rgba(0, 0, 0, 0.25);
    }}

    .jar-liquid-fill {{
        position: absolute;
        bottom: 0;
        left: 0;
        width: 100%;
        transition: height 0.6s cubic-bezier(0.22, 1, 0.36, 1);
    }}

    /* Termómetro do Radar de Pequenos Gastos */
    .thermometer-track {{
        width: 100%;
        height: 14px;
        background: {track_bg};
        border-radius: 999px;
        overflow: hidden;
        margin: 10px 0;
    }}

    /* Respeito a prefers-reduced-motion (Regra de Acessibilidade Antigravity) */
    @media (prefers-reduced-motion: reduce) {{
        *, .hero-card, .pot-box, .hp-bar-fill, .jar-liquid-fill {{
            animation: none !important;
            transition: none !important;
            transform: none !important;
        }}
    }}
    </style>
    """,
    unsafe_allow_html=True,
)


# =====================================================================
# CÁLCULO DAS MÉTRICAS DO MÊS SELECIONADO
# =====================================================================

oxigenio = calcular_oxigenio_financeiro(ano_mes_selecionado)
burn_rate = calcular_burn_rate_pequenos_gastos(ano_mes_selecionado)
potes = calcular_potes_50_30_20(ano_mes_selecionado)
guardiao = obter_estado_guardiao(
    oxigenio=oxigenio,
    burn_rate=burn_rate,
    potes=potes,
    mascote_base=novo_mascote,
)
mapa_carga = calcular_mapa_carga_futura(meses_horizonte=6)


# =====================================================================
# 1. HERO CARD UNIFICADO:
#    ESQUERDA = CONSELHO DO GUARDIÃO | DIREITA = QUANTO POSSO GASTAR HOJE (HP)
# =====================================================================

titulo_saldo_principal = (
    f"Ainda tens R$ {oxigenio['oxigenio_restante']:,.2f} livres"
    if oxigenio["oxigenio_restante"] >= 0
    else f"Faltam R$ {abs(oxigenio['oxigenio_restante']):,.2f} no orçamento"
)

st.markdown(
    f"""
    <div class="hero-card">
        <div class="hero-grid">
            <div class="mascote-row">
                <div class="mascote-avatar" style="background:{guardiao['cor_fundo']}; border: 1.5px solid {guardiao['cor_borda']};">
                    {guardiao['expressao']}
                </div>
                <div>
                    <div style="margin-bottom:6px;">
                        <span style="font-weight:800; font-size:1.05rem; color:{txt_main};">Resumo da Aria</span>
                        <span class="pill-badge" style="background:{guardiao['cor_fundo']}; color:{guardiao['cor_texto']}; border:1px solid {guardiao['cor_borda']};">
                            {guardiao['titulo_humor']}
                        </span>
                    </div>
                    <p style="font-size:0.95rem; color:{txt_body}; line-height:1.5; margin:0;">
                        {guardiao['fala']}
                    </p>
                </div>
            </div>
            <div class="hero-right">
                <div style="display:flex; justify-content:space-between; align-items:baseline;">
                    <span style="font-size:0.82rem; font-weight:700; color:{txt_muted}; text-transform:uppercase; letter-spacing:0.04em;">
                        Barra de Oxigénio (HP do Mês)
                    </span>
                    <span style="font-weight:800; font-size:0.9rem; color:{oxigenio['cor_hex']};">
                        {oxigenio['hp_percent']:.0f}% de vida
                    </span>
                </div>
                <div style="font-size:1.45rem; font-weight:800; color:{txt_main}; margin-top:2px;">
                    {titulo_saldo_principal}
                </div>
                <div class="daily-safe-badge">
                    💡 Podes gastar até <b>R$ {oxigenio['orcamento_diario_livre']:,.2f} / dia</b> nos próximos {oxigenio['dias_restantes']} dias
                </div>
                <div class="hp-bar-track">
                    <div class="hp-bar-fill" style="width:{max(3.0, oxigenio['hp_percent'])}%; background:{oxigenio['cor_hex']};"></div>
                </div>
                <div class="hp-breakdown">
                    <span>💰 Renda: <b style="color:{txt_main};">R$ {oxigenio['renda_mensal']:,.0f}</b></span>
                    <span>💸 Já Pago: <b style="color:{txt_main};">R$ {oxigenio['total_pago']:,.0f}</b></span>
                    <span>💳 Fatura do Mês: <b style="color:{txt_main};">R$ {oxigenio['faturas_pendentes']:,.0f}</b></span>
                </div>
            </div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)


# =====================================================================
# 2. BARRA DE ADIÇÃO RÁPIDA COM PRÉ-VISUALIZAÇÃO DA FATURA (ZERO DÚVIDA)
# =====================================================================

contas_disponiveis = get_contas()
mapa_contas = {c["id"]: c for c in contas_disponiveis}
ids_contas = list(mapa_contas.keys())

with st.container(border=True):
    col_add1, col_add2, col_add3 = st.columns([2.6, 2.2, 1.1])

    with col_add1:
        input_magico = st.text_input(
            "➕ O que compraste hoje? (Digita valor + nome)",
            placeholder="Ex: 25 uber   |   18,90 cafe   |   300 3x tenis",
            help="Podes escrever '300 3x tenis' para dividir em 3 parcelas automaticamente!",
        )

    with col_add2:
        conta_magica_id = st.selectbox(
            "💳 Com qual cartão ou conta pagaste?",
            options=ids_contas,
            format_func=lambda cid: f"{mapa_contas[cid]['nome_banco']} ({mapa_contas[cid]['tipo_conta']})",
        )
        info_fecho = status_fechamento_cartao(mapa_contas[conta_magica_id], hoje)

    with col_add3:
        st.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
        btn_lancar = st.button("➕ Registar Gasto", type="primary", width="stretch")

    sub_c1, sub_c2 = st.columns([2.6, 3.3])
    with sub_c1:
        previa = interpretar_input_magico(input_magico) if input_magico else None
        if previa:
            st.caption(
                f"✨ **Pré-visualização**: R$ {previa['valor']:.2f} em **{previa['parcelas']}x** · "
                f"Vai para o **Pote {previa['categoria_pote']}** ({previa['descricao']})"
            )
        else:
            st.caption("💡 Dica: escreve `25 uber` (1x) ou `450 3x casaco` (parcelado em 3x).")

    with sub_c2:
        st.markdown(
            f"<div style='font-size:0.8rem; color:{info_fecho['cor_txt']}; background:{info_fecho['cor_bg']}; "
            f"padding:4px 12px; border-radius:8px; display:inline-block; font-weight:600;'>"
            f"📌 {info_fecho['badge']} — {info_fecho['dica']}</div>",
            unsafe_allow_html=True,
        )

    if btn_lancar:
        parsed = interpretar_input_magico(input_magico)
        if not parsed:
            st.warning("Escreve o valor e o nome do gasto, por exemplo: `25 uber` ou `18,50 padaria`.")
        else:
            res = registar_despesa(
                valor_total=parsed["valor"],
                descricao=parsed["descricao"],
                conta_id=conta_magica_id,
                parcelas=parsed["parcelas"],
                data_compra=hoje,
                categoria_pote=parsed["categoria_pote"],
            )
            aviso_salto = " (Entrou na fatura do próximo mês!)" if res["salto_fatura_aplicado"] else ""
            st.toast(
                f"Registado: {parsed['descricao']} • R$ {parsed['valor']:.2f} no Pote {parsed['categoria_pote']}{aviso_salto}",
                icon="✅",
            )
            st.rerun()

    with st.expander("Opções avançadas (escolher outra data ou categoria manualmente)"):
        with st.form("form_manual", clear_on_submit=True):
            m1, m2, m3, m4, m5 = st.columns([1.1, 1.8, 1.1, 1.2, 1.2])
            f_val = m1.number_input("Valor (R$)", min_value=0.5, value=50.0, step=10.0)
            f_desc = m2.text_input("Descrição", placeholder="Ex: Farmácia")
            f_parc = m3.number_input("Parcelas", min_value=1, max_value=24, value=1)
            f_pote = m4.selectbox("Pote", options=["Lazer", "Essenciais", "Futuro"])
            f_data = m5.date_input("Data da compra", value=hoje)
            if st.form_submit_button("Guardar com data personalizada"):
                if f_desc.strip():
                    registar_despesa(
                        valor_total=float(f_val),
                        descricao=f_desc.strip(),
                        conta_id=conta_magica_id,
                        parcelas=int(f_parc),
                        data_compra=f_data,
                        categoria_pote=f_pote,
                    )
                    st.rerun()


# =====================================================================
# 3. OS 3 POTES (REGRA 50/30/20) — LEITURA EM 2 SEGUNDOS
# =====================================================================

st.markdown("#### 🏺 Os 3 Potes do teu Mês (Onde o dinheiro está a ir)")
col_p1, col_p2, col_p3 = st.columns(3)

potes_config = [
    {
        "chave": "Essenciais",
        "col": col_p1,
        "nome": "1. Essenciais (Meta 50%)",
        "exemplos": "Casa, luz, internet, supermercado",
        "cor": "#60A5FA",
        "bg": "rgba(59, 130, 246, 0.16)",
        "tipo": "despesa",
    },
    {
        "chave": "Lazer",
        "col": col_p2,
        "nome": "2. Lazer & Mimos (Meta 30%)",
        "exemplos": "Uber, iFood, cafés, compras no cartão",
        "cor": "#F472B6",
        "bg": "rgba(236, 72, 153, 0.16)",
        "tipo": "despesa_foco",
    },
    {
        "chave": "Futuro",
        "col": col_p3,
        "nome": f"3. Teu Futuro (Meta {int(cfg['meta_economia'])}%)",
        "exemplos": "Cofrinho, reserva da paz e sonhos",
        "cor": "#FBBF24",
        "bg": "rgba(245, 158, 11, 0.16)",
        "tipo": "poupanca",
    },
]

for idx_p, p in enumerate(potes_config):
    d = potes[p["chave"]]
    delay_s = round((idx_p + 1) * 0.1, 2)
    with p["col"]:
        if p["tipo"] == "poupanca":
            frase_acao = (
                f"Faltam R$ {max(0.0, d['disponivel']):,.0f} para bater a meta"
                if d["disponivel"] > 0
                else "🏆 Meta do mês atingida!"
            )
            cor_frase = "#FBBF24" if d["disponivel"] > 0 else "#34D399"
        else:
            if d["disponivel"] >= 0:
                frase_acao = f"Podes gastar mais R$ {d['disponivel']:,.0f}"
                cor_frase = "#34D399" if not d["quase_cheio"] else "#FBBF24"
            else:
                frase_acao = f"Passou R$ {abs(d['disponivel']):,.0f} do limite!"
                cor_frase = "#F87171"

        st.markdown(
            f"""
            <div class="pot-box" style="animation-delay:{delay_s}s;">
                <div class="pot-top-row">
                    <div>
                        <div style="font-weight:800; font-size:0.98rem; color:{txt_main};">{p['nome']}</div>
                        <div style="font-size:0.78rem; color:{txt_muted};">{p['exemplos']}</div>
                    </div>
                    <span class="pill-badge" style="background:{p['bg']}; color:{p['cor']};">
                        {d['enchimento_pct']:.0f}%
                    </span>
                </div>
                <div class="pot-body">
                    <div class="jar-illustration" style="border-color:{p['cor']}88;">
                        <div class="jar-liquid-fill" style="height:{d['enchimento_visual']}%; background:{p['cor']}; opacity:0.85;"></div>
                    </div>
                    <div>
                        <div style="font-size:1.18rem; font-weight:800; color:{cor_frase};">
                            {frase_acao}
                        </div>
                        <div style="font-size:0.84rem; color:{txt_body}; margin-top:3px;">
                            Usado: <b style="color:{txt_main};">R$ {d['atual']:,.2f}</b> de R$ {d['teto']:,.0f}
                        </div>
                    </div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

st.write("")

# =====================================================================
# 4. NAVEGAÇÃO POR ABAS CLARAS
# =====================================================================

aba_raiox, aba_extrato, aba_config = st.tabs(
    [
        "🔮 1. Raio-X do Cartão (Pequenos Gastos & Faturas Futuras)",
        f"🧾 2. Extrato do Mês ({len(get_transacoes(ano_mes=ano_mes_selecionado))} itens)",
        "💳 3. Meus Cartões, Cofrinho & Renda",
    ]
)

with aba_raiox:
    rx_col1, rx_col2 = st.columns([1.1, 1.4])

    with rx_col1:
        with st.container(border=True):
            cor_r = (
                "#34D399" if burn_rate["nivel_radar"] == "Verde"
                else ("#FBBF24" if burn_rate["nivel_radar"] == "Amarelo" else "#F87171")
            )
            st.markdown(f"**🕵️‍♀️ Dinheiro Invisível: Gastos até R$ 30 ({burn_rate['qtd_pequenos']} compras)**")
            st.caption("Uber, café, açaí e lanches parecem baratos, mas somados furam o orçamento.")

            pct_barra_peq = min(100.0, round((burn_rate["projecao_mensal"] / max(1.0, burn_rate["limite_seguro"])) * 100, 1))
            st.markdown(
                f"""
                <div style="background:{bg_subcard}; padding:14px 16px; border-radius:14px; border:1px solid {border_col}; margin:8px 0;">
                    <div style="display:flex; justify-content:space-between; font-size:0.88rem; color:{txt_body};">
                        <span>Já gastaste: <b style="color:{txt_main};">R$ {burn_rate['total_acumulado']:,.2f}</b> (R$ {burn_rate['media_diaria']:.2f}/dia)</span>
                        <span style="color:{cor_r}; font-weight:800;">Ritmo {burn_rate['nivel_radar']}</span>
                    </div>
                    <div class="thermometer-track">
                        <div style="width:{pct_barra_peq}%; height:100%; background:{cor_r}; border-radius:999px;"></div>
                    </div>
                    <div style="display:flex; justify-content:space-between; font-size:0.83rem; color:{txt_muted};">
                        <span>Projeção fim do mês: <b style="color:{cor_r};">R$ {burn_rate['projecao_mensal']:,.0f}</b></span>
                        <span>Meta segura: <b style="color:{txt_main};">R$ {burn_rate['limite_seguro']:,.0f}</b></span>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            if burn_rate["transacoes_pequenas"]:
                st.caption("Últimos pequenos gastos deste mês:")
                for pg in burn_rate["transacoes_pequenas"][:5]:
                    st.markdown(
                        f"- **{pg['descricao']}** — `R$ {float(pg['valor']):.2f}` *(em {pg['data'][8:10]}/{pg['data'][5:7]})*"
                    )

    with rx_col2:
        with st.container(border=True):
            st.markdown("**📆 Quanto da tua renda já está presa nos próximos 6 meses?**")
            st.caption("Soma de todas as parcelas e faturas pendentes de cartão de crédito por mês.")

            df_carga = pd.DataFrame(mapa_carga)
            cores_barras = [
                "#F87171" if pct >= 35.0 else ("#FBBF24" if pct >= 20.0 else "#818CF8")
                for pct in df_carga["pct_renda"]
            ]
            fig_carga = go.Figure(
                go.Bar(
                    x=df_carga["label_mes"],
                    y=df_carga["total_pendente"],
                    marker_color=cores_barras,
                    text=[f"R$ {v:,.0f}<br>({p:.0f}% da renda)" for v, p in zip(df_carga["total_pendente"], df_carga["pct_renda"])],
                    textposition="outside",
                    textfont=dict(color=txt_main),
                )
            )
            fig_carga.update_layout(
                height=245,
                margin=dict(l=10, r=10, t=28, b=5),
                paper_bgcolor="rgba(0,0,0,0)",
                plot_bgcolor="rgba(0,0,0,0)",
                yaxis=dict(title="", gridcolor=border_col, zeroline=False, tickfont=dict(color=txt_muted)),
                xaxis=dict(title="", tickfont=dict(color=txt_body)),
                font=dict(family="Plus Jakarta Sans, sans-serif", size=12, color=txt_main),
            )
            st.plotly_chart(fig_carga, width="stretch")


with aba_extrato:
    transacoes_mes = get_transacoes(ano_mes=ano_mes_selecionado)

    f_col1, f_col2 = st.columns([2.5, 1.2])
    with f_col1:
        filtro_extrato = st.radio(
            "Filtrar lista:",
            options=[
                "Todos",
                "Só Faturas Pendentes (Cartão)",
                "Só Pequenos Gastos (< R$ 30)",
                "Já Pagos",
            ],
            horizontal=True,
            label_visibility="collapsed",
        )
    with f_col2:
        pendentes_ids = [t["id"] for t in transacoes_mes if t["status"] == "Pendente"]
        if pendentes_ids:
            if st.button(f"✅ Pagar Fatura do Mês ({len(pendentes_ids)} itens)", width="stretch"):
                for pid in pendentes_ids:
                    update_transacao_status(pid, "Pago")
                st.toast("Fatura do mês marcada como Paga!", icon="🎉")
                st.rerun()

    lista_filtrada = transacoes_mes
    if filtro_extrato == "Só Faturas Pendentes (Cartão)":
        lista_filtrada = [t for t in transacoes_mes if t["status"] == "Pendente"]
    elif filtro_extrato == "Só Pequenos Gastos (< R$ 30)":
        lista_filtrada = [t for t in transacoes_mes if float(t["valor"]) < 30.0]
    elif filtro_extrato == "Já Pagos":
        lista_filtrada = [t for t in transacoes_mes if t["status"] == "Pago"]

    if not lista_filtrada:
        st.info("Nenhum gasto encontrado para este filtro.")
    else:
        for t in lista_filtrada:
            with st.container(border=True):
                c1, c2, c3, c4, c5 = st.columns([2.6, 1.3, 1.6, 1.2, 0.9])
                dia_mes_fmt = f"{t['data'][8:10]}/{t['data'][5:7]}"
                c1.markdown(
                    f"**{t['descricao']}**  \n<span style='font-size:0.8rem; color:{txt_muted};'>Dia {dia_mes_fmt} · {t.get('nome_banco') or t['metodo_pagamento']}</span>",
                    unsafe_allow_html=True,
                )
                c2.markdown(f"Pote **{t['categoria_pote']}**")
                c3.markdown(f"**R$ {float(t['valor']):,.2f}**")
                c4.markdown("🟢 **Pago**" if t["status"] == "Pago" else "🟡 **Na Fatura**")
                with c5:
                    b1, b2 = st.columns(2)
                    if t["status"] == "Pendente":
                        if b1.button("✓", key=f"pay_{t['id']}", help="Marcar como pago"):
                            update_transacao_status(t["id"], "Pago")
                            st.rerun()
                    if b2.button("🗑️", key=f"del_{t['id']}", help="Apagar e devolver limite"):
                        delete_transacao(t["id"])
                        st.rerun()


with aba_config:
    cfg_col1, cfg_col2, cfg_col3 = st.columns(3)

    with cfg_col1:
        with st.container(border=True):
            st.markdown("##### 🐷 Guardar no Cofrinho (Pote Futuro)")
            with st.form("form_inv", clear_on_submit=True):
                inv_nome = st.text_input("Onde guardaste?", value=str(cfg["banco_cofrinho"]))
                inv_val = st.number_input("Valor guardado (R$)", min_value=5.0, value=100.0, step=20.0)
                if st.form_submit_button("🌟 Somar ao Pote do Futuro", width="stretch"):
                    create_investimento(inv_nome, float(inv_val), hoje.strftime("%Y-%m-%d"))
                    st.toast("Guardado no Pote do Futuro!", icon="🐷")
                    st.rerun()

            for inv in get_investimentos(ano_mes=ano_mes_selecionado):
                ic1, ic2 = st.columns([3, 1])
                ic1.caption(f"**{inv['tipo_ativo']}**: R$ {float(inv['valor']):,.2f}")
                if ic2.button("✕", key=f"dinv_{inv['id']}"):
                    delete_investimento(inv["id"])
                    st.rerun()

    with cfg_col2:
        with st.container(border=True):
            st.markdown("##### 💳 Os Teus Cartões & Contas")
            for c in contas_disponiveis:
                st_fecho = status_fechamento_cartao(c, hoje)
                st.markdown(
                    f"**{c['nome_banco']}** ({c['tipo_conta']})  \n"
                    + (
                        f"<span style='font-size:0.82rem; color:{txt_body};'>Limite disp.: <b>R$ {float(c['limite_total']):,.2f}</b> · Fecha dia {c['dia_fechamento']}</span>  \n"
                        f"<span style='font-size:0.78rem; color:{st_fecho['cor_txt']};'>{st_fecho['badge']}</span>"
                        if c["tipo_conta"] == "Crédito"
                        else f"<span style='font-size:0.82rem; color:{txt_muted};'>Débito / Pix</span>"
                    ),
                    unsafe_allow_html=True,
                )
                st.divider()

            with st.expander("➕ Adicionar novo cartão"):
                with st.form("form_cartao", clear_on_submit=True):
                    nc_nome = st.text_input("Nome do Cartão", placeholder="Ex: Itaú Click")
                    nc_tipo = st.selectbox("Tipo", options=["Crédito", "Corrente"])
                    nc_lim = st.number_input("Limite Disponível (R$)", min_value=0.0, value=2000.0, step=100.0)
                    nc_fecho = st.number_input("Dia que a fatura fecha", min_value=1, max_value=31, value=15)
                    nc_venc = st.number_input("Dia que a fatura vence", min_value=1, max_value=31, value=22)
                    if st.form_submit_button("Criar Cartão", width="stretch"):
                        if nc_nome.strip():
                            create_conta(nc_nome.strip(), nc_tipo, float(nc_lim), int(nc_fecho), int(nc_venc))
                            st.rerun()

    with cfg_col3:
        with st.container(border=True):
            st.markdown("##### ⚙️ A Tua Renda & Metas")
            with st.form("form_cfg_main"):
                in_renda = st.number_input("Renda Mensal (R$)", min_value=100.0, value=float(cfg["renda_mensal"]), step=100.0)
                in_meta = st.slider("Meta para o Pote Futuro (%)", 5, 50, int(cfg["meta_economia"]))
                in_peq = st.number_input(
                    "Limite seguro p/ Pequenos Gastos < R$ 30 (R$)",
                    min_value=50.0,
                    value=float(cfg.get("limite_pequenos_gastos", 350.0)),
                    step=25.0,
                )
                in_cof = st.text_input("Nome do teu Cofrinho", value=str(cfg["banco_cofrinho"]))
                if st.form_submit_button("💾 Guardar Alterações", width="stretch"):
                    upsert_configuracoes(
                        renda_mensal=in_renda,
                        meta_economia=float(in_meta),
                        banco_cofrinho=in_cof,
                        limite_pequenos_gastos=in_peq,
                        mascote_preferido=novo_mascote,
                    )
                    st.toast("Configurações atualizadas!", icon="✅")
                    st.rerun()
