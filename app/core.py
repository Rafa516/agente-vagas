"""Banco, parâmetros, pontuação e execução da busca."""
import csv
import os
import re
import threading
import unicodedata
from datetime import date, timedelta
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from sources import collect

SCHEMA = """
CREATE TABLE IF NOT EXISTS vagas (
    id serial PRIMARY KEY,
    key text NOT NULL UNIQUE,          -- identificador da vaga na fonte
    sig text NOT NULL UNIQUE,          -- empresa+título: mesma vaga em outro site não entra
    source text NOT NULL, url text NOT NULL, title text NOT NULL, company text NOT NULL,
    description text NOT NULL DEFAULT '', location text NOT NULL DEFAULT '',
    contract text NOT NULL DEFAULT '', published date, deadline date,
    remote boolean NOT NULL DEFAULT true,
    score int NOT NULL DEFAULT 0, matches text NOT NULL DEFAULT '', blocked text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'nova',
    first_seen timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS execucoes (
    id serial PRIMARY KEY, started timestamptz NOT NULL DEFAULT now(), finished timestamptz,
    found int NOT NULL DEFAULT 0, added int NOT NULL DEFAULT 0, errors text NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS parametros (id int PRIMARY KEY CHECK (id = 1), data jsonb NOT NULL);
"""

# Valores iniciais de exemplo. Depois disso, valem os da tela de parâmetros.
DEFAULTS = {
    "horario": "08:00",
    "fontes": ["gupy", "solides"],
    # Sites sem busca automática (recusam robôs): viram links prontos na tela. Nome | endereço.
    "atalhos": [
        "LinkedIn | https://www.linkedin.com/jobs/search/?keywords={termo}&location=Brasil&f_WT=2&f_TPR=r604800",
        "Catho | https://www.catho.com.br/vagas/{termo-com-hifen}/home-office/",
        "Revelo | https://app.careers.revelo.com/",
    ],
    "termos": ["engenheiro de dados", "cientista de dados", "data engineer", "data scientist",
               "machine learning", "analytics engineer"],
    "termos_internacionais": ["data engineer", "data scientist", "machine learning"],
    "gupy_paginas": 3,
    "regioes_aceitas": ["worldwide", "anywhere", "latam", "latin america", "brazil", "americas"],
    "cargos": {"engenheiro de dados": 40, "engenheiro(a) de dados": 40, "data engineer": 40,
               "cientista de dados": 40, "data scientist": 40, "machine learning": 40,
               "analytics engineer": 40, "full stack": 20, "fullstack": 20},
    "tecnologias": {"python": 8, "sql": 6, "spark": 8, "airflow": 8, "dbt": 8, "airbyte": 6,
                    "scikit-learn": 5, "mllib": 5, "postgresql": 4, "metabase": 4, "power bi": 3,
                    "docker": 3, "aws": 3, "gcp": 3, "java": 3, "php": 3},
    "bloquear_titulo": ["híbrido", "presencial", "estágio", "estagiário", "júnior", "junior", "jr",
                        "intern", "trainee"],
    "bloquear_descricao": ["inglês fluente", "fluent english", "modelo híbrido"],
    "bloquear_empresas": [],
    "contratos": ["CLT", "PJ", "Freelance", "Temporário"],
    "banco_de_talentos": False,
    "somente_remoto": True,
    "idade_maxima_dias": 45,
    "nota_minima": 45,
}

# Nome gravado na vaga -> chave do site nos parâmetros.
SOURCE_KEYS = {"Gupy": "gupy", "Sólides": "solides", "GitHub backend-br": "github",
               "Get on Board": "getonbrd", "Remotive": "remotive"}

run_lock = threading.Lock()


def db():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, autocommit=True)


def normalize(value):
    value = unicodedata.normalize("NFKD", value.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9+#]+", " ", value).strip()


def signature(job):
    # Sem empresa (issues do GitHub) o título sozinho é genérico demais; usa a própria chave.
    if not job["company"]:
        return job["key"]
    return f"{normalize(job['company'])}|{normalize(job['title'])}"


def has(term, haystack):
    """Palavra inteira: 'java' não casa com 'javascript'."""
    term = normalize(term)
    return bool(term) and f" {term} " in f" {haystack} "


def evaluate(job, p):
    title, desc = normalize(job["title"]), normalize(job["description"])
    everything = f"{title} {desc}"
    cargo = max((weight for term, weight in p["cargos"].items() if has(term, title)), default=0)
    techs = [(term, weight) for term, weight in p["tecnologias"].items() if has(term, everything)]
    score = min(100, cargo + sum(weight for _, weight in techs))

    reasons = [f"título tem '{t}'" for t in p["bloquear_titulo"] if has(t, title)]
    reasons += [f"descrição tem '{t}'" for t in p["bloquear_descricao"] if has(t, desc)]
    reasons += [f"empresa bloqueada: {t}" for t in p["bloquear_empresas"] if has(t, normalize(job["company"]))]
    talent = job["contract"] == "Banco de Talentos" or has("banco de talentos", title)
    if talent and not p["banco_de_talentos"]:
        reasons.append("banco de talentos")
    elif job["contract"] and not talent and job["contract"] not in p["contratos"]:
        reasons.append(f"contrato {job['contract']}")
    if job.get("source") in SOURCE_KEYS and SOURCE_KEYS[job["source"]] not in p["fontes"]:
        reasons.append("site desligado")
    if p["somente_remoto"] and not job["remote"]:
        reasons.append("não é remota")
    if job["deadline"] and job["deadline"] < date.today():
        reasons.append("prazo encerrado")
    # Com prazo ainda aberto, a data de publicação não importa.
    elif not job["deadline"] and job["published"] and job["published"] < date.today() - timedelta(days=p["idade_maxima_dias"]):
        reasons.append("publicada há muito tempo")
    if score < p["nota_minima"]:
        reasons.append("nota abaixo do mínimo")
    return score, ", ".join(t for t, _ in techs), "; ".join(reasons)


def get_params(conn):
    row = conn.execute("SELECT data FROM parametros WHERE id = 1").fetchone()
    return {**DEFAULTS, **(row["data"] if row else {})}


def save_params(conn, params):
    conn.execute("INSERT INTO parametros (id, data) VALUES (1, %s) "
                 "ON CONFLICT (id) DO UPDATE SET data = EXCLUDED.data", [Jsonb(params)])
    rescore(conn, params)


def rescore(conn, params):
    """Reaplica os parâmetros às vagas ainda não tratadas."""
    for row in conn.execute("SELECT * FROM vagas WHERE status = 'nova'").fetchall():
        score, matches, blocked = evaluate(row, params)
        conn.execute("UPDATE vagas SET score = %s, matches = %s, blocked = %s WHERE id = %s",
                     [score, matches, blocked, row["id"]])


def insert(conn, job, status="nova"):
    """Grava a vaga só se ela nunca foi vista. Devolve True quando é nova."""
    columns = ["key", "source", "url", "title", "company", "description", "location", "contract",
               "published", "deadline", "remote", "score", "matches", "blocked"]
    values = [job[c] for c in columns]
    sql = (f"INSERT INTO vagas ({', '.join(columns)}, sig, status) "
           f"VALUES ({', '.join(['%s'] * (len(columns) + 2))}) ON CONFLICT DO NOTHING")
    return conn.execute(sql, values + [signature(job), status]).rowcount == 1


def import_seen(conn, path):
    """Vagas já mostradas pela busca antiga (vistas.csv) não voltam como novas."""
    path = Path(path)
    if not path.is_file():
        return
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            gupy_id = re.search(r"gupy\.io/jobs?/(\d+)", row["link"])
            insert(conn, dict(
                key=f"gupy:{gupy_id.group(1)}" if gupy_id else row["link"], source="Busca anterior",
                url=row["link"], title=row["titulo"], company=row["empresa"], description="",
                location="", contract="", published=None, deadline=None, remote=True,
                score=0, matches="", blocked=""), status="vista")


def init():
    with db() as conn:
        conn.execute(SCHEMA)
        conn.execute("UPDATE execucoes SET finished = now(), errors = 'interrompida' WHERE finished IS NULL")
        import_seen(conn, os.environ.get("SEEN_CSV", "/dados/vistas.csv"))


def run_search():
    """Uma busca completa. Não roda duas ao mesmo tempo."""
    if not run_lock.acquire(blocking=False):
        return
    try:
        with db() as conn:
            run_id = conn.execute("INSERT INTO execucoes DEFAULT VALUES RETURNING id").fetchone()["id"]
            params = get_params(conn)
            jobs, errors, added = [], [], 0
            try:
                jobs, errors = collect(params)
                for job in jobs:
                    job["score"], job["matches"], job["blocked"] = evaluate(job, params)
                    added += insert(conn, job)
                rescore(conn, params)
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}"[:300])
            conn.execute("UPDATE execucoes SET finished = now(), found = %s, added = %s, errors = %s WHERE id = %s",
                         [len(jobs), added, "\n".join(errors), run_id])
    finally:
        run_lock.release()
