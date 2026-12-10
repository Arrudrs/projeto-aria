"""
API FastAPI do Projeto Aria (V4) — Conecta o SQLite (db_setup.py + logic.py)
ao Frontend Inteligente & Intuitivo com:
- Contas Fixas Automáticas na Virada do Mês (#2)
- Modo Resgate de Dívidas: Bola de Neve & Avalanche (#3)
- Sincronização na Nuvem (Backup JSON, Rede Local Telemóvel & Firebase Firestore REST) (#5)
"""

import json
import os
import socket
import time
from collections import defaultdict
from datetime import date, datetime
from typing import Any, Dict, List, Optional

import requests
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from db_setup import (
    amortizar_divida,
    aportar_sonho,
    autenticar_usuario,
    contar_usuarios,
    create_assinatura,
    create_conta,
    create_despesa_fixa,
    create_divida,
    create_investimento,
    create_sonho,
    criar_sessao,
    criar_usuario,
    current_user_id,
    delete_assinatura,
    delete_conta,
    delete_despesa_fixa,
    delete_divida,
    delete_investimento,
    delete_sonho,
    delete_transacao,
    encerrar_sessao,
    exportar_backup_completo,
    get_assinaturas,
    get_configuracoes,
    get_contas,
    get_despesas_fixas,
    get_dividas,
    get_investimentos,
    get_sonhos,
    get_transacoes,
    init_db,
    restaurar_backup_completo,
    update_transacao_pote,
    update_transacao_status,
    upsert_configuracoes,
    validar_sessao,
)
from logic import (
    adicionar_meses,
    aplicar_virada_mes,
    avaliar_decisao_compra,
    calcular_burn_rate_pequenos_gastos,
    calcular_mapa_carga_futura,
    calcular_oxigenio_financeiro,
    calcular_parcelamentos_ativos,
    calcular_potes_50_30_20,
    detetar_conta_no_texto,
    formatar_ano_mes_pt,
    gerar_insights_inteligentes,
    importar_fatura_csv,
    interpretar_input_magico,
    interpretar_lote_magico,
    obter_estado_guardiao,
    processar_mensagem_aria,
    registar_despesa,
    simular_resgate_dividas,
    status_fechamento_cartao,
    status_virada_mes,
)

init_db(seed_if_empty=False)

ARIA_ENV = os.environ.get("ARIA_ENV", "development").lower()
IS_PROD = ARIA_ENV == "production"
COOKIE_SECURE = os.environ.get("ARIA_COOKIE_SECURE", "true" if IS_PROD else "false").lower() == "true"
CORS_ORIGINS_RAW = os.environ.get("ARIA_CORS_ORIGINS", "*")
CORS_ORIGINS = [o.strip() for o in CORS_ORIGINS_RAW.split(",") if o.strip()]

app = FastAPI(title="Projeto Aria API", version="5.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Rate Limiter simples em memória (janela deslizante de 5 minutos, máx 15 tentativas por IP)
_auth_attempts: Dict[str, List[float]] = defaultdict(list)


def _check_rate_limit(ip: str, limit: int = 60, window_sec: int = 300) -> None:
    agora = time.time()
    recentes = [t for t in _auth_attempts[ip] if agora - t < window_sec]
    if len(recentes) >= limit:
        raise HTTPException(
            status_code=429,
            detail="Muitas tentativas de acesso. Aguarda alguns minutos antes de tentar novamente.",
        )
    recentes.append(agora)
    _auth_attempts[ip] = recentes


def _extrair_token(request: Request) -> Optional[str]:
    cookie_token = request.cookies.get("aria_session")
    if cookie_token:
        return cookie_token
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:].strip()
    return None


@app.middleware("http")
async def middleware_autenticacao(request: Request, call_next: Any) -> Any:
    """
    1. Protege todos os endpoints /api/* exceto /api/auth/*
    2. Isola o `usuario_id` no ContextVar para multi-tenancy seguro
    3. Adiciona cabeçalhos de segurança HTTP de produção
    """
    path = request.url.path
    ctx_token = None
    try:
        if path.startswith("/api/") and not path.startswith("/api/auth/"):
            token = _extrair_token(request)
            usuario = validar_sessao(token)
            if not usuario:
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Sessão expirada ou não autenticado. Faça login para continuar."},
                )
            ctx_token = current_user_id.set(int(usuario["id"]))

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response
    finally:
        if ctx_token is not None:
            current_user_id.reset(ctx_token)


@app.get("/health")
def healthcheck() -> Dict[str, Any]:
    """Healthcheck para servidores de produção (Render, Railway, Fly.io, Vercel)."""
    from db_setup import USE_POSTGRES
    return {
        "status": "ok",
        "version": "5.1.0",
        "env": ARIA_ENV,
        "multi_tenant": True,
        "database_engine": "postgresql" if USE_POSTGRES else "sqlite",
    }

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def obter_ip_rede_local() -> str:
    """Deteta o IP local da máquina na rede Wi-Fi para acesso via telemóvel."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


# =====================================================================
# MODELOS DE ENTRADA (PYDANTIC)
# =====================================================================

class DespesaMagicaIn(BaseModel):
    texto: str
    conta_id: int


class DespesaCompletaIn(BaseModel):
    valor: float
    descricao: str
    conta_id: int
    parcelas: int = 1
    categoria_pote: Optional[str] = None
    data_compra: Optional[str] = None


class ConfiguracoesIn(BaseModel):
    renda_mensal: float
    meta_economia: float
    banco_cofrinho: str
    limite_pequenos_gastos: float
    mascote_preferido: str = "🐱"
    nome_usuario: str = ""
    nome_mascote: str = "Aria"
    tom_voz: str = "amigavel"
    dia_pagamento: int = 5


class InvestimentoIn(BaseModel):
    tipo_ativo: str
    valor: float
    data: Optional[str] = None


class ContaIn(BaseModel):
    nome_banco: str
    tipo_conta: str
    limite_total: float
    dia_fechamento: int
    dia_vencimento: int


class AssinaturaIn(BaseModel):
    nome: str
    valor: float
    dia_cobranca: int = 5
    categoria_pote: str = "Lazer"


class DespesaFixaIn(BaseModel):
    nome: str
    valor: float
    dia_vencimento: int = 5
    categoria_pote: str = "Essenciais"


class ViradaMesIn(BaseModel):
    ano_mes: str
    incluir_assinaturas: bool = True


class DividaIn(BaseModel):
    nome: str
    valor_total: float
    juros_mensal: float
    parcela_minima: float
    valor_pago: float = 0.0


class AmortizarDividaIn(BaseModel):
    valor: float


class AnteciparParcelasIn(BaseModel):
    ids_pendentes: List[int]


class ChatAriaIn(BaseModel):
    mensagem: str
    conta_padrao_id: Optional[int] = None
    ano_mes: Optional[str] = None


class BackupImportIn(BaseModel):
    snapshot: Dict[str, Any]


class FirebaseSyncIn(BaseModel):
    project_id: str
    user_key: str = "principal"
    api_key: Optional[str] = None


class RegisterIn(BaseModel):
    nome: str
    email: str
    senha: str


class LoginIn(BaseModel):
    email: str
    senha: str


class ImportCsvIn(BaseModel):
    conteudo_csv: str
    conta_id: int


class SonhoIn(BaseModel):
    nome: str
    valor_meta: float
    valor_atual: float = 0.0
    aporte_mensal_previsto: float = 200.0
    icone: str = "🎯"


class AporteSonhoIn(BaseModel):
    valor: float


# =====================================================================
# ENDPOINTS DE AUTENTICAÇÃO (LOGIN, CADASTRO, SESSÃO E LOGOUT)
# =====================================================================

@app.get("/api/auth/me")
def auth_me(request: Request) -> Dict[str, Any]:
    token = _extrair_token(request)
    usuario = validar_sessao(token)
    return {
        "autenticado": usuario is not None,
        "tem_usuario": contar_usuarios() > 0,
        "usuario": usuario,
    }


@app.post("/api/auth/register")
def auth_register(payload: RegisterIn, request: Request, response: Response) -> Dict[str, Any]:
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)
    if len(payload.nome.strip()) < 2:
        raise HTTPException(status_code=400, detail="Informa o teu nome (mínimo 2 letras).")
    if "@" not in payload.email or "." not in payload.email:
        raise HTTPException(status_code=400, detail="Informa um e-mail válido.")
    if len(payload.senha) < 6:
        raise HTTPException(status_code=400, detail="A senha precisa ter pelo menos 6 caracteres.")
    try:
        usuario = criar_usuario(payload.nome, payload.email, payload.senha)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    token = criar_sessao(usuario["id"])
    response.set_cookie(
        key="aria_session",
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=60 * 60 * 24 * 30,
    )
    return {"sucesso": True, "usuario": usuario}


@app.post("/api/auth/login")
def auth_login(payload: LoginIn, request: Request, response: Response) -> Dict[str, Any]:
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)
    usuario = autenticar_usuario(payload.email, payload.senha)
    if not usuario:
        raise HTTPException(status_code=401, detail="E-mail ou senha incorretos.")

    token = criar_sessao(usuario["id"])
    response.set_cookie(
        key="aria_session",
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=60 * 60 * 24 * 30,
    )
    return {"sucesso": True, "usuario": usuario}


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> Dict[str, Any]:
    token = _extrair_token(request)
    encerrar_sessao(token)
    response.delete_cookie("aria_session")
    return {"sucesso": True}


@app.post("/api/auth/guest")
def auth_guest(request: Request, response: Response) -> Dict[str, Any]:
    """Cria uma conta isolada de visitante em 1 clique para testes sem fricção."""
    import secrets as _sec

    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(client_ip)

    tag = _sec.token_hex(4)
    email = f"visitante_{tag}@aria.app"
    senha = _sec.token_urlsafe(12)
    usuario = criar_usuario("Visitante", email, senha)

    # Popula exemplos leves apenas no Modo Convidado (contas reais sempre nascem 100% limpas)
    tok = current_user_id.set(usuario["id"])
    try:
        upsert_configuracoes(
            renda_mensal=4200.0,
            meta_economia=20.0,
            banco_cofrinho="Caixinha Nubank ✨",
            limite_pequenos_gastos=380.0,
            mascote_preferido="🐱",
            nome_usuario="Visitante",
            nome_mascote="Aria",
            tom_voz="amigavel",
            dia_pagamento=5,
        )
        if len(get_contas()) < 2:
            create_conta("Nubank (Roxinho) 💜", "Crédito", 2800.0, 20, 27)
            create_conta("Banco Inter 🧡", "Crédito", 1900.0, 10, 17)
        if not get_despesas_fixas():
            create_despesa_fixa("Aluguel + Condomínio 🏠", 1150.0, 5, "Essenciais")
            create_despesa_fixa("Supermercado Mensal 🛒", 480.0, 6, "Essenciais")
            create_despesa_fixa("Luz + Internet ⚡", 145.0, 10, "Essenciais")
        if not get_dividas():
            create_divida("Cartão Antigo 🔥", 1200.0, 11.5, 160.0, 200.0)
            create_divida("Empréstimo Pessoal 🏦", 2100.0, 4.0, 210.0, 300.0)
        if not get_assinaturas():
            create_assinatura("Netflix 🎬", 44.90, 15, "Lazer")
            create_assinatura("Spotify 🎵", 21.90, 18, "Lazer")
        if not get_sonhos():
            create_sonho("Reserva da Paz", 2000.0, 400.0, 300.0, "🛡️")
            create_sonho("Viagem dos Sonhos", 1800.0, 150.0, 200.0, "✈️")
    finally:
        current_user_id.reset(tok)

    token = criar_sessao(usuario["id"], nome=usuario["nome"], email=usuario["email"])
    response.set_cookie(
        key="aria_session",
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=60 * 60 * 24 * 30,
    )
    return {"sucesso": True, "usuario": usuario}


# =====================================================================
# ENDPOINTS PRINCIPAIS
# =====================================================================

@app.get("/api/dashboard")
def obter_dashboard(
    ano_mes: Optional[str] = Query(default=None),
    orcamento_dividas: float = Query(default=800.0),
    estrategia_dividas: str = Query(default="avalanche"),
) -> Dict[str, Any]:
    """Retorna todo o estado financeiro calculado em tempo real para o mês selecionado."""
    hoje = date.today()
    ano_mes_atual = hoje.strftime("%Y-%m")
    if not ano_mes:
        ano_mes = ano_mes_atual

    cfg = get_configuracoes()
    contas_raw = get_contas()
    contas = [
        {**c, "fechamento_info": status_fechamento_cartao(c, hoje)}
        for c in contas_raw
    ]

    oxigenio = calcular_oxigenio_financeiro(ano_mes)
    burn_rate = calcular_burn_rate_pequenos_gastos(ano_mes)
    potes = calcular_potes_50_30_20(ano_mes)
    guardiao = obter_estado_guardiao(
        oxigenio=oxigenio,
        burn_rate=burn_rate,
        potes=potes,
        mascote_base=cfg.get("mascote_preferido", "🐱"),
    )
    mapa_carga = calcular_mapa_carga_futura(meses_horizonte=6)
    parcelamentos_ativos = calcular_parcelamentos_ativos()
    insights = gerar_insights_inteligentes(ano_mes)
    virada = status_virada_mes(ano_mes)
    resgate = simular_resgate_dividas(
        orcamento_mensal=orcamento_dividas,
        estrategia=estrategia_dividas,
    )
    assinaturas = get_assinaturas()
    custo_anual_assinaturas = round(sum(float(a["valor"]) * 12 for a in assinaturas), 2)
    custo_mensal_assinaturas = round(sum(float(a["valor"]) for a in assinaturas), 2)

    transacoes = get_transacoes(ano_mes=ano_mes)
    investimentos = get_investimentos(ano_mes=ano_mes)

    # Enriquecer Sonhos com progresso e mês previsto de conquista
    import math as _math
    sonhos_enriquecidos = []
    for s in get_sonhos():
        meta_v = max(1.0, float(s["valor_meta"]))
        atual_v = float(s["valor_atual"])
        aporte_v = max(10.0, float(s["aporte_mensal_previsto"]))
        falta_v = max(0.0, round(meta_v - atual_v, 2))
        pct_v = min(100.0, round((atual_v / meta_v) * 100, 1))
        meses_v = int(_math.ceil(falta_v / aporte_v)) if falta_v > 0 else 0
        mes_conq = (
            formatar_ano_mes_pt(adicionar_meses(hoje.replace(day=1), meses_v).strftime("%Y-%m"))
            if meses_v > 0
            else "Conquistado! 🏆"
        )
        sonhos_enriquecidos.append({
            **s,
            "falta": falta_v,
            "progresso_pct": pct_v,
            "meses_restantes": meses_v,
            "mes_conquista": mes_conq,
        })

    opcoes_meses = [
        {
            "valor": adicionar_meses(hoje.replace(day=1), offset).strftime("%Y-%m"),
            "label": formatar_ano_mes_pt(adicionar_meses(hoje.replace(day=1), offset).strftime("%Y-%m")),
            "atual": adicionar_meses(hoje.replace(day=1), offset).strftime("%Y-%m") == ano_mes_atual,
        }
        for offset in range(-1, 7)
    ]

    ip_lan = obter_ip_rede_local()

    return {
        "ano_mes": ano_mes,
        "label_mes": formatar_ano_mes_pt(ano_mes),
        "opcoes_meses": opcoes_meses,
        "configuracoes": cfg,
        "contas": contas,
        "oxigenio": oxigenio,
        "burn_rate": burn_rate,
        "potes": potes,
        "guardiao": guardiao,
        "insights": insights,
        "virada_mes": virada,
        "resgate_dividas": resgate,
        "sync_info": {
            "lan_url": f"http://{ip_lan}:8501",
            "ip_lan": ip_lan,
        },
        "mapa_carga": mapa_carga,
        "parcelamentos_ativos": parcelamentos_ativos,
        "assinaturas": {
            "itens": assinaturas,
            "custo_mensal": custo_mensal_assinaturas,
            "custo_anual": custo_anual_assinaturas,
        },
        "transacoes": transacoes,
        "investimentos": investimentos,
        "sonhos": sonhos_enriquecidos,
    }


@app.get("/api/preview-magico")
def preview_magico(texto: str = Query(default="")) -> Dict[str, Any]:
    lote = interpretar_lote_magico(texto)
    if not lote:
        return {"valido": False, "parsed": None, "lote": []}
    total_lote = round(sum(i["valor"] for i in lote), 2)
    return {
        "valido": True,
        "parsed": lote[0],
        "lote": lote,
        "qtd_itens": len(lote),
        "total_lote": total_lote,
    }


@app.post("/api/despesa-magica")
def criar_despesa_magica(payload: DespesaMagicaIn) -> Dict[str, Any]:
    contas = get_contas()
    conta_final_id, texto_limpo = detetar_conta_no_texto(payload.texto, contas, payload.conta_id)
    lote = interpretar_lote_magico(texto_limpo)
    if not lote:
        raise HTTPException(status_code=400, detail="Informe um valor e uma descrição (ex: '25 uber').")

    resultados = []
    for item in lote:
        res = registar_despesa(
            valor_total=item["valor"],
            descricao=item["descricao"],
            conta_id=conta_final_id or payload.conta_id,
            parcelas=item["parcelas"],
            data_compra=date.today(),
            categoria_pote=item["categoria_pote"],
        )
        resultados.append(res)

    return {
        "sucesso": True,
        "qtd_lancada": len(lote),
        "parsed": lote[0],
        "lote": lote,
        "resultado": resultados[0],
    }


@app.post("/api/despesa")
def criar_despesa_completa(payload: DespesaCompletaIn) -> Dict[str, Any]:
    dt = (
        datetime.strptime(payload.data_compra, "%Y-%m-%d").date()
        if payload.data_compra
        else date.today()
    )
    pote = None if (not payload.categoria_pote or payload.categoria_pote == "Automático") else payload.categoria_pote
    res = registar_despesa(
        valor_total=payload.valor,
        descricao=payload.descricao,
        conta_id=payload.conta_id,
        parcelas=payload.parcelas,
        data_compra=dt,
        categoria_pote=pote,
    )
    return {"sucesso": True, "resultado": res}


@app.post("/api/aria/chat")
def conversar_com_aria(payload: ChatAriaIn) -> Dict[str, Any]:
    return processar_mensagem_aria(
        mensagem=payload.mensagem,
        conta_padrao_id=payload.conta_padrao_id,
        ano_mes=payload.ano_mes,
    )


# =====================================================================
# ENDPOINTS #2: VIRADA DO MÊS & CONTAS FIXAS
# =====================================================================

@app.post("/api/virar-mes")
def executar_virada_mes(payload: ViradaMesIn) -> Dict[str, Any]:
    res = aplicar_virada_mes(
        ano_mes=payload.ano_mes,
        incluir_assinaturas=payload.incluir_assinaturas,
    )
    return {"sucesso": True, **res}


@app.post("/api/despesas-fixas")
def adicionar_despesa_fixa(payload: DespesaFixaIn) -> Dict[str, Any]:
    fid = create_despesa_fixa(
        nome=payload.nome,
        valor=payload.valor,
        dia_vencimento=payload.dia_vencimento,
        categoria_pote=payload.categoria_pote,
    )
    return {"sucesso": True, "id": fid}


@app.delete("/api/despesas-fixas/{fixa_id}")
def remover_despesa_fixa(fixa_id: int) -> Dict[str, Any]:
    delete_despesa_fixa(fixa_id)
    return {"sucesso": True}


# =====================================================================
# ENDPOINTS #3: MODO RESGATE DE DÍVIDAS (AVALANCHE / BOLA DE NEVE)
# =====================================================================

@app.get("/api/dividas/plano")
def obter_plano_resgate(
    orcamento: float = Query(default=800.0),
    estrategia: str = Query(default="avalanche"),
) -> Dict[str, Any]:
    return simular_resgate_dividas(orcamento_mensal=orcamento, estrategia=estrategia)


@app.post("/api/dividas")
def adicionar_divida(payload: DividaIn) -> Dict[str, Any]:
    did = create_divida(
        nome=payload.nome,
        valor_total=payload.valor_total,
        juros_mensal=payload.juros_mensal,
        parcela_minima=payload.parcela_minima,
        valor_pago=payload.valor_pago,
    )
    return {"sucesso": True, "id": did}


@app.post("/api/dividas/{divida_id}/amortizar")
def pagar_parte_divida(divida_id: int, payload: AmortizarDividaIn) -> Dict[str, Any]:
    atualizada = amortizar_divida(divida_id, payload.valor)
    if not atualizada:
        raise HTTPException(status_code=404, detail="Dívida não encontrada.")
    return {"sucesso": True, "divida": atualizada}


@app.delete("/api/dividas/{divida_id}")
def remover_divida(divida_id: int) -> Dict[str, Any]:
    delete_divida(divida_id)
    return {"sucesso": True}


# =====================================================================
# ENDPOINTS #5: SINCRONIZAÇÃO NA NUVEM (BACKUP JSON & FIREBASE REST)
# =====================================================================

@app.get("/api/sync/export")
def exportar_dados_sync() -> Dict[str, Any]:
    return exportar_backup_completo()


@app.post("/api/sync/import")
def importar_dados_sync(payload: BackupImportIn) -> Dict[str, Any]:
    try:
        contagens = restaurar_backup_completo(payload.snapshot)
        return {"sucesso": True, "contagens": contagens}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/sync/firebase/push")
def sync_firebase_push(payload: FirebaseSyncIn) -> Dict[str, Any]:
    """Envia o snapshot completo da Aria para um documento no Cloud Firestore (REST API)."""
    snapshot = exportar_backup_completo()
    url = (
        f"https://firestore.googleapis.com/v1/projects/{payload.project_id.strip()}"
        f"/databases/(default)/documents/aria_backups/{payload.user_key.strip()}"
    )
    if payload.api_key:
        url += f"?key={payload.api_key.strip()}"

    body = {
        "fields": {
            "versao": {"stringValue": snapshot["versao"]},
            "exportado_em": {"stringValue": snapshot["exportado_em"]},
            "snapshot_json": {"stringValue": json.dumps(snapshot, ensure_ascii=False)},
        }
    }
    try:
        resp = requests.patch(url, json=body, timeout=10)
        if resp.status_code not in (200, 201):
            raise HTTPException(status_code=400, detail=f"Erro Firebase ({resp.status_code}): {resp.text[:180]}")
        return {"sucesso": True, "exportado_em": snapshot["exportado_em"]}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao conectar ao Firebase: {exc}")


@app.post("/api/sync/firebase/pull")
def sync_firebase_pull(payload: FirebaseSyncIn) -> Dict[str, Any]:
    """Baixa e restaura o snapshot salvo no Cloud Firestore (REST API)."""
    url = (
        f"https://firestore.googleapis.com/v1/projects/{payload.project_id.strip()}"
        f"/databases/(default)/documents/aria_backups/{payload.user_key.strip()}"
    )
    if payload.api_key:
        url += f"?key={payload.api_key.strip()}"

    try:
        resp = requests.get(url, timeout=10)
        if resp.status_code != 200:
            raise HTTPException(status_code=400, detail=f"Backup não encontrado no Firebase ({resp.status_code}).")
        fields = resp.json().get("fields", {})
        raw_json = fields.get("snapshot_json", {}).get("stringValue")
        if not raw_json:
            raise HTTPException(status_code=400, detail="Documento Firebase sem dados válidos.")
        snapshot = json.loads(raw_json)
        contagens = restaurar_backup_completo(snapshot)
        return {"sucesso": True, "contagens": contagens, "exportado_em": snapshot.get("exportado_em")}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Falha ao baixar do Firebase: {exc}")


# =====================================================================
# ENDPOINTS DE GESTÃO (PARCELAS, ASSINATURAS, TRANSAÇÕES, CONTAS)
# =====================================================================

@app.post("/api/parcelamentos/antecipar")
def antecipar_parcelas(payload: AnteciparParcelasIn) -> Dict[str, Any]:
    qtd = 0
    for tid in payload.ids_pendentes:
        update_transacao_status(tid, "Pago")
        qtd += 1
    return {"sucesso": True, "parcelas_quitadas": qtd}


@app.post("/api/assinaturas")
def criar_nova_assinatura(payload: AssinaturaIn) -> Dict[str, Any]:
    aid = create_assinatura(
        nome=payload.nome,
        valor=payload.valor,
        dia_cobranca=payload.dia_cobranca,
        categoria_pote=payload.categoria_pote,
    )
    return {"sucesso": True, "id": aid}


@app.delete("/api/assinaturas/{assinatura_id}")
def cancelar_assinatura(assinatura_id: int) -> Dict[str, Any]:
    delete_assinatura(assinatura_id)
    return {"sucesso": True}


@app.post("/api/transacoes/{transacao_id}/pagar")
def pagar_transacao(transacao_id: int) -> Dict[str, Any]:
    update_transacao_status(transacao_id, "Pago")
    return {"sucesso": True}


@app.post("/api/transacoes/{transacao_id}/pote")
def alternar_pote_transacao(transacao_id: int, novo_pote: str = Query(...)) -> Dict[str, Any]:
    update_transacao_pote(transacao_id, novo_pote)
    return {"sucesso": True, "novo_pote": novo_pote}


@app.post("/api/fatura/pagar-mes")
def pagar_fatura_mes(ano_mes: str = Query(...)) -> Dict[str, Any]:
    transacoes = get_transacoes(ano_mes=ano_mes)
    qtd = 0
    for t in transacoes:
        if t["status"] == "Pendente":
            update_transacao_status(t["id"], "Pago")
            qtd += 1
    return {"sucesso": True, "itens_pagos": qtd}


@app.post("/api/fatura/importar-csv")
def api_importar_fatura_csv(payload: ImportCsvIn) -> Dict[str, Any]:
    try:
        res = importar_fatura_csv(payload.conteudo_csv, payload.conta_id)
        return {"sucesso": True, **res}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/transacoes/{transacao_id}")
def remover_transacao(transacao_id: int) -> Dict[str, Any]:
    delete_transacao(transacao_id)
    return {"sucesso": True}


@app.post("/api/investimentos")
def adicionar_investimento(payload: InvestimentoIn) -> Dict[str, Any]:
    dt = payload.data or date.today().strftime("%Y-%m-%d")
    inv_id = create_investimento(payload.tipo_ativo, payload.valor, dt)
    return {"sucesso": True, "id": inv_id}


@app.delete("/api/investimentos/{inv_id}")
def remover_investimento(inv_id: int) -> Dict[str, Any]:
    delete_investimento(inv_id)
    return {"sucesso": True}


@app.post("/api/sonhos")
def api_criar_sonho(payload: SonhoIn) -> Dict[str, Any]:
    sid = create_sonho(
        nome=payload.nome,
        valor_meta=payload.valor_meta,
        valor_atual=payload.valor_atual,
        aporte_mensal_previsto=payload.aporte_mensal_previsto,
        icone=payload.icone,
    )
    return {"sucesso": True, "id": sid}


@app.post("/api/sonhos/{sonho_id}/aportar")
def api_aportar_sonho(sonho_id: int, payload: AporteSonhoIn) -> Dict[str, Any]:
    atualizado = aportar_sonho(sonho_id, payload.valor)
    if not atualizado:
        raise HTTPException(status_code=404, detail="Sonho não encontrado.")
    return {"sucesso": True, "sonho": atualizado}


@app.delete("/api/sonhos/{sonho_id}")
def api_remover_sonho(sonho_id: int) -> Dict[str, Any]:
    delete_sonho(sonho_id)
    return {"sucesso": True}


@app.post("/api/contas")
def adicionar_conta(payload: ContaIn) -> Dict[str, Any]:
    cid = create_conta(
        nome_banco=payload.nome_banco,
        tipo_conta=payload.tipo_conta,
        limite_total=payload.limite_total,
        dia_fechamento=payload.dia_fechamento,
        dia_vencimento=payload.dia_vencimento,
    )
    return {"sucesso": True, "id": cid}


@app.delete("/api/contas/{conta_id}")
def remover_conta(conta_id: int) -> Dict[str, Any]:
    delete_conta(conta_id)
    return {"sucesso": True}


@app.post("/api/configuracoes")
def salvar_configuracoes(payload: ConfiguracoesIn) -> Dict[str, Any]:
    upsert_configuracoes(
        renda_mensal=payload.renda_mensal,
        meta_economia=payload.meta_economia,
        banco_cofrinho=payload.banco_cofrinho,
        limite_pequenos_gastos=payload.limite_pequenos_gastos,
        mascote_preferido=payload.mascote_preferido,
        nome_usuario=payload.nome_usuario,
        nome_mascote=payload.nome_mascote,
        tom_voz=payload.tom_voz,
        dia_pagamento=payload.dia_pagamento,
    )
    return {"sucesso": True}


@app.get("/manifest.json")
def servir_manifest() -> Any:
    return FileResponse(os.path.join(WEB_DIR, "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
def servir_service_worker() -> Any:
    return FileResponse(
        os.path.join(WEB_DIR, "sw.js"),
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )


@app.get("/icon-192.png")
def servir_icon_192() -> Any:
    return FileResponse(os.path.join(WEB_DIR, "icon-192.png"), media_type="image/png")


@app.get("/icon-512.png")
def servir_icon_512() -> Any:
    return FileResponse(os.path.join(WEB_DIR, "icon-512.png"), media_type="image/png")


@app.get("/logo-light.png")
def servir_logo_light() -> Any:
    return FileResponse(os.path.join(WEB_DIR, "logo-light.png"), media_type="image/png")


@app.get("/logo-dark.png")
def servir_logo_dark() -> Any:
    return FileResponse(os.path.join(WEB_DIR, "logo-dark.png"), media_type="image/png")


@app.get("/", response_class=HTMLResponse)
def servir_frontend() -> Any:
    index_path = os.path.join(WEB_DIR, "index.html")
    return FileResponse(index_path)
