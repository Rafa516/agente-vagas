"""Interface web e agendamento diário."""
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

import core
import curriculo
import sites
from sources import SOURCES

TABS = {"novas": "Novas", "inscritas": "Já me cadastrei", "descartadas": "Não quero",
        "filtradas": "Filtradas", "anteriores": "Busca anterior"}
WHERE = {"novas": "status = 'nova' AND blocked = ''", "inscritas": "status = 'inscrita'",
         "descartadas": "status IN ('descartada', 'repetida')",
         "filtradas": "status = 'nova' AND blocked <> ''", "anteriores": "status = 'vista'"}
LISTS = ["termos", "termos_internacionais", "regioes_aceitas", "bloquear_titulo",
         "bloquear_descricao", "bloquear_empresas", "contratos", "atalhos"]
WEIGHTS = ["cargos", "tecnologias"]
NUMBERS = {"gupy_paginas": (1, 10), "idade_maxima_dias": (1, 365), "nota_minima": (0, 100)}


def scheduler():
    while True:
        try:
            with core.db() as conn:
                due = core.get_params(conn)["horario"]
                last = conn.execute("SELECT max(started) AS s FROM execucoes").fetchone()["s"]
            now = datetime.now().astimezone()
            today_due = now.replace(hour=int(due[:2]), minute=int(due[3:]), second=0, microsecond=0)
            # Se o computador estava desligado no horário, roda assim que o container subir.
            if last is None or (now >= today_due and last < today_due):
                core.run_search()
        except Exception as exc:
            print("agendador:", exc, flush=True)
        time.sleep(30)


@asynccontextmanager
async def lifespan(app):
    core.init()
    sites.init()
    curriculo.init()
    threading.Thread(target=scheduler, daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
templates = Jinja2Templates(directory=os.path.join(os.path.dirname(__file__), "templates"))
app.state.templates = templates
app.include_router(sites.router)
app.include_router(curriculo.router)


@app.middleware("http")
async def only_local(request: Request, call_next):
    """Não há login: só aceita o endereço local e formulários da própria página."""
    host = request.headers.get("host", "")
    if urlsplit(f"//{host}").hostname not in ("localhost", "127.0.0.1"):
        return PlainTextResponse("Acesse por http://localhost", status_code=403)
    origin = request.headers.get("origin")
    if request.method == "POST" and origin and urlsplit(origin).netloc != host:
        return PlainTextResponse("Origem não permitida", status_code=403)
    return await call_next(request)


def shortcuts(p):
    """Para cada site sem coleta automática, um link por termo de busca."""
    result = []
    for line in p["atalhos"]:
        name, _, url = (part.strip() for part in line.partition("|"))
        if not url.startswith("https://"):
            continue
        links = [(t, url.replace("{termo}", quote(t)).replace("{termo-com-hifen}", quote("-".join(t.split()))))
                 for t in p["termos"]] if "{termo" in url else [("abrir", url)]
        result.append((name, links))
    return result


@app.get("/")
def index(request: Request, aba: str = "novas", q: str = ""):
    aba = aba if aba in TABS else "novas"
    with core.db() as conn:
        rows = conn.execute(
            f"SELECT * FROM vagas WHERE {WHERE[aba]} AND (title ILIKE %s OR company ILIKE %s) "
            "ORDER BY score DESC, first_seen DESC LIMIT 300", [f"%{q}%", f"%{q}%"]).fetchall()
        counts = conn.execute("SELECT " + ", ".join(
            f"count(*) FILTER (WHERE {cond}) AS {name}" for name, cond in WHERE.items()) + " FROM vagas").fetchone()
        last = conn.execute("SELECT * FROM execucoes ORDER BY id DESC LIMIT 1").fetchone()
        p = core.get_params(conn)
    return templates.TemplateResponse(request, "vagas.html", {
        "rows": rows, "tabs": TABS, "aba": aba, "q": q, "counts": counts, "last": last,
        "running": core.run_lock.locked(), "atalhos": shortcuts(p)})


@app.post("/vaga/{job_id}/{status}")
def set_status(job_id: int, status: str, request: Request):
    if status in ("nova", "inscrita", "descartada", "repetida"):
        with core.db() as conn:
            conn.execute("UPDATE vagas SET status = %s WHERE id = %s", [status, job_id])
            if status == "nova":
                core.rescore(conn, core.get_params(conn))
    back = urlsplit(request.headers.get("referer", "/"))
    return RedirectResponse(f"/?{back.query}" if back.query else "/", status_code=303)


@app.post("/buscar")
def search_now():
    threading.Thread(target=core.run_search, daemon=True).start()
    time.sleep(1)
    return RedirectResponse("/", status_code=303)


@app.get("/parametros")
def params_page(request: Request, salvo: int = 0):
    with core.db() as conn:
        p = core.get_params(conn)
    return templates.TemplateResponse(request, "parametros.html", {
        "p": p, "salvo": salvo, "sources": list(SOURCES),
        "lists": {k: "\n".join(p[k]) for k in LISTS},
        "weights": {k: "\n".join(f"{t} = {w}" for t, w in p[k].items()) for k in WEIGHTS}})


@app.post("/parametros")
async def params_save(request: Request):
    form = await request.form()
    with core.db() as conn:
        p = core.get_params(conn)
        for key in LISTS:
            p[key] = [line.strip() for line in form.get(key, "").splitlines() if line.strip()]
        for key in WEIGHTS:
            pairs = (re.match(r"\s*(.+?)\s*=\s*(-?\d+)\s*$", line) for line in form.get(key, "").splitlines())
            p[key] = {m.group(1): int(m.group(2)) for m in pairs if m}
        for key, (low, high) in NUMBERS.items():
            value = form.get(key, "")
            if value.isdigit():
                p[key] = max(low, min(high, int(value)))
        if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", form.get("horario", "")):
            p["horario"] = form["horario"]
        p["fontes"] = [name for name in SOURCES if name in form.getlist("fontes")]
        p["banco_de_talentos"] = "banco_de_talentos" in form
        p["somente_remoto"] = "somente_remoto" in form
        core.save_params(conn, p)
    return RedirectResponse("/parametros?salvo=1", status_code=303)


@app.get("/execucoes")
def runs(request: Request):
    with core.db() as conn:
        rows = conn.execute("SELECT * FROM execucoes ORDER BY id DESC LIMIT 60").fetchall()
    return templates.TemplateResponse(request, "execucoes.html", {"rows": rows})
