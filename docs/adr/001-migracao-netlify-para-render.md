# ADR-001: Migração da hospedagem do Netlify para o Render

- **Status:** Aceito
- **Data:** 2026-11
- **Autores:** Gabriel Dutra Chaves, Sávio Giovani Lins da Silva

## Contexto
No Checkpoint 2, o MVP estático da Mensura estava hospedado no Netlify (`mensura-mvp.netlify.app`). Com a evolução para a POC técnica no Checkpoint 3, a aplicação passou a exigir um backend em Python (FastAPI + Uvicorn) para executar buscas regionais via Serper API, extrair metadados JSON-LD e gerenciar cache local em SQLite. O Netlify é voltado a sites estáticos e funções serverless pontuais, não suportando um servidor FastAPI persistente de forma nativa.

## Decisão
Migrar a hospedagem da aplicação para o **Render** (plano gratuito), configurado via Infrastructure as Code (`render.yaml`) com deploy contínuo automático a partir da branch `master` do GitHub e HTTPS nativo (`https://mensura-api-u9s5.onrender.com`).

## Alternativas Consideradas
- **Manter front-end no Netlify + backend separado:** aumentaria a complexidade de deploy, configuração de CORS e manutenção de dois ambientes distintos para uma dupla enxuta.
- **VPS tradicional (Hostinger/EC2):** exigiria configuração manual de servidor web, SSL e CI/CD, consumindo tempo de desenvolvimento e gerando custo fixo imediato na fase de POC.

## Consequências
- **Positivas:** deploy unificado (API + SPA no mesmo serviço), custo R$ 0 na POC, HTTPS automático e health check nativo em `GET /api/status`.
- **Negativas / Trade-offs:** o plano gratuito do Render sofre *cold start* após períodos de inatividade e limpa o diretório `/tmp`, o que exige plano de upgrade pago no início da operação comercial.
