"""
Módulo de Configuração da Base de Dados (SQLite Multi-Utilizador) e Operações CRUD — Projeto Aria.
Suporta isolamento completo por `usuario_id` via ContextVar (async-safe para FastAPI/Uvicorn)
e caminho configurável via variável de ambiente `ARIA_DB_PATH` para deploy em nuvem.
"""

import base64
import contextvars
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = (
    "/tmp/aria_financas.db"
    if os.environ.get("VERCEL")
    else os.path.join(os.path.dirname(os.path.abspath(__file__)), "aria_financas.db")
)
DB_PATH = os.environ.get("ARIA_DB_PATH", DEFAULT_DB_PATH)
DATABASE_URL = (
    os.environ.get("DATABASE_URL")
    or os.environ.get("POSTGRES_URL")
    or os.environ.get("POSTGRES_PRISMA_URL")
    or ""
).strip()
USE_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))
AUTH_SECRET = os.environ.get("ARIA_SECRET_KEY", "aria-v5-serverless-hmac-secret-2026")

# ContextVar async-safe que isola cada requisição HTTP ao seu `usuario_id`
current_user_id: contextvars.ContextVar[int] = contextvars.ContextVar("current_user_id", default=1)


def get_active_user_id() -> int:
    return int(current_user_id.get())


class _PgCursorWrapper:
    """Adapta queries SQLite para PostgreSQL (Neon/Supabase) de forma transparente."""

    def __init__(self, pg_cursor: Any) -> None:
        self._cur = pg_cursor
        self.lastrowid: Optional[int] = None

    @staticmethod
    def _translate_sql(sql: str) -> str:
        s = sql.strip()
        # Substitui placeholders '?' por '%s'
        s = s.replace("?", "%s")
        # DDL: AUTOINCREMENT -> SERIAL
        s = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "SERIAL PRIMARY KEY", s, flags=re.IGNORECASE)
        # INSERT OR IGNORE -> ON CONFLICT DO NOTHING
        if re.match(r"INSERT\s+OR\s+IGNORE\s+INTO", s, flags=re.IGNORECASE):
            s = re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", s, flags=re.IGNORECASE)
            s = s.rstrip(";") + " ON CONFLICT DO NOTHING;"
        # INSERT OR REPLACE INTO viradas_mes
        if re.match(r"INSERT\s+OR\s+REPLACE\s+INTO\s+viradas_mes", s, flags=re.IGNORECASE):
            s = (
                "INSERT INTO viradas_mes (usuario_id, ano_mes, aplicado_em) VALUES (%s, %s, %s) "
                "ON CONFLICT (usuario_id, ano_mes) DO UPDATE SET aplicado_em = EXCLUDED.aplicado_em;"
            )
        # INSERT OR REPLACE INTO sessoes
        if re.match(r"INSERT\s+OR\s+REPLACE\s+INTO\s+sessoes", s, flags=re.IGNORECASE):
            s = (
                "INSERT INTO sessoes (token, usuario_id, criado_em, expira_em) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (token) DO UPDATE SET usuario_id = EXCLUDED.usuario_id, expira_em = EXCLUDED.expira_em;"
            )
        return s

    def execute(self, sql: str, params: Any = None) -> "_PgCursorWrapper":
        s_clean = sql.strip()
        if s_clean.upper().startswith("PRAGMA"):
            return self
        pg_sql = self._translate_sql(s_clean)
        wants_id = (
            pg_sql.upper().startswith("INSERT INTO")
            and "RETURNING" not in pg_sql.upper()
            and "ON CONFLICT" not in pg_sql.upper()
            and not any(
                tb in pg_sql.lower()
                for tb in ("into sessoes", "into viradas_mes")
            )
        )
        if wants_id:
            pg_sql = pg_sql.rstrip(";") + " RETURNING id;"
        self._cur.execute(pg_sql, params or ())
        if wants_id:
            row = self._cur.fetchone()
            if row and "id" in row:
                self.lastrowid = int(row["id"])
        return self

    def fetchone(self) -> Any:
        return self._cur.fetchone()

    def fetchall(self) -> List[Any]:
        return self._cur.fetchall()


class _PgConnectionWrapper:
    """Wrapper de conexão PostgreSQL com a mesma interface de sqlite3.Connection."""

    def __init__(self, pg_conn: Any) -> None:
        self._conn = pg_conn

    def cursor(self) -> _PgCursorWrapper:
        import psycopg2.extras
        return _PgCursorWrapper(self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor))

    def execute(self, sql: str, params: Any = None) -> _PgCursorWrapper:
        cur = self.cursor()
        return cur.execute(sql, params)

    def commit(self) -> None:
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()


def get_connection() -> Any:
    """Retorna conexão PostgreSQL (se DATABASE_URL estiver configurada) ou SQLite local."""
    if USE_POSTGRES:
        import psycopg2
        conn = psycopg2.connect(DATABASE_URL)
        return _PgConnectionWrapper(conn)

    db_dir = os.path.dirname(os.path.abspath(DB_PATH))
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def _add_column_if_missing(cursor: Any, table: str, column: str, definition: str) -> None:
    if USE_POSTGRES:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition};")
        return
    cols = {row["name"] for row in cursor.execute(f"PRAGMA table_info({table});").fetchall()}
    if column not in cols:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition};")


def init_db(seed_if_empty: bool = True) -> None:
    """Cria/migra todas as tabelas com suporte multi-utilizador (`usuario_id`)."""
    conn = get_connection()
    cursor = conn.cursor()

    # 1. Tabela usuarios
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS usuarios (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            senha_hash TEXT NOT NULL,
            criado_em TEXT NOT NULL
        );
        """
    )

    # 2. Tabela sessoes
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS sessoes (
            token TEXT PRIMARY KEY,
            usuario_id INTEGER NOT NULL,
            criado_em TEXT NOT NULL,
            expira_em TEXT NOT NULL,
            FOREIGN KEY (usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE
        );
        """
    )

    # 3. Tabela configuracoes (1 linha por usuario_id)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS configuracoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL DEFAULT 1,
            nome_usuario TEXT NOT NULL DEFAULT '',
            nome_mascote TEXT NOT NULL DEFAULT 'Aria',
            tom_voz TEXT NOT NULL DEFAULT 'amigavel',
            dia_pagamento INTEGER NOT NULL DEFAULT 5,
            renda_mensal REAL NOT NULL DEFAULT 3500.0,
            meta_economia REAL NOT NULL DEFAULT 20.0,
            banco_cofrinho TEXT NOT NULL DEFAULT 'Caixinha Nubank ✨',
            limite_pequenos_gastos REAL NOT NULL DEFAULT 350.0,
            mascote_preferido TEXT NOT NULL DEFAULT '🐱'
        );
        """
    )
    # Migração segura caso a tabela antiga tenha CHECK (id = 1) (apenas SQLite legado)
    tbl_sql = None
    if not USE_POSTGRES:
        tbl_sql = cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='configuracoes';"
        ).fetchone()
    if tbl_sql and "CHECK (id = 1)" in (tbl_sql["sql"] or ""):
        old_rows = [dict(r) for r in cursor.execute("SELECT * FROM configuracoes;").fetchall()]
        cursor.execute("ALTER TABLE configuracoes RENAME TO configuracoes_old;")
        cursor.execute(
            """
            CREATE TABLE configuracoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario_id INTEGER NOT NULL UNIQUE,
                nome_usuario TEXT NOT NULL DEFAULT '',
                nome_mascote TEXT NOT NULL DEFAULT 'Aria',
                tom_voz TEXT NOT NULL DEFAULT 'amigavel',
                dia_pagamento INTEGER NOT NULL DEFAULT 5,
                renda_mensal REAL NOT NULL DEFAULT 3500.0,
                meta_economia REAL NOT NULL DEFAULT 20.0,
                banco_cofrinho TEXT NOT NULL DEFAULT 'Caixinha Nubank ✨',
                limite_pequenos_gastos REAL NOT NULL DEFAULT 350.0,
                mascote_preferido TEXT NOT NULL DEFAULT '🐱'
            );
            """
        )
        for r in old_rows:
            cursor.execute(
                """
                INSERT OR IGNORE INTO configuracoes (
                    usuario_id, nome_usuario, nome_mascote, tom_voz, dia_pagamento,
                    renda_mensal, meta_economia, banco_cofrinho, limite_pequenos_gastos, mascote_preferido
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    1,
                    r.get("nome_usuario", ""),
                    r.get("nome_mascote", "Aria"),
                    r.get("tom_voz", "amigavel"),
                    r.get("dia_pagamento", 5),
                    r.get("renda_mensal", 3500.0),
                    r.get("meta_economia", 20.0),
                    r.get("banco_cofrinho", "Caixinha Nubank ✨"),
                    r.get("limite_pequenos_gastos", 350.0),
                    r.get("mascote_preferido", "🐱"),
                ),
            )
        cursor.execute("DROP TABLE configuracoes_old;")
    else:
        _add_column_if_missing(cursor, "configuracoes", "usuario_id", "INTEGER NOT NULL DEFAULT 1")
        _add_column_if_missing(cursor, "configuracoes", "nome_usuario", "TEXT NOT NULL DEFAULT ''")
        _add_column_if_missing(cursor, "configuracoes", "nome_mascote", "TEXT NOT NULL DEFAULT 'Aria'")
        _add_column_if_missing(cursor, "configuracoes", "tom_voz", "TEXT NOT NULL DEFAULT 'amigavel'")
        _add_column_if_missing(cursor, "configuracoes", "dia_pagamento", "INTEGER NOT NULL DEFAULT 5")
        cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_cfg_usuario ON configuracoes(usuario_id);")

    # 4. Tabela contas
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS contas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL DEFAULT 1,
            nome_banco TEXT NOT NULL,
            tipo_conta TEXT NOT NULL CHECK (tipo_conta IN ('Corrente', 'Crédito')),
            limite_total REAL NOT NULL DEFAULT 0.0,
            dia_fechamento INTEGER NOT NULL DEFAULT 1,
            dia_vencimento INTEGER NOT NULL DEFAULT 10
        );
        """
    )
    _add_column_if_missing(cursor, "contas", "usuario_id", "INTEGER NOT NULL DEFAULT 1")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_contas_user ON contas(usuario_id);")

    # 5. Tabela transacoes
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS transacoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL DEFAULT 1,
            data TEXT NOT NULL,
            valor REAL NOT NULL,
            descricao TEXT NOT NULL,
            categoria_pote TEXT NOT NULL DEFAULT 'Lazer' CHECK (categoria_pote IN ('Essenciais', 'Lazer', 'Futuro')),
            metodo_pagamento TEXT NOT NULL,
            conta_id INTEGER,
            status TEXT NOT NULL CHECK (status IN ('Pago', 'Pendente')),
            FOREIGN KEY (conta_id) REFERENCES contas (id) ON DELETE SET NULL
        );
        """
    )
    _add_column_if_missing(cursor, "transacoes", "usuario_id", "INTEGER NOT NULL DEFAULT 1")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_transacoes_user_data ON transacoes(usuario_id, data);")

    # 6. Tabela investimentos
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS investimentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL DEFAULT 1,
            tipo_ativo TEXT NOT NULL,
            valor REAL NOT NULL,
            data TEXT NOT NULL
        );
        """
    )
    _add_column_if_missing(cursor, "investimentos", "usuario_id", "INTEGER NOT NULL DEFAULT 1")

    # 7. Tabela assinaturas_recorrentes
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS assinaturas_recorrentes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL DEFAULT 1,
            nome TEXT NOT NULL,
            valor REAL NOT NULL,
            dia_cobranca INTEGER NOT NULL DEFAULT 5,
            categoria_pote TEXT NOT NULL DEFAULT 'Lazer' CHECK (categoria_pote IN ('Essenciais', 'Lazer', 'Futuro')),
            ativa INTEGER NOT NULL DEFAULT 1
        );
        """
    )
    _add_column_if_missing(cursor, "assinaturas_recorrentes", "usuario_id", "INTEGER NOT NULL DEFAULT 1")

    # 8. Tabela despesas_fixas
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS despesas_fixas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL DEFAULT 1,
            nome TEXT NOT NULL,
            valor REAL NOT NULL,
            dia_vencimento INTEGER NOT NULL DEFAULT 5,
            categoria_pote TEXT NOT NULL DEFAULT 'Essenciais' CHECK (categoria_pote IN ('Essenciais', 'Lazer', 'Futuro')),
            ativa INTEGER NOT NULL DEFAULT 1
        );
        """
    )
    _add_column_if_missing(cursor, "despesas_fixas", "usuario_id", "INTEGER NOT NULL DEFAULT 1")

    # 9. Tabela viradas_mes (isolada por usuario_id + ano_mes)
    vir_sql = None
    if not USE_POSTGRES:
        vir_sql = cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='viradas_mes';"
        ).fetchone()
    if vir_sql and "usuario_id" not in (vir_sql["sql"] or ""):
        old_v = [dict(r) for r in cursor.execute("SELECT * FROM viradas_mes;").fetchall()]
        cursor.execute("ALTER TABLE viradas_mes RENAME TO viradas_mes_old;")
        cursor.execute(
            """
            CREATE TABLE viradas_mes (
                usuario_id INTEGER NOT NULL DEFAULT 1,
                ano_mes TEXT NOT NULL,
                aplicado_em TEXT NOT NULL,
                PRIMARY KEY (usuario_id, ano_mes)
            );
            """
        )
        for r in old_v:
            cursor.execute(
                "INSERT OR IGNORE INTO viradas_mes (usuario_id, ano_mes, aplicado_em) VALUES (1, ?, ?);",
                (r["ano_mes"], r["aplicado_em"]),
            )
        cursor.execute("DROP TABLE viradas_mes_old;")
    else:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS viradas_mes (
                usuario_id INTEGER NOT NULL DEFAULT 1,
                ano_mes TEXT NOT NULL,
                aplicado_em TEXT NOT NULL,
                PRIMARY KEY (usuario_id, ano_mes)
            );
            """
        )

    # 10. Tabela dividas
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS dividas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL DEFAULT 1,
            nome TEXT NOT NULL,
            valor_total REAL NOT NULL,
            valor_pago REAL NOT NULL DEFAULT 0.0,
            juros_mensal REAL NOT NULL DEFAULT 5.0,
            parcela_minima REAL NOT NULL DEFAULT 100.0,
            status TEXT NOT NULL DEFAULT 'Ativa' CHECK (status IN ('Ativa', 'Quitada'))
        );
        """
    )
    _add_column_if_missing(cursor, "dividas", "usuario_id", "INTEGER NOT NULL DEFAULT 1")

    # 11. Tabela sonhos (Cofrinho de Sonhos — Múltiplas Metas com Prazo)
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS sonhos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario_id INTEGER NOT NULL DEFAULT 1,
            nome TEXT NOT NULL,
            icone TEXT NOT NULL DEFAULT '🎯',
            valor_meta REAL NOT NULL,
            valor_atual REAL NOT NULL DEFAULT 0.0,
            aporte_mensal_previsto REAL NOT NULL DEFAULT 200.0,
            criado_em TEXT NOT NULL
        );
        """
    )
    _add_column_if_missing(cursor, "sonhos", "usuario_id", "INTEGER NOT NULL DEFAULT 1")

    conn.commit()
    conn.close()

    if seed_if_empty:
        seed_initial_data(usuario_id=1)


# =====================================================================
# CRUD: CONFIGURAÇÕES (POR USUÁRIO)
# =====================================================================

def get_configuracoes() -> Dict[str, Any]:
    uid = get_active_user_id()
    conn = get_connection()
    row = conn.execute("SELECT * FROM configuracoes WHERE usuario_id = ?;", (uid,)).fetchone()
    conn.close()
    if row:
        d = dict(row)
        d.setdefault("nome_usuario", "")
        d.setdefault("nome_mascote", "Aria")
        d.setdefault("tom_voz", "amigavel")
        d.setdefault("dia_pagamento", 5)
        return d
    return {
        "usuario_id": uid,
        "nome_usuario": "",
        "nome_mascote": "Aria",
        "tom_voz": "amigavel",
        "dia_pagamento": 5,
        "renda_mensal": 3500.0,
        "meta_economia": 20.0,
        "banco_cofrinho": "Caixinha Nubank ✨",
        "limite_pequenos_gastos": 350.0,
        "mascote_preferido": "🐱",
    }


def upsert_configuracoes(
    renda_mensal: float,
    meta_economia: float,
    banco_cofrinho: str,
    limite_pequenos_gastos: float = 350.0,
    mascote_preferido: str = "🐱",
    nome_usuario: str = "",
    nome_mascote: str = "Aria",
    tom_voz: str = "amigavel",
    dia_pagamento: int = 5,
) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute(
        """
        INSERT INTO configuracoes (
            usuario_id, nome_usuario, nome_mascote, tom_voz, dia_pagamento,
            renda_mensal, meta_economia, banco_cofrinho, limite_pequenos_gastos, mascote_preferido
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(usuario_id) DO UPDATE SET
            nome_usuario = excluded.nome_usuario,
            nome_mascote = excluded.nome_mascote,
            tom_voz = excluded.tom_voz,
            dia_pagamento = excluded.dia_pagamento,
            renda_mensal = excluded.renda_mensal,
            meta_economia = excluded.meta_economia,
            banco_cofrinho = excluded.banco_cofrinho,
            limite_pequenos_gastos = excluded.limite_pequenos_gastos,
            mascote_preferido = excluded.mascote_preferido;
        """,
        (
            uid,
            nome_usuario,
            nome_mascote or "Aria",
            tom_voz or "amigavel",
            int(dia_pagamento),
            renda_mensal,
            meta_economia,
            banco_cofrinho,
            limite_pequenos_gastos,
            mascote_preferido,
        ),
    )
    conn.commit()
    conn.close()


# =====================================================================
# CRUD: CONTAS (ISOLADO POR USUÁRIO)
# =====================================================================

def create_conta(
    nome_banco: str,
    tipo_conta: str,
    limite_total: float,
    dia_fechamento: int,
    dia_vencimento: int,
) -> int:
    uid = get_active_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO contas (usuario_id, nome_banco, tipo_conta, limite_total, dia_fechamento, dia_vencimento)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        (uid, nome_banco, tipo_conta, limite_total, dia_fechamento, dia_vencimento),
    )
    conta_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return int(conta_id)


def get_contas(tipo_conta: Optional[str] = None) -> List[Dict[str, Any]]:
    uid = get_active_user_id()
    conn = get_connection()
    if tipo_conta:
        rows = conn.execute(
            "SELECT * FROM contas WHERE usuario_id = ? AND tipo_conta = ? ORDER BY id ASC;",
            (uid, tipo_conta),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM contas WHERE usuario_id = ? ORDER BY id ASC;", (uid,)
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_conta_by_id(conta_id: int) -> Optional[Dict[str, Any]]:
    uid = get_active_user_id()
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM contas WHERE id = ? AND usuario_id = ?;", (conta_id, uid)
    ).fetchone()
    conn.close()
    return dict(row) if row else None


def update_conta_limite(conta_id: int, novo_limite: float) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute(
        "UPDATE contas SET limite_total = ? WHERE id = ? AND usuario_id = ?;",
        (novo_limite, conta_id, uid),
    )
    conn.commit()
    conn.close()


def delete_conta(conta_id: int) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute("DELETE FROM contas WHERE id = ? AND usuario_id = ?;", (conta_id, uid))
    conn.commit()
    conn.close()


# =====================================================================
# CRUD: TRANSAÇÕES (ISOLADO POR USUÁRIO)
# =====================================================================

def create_transacao(
    data: str,
    valor: float,
    descricao: str,
    metodo_pagamento: str,
    conta_id: Optional[int],
    status: str = "Pago",
    categoria_pote: str = "Lazer",
) -> int:
    uid = get_active_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO transacoes (usuario_id, data, valor, descricao, categoria_pote, metodo_pagamento, conta_id, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?);
        """,
        (uid, data, valor, descricao, categoria_pote, metodo_pagamento, conta_id, status),
    )
    transacao_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return int(transacao_id)


def get_transacoes(
    ano_mes: Optional[str] = None,
    status: Optional[str] = None,
) -> List[Dict[str, Any]]:
    uid = get_active_user_id()
    conn = get_connection()
    query = """
        SELECT t.*, c.nome_banco, c.tipo_conta
        FROM transacoes t
        LEFT JOIN contas c ON t.conta_id = c.id AND c.usuario_id = t.usuario_id
        WHERE t.usuario_id = ?
    """
    params: List[Any] = [uid]

    if ano_mes:
        query += " AND substr(t.data, 1, 7) = ?"
        params.append(ano_mes)

    if status:
        query += " AND t.status = ?"
        params.append(status)

    query += " ORDER BY t.data DESC, t.id DESC;"
    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def update_transacao_status(transacao_id: int, novo_status: str) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute(
        "UPDATE transacoes SET status = ? WHERE id = ? AND usuario_id = ?;",
        (novo_status, transacao_id, uid),
    )
    conn.commit()
    conn.close()


def update_transacao_pote(transacao_id: int, novo_pote: str) -> None:
    if novo_pote not in ("Essenciais", "Lazer", "Futuro"):
        raise ValueError("Pote inválido.")
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute(
        "UPDATE transacoes SET categoria_pote = ? WHERE id = ? AND usuario_id = ?;",
        (novo_pote, transacao_id, uid),
    )
    conn.commit()
    conn.close()


def delete_transacao(transacao_id: int) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM transacoes WHERE id = ? AND usuario_id = ?;", (transacao_id, uid)
    ).fetchone()
    if row and row["conta_id"] and row["metodo_pagamento"] == "Crédito":
        conta = conn.execute(
            "SELECT * FROM contas WHERE id = ? AND usuario_id = ?;", (row["conta_id"], uid)
        ).fetchone()
        if conta and conta["tipo_conta"] == "Crédito":
            conn.execute(
                "UPDATE contas SET limite_total = limite_total + ? WHERE id = ? AND usuario_id = ?;",
                (row["valor"], row["conta_id"], uid),
            )
    conn.execute("DELETE FROM transacoes WHERE id = ? AND usuario_id = ?;", (transacao_id, uid))
    conn.commit()
    conn.close()


# =====================================================================
# CRUD: INVESTIMENTOS, ASSINATURAS, FIXAS & DÍVIDAS (ISOLADO POR USUÁRIO)
# =====================================================================

def create_investimento(tipo_ativo: str, valor: float, data_inv: str) -> int:
    uid = get_active_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO investimentos (usuario_id, tipo_ativo, valor, data) VALUES (?, ?, ?, ?);",
        (uid, tipo_ativo, valor, data_inv),
    )
    inv_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return int(inv_id)


def get_investimentos(ano_mes: Optional[str] = None) -> List[Dict[str, Any]]:
    uid = get_active_user_id()
    conn = get_connection()
    if ano_mes:
        rows = conn.execute(
            "SELECT * FROM investimentos WHERE usuario_id = ? AND substr(data, 1, 7) = ? ORDER BY data DESC, id DESC;",
            (uid, ano_mes),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM investimentos WHERE usuario_id = ? ORDER BY data DESC, id DESC;",
            (uid,),
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def delete_investimento(inv_id: int) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute("DELETE FROM investimentos WHERE id = ? AND usuario_id = ?;", (inv_id, uid))
    conn.commit()
    conn.close()


def get_assinaturas() -> List[Dict[str, Any]]:
    uid = get_active_user_id()
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM assinaturas_recorrentes WHERE usuario_id = ? ORDER BY valor DESC;",
        (uid,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def create_assinatura(nome: str, valor: float, dia_cobranca: int = 5, categoria_pote: str = "Lazer") -> int:
    uid = get_active_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO assinaturas_recorrentes (usuario_id, nome, valor, dia_cobranca, categoria_pote, ativa)
        VALUES (?, ?, ?, ?, ?, 1);
        """,
        (uid, nome, valor, dia_cobranca, categoria_pote),
    )
    aid = cursor.lastrowid
    conn.commit()
    conn.close()
    return int(aid)


def delete_assinatura(assinatura_id: int) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute(
        "DELETE FROM assinaturas_recorrentes WHERE id = ? AND usuario_id = ?;",
        (assinatura_id, uid),
    )
    conn.commit()
    conn.close()


def get_despesas_fixas() -> List[Dict[str, Any]]:
    uid = get_active_user_id()
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM despesas_fixas WHERE usuario_id = ? ORDER BY dia_vencimento ASC, valor DESC;",
        (uid,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def create_despesa_fixa(nome: str, valor: float, dia_vencimento: int = 5, categoria_pote: str = "Essenciais") -> int:
    uid = get_active_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO despesas_fixas (usuario_id, nome, valor, dia_vencimento, categoria_pote, ativa)
        VALUES (?, ?, ?, ?, ?, 1);
        """,
        (uid, nome, valor, dia_vencimento, categoria_pote),
    )
    fid = cursor.lastrowid
    conn.commit()
    conn.close()
    return int(fid)


def delete_despesa_fixa(fixa_id: int) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute("DELETE FROM despesas_fixas WHERE id = ? AND usuario_id = ?;", (fixa_id, uid))
    conn.commit()
    conn.close()


def is_virada_mes_aplicada(ano_mes: str) -> bool:
    uid = get_active_user_id()
    conn = get_connection()
    row = conn.execute(
        "SELECT ano_mes FROM viradas_mes WHERE usuario_id = ? AND ano_mes = ?;",
        (uid, ano_mes),
    ).fetchone()
    conn.close()
    return row is not None


def marcar_virada_mes_aplicada(ano_mes: str) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO viradas_mes (usuario_id, ano_mes, aplicado_em) VALUES (?, ?, ?);",
        (uid, ano_mes, datetime.now().isoformat(timespec="seconds")),
    )
    conn.commit()
    conn.close()


def get_dividas(apenas_ativas: bool = False) -> List[Dict[str, Any]]:
    uid = get_active_user_id()
    conn = get_connection()
    if apenas_ativas:
        rows = conn.execute(
            "SELECT * FROM dividas WHERE usuario_id = ? AND status = 'Ativa' ORDER BY juros_mensal DESC;",
            (uid,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM dividas WHERE usuario_id = ? ORDER BY status ASC, juros_mensal DESC;",
            (uid,),
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def create_divida(
    nome: str,
    valor_total: float,
    juros_mensal: float,
    parcela_minima: float,
    valor_pago: float = 0.0,
) -> int:
    uid = get_active_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    status = "Quitada" if valor_pago >= valor_total else "Ativa"
    cursor.execute(
        """
        INSERT INTO dividas (usuario_id, nome, valor_total, valor_pago, juros_mensal, parcela_minima, status)
        VALUES (?, ?, ?, ?, ?, ?, ?);
        """,
        (uid, nome, valor_total, valor_pago, juros_mensal, parcela_minima, status),
    )
    did = cursor.lastrowid
    conn.commit()
    conn.close()
    return int(did)


def amortizar_divida(divida_id: int, valor_pagamento: float) -> Optional[Dict[str, Any]]:
    uid = get_active_user_id()
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM dividas WHERE id = ? AND usuario_id = ?;", (divida_id, uid)
    ).fetchone()
    if not row:
        conn.close()
        return None
    novo_pago = round(min(float(row["valor_total"]), float(row["valor_pago"]) + float(valor_pagamento)), 2)
    novo_status = "Quitada" if novo_pago >= float(row["valor_total"]) - 0.01 else "Ativa"
    conn.execute(
        "UPDATE dividas SET valor_pago = ?, status = ? WHERE id = ? AND usuario_id = ?;",
        (novo_pago, novo_status, divida_id, uid),
    )
    conn.commit()
    updated = conn.execute(
        "SELECT * FROM dividas WHERE id = ? AND usuario_id = ?;", (divida_id, uid)
    ).fetchone()
    conn.close()
    return dict(updated) if updated else None


def delete_divida(divida_id: int) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute("DELETE FROM dividas WHERE id = ? AND usuario_id = ?;", (divida_id, uid))
    conn.commit()
    conn.close()


# =====================================================================
# CRUD: COFRINHO DE SONHOS (MÚLTIPLAS METAS COM PRAZO)
# =====================================================================

def get_sonhos() -> List[Dict[str, Any]]:
    uid = get_active_user_id()
    conn = get_connection()
    rows = conn.execute(
        "SELECT * FROM sonhos WHERE usuario_id = ? ORDER BY id ASC;", (uid,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def create_sonho(
    nome: str,
    valor_meta: float,
    valor_atual: float = 0.0,
    aporte_mensal_previsto: float = 200.0,
    icone: str = "🎯",
) -> int:
    uid = get_active_user_id()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO sonhos (usuario_id, nome, icone, valor_meta, valor_atual, aporte_mensal_previsto, criado_em)
        VALUES (?, ?, ?, ?, ?, ?, ?);
        """,
        (
            uid,
            nome,
            icone or "🎯",
            float(valor_meta),
            float(valor_atual),
            max(10.0, float(aporte_mensal_previsto)),
            date.today().strftime("%Y-%m-%d"),
        ),
    )
    sid = cursor.lastrowid
    conn.commit()
    conn.close()
    return int(sid)


def aportar_sonho(sonho_id: int, valor: float) -> Optional[Dict[str, Any]]:
    uid = get_active_user_id()
    conn = get_connection()
    row = conn.execute(
        "SELECT * FROM sonhos WHERE id = ? AND usuario_id = ?;", (sonho_id, uid)
    ).fetchone()
    if not row:
        conn.close()
        return None
    novo_atual = round(float(row["valor_atual"]) + float(valor), 2)
    conn.execute(
        "UPDATE sonhos SET valor_atual = ? WHERE id = ? AND usuario_id = ?;",
        (novo_atual, sonho_id, uid),
    )
    conn.commit()
    updated = conn.execute(
        "SELECT * FROM sonhos WHERE id = ? AND usuario_id = ?;", (sonho_id, uid)
    ).fetchone()
    conn.close()
    # Regista também no Pote Futuro (investimentos) para atualizar a barra do mês automaticamente
    create_investimento(f"{row['icone']} {row['nome']}", float(valor), date.today().strftime("%Y-%m-%d"))
    return dict(updated) if updated else None


def delete_sonho(sonho_id: int) -> None:
    uid = get_active_user_id()
    conn = get_connection()
    conn.execute("DELETE FROM sonhos WHERE id = ? AND usuario_id = ?;", (sonho_id, uid))
    conn.commit()
    conn.close()


# =====================================================================
# AUTENTICAÇÃO SEGURA (USUÁRIOS & SESSÕES — SCRYPT + SALT)
# =====================================================================

def hash_senha(senha: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(senha.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
    return f"scrypt${salt}${dk.hex()}"


def verificar_senha(senha: str, senha_hash: str) -> bool:
    try:
        alg, salt, expected_hex = senha_hash.split("$")
        if alg != "scrypt":
            return False
        dk = hashlib.scrypt(senha.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def contar_usuarios() -> int:
    conn = get_connection()
    total = conn.execute("SELECT COUNT(*) as c FROM usuarios;").fetchone()["c"]
    conn.close()
    return int(total)


def criar_usuario(nome: str, email: str, senha: str) -> Dict[str, Any]:
    email_norm = email.strip().lower()
    nome_limpo = nome.strip()
    conn = get_connection()
    existente = conn.execute("SELECT id FROM usuarios WHERE email = ?;", (email_norm,)).fetchone()
    if existente:
        conn.close()
        raise ValueError("Já existe uma conta cadastrada com este e-mail.")

    cursor = conn.cursor()
    agora = datetime.now().isoformat(timespec="seconds")
    cursor.execute(
        "INSERT INTO usuarios (nome, email, senha_hash, criado_em) VALUES (?, ?, ?, ?);",
        (nome_limpo, email_norm, hash_senha(senha), agora),
    )
    uid = int(cursor.lastrowid)
    conn.commit()
    conn.close()

    # Inicializa espaço isolado para este usuário (se ainda não tiver contas/config)
    tok = current_user_id.set(uid)
    try:
        cfg_atual = get_configuracoes()
        upsert_configuracoes(
            renda_mensal=float(cfg_atual["renda_mensal"]),
            meta_economia=float(cfg_atual["meta_economia"]),
            banco_cofrinho=str(cfg_atual["banco_cofrinho"]),
            limite_pequenos_gastos=float(cfg_atual["limite_pequenos_gastos"]),
            mascote_preferido=str(cfg_atual["mascote_preferido"]),
            nome_usuario=nome_limpo,
            nome_mascote=str(cfg_atual.get("nome_mascote", "Aria")),
            tom_voz=str(cfg_atual.get("tom_voz", "amigavel")),
            dia_pagamento=int(cfg_atual.get("dia_pagamento", 5)),
        )
        if not get_contas():
            create_conta("Cartão Principal 💳", "Crédito", 2500.0, 20, 27)
            create_conta("Conta Pix / Débito 🏦", "Corrente", 0.0, 1, 1)
    finally:
        current_user_id.reset(tok)

    return {"id": uid, "nome": nome_limpo, "email": email_norm}


def autenticar_usuario(email: str, senha: str) -> Optional[Dict[str, Any]]:
    email_norm = email.strip().lower()
    conn = get_connection()
    row = conn.execute("SELECT * FROM usuarios WHERE email = ?;", (email_norm,)).fetchone()
    conn.close()
    if not row or not verificar_senha(senha, row["senha_hash"]):
        return None
    return {"id": int(row["id"]), "nome": row["nome"], "email": row["email"]}


def _assinar_payload_sessao(payload: Dict[str, Any]) -> str:
    """Gera token stateless assinado com HMAC-SHA256 (sobrevive a cold-starts na Vercel)."""
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(AUTH_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"v2.{b64}.{sig}"


def _verificar_token_assinado(token: str) -> Optional[Dict[str, Any]]:
    try:
        parts = token.split(".")
        if len(parts) != 3 or parts[0] != "v2":
            return None
        _, b64, sig = parts
        expected = hmac.new(AUTH_SECRET.encode("utf-8"), b64.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        pad = "=" * ((4 - len(b64) % 4) % 4)
        payload = json.loads(base64.urlsafe_b64decode((b64 + pad).encode("ascii")).decode("utf-8"))
        if datetime.fromisoformat(payload["exp"]) < datetime.now():
            return None
        return payload
    except Exception:
        return None


def _garantir_usuario_no_banco(uid: int, nome: str, email: str) -> int:
    """Garante que o usuário da sessão assinada existe no SQLite local (essencial em cold-start na Vercel)."""
    conn = get_connection()
    row = conn.execute("SELECT id FROM usuarios WHERE email = ?;", (email.lower(),)).fetchone()
    if row:
        real_id = int(row["id"])
        conn.close()
        return real_id
    cursor = conn.cursor()
    agora = datetime.now().isoformat(timespec="seconds")
    cursor.execute(
        "INSERT OR IGNORE INTO usuarios (id, nome, email, senha_hash, criado_em) VALUES (?, ?, ?, ?, ?);",
        (uid, nome, email.lower(), hash_senha(secrets.token_urlsafe(16)), agora),
    )
    conn.commit()
    row2 = conn.execute("SELECT id FROM usuarios WHERE email = ?;", (email.lower(),)).fetchone()
    conn.close()
    real_id = int(row2["id"]) if row2 else uid

    tok = current_user_id.set(real_id)
    try:
        if not get_contas():
            upsert_configuracoes(
                renda_mensal=4200.0,
                meta_economia=20.0,
                banco_cofrinho="Caixinha Nubank ✨",
                limite_pequenos_gastos=380.0,
                mascote_preferido="🐱",
                nome_usuario=nome,
            )
            create_conta("Cartão Principal 💳", "Crédito", 2500.0, 20, 27)
            create_conta("Conta Pix / Débito 🏦", "Corrente", 0.0, 1, 1)
    finally:
        current_user_id.reset(tok)
    return real_id


def criar_sessao(usuario_id: int, dias_validade: int = 30, nome: str = "", email: str = "") -> str:
    agora = datetime.now()
    expira = agora + timedelta(days=dias_validade)
    if not email:
        conn = get_connection()
        row = conn.execute("SELECT nome, email FROM usuarios WHERE id = ?;", (usuario_id,)).fetchone()
        conn.close()
        if row:
            nome = row["nome"]
            email = row["email"]

    token = _assinar_payload_sessao({
        "uid": int(usuario_id),
        "nome": nome,
        "email": email.lower(),
        "exp": expira.isoformat(timespec="seconds"),
    })
    conn = get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO sessoes (token, usuario_id, criado_em, expira_em) VALUES (?, ?, ?, ?);",
        (token, usuario_id, agora.isoformat(timespec="seconds"), expira.isoformat(timespec="seconds")),
    )
    conn.commit()
    conn.close()
    return token


def validar_sessao(token: Optional[str]) -> Optional[Dict[str, Any]]:
    if not token:
        return None

    # 1. Validação stateless HMAC-SHA256 (funciona mesmo após cold-start na Vercel!)
    if token.startswith("v2."):
        payload = _verificar_token_assinado(token)
        if not payload:
            return None
        real_uid = _garantir_usuario_no_banco(int(payload["uid"]), str(payload["nome"]), str(payload["email"]))
        return {"id": real_uid, "nome": str(payload["nome"]), "email": str(payload["email"])}

    # 2. Fallback legado via tabela sessoes
    conn = get_connection()
    row = conn.execute(
        """
        SELECT s.token, s.expira_em, u.id, u.nome, u.email
        FROM sessoes s
        JOIN usuarios u ON u.id = s.usuario_id
        WHERE s.token = ?;
        """,
        (token,),
    ).fetchone()
    if not row:
        conn.close()
        return None
    if datetime.fromisoformat(row["expira_em"]) < datetime.now():
        conn.execute("DELETE FROM sessoes WHERE token = ?;", (token,))
        conn.commit()
        conn.close()
        return None
    conn.close()
    return {"id": int(row["id"]), "nome": row["nome"], "email": row["email"]}


def encerrar_sessao(token: Optional[str]) -> None:
    if not token:
        return
    conn = get_connection()
    conn.execute("DELETE FROM sessoes WHERE token = ?;", (token,))
    conn.commit()
    conn.close()


# =====================================================================
# BACKUP & SINCRONIZAÇÃO NA NUVEM (EXPORT / IMPORT ISOLADO POR USUÁRIO)
# =====================================================================

def exportar_backup_completo() -> Dict[str, Any]:
    uid = get_active_user_id()
    conn = get_connection()
    tabelas = [
        "configuracoes",
        "contas",
        "transacoes",
        "investimentos",
        "assinaturas_recorrentes",
        "despesas_fixas",
        "viradas_mes",
        "dividas",
        "sonhos",
    ]
    dados = {}
    for tb in tabelas:
        rows = conn.execute(f"SELECT * FROM {tb} WHERE usuario_id = ?;", (uid,)).fetchall()
        dados[tb] = [dict(r) for r in rows]
    conn.close()
    return {
        "versao": "aria-backup-v5-multitenant",
        "exportado_em": datetime.now().isoformat(timespec="seconds"),
        "usuario_id": uid,
        "dados": dados,
    }


def restaurar_backup_completo(snapshot: Dict[str, Any]) -> Dict[str, int]:
    uid = get_active_user_id()
    dados = snapshot.get("dados")
    if not isinstance(dados, dict):
        raise ValueError("Formato de backup inválido: campo 'dados' ausente.")

    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("PRAGMA foreign_keys = OFF;")

    ordem_limpeza = [
        "transacoes",
        "contas",
        "investimentos",
        "assinaturas_recorrentes",
        "despesas_fixas",
        "viradas_mes",
        "dividas",
        "configuracoes",
    ]
    for tb in ordem_limpeza:
        if tb in dados:
            cursor.execute(f"DELETE FROM {tb} WHERE usuario_id = ?;", (uid,))

    contagens: Dict[str, int] = {}
    ordem_insercao = [
        "configuracoes",
        "contas",
        "transacoes",
        "investimentos",
        "assinaturas_recorrentes",
        "despesas_fixas",
        "viradas_mes",
        "dividas",
        "sonhos",
    ]
    for tb in ordem_insercao:
        linhas = dados.get(tb, [])
        contagens[tb] = len(linhas)
        for linha in linhas:
            row_copy = dict(linha)
            row_copy["usuario_id"] = uid
            row_copy.pop("id", None)  # Deixa o SQLite gerar novos IDs seguros para este tenant
            cols = list(row_copy.keys())
            placeholders = ", ".join(["?"] * len(cols))
            col_names = ", ".join(cols)
            cursor.execute(
                f"INSERT INTO {tb} ({col_names}) VALUES ({placeholders});",
                [row_copy[c] for c in cols],
            )

    cursor.execute("PRAGMA foreign_keys = ON;")
    conn.commit()
    conn.close()
    return contagens


# =====================================================================
# DADOS INICIAIS DE DEMONSTRAÇÃO (SEED PARA USUÁRIO 1)
# =====================================================================

def seed_initial_data(usuario_id: int = 1) -> None:
    tok = current_user_id.set(usuario_id)
    try:
        conn = get_connection()
        cfg_count = conn.execute("SELECT COUNT(*) as c FROM configuracoes WHERE usuario_id = ?;", (usuario_id,)).fetchone()["c"]
        ass_count = conn.execute("SELECT COUNT(*) as c FROM assinaturas_recorrentes WHERE usuario_id = ?;", (usuario_id,)).fetchone()["c"]
        fix_count = conn.execute("SELECT COUNT(*) as c FROM despesas_fixas WHERE usuario_id = ?;", (usuario_id,)).fetchone()["c"]
        div_count = conn.execute("SELECT COUNT(*) as c FROM dividas WHERE usuario_id = ?;", (usuario_id,)).fetchone()["c"]
        son_count = conn.execute("SELECT COUNT(*) as c FROM sonhos WHERE usuario_id = ?;", (usuario_id,)).fetchone()["c"]
        conn.close()

        if son_count == 0:
            create_sonho("Reserva da Paz", 2000.0, 400.0, 300.0, "🛡️")
            create_sonho("Viagem dos Sonhos", 1800.0, 150.0, 200.0, "✈️")

        if ass_count == 0:
            create_assinatura("Academia Smart Fit 🏋️", 129.90, 10, "Essenciais")
            create_assinatura("Netflix Padrão 🎬", 44.90, 15, "Lazer")
            create_assinatura("Spotify Premium 🎵", 21.90, 18, "Lazer")
            create_assinatura("Amazon Prime 📦", 19.90, 22, "Lazer")

        if fix_count == 0:
            create_despesa_fixa("Aluguel + Condomínio 🏠", 1150.0, 5, "Essenciais")
            create_despesa_fixa("Supermercado Mensal 🛒", 480.0, 6, "Essenciais")
            create_despesa_fixa("Luz + Internet Fibra ⚡", 145.0, 10, "Essenciais")

        if div_count == 0:
            create_divida("Rotativo Cartão Antigo 🔥", 1450.0, 12.5, 180.0, 250.0)
            create_divida("Empréstimo Pessoal 🏦", 2800.0, 4.2, 240.0, 400.0)
            create_divida("Parcelamento Loja 🛍️", 680.0, 2.5, 110.0, 180.0)

        if cfg_count > 0:
            return

        upsert_configuracoes(
            renda_mensal=4200.0,
            meta_economia=20.0,
            banco_cofrinho="Caixinha Nubank 🌸",
            limite_pequenos_gastos=380.0,
            mascote_preferido="🐱",
        )

        id_roxinho = create_conta("Nubank (Roxinho) 💜", "Crédito", 2800.0, 20, 27)
        id_inter = create_conta("Banco Inter 🧡", "Crédito", 1900.0, 10, 17)
        id_corrente = create_conta("Conta Principal (Pix/Débito) 🏦", "Corrente", 0.0, 1, 1)

        hoje = date.today()
        dia_seguro = min(hoje.day, 28)

        def fmt_data(offset_meses: int, dia: int) -> str:
            mes_total = (hoje.year * 12 + (hoje.month - 1)) + offset_meses
            ano = mes_total // 12
            mes = (mes_total % 12) + 1
            return f"{ano:04d}-{mes:02d}-{min(dia, 28):02d}"

        exemplos_atuais = [
            (fmt_data(0, 1), 1150.0, "Aluguer + Condomínio 🏠", "Débito/Pix", id_corrente, "Pago", "Essenciais"),
            (fmt_data(0, 2), 480.0, "Supermercado do Mês 🛒", "Débito/Pix", id_corrente, "Pago", "Essenciais"),
            (fmt_data(0, 3), 145.0, "Luz + Internet Fibra ⚡", "Débito/Pix", id_corrente, "Pago", "Essenciais"),
            (fmt_data(0, min(dia_seguro, 2)), 24.90, "Uber para o trabalho 🚗", "Crédito", id_roxinho, "Pendente", "Lazer"),
            (fmt_data(0, min(dia_seguro, 3)), 18.50, "Café gelado + Pão de queijo ☕", "Crédito", id_roxinho, "Pendente", "Lazer"),
            (fmt_data(0, min(dia_seguro, 4)), 28.90, "Açaí de fim de tarde 🍨", "Crédito", id_roxinho, "Pendente", "Lazer"),
            (fmt_data(0, 5), 180.0, "Ténis de Corrida (1/4) 👟", "Crédito", id_roxinho, "Pendente", "Lazer"),
            (fmt_data(1, 5), 180.0, "Ténis de Corrida (2/4) 👟", "Crédito", id_roxinho, "Pendente", "Lazer"),
            (fmt_data(2, 5), 180.0, "Ténis de Corrida (3/4) 👟", "Crédito", id_roxinho, "Pendente", "Lazer"),
            (fmt_data(3, 5), 180.0, "Ténis de Corrida (4/4) 👟", "Crédito", id_roxinho, "Pendente", "Lazer"),
        ]
        for dt, val, desc, met, cid, st, pote in exemplos_atuais:
            create_transacao(dt, val, desc, met, cid, st, pote)

        create_investimento("Caixinha Reserva da Paz 🌸", 400.0, fmt_data(0, 2))
    finally:
        current_user_id.reset(tok)
