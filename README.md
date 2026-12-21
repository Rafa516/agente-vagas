# Agente de vagas

Aplicação que procura vagas remotas uma vez por dia, dá uma nota para cada uma conforme o seu perfil e mostra tudo em uma interface web, sem repetir vaga.

Ela **só garimpa e analisa**. Não faz login em nenhum site, não guarda senhas de sites e não se candidata: quem se inscreve é você.

## Sumário

- [O que ela faz](#o-que-ela-faz)
- [Requisitos](#requisitos)
- [Instalação](#instalação)
- [Telas](#telas)
- [Como a nota é calculada](#como-a-nota-é-calculada)
- [Como as repetidas são evitadas](#como-as-repetidas-são-evitadas)
- [Fontes](#fontes)
- [Uso no dia a dia](#uso-no-dia-a-dia)
- [Backup e restauração](#backup-e-restauração)
- [Problemas comuns](#problemas-comuns)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Segurança e limites](#segurança-e-limites)

## O que ela faz

1. No horário configurado, consulta os sites de vagas pelos termos que você definiu.
2. Grava no PostgreSQL só as vagas que ainda não viu.
3. Calcula a nota de aderência e separa as que não passam nos filtros, dizendo o motivo.
4. Mostra o resultado em `http://localhost:8090`.

Feita em Python 3.13 (FastAPI), Bootstrap 5, PostgreSQL 17 e Docker Compose. O Bootstrap é carregado do CDN jsDelivr, com verificação de integridade. O filtro é por regras e palavras, sem IA e sem custo de API.

## Requisitos

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (ou Docker Engine com o plugin Compose)
- Acesso à internet
- Porta `8090` livre no computador

## Instalação

Clone o repositório e entre na pasta.

Crie o arquivo de configuração a partir do exemplo:

```powershell
Copy-Item .env.example .env
```

Abra o `.env` e troque o valor de `DB_PASSWORD` por uma senha longa, **só com letras e números** (ela vai dentro do endereço de conexão do banco).

Suba a aplicação:

```powershell
docker compose up -d --build
```

Abra <http://localhost:8090>. A primeira busca começa sozinha e leva alguns minutos.

Depois, entre em **Parâmetros** e ajuste cargos, tecnologias e termos ao seu perfil: os valores iniciais são um exemplo voltado para a área de dados.

### Vagas que você já viu (opcional)

Para que vagas já conhecidas não apareçam como novas, crie `dados/vistas.csv` antes de subir:

```csv
link,titulo,empresa,data
https://exemplo.gupy.io/jobs/123,Engenheiro de Dados,Empresa Exemplo,2026-01-01
```

Elas vão para a aba **Busca anterior**. A pasta `dados/` não é versionada.

## Telas

### Vagas

As vagas em ordem de nota, com contrato, prazo, data de publicação e as tecnologias que combinaram. O título abre a vaga no site de origem.

| Botão | Efeito |
|---|---|
| Já me cadastrei | Vai para a aba "Já me cadastrei" |
| Não quero | Sai das novas |
| É repetida | Sai das novas; use quando o mesmo anúncio aparecer com outro texto |
| Desfazer | Volta para a análise |

A aba **Filtradas** mostra o que foi descartado e por quê. Vale olhar nos primeiros dias para calibrar os filtros.

**Buscar agora** roda uma busca fora do horário. No fim da página ficam os links para os sites sem busca automática.

### Meus sites

Controle do seu cadastro em cada site: **Atualizado**, **Falta atualizar**, **Falta cadastrar** ou **Não vou usar**. A lista inicial é só uma sugestão; mude a situação de cada um e adicione outros. Os dados ficam apenas no seu banco.

### Currículo

- Envia um PDF (até 5 MB) e guarda as versões anteriores. Cada versão pode ser baixada ou removida; reenviar o mesmo arquivo não cria versão nova.
- Ao enviar, pode marcar os sites atualizados como "Falta atualizar".
- Mostra tecnologias do currículo que ainda não contam na nota, com um clique para incluir, e as que contam na nota mas não aparecem no currículo.

O arquivo fica no banco local. A aplicação não envia o currículo para lugar nenhum.

### Parâmetros

| Parâmetro | Para que serve |
|---|---|
| Sites com busca automática | Quais fontes são consultadas |
| Horário da busca | Hora da execução diária (fuso `America/Sao_Paulo`) |
| Páginas por termo | Profundidade da busca na Gupy e na Sólides |
| Nota mínima | Abaixo disso a vaga vai para Filtradas |
| Idade máxima da vaga | Vale para vagas sem prazo informado |
| Somente remotas | Descarta híbridas e presenciais |
| Incluir banco de talentos | Mostra cadastros sem vaga aberta |
| Cargos no título | Termo e peso |
| Tecnologias | Termo e peso |
| Termos de busca | O que é pesquisado nos sites |
| Sites por link | Nome e endereço; `{termo}` ou `{termo-com-hifen}` geram um link por termo |
| Bloquear pelo título ou descrição | Palavras e frases que descartam a vaga |
| Empresas bloqueadas | Nunca mostrar |
| Contratos aceitos | CLT, PJ, Freelance etc. |

Nada muda até clicar em **Salvar parâmetros**. Ao salvar, as vagas ainda não tratadas são reavaliadas.

O botão no canto superior direito alterna entre tema claro e escuro.

### Execuções

Histórico das buscas: resultados, vagas inéditas e erros por fonte.

## Como a nota é calculada

```
nota = maior peso de cargo encontrado no título
     + soma dos pesos das tecnologias encontradas no título ou na descrição
     (limitada a 100)
```

A comparação ignora maiúsculas e acentos e exige a palavra inteira: `java` não casa com `javascript`.

Exemplo: título "Engenheiro de Dados" (40) com descrição citando Python (8), SQL (6) e Airflow (8) resulta em 62.

A vaga vai para **Filtradas** se qualquer regra a descartar, mesmo com nota alta.

## Como as repetidas são evitadas

- Cada vaga tem um identificador da fonte, único no banco.
- A combinação empresa + título também é única, para pegar a mesma vaga publicada em sites diferentes.
- Vagas descartadas continuam gravadas, então não voltam.

Consequência: se uma empresa abrir duas vagas com o mesmo título, só a primeira aparece.

## Fontes

| Fonte | Como é usada | Padrão |
|---|---|---|
| Gupy | Portal público de vagas | Ligada |
| Sólides | Portal público de vagas | Ligada |
| GitHub `backend-br/vagas` | API pública | Desligada |
| Get on Board | API pública | Desligada |
| Remotive | API pública | Desligada |

As desligadas podem ser ativadas em **Parâmetros**.

**LinkedIn, Catho e Revelo** recusam acesso automatizado, por isso viram apenas links na tela. Não há login nem contorno de bloqueio.

A Gupy e a Sólides são lidas a partir das próprias páginas. Se um dos sites mudar o formato, a fonte mostra erro em **Execuções** e o código em `app/sources.py` precisa de ajuste.

## Uso no dia a dia

```powershell
docker compose up -d
```

```powershell
docker compose logs -f web
```

```powershell
docker compose down
```

Depois de alterar o código:

```powershell
docker compose up -d --build
```

A busca roda no horário definido enquanto os containers estiverem no ar. Se o computador estiver desligado nesse horário, ela roda quando eles subirem. No Windows, ative em Docker Desktop > Settings > General a opção de iniciar junto com o sistema.

## Backup e restauração

Os dados ficam no volume `agente-vagas_dados`.

Gerar o backup:

```powershell
docker compose exec db pg_dump -U vagas -d vagas --clean --if-exists -f /tmp/vagas.sql
```

```powershell
docker compose cp db:/tmp/vagas.sql ./dados/vagas.sql
```

Restaurar:

```powershell
docker compose cp ./dados/vagas.sql db:/tmp/vagas.sql
```

```powershell
docker compose exec db psql -U vagas -d vagas -f /tmp/vagas.sql
```

O backup contém o seu currículo. Não o publique.

> `docker compose down -v` apaga o volume e, com ele, todo o histórico.

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| `defina DB_PASSWORD no arquivo .env` | Crie o `.env` a partir do `.env.example` |
| Página não abre | Veja `docker compose ps` e `docker compose logs web` |
| Erro de senha do banco após editar o `.env` | A senha é gravada na criação do volume; volte à anterior ou altere no PostgreSQL |
| Porta 8090 ocupada | Mude `127.0.0.1:8090:8000` no `docker-compose.yml` |
| "Acesse por http://localhost" | Abra por `localhost` ou `127.0.0.1` |
| Poucas vagas | Reduza a nota mínima, aumente os termos ou confira a aba Filtradas |
| Execução "interrompida" | O container reiniciou durante a busca; clique em Buscar agora |

## Estrutura do projeto

```
app/
  main.py         interface web e agendamento
  core.py         banco, parâmetros, nota e execução da busca
  sources.py      um coletor por fonte
  sites.py        tela Meus sites
  curriculo.py    tela Currículo
  templates/      páginas HTML
docker-compose.yml  serviços web e db
Dockerfile
.env.example
```

Para adicionar uma fonte, escreva em `sources.py` uma função que devolva vagas com `job(...)`, registre em `SOURCES` e em `SOURCE_KEYS` (`core.py`).

## Segurança e limites

- A aplicação **não tem login**. Ela escuta só em `127.0.0.1` e recusa outros endereços. Não a exponha na internet nem na rede sem adicionar autenticação.
- Não versione `.env`, `dados/`, currículos nem backups. O `.gitignore` já cobre esses casos.
- Uso pessoal: poucas consultas por dia. Respeite os termos de cada site.
- A nota é uma triagem por palavras. Leia a vaga antes de decidir.
