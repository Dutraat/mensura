# Mensura — Cotação Inteligente e Controle de Estoque

> **A Mensura é uma plataforma web de cotação inteligente que compara fornecedores pelo custo real (preço + imposto + frete + prazo) e controla o estoque de pequenos negócios.**

- **URL Pública da POC (Render):** https://mensura-api-u9s5.onrender.com
- **Repositório:** https://github.com/Dutraat/mensura
- **Autores:** Gabriel Dutra Chaves e Sávio Giovani Lins da Silva (Escola Politécnica da UPE — 2026.2)

---

## 1. Sobre o Projeto e Fluxo Principal

Pequenos negócios e profissionais autônomos perdem tempo e margem financeira ao comparar orçamentos espalhados entre cadernos, planilhas e conversas de WhatsApp olhando apenas o preço de etiqueta. A **Mensura** centraliza esse processo em 5 passos:

1. **Acesso instantâneo (PWA/SPA):** O usuário abre a aplicação no navegador (`/`), servida em HTTPS pelo backend FastAPI, sem precisar instalar aplicativos pesados.
2. **Busca regional de insumos:** Pesquisa preços online por macrorregião do Brasil via **Serper API** + extrator estruturado **JSON-LD** (`schema.org/Product`), com cache SQLite de 24 horas para velocidade e economia de créditos.
3. **Comparação pelo custo real:** Registra ou compara 2 ou mais fornecedores somando preço de etiqueta, impostos, frete e prazo, calculando automaticamente o **custo real unitário** e a economia (*saving*) em reais e percentual.
4. **Histórico e melhor época para comprar:** Visualiza a evolução de preços em gráficos SVG interativos, média ponderada histórica e tendência estatística via regressão linear (inteligência 100% determinística, sem custo de LLM na POC).
5. **Controle de estoque e portabilidade:** Acompanha entradas/saídas com alertas preventivos de reposição e exporta/restaura todos os dados localmente em `.json` ou `.csv`.

*(Caso a busca externa esteja indisponível ou sem chave de API configurada, o sistema degrada graciosamente para o cadastro manual de cotações recebidas no WhatsApp ou telefone.)*

---

## 2. Stack Tecnológica e Arquitetura

| Camada | Tecnologia | Papel no Sistema |
| :--- | :--- | :--- |
| **Frontend** | HTML5, CSS3, JavaScript Vanilla (SPA + PWA) | Interface única (`frontend/index.html`), gráficos SVG interativos e `manifest.json` servidos diretamente na rota `/`. |
| **Backend** | Python 3.11, FastAPI, Uvicorn, Pydantic | API REST (`/api/*`), normalização de preços BR/US, validação de dados e serviço de arquivos estáticos. |
| **Busca e Parsing** | `httpx`, BeautifulSoup4, Serper API | Busca regional (`/shopping`) e extração de metadados `schema.org/Product` (JSON-LD). |
| **Persistência (Negócio)** | `localStorage` (Navegador) | Armazena itens, fornecedores, histórico e estoque localmente (com backup `.json` e exportação `.csv`), zerando custo de banco na POC e simplificando a LGPD. |
| **Cache (Servidor)** | SQLite (`/tmp/.mensura_cache.db`) | Cache de 24 horas das buscas externas para reduzir latência e consumo de créditos da Serper API. |
| **Hospedagem / Deploy** | Render (Blueprint `render.yaml`) | Deploy contínuo na branch `master`, liberado só depois que o CI passa (`autoDeployTrigger: checksPass`), com HTTPS nativo. |
| **E-mail (Opcional)** | Resend (`send-email.js`) | Envio opcional de relatórios por e-mail. |

---

## 3. Estrutura do Repositório

```text
mensura/
├── backend/
│   ├── main.py                    # Aplicação FastAPI (rotas / e /api/*)
│   ├── mensura_cache_jsonld.py    # Cache SQLite 24h e extrator JSON-LD
│   └── requirements.txt           # Dependências Python do backend
├── frontend/
│   ├── index.html                 # SPA completa (HTML5 + CSS3 + JS + SVG)
│   └── manifest.json              # Manifesto PWA
├── docs/
│   └── adr/                       # Registros de Decisão de Arquitetura (ADR-001 a ADR-005)
├── tests/
│   └── test_main.py               # Suíte de testes automatizados (pytest)
├── requirements-dev.txt           # Dependências de teste (produção + pytest)
├── .github/
│   └── workflows/
│       └── ci.yml                 # Pipeline de CI (PR e push na master)
├── render.yaml                    # Configuração de deploy automático no Render
├── .gitignore                     # Garante que .env e arquivos temporários não sejam versionados
└── README.md                      # Este guia
```

---

## 4. Como Rodar o Projeto do Zero

### Pré-requisitos
- **Python 3.11** instalado (produção usa 3.11.11, definido em `render.yaml`)
- **Git** instalado
- *(Opcional)* Uma chave gratuita da [Serper API](https://serper.dev/) para testar a busca online em tempo real (sem a chave, toda a aplicação funciona normalmente em modo manual/local).

### Passo 1 — Clonar o repositório
```bash
git clone https://github.com/Dutraat/mensura.git
cd mensura
```

### Passo 2 — Criar e ativar o ambiente virtual (`venv`)

**No Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**No Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### Passo 3 — Instalar as dependências
```bash
pip install --upgrade pip
pip install -r backend/requirements.txt
```

### Passo 4 — Configurar as variáveis de ambiente
Crie um arquivo `.env` na raiz do projeto (nunca commite este arquivo):

```env
# Opcional: ativa a busca online regional via Serper API
SERPER_API_KEY=sua_chave_serper_aqui

# Opcional: apenas caso utilize o disparo de relatórios por e-mail
RESEND_API_KEY=sua_chave_resend_aqui
```

### Passo 5 — Subir o servidor local
A partir da raiz do repositório, execute:

```bash
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

### Passo 6 — Acessar a aplicação
- **Aplicação Web (SPA):** http://localhost:8000
- **Documentação interativa da API (Swagger/OpenAPI):** http://localhost:8000/docs
- **Health Check:** http://localhost:8000/api/status
- **Métricas do Cache SQLite:** http://localhost:8000/api/cache/status

---

## 5. Observabilidade e Diagnóstico

Com a aplicação rodando (localmente ou no Render), é possível inspecionar a saúde do sistema em tempo real:
- `GET /api/status` — Verifica se o serviço está ativo e pronto para responder (monitorado automaticamente pelo Render via `render.yaml`).
- `GET /api/cache/status` — Retorna estatísticas do cache SQLite de 24 horas.
- **Cabeçalhos HTTP de diagnóstico:** As respostas de busca incluem `X-Mensura-Cache` (`HIT` ou `MISS`) e `X-Mensura-Search-Source`, permitindo auditar se o resultado veio do cache local ou da chamada externa.

---

## 6. Testes Automatizados e Pipeline (CI/CD)

Para rodar a suíte de testes localmente:

```bash
pip install -r requirements-dev.txt
python -m pytest tests -q
```

`requirements-dev.txt` inclui as dependências de produção (`backend/requirements.txt`) mais o `pytest`. O Render instala só as de produção.

`tests/test_main.py` cobre o healthcheck, a validação de parâmetros e o cálculo de custo real (`backend/custo_real.py`). Com o [Node.js](https://nodejs.org) instalado, também confere a sintaxe do JavaScript do `frontend/index.html` e exige que as regras de cálculo do frontend deem o mesmo resultado que as do Python. Sem Node, esses dois testes são pulados na sua máquina, mas **falham no CI**, para nunca passarem verdes sem verificar nada.

### Integração Contínua (GitHub Actions — `.github/workflows/ci.yml`)

**Quando roda:**
- em todo Pull Request para a `master`, a cada novo commit;
- em todo push na `master`, seja merge ou push direto (é esse resultado que libera o deploy);
- toda segunda-feira, para verificar vulnerabilidades novas nas dependências;
- manualmente, pela aba *Actions*.

**O que verifica:**

| Job | O que garante |
| :--- | :--- |
| Versão do Python da produção | Lê `PYTHON_VERSION` e `healthCheckPath` do `render.yaml`, para que o CI use sempre a mesma versão da produção. |
| Testes (pytest) | Instala as dependências, roda `pip check` e executa a suíte inteira com Node instalado. |
| Sobe como em produção | Instala **só** `backend/requirements.txt`, sobe com o mesmo comando do Render e consulta `/api/status` e `/`. |
| Vulnerabilidades | `pip-audit` nas dependências de produção. |

### Deploy Contínuo (Render)
O `render.yaml` publica a branch `master` com `autoDeployTrigger: checksPass`. Um commit só entra em produção se **todos** os jobs do CI passarem nele. Se algum falhar, o Render mantém a versão anterior no ar.

---

## 7. Decisões de Arquitetura (ADRs) e Evolução de Planos

As decisões técnicas da Mensura estão documentadas em `docs/adr/`:
- **ADR-001:** Migração de hospedagem do Netlify para o Render (suporte a FastAPI).
- **ADR-002:** SPA em HTML5/CSS3/JS Vanilla servida diretamente pelo FastAPI.
- **ADR-003:** Persistência local em `localStorage` + cache SQLite em `/tmp`.
- **ADR-004:** Serper API + JSON-LD em vez de scraping genérico.
- **ADR-005:** Inteligência determinística e estatística sem LLM na POC.

### Evolução Comercial da Arquitetura de Busca
- **Plano Base (Entrada):** Integração planejada com APIs oficiais de marketplaces (**Mercado Livre, Amazon e Shopee**) após liberação do acesso de desenvolvedor, mantendo o custo variável de busca próximo de zero.
- **Plano Pro (Upgrade):** Busca expandida via **Serper API** (Brasil + EUA) com cota de créditos já embutida na mensalidade e protegida pelo cache de 24h.

---

## 8. Segurança e Privacidade

- Nenhuma chave de API ou senha é armazenada no código-fonte ou no histórico do Git.
- Em produção, todos os segredos são injetados via variáveis de ambiente do Render e o tráfego ocorre exclusivamente em HTTPS.
- Dados comerciais (itens, preços, fornecedores e estoque) ficam no `localStorage` do próprio usuário na POC, garantindo controle total de backup e exclusão.
