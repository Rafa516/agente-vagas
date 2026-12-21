"""Coletores. Cada um devolve vagas no mesmo formato e nunca faz login."""
import html
import json
import re
from datetime import datetime, timezone
from urllib.parse import quote

import httpx

NEXT_DATA = re.compile(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
RSC = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')


def text_of(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value or ""))).strip()


def day(value):
    if not value:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, timezone.utc).date()
    return datetime.fromisoformat(value.replace("Z", "+00:00")).date()


def job(source, key, url, title, company, description="", location="", contract="",
        published=None, deadline=None, remote=True):
    return dict(source=source, key=key, url=url, title=text_of(title), company=text_of(company),
                description=text_of(description), location=location or "", contract=contract,
                published=day(published), deadline=day(deadline), remote=remote)


def gupy(client, params):
    types = {"vacancy_type_effective": "CLT", "vacancy_legal_entity": "PJ",
             "vacancy_type_talent_pool": "Banco de Talentos", "vacancy_type_internship": "Estágio",
             "vacancy_type_autonomous": "Freelance", "vacancy_type_temporary": "Temporário"}
    for term in params["termos"]:
        for page in range(1, params["gupy_paginas"] + 1):
            url = f"https://portal.gupy.io/job-search/term={quote(term)}&workplaceTypes[]=remote&page={page}"
            match = NEXT_DATA.search(client.get(url).raise_for_status().text)
            if not match:
                raise ValueError("a página da Gupy mudou de formato")
            data = json.loads(match.group(1))["props"]["pageProps"]["initialJobList"]
            for j in data["data"]:
                yield job("Gupy", f"gupy:{j['id']}", j["jobUrl"].split("?")[0], j["name"],
                          j.get("careerPageName"), j.get("description"),
                          ", ".join(filter(None, [j.get("city"), j.get("state")])),
                          types.get(j.get("type"), ""), j.get("publishedDate"),
                          j.get("applicationDeadline"), j.get("workplaceType") == "remote")
            if page * data["pagination"]["limit"] >= data["pagination"]["total"]:
                break


def rsc_payload(page):
    """Junta os dados que o portal da Sólides embute na própria página."""
    return "".join(json.loads(f'"{part}"') for part in RSC.findall(page))


def rsc_text(blob, value):
    """Textos longos vêm à parte, como referência "$id" para um bloco "id:Ttamanho,texto"."""
    if not str(value).startswith("$"):
        return value or ""
    match = re.search(rf"(?<![0-9a-z]){re.escape(value[1:])}:T([0-9a-f]+),", blob)
    if not match:
        return ""
    return blob[match.end():].encode()[:int(match.group(1), 16)].decode(errors="ignore")


def solides(client, params):
    for term in params["termos"]:
        slug = quote("-".join(term.split()))
        for page in range(1, params["gupy_paginas"] + 1):
            url = f"https://vagas.solides.com.br/vagas/remoto/{slug}?page={page}"
            blob = rsc_payload(client.get(url).raise_for_status().text)
            start = blob.find('"initialData":')
            if start < 0:
                raise ValueError("a página da Sólides mudou de formato")
            data, _ = json.JSONDecoder().raw_decode(blob, start + len('"initialData":'))
            for j in data["data"]:
                kinds = [c["name"] for c in j.get("recruitmentContractType") or []]
                contract = next((k for k in kinds if k in params["contratos"]), kinds[0] if kinds else "")
                skills = " ".join(s["name"] for s in j.get("hardSkills") or [])
                yield job("Sólides", f"solides:{j['id']}", j["redirectLink"], j["title"], j.get("companyName"),
                          f"{rsc_text(blob, j.get('description'))} {skills}",
                          ", ".join(filter(None, [(j.get("city") or {}).get("name"), (j.get("state") or {}).get("code")])),
                          contract, j.get("createdAt"), (j.get("date") or {}).get("due"),
                          j.get("jobType") == "remoto")
            if page >= data["totalPages"]:
                break


def github(client, params):
    url = "https://api.github.com/repos/backend-br/vagas/issues?state=open&per_page=100"
    for j in client.get(url).raise_for_status().json():
        if "pull_request" in j:
            continue
        labels = " ".join(label["name"] for label in j["labels"])
        yield job("GitHub backend-br", f"github:{j['id']}", j["html_url"], j["title"], "",
                  f"{labels} {j.get('body') or ''}", published=j["created_at"],
                  remote="remot" in (j["title"] + labels).lower())


def getonbrd(client, params):
    for term in params["termos_internacionais"]:
        r = client.get("https://www.getonbrd.com/api/v0/search/jobs",
                       params={"query": term, "remote": "true", "per_page": 50, "expand": '["company"]'})
        for j in r.raise_for_status().json()["data"]:
            a = j["attributes"]
            company = ((a.get("company") or {}).get("data") or {}).get("attributes", {}).get("name", "")
            yield job("Get on Board", f"getonbrd:{j['id']}", j["links"]["public_url"], a["title"], company,
                      " ".join(a.get(k) or "" for k in ("description", "functions", "desirable")),
                      ", ".join(a.get("countries") or []), published=a.get("published_at"),
                      remote=a.get("remote_modality") == "fully_remote")


def remotive(client, params):
    accepted = [r.lower() for r in params["regioes_aceitas"]]
    for term in params["termos_internacionais"]:
        r = client.get("https://remotive.com/api/remote-jobs", params={"search": term, "limit": 50})
        for j in r.raise_for_status().json()["jobs"]:
            where = j.get("candidate_required_location") or ""
            if where and not any(region in where.lower() for region in accepted):
                continue
            yield job("Remotive", f"remotive:{j['id']}", j["url"], j["title"], j["company_name"],
                      j.get("description"), where, published=j.get("publication_date"))


SOURCES = {"gupy": gupy, "solides": solides, "github": github, "getonbrd": getonbrd, "remotive": remotive}


def collect(params):
    """Devolve (vagas, erros). A falha de uma fonte não interrompe as outras."""
    jobs, errors = [], []
    with httpx.Client(timeout=40, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 agente-vagas"}) as client:
        for name, source in SOURCES.items():
            if name not in params["fontes"]:
                continue
            try:
                for item in source(client, params):
                    jobs.append(item)
            except Exception as exc:  # a mensagem vai para a tela de execuções
                errors.append(f"{name}: {type(exc).__name__}: {exc}"[:200])
    return jobs, errors
