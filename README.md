# Agente de vagas

Garimpa e pontua vagas remotas. Não faz login nem se candidata.

Primeira vez: copie `.env.example` para `.env` e troque a senha.

Subir (dentro desta pasta):

```powershell
docker compose up -d --build
```

Abrir: http://localhost:8090

- **Vagas:** marque "Já me cadastrei", "Não quero" ou "É repetida"; a vaga não volta.
- **Meus sites:** onde o cadastro está em dia, falta atualizar ou falta criar.
- **Currículo:** guarda o PDF no banco local e compara com os parâmetros.
- **Parâmetros:** horário, fontes, pesos, bloqueios e nota mínima.
- **Execuções:** histórico das buscas e erros por fonte.

A busca roda todo dia no horário definido. Se o computador estiver desligado, roda quando o container subir.

Parar: `docker compose down`. Os dados ficam no volume `agente-vagas_dados`; `down -v` apaga tudo.

A senha do banco está em `.env`. Não envie esse arquivo para o Git.
