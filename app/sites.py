"""Controle dos sites: onde o cadastro está em dia, onde falta atualizar ou criar."""
from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

import core

STATUS = {"atualizar": "Falta atualizar", "cadastrar": "Falta cadastrar",
          "atualizado": "Atualizado", "ignorar": "Não vou usar"}

# Lista inicial de sugestões. A situação de cada um é marcada pela tela e fica só no banco.
SEED = [
    ("Gupy", "https://portal.gupy.io"),
    ("Catho", "https://www.catho.com.br"),
    ("LinkedIn", "https://www.linkedin.com/jobs"),
    ("Revelo", "https://app.careers.revelo.com"),
    ("Sólides", "https://vagas.solides.com.br"),
    ("Indeed", "https://br.indeed.com"),
    ("InfoJobs", "https://www.infojobs.com.br"),
    ("Vagas.com", "https://www.vagas.com.br"),
    ("Empregare", "https://www.empregare.com/pt-br"),
    ("Trabalha Brasil", "https://www.trabalhabrasil.com.br"),
    ("Programathor", "https://programathor.com.br"),
    ("GeekHunter", "https://www.geekhunter.com.br"),
    ("Remotar", "https://remotar.com.br"),
    ("Coodesh", "https://coodesh.com"),
    ("Get on Board", "https://www.getonbrd.com"),
    ("Himalayas", "https://himalayas.app"),
    ("Wellfound", "https://wellfound.com"),
    ("Torre", "https://torre.ai"),
    ("Workana", "https://www.workana.com"),
    ("99Freelas", "https://www.99freelas.com.br"),
]
AUTOMATIC = {"Gupy": "gupy", "Sólides": "solides", "Get on Board": "getonbrd"}

router = APIRouter()


def init():
    with core.db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS sites (id serial PRIMARY KEY, name text NOT NULL UNIQUE, "
                     "url text NOT NULL DEFAULT '', status text NOT NULL, updated date)")
        if conn.execute("SELECT 1 FROM sites LIMIT 1").fetchone():
            return
        for name, url in SEED:
            conn.execute("INSERT INTO sites (name, url, status) VALUES (%s, %s, 'cadastrar')", [name, url])


@router.get("/sites")
def page(request: Request):
    with core.db() as conn:
        rows = conn.execute("SELECT * FROM sites ORDER BY lower(name)").fetchall()
        enabled = core.get_params(conn)["fontes"]
    groups = [(key, label, [r for r in rows if r["status"] == key]) for key, label in STATUS.items()]
    automatic = [name for name, source in AUTOMATIC.items() if source in enabled]
    return request.app.state.templates.TemplateResponse(
        request, "sites.html", {"groups": groups, "status": STATUS, "automatic": automatic})


@router.post("/sites/{site_id}")
def change(site_id: int, status: str = Form(...)):
    if status in STATUS:
        with core.db() as conn:
            conn.execute("UPDATE sites SET status = %s, updated = CASE WHEN %s = 'atualizado' THEN CURRENT_DATE "
                         "ELSE updated END WHERE id = %s", [status, status, site_id])
    return RedirectResponse("/sites", status_code=303)


@router.post("/sites")
def add(name: str = Form(...), url: str = Form(""), status: str = Form("cadastrar")):
    url = url.strip() if url.strip().startswith(("https://", "http://")) else ""
    if name.strip() and status in STATUS:
        with core.db() as conn:
            conn.execute("INSERT INTO sites (name, url, status) VALUES (%s, %s, %s) ON CONFLICT (name) DO NOTHING",
                         [name.strip()[:80], url, status])
    return RedirectResponse("/sites", status_code=303)
