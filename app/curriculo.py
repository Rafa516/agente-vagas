"""Guarda o currículo enviado pela tela e compara com os parâmetros da busca."""
import io
import re
from urllib.parse import quote

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from pypdf import PdfReader

import core

MAX_BYTES = 5 * 1024 * 1024
# Tecnologias procuradas no currículo para sugerir como parâmetro.
KNOWN = ["python", "sql", "java", "php", "javascript", "typescript", "spring", "laravel", "vue", "angular",
         "ionic", "spark", "airflow", "dbt", "airbyte", "hadoop", "hive", "kafka", "postgresql", "mysql",
         "oracle", "mongodb", "docker", "kubernetes", "aws", "gcp", "azure", "git", "linux", "scikit-learn",
         "tensorflow", "keras", "xgboost", "pandas", "mllib", "metabase", "power bi", "etl", "elt"]

router = APIRouter()


def init():
    with core.db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS curriculos (id serial PRIMARY KEY, name text NOT NULL, "
                     "data bytea NOT NULL, content text NOT NULL DEFAULT '', "
                     "uploaded timestamptz NOT NULL DEFAULT now())")


@router.get("/curriculo")
def page(request: Request, msg: str = ""):
    with core.db() as conn:
        rows = conn.execute("SELECT id, name, uploaded, length(data) AS size, content FROM curriculos "
                            "ORDER BY id DESC").fetchall()
        techs = core.get_params(conn)["tecnologias"]
    text = core.normalize(rows[0]["content"]) if rows else ""
    have = {core.normalize(t) for t in techs}
    suggestions = [t for t in KNOWN if core.has(t, text) and core.normalize(t) not in have]
    missing = [t for t in techs if not core.has(t, text)] if text else []
    messages = {"ok": "Currículo enviado.", "removido": "Currículo removido.",
                "igual": "Este arquivo é igual ao atual: nada mudou.", "tipo": "Envie um arquivo PDF.", "grande": "O arquivo passa de 5 MB."}
    return request.app.state.templates.TemplateResponse(request, "curriculo.html", {
        "rows": rows, "suggestions": suggestions, "missing": missing, "msg": messages.get(msg, "")})


@router.post("/curriculo")
async def upload(file: UploadFile = File(...), marcar: str = Form("")):
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return RedirectResponse("/curriculo?msg=grande", status_code=303)
    if not data.startswith(b"%PDF-"):
        return RedirectResponse("/curriculo?msg=tipo", status_code=303)
    try:
        content = "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    except Exception:  # PDF protegido ou fora do padrão: guarda mesmo assim, sem comparar
        content = ""
    name = re.split(r"[\\/]", file.filename or "curriculo.pdf")[-1][:120]
    with core.db() as conn:
        current = conn.execute("SELECT data FROM curriculos ORDER BY id DESC LIMIT 1").fetchone()
        if current and bytes(current["data"]) == data:  # mesmo arquivo: não é versão nova
            return RedirectResponse("/curriculo?msg=igual", status_code=303)
        conn.execute("INSERT INTO curriculos (name, data, content) VALUES (%s, %s, %s)",
                     [name, data, content.replace("\x00", "")])
        if marcar:
            conn.execute("UPDATE sites SET status = 'atualizar' WHERE status = 'atualizado'")
    return RedirectResponse("/curriculo?msg=ok", status_code=303)


@router.get("/curriculo/{cv_id}")
def download(cv_id: int):
    with core.db() as conn:
        row = conn.execute("SELECT name, data FROM curriculos WHERE id = %s", [cv_id]).fetchone()
    if not row:
        return Response(status_code=404)
    return Response(bytes(row["data"]), media_type="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(row['name'])}"})


@router.post("/curriculo/{cv_id}/remover")
def remove(cv_id: int):
    with core.db() as conn:
        conn.execute("DELETE FROM curriculos WHERE id = %s", [cv_id])
    return RedirectResponse("/curriculo?msg=removido", status_code=303)


@router.post("/curriculo/sugestao")
def add_suggestion(tech: str = Form(...)):
    if tech in KNOWN:
        with core.db() as conn:
            params = core.get_params(conn)
            params["tecnologias"] = {**params["tecnologias"], tech: 4}
            core.save_params(conn, params)
    return RedirectResponse("/curriculo", status_code=303)
