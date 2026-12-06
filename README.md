# StarBank — Plataforma Bancária Distribuída

**Protótipo académico | Sistemas Distribuídos e Paralelos | Python + FastAPI + PostgreSQL + Node.js**

O StarBank demonstra uma plataforma financeira com três shards regionais (EU, US e AF), API REST, autenticação JWT, transferência coordenada por Two-Phase Commit (2PC), assinatura HMAC-SHA-256, auditoria encadeada por SHA-256, TLS e um adaptador de banco parceiro implementado em Node.js.

> **Aviso:** este repositório é um protótipo académico. Não utilizar com dinheiro real, dados pessoais reais ou como serviço bancário de produção. As credenciais, certificados e segredos de desenvolvimento são demonstrativos.

## 1. Funcionalidades

- Login com palavra-passe armazenada com bcrypt e token JWT de 60 minutos.
- Perfis `user` e `admin`, com autorização por endpoint e validação de propriedade da conta.
- Shards EU (Europa), US (América do Norte) e AF (África) em instâncias PostgreSQL independentes.
- Abertura pública de cliente e conta (`POST /auth/register`) e abertura administrativa de contas (`POST /accounts`).
- Depósitos e levantamentos com validação de titularidade, saldo não negativo e registo no histórico (`POST /banking/deposit` e `/banking/withdraw`).
- Moedas regionais EUR, USD e MZN; conversão demonstrativa configurável para transferências entre regiões.
- Transferências entre regiões com `PREPARE TRANSACTION`, decisão persistida pelo coordenador e `COMMIT PREPARED`.
- Recuperação administrativa de participantes 2PC que ficaram preparados após falha.
- Registo de auditoria JSONL com encadeamento SHA-256 e bloqueio de escrita.
- Comunicação TLS entre gateway e browser e ligações TLS entre API e PostgreSQL.
- Adaptador legado independente em Node.js, com troca de mensagens JSON.
- Painel administrativo com saúde dos nós e integridade do audit log.
- Interface responsiva com ícones Lucide (sem emojis).

## 2. Arquitectura

```mermaid
flowchart TB
  U[Utilizador / Browser] -->|HTTPS :8443| G[Nginx API Gateway]
  G -->|HTTP interno| API[FastAPI · Auth + REST]
  API -->|TLS / PostgreSQL| EU[(PostgreSQL EU · Shard A)]
  API -->|TLS / PostgreSQL| US[(PostgreSQL US · Shard B)]
  API -->|TLS / PostgreSQL| AF[(PostgreSQL AF · Shard C)]
  API -->|JSON / HTTP| LEG[Node.js · Legacy Adapter]
  API --> COORD[(PostgreSQL Coordinator · decisão 2PC)]
  API --> AUD[(Volume partilhado · Audit JSONL)]
  EU <-->|2PC · PREPARE / COMMIT| US
  EU <-->|2PC · PREPARE / COMMIT| AF
  US <-->|2PC · PREPARE / COMMIT| AF
  API -->|JWT HS256| API
```

| Componente | Função | Porta / rede |
|---|---|---|
| Nginx Gateway | Terminação TLS e encaminhamento | `8443` HTTPS, `8080` redirect |
| FastAPI | Login, autorização, contas, transferências e administração | `8000` apenas na rede Docker |
| PostgreSQL EU | Utilizadores e contas europeias | `5432`, TLS |
| PostgreSQL US | Utilizadores e contas da América do Norte | `5432`, TLS |
| PostgreSQL AF | Utilizadores e contas africanas (MZN) | `5432`, TLS |
| PostgreSQL Coordinator | Registo durável da decisão COMMIT/ABORT do 2PC | `5432`, TLS |
| Legacy Adapter | Simulação de sistema parceiro em Node.js | `3001`, rede interna |
| Audit volume | Ficheiro JSONL de auditoria partilhado | `/shared/audit` |

A rede Docker `banknet` usa a sub-rede `172.28.0.0/16`; os serviços descobrem-se por DNS interno através dos nomes `db-eu`, `db-us`, `db-af`, `api` e `legacy-adapter`. Os endereços não precisam de ser codificados na interface.

## 3. Execução local com Docker

Requisitos: Docker Desktop ou Docker Engine e Docker Compose v2.

```bash
# 1. Entrar na pasta StarBank
cp .env.example .env

# 2. Alterar JWT_SECRET e DB_PASSWORD no .env
# 3. Construir e iniciar os serviços
docker compose up --build -d

# 4. Acompanhar a inicialização
docker compose ps
docker compose logs -f api
```

Abrir **https://localhost:8443**. O certificado incluído é autoassinado para desenvolvimento; o browser apresentará um aviso de confiança. Em produção deve ser substituído por certificado emitido por uma CA.

Documentação OpenAPI: `https://localhost:8443/docs`.

### Credenciais demonstrativas

| Perfil | E-mail | Palavra-passe |
|---|---|---|
| Cliente EU | `alice@starbank.eu` | `alice123` |
| Cliente EU | `bruno@starbank.eu` | `bruno123` |
| Cliente US | `carlos@starbank.us` | `carlos123` |
| Cliente US | `diana@starbank.us` | `diana123` |
| Administrador | `admin@starbank.com` | `admin123` |

As contas demonstrativas são criadas automaticamente quando os dois shards estão disponíveis. Não usar estas credenciais fora do ambiente local.

## 4. API REST

| Método | Endpoint | Acesso | Descrição |
|---|---|---|---|
| `GET` | `/health` | Público | Saúde da API |
| `POST` | `/auth/login` | Público | Emissão JWT |
| `GET` | `/me` | JWT | Perfil e contas do utilizador |
| `GET` | `/balance/{account_id}` | JWT | Saldo com validação de propriedade |
| `GET` | `/transactions` | JWT | Histórico de transacções |
| `POST` | `/auth/register` | Público | Registo de cliente e abertura de conta regional |
| `POST` | `/accounts` | Admin JWT | Abertura administrativa de conta |
| `POST` | `/banking/deposit` | JWT | Depósito simulado e auditado |
| `POST` | `/banking/withdraw` | JWT | Levantamento com controlo de saldo |
| `POST` | `/transfer` | JWT | Transferência local atómica ou cross-shard via 2PC |
| `GET` | `/audit/verify` | JWT | Verificação SHA-256 da auditoria |
| `GET` | `/integration/legacy/quote` | JWT | Consulta ao adaptador legado Node.js |
| `GET` | `/admin/overview` | Admin | Estado, contas e transacções globais |
| `GET` | `/system/status` | Admin | Saúde dos shards e audit log |
| `POST` | `/admin/recover-2pc` | Admin | Recuperação de participantes preparados |

Exemplo de autenticação:

```bash
curl -k -X POST https://localhost:8443/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"alice@starbank.eu","password":"alice123"}'
```

Copiar `access_token` da resposta e usá-lo como `Authorization: Bearer <token>`.

Exemplo de transferência entre shards:

```bash
curl -k -X POST https://localhost:8443/transfer \
  -H 'Authorization: Bearer TOKEN' -H 'Content-Type: application/json' \
  -d '{"from_account":"ACC-EU-001","to_account":"ACC-US-002","amount":"25.00","description":"Teste académico"}'
```

A API recebe o montante na moeda da conta de origem. O protótipo usa taxas fixas configuráveis `EUR_TO_USD=1.08` e `EUR_TO_MZN=68.00`, exclusivamente para demonstração; não são cotações em tempo real.

## Resiliência regional e disponibilidade parcial

- A API já não exige que todos os nós estejam `healthy` para arrancar; os serviços de base de dados são dependências `service_started`.
- O login, a consulta de contas, o histórico e o painel administrativo consultam os shards que respondem e identificam nós offline.
- Depósitos, levantamentos e transferências locais dependem apenas do shard proprietário da conta e não do coordenador 2PC.
- Uma transferência entre regiões exige que ambos os participantes e o coordenador estejam disponíveis para concluir o protocolo. Se um nó cair, a operação não é apresentada como concluída; estados preparados são tratados por `/admin/recover-2pc` ou pelo botão **Recuperar 2PC** no painel administrativo, depois de o nó regressar.
- `restart: unless-stopped` permite ao Docker reiniciar containers que terminem inesperadamente.

**Limite de resiliência:** não existe replicação síncrona/assíncrona dos dados entre regiões, failover automático de armazenamento, nem consenso/HA para o coordenador. Se o volume de um shard for perdido, os dados desse shard não são recuperados a partir dos outros. Esta versão oferece degradação controlada e recuperação de transacções preparadas, não alta disponibilidade de produção.

## 5. Two-Phase Commit e recuperação

1. O coordenador localiza os dois shards sem expor a localização ao cliente.
2. Inicia uma transacção local em cada shard e aplica débito/crédito com validações.
3. Cada participante grava o registo da transacção e responde `PREPARED` usando `PREPARE TRANSACTION`.
4. Só depois das duas preparações o coordenador persiste a decisão `COMMIT` na instância PostgreSQL independente `db-coordinator`, fora dos dois participantes financeiros.
5. O coordenador executa `COMMIT PREPARED` em cada participante.
6. Se a rede falhar depois da decisão persistida, os participantes que ainda estejam preparados não são revertidos: ficam pendentes para recuperação. O administrador executa `POST /admin/recover-2pc` quando os nós voltarem.
7. Se a falha ocorrer antes da decisão COMMIT, o coordenador tenta `ROLLBACK PREPARED` nos participantes já preparados.

**Limitação importante:** o 2PC clássico pode bloquear enquanto o coordenador ou um participante estiver indisponível. A decisão persistida numa instância separada do coordenador permite recuperação posterior, mas este protótipo ainda não implementa consenso replicado do coordenador, fencing, idempotência de ponta a ponta nem uma política de recuperação operacional de produção. O endpoint de recuperação executa COMMIT para decisões duráveis e ROLLBACK para participantes preparados sem decisão COMMIT registada. A garantia demonstrada é a coordenação de commit/abort com recuperação de estados preparados, não disponibilidade contínua durante qualquer partição.

## 6. Base de dados distribuída

Os shards EU, US e AF são instâncias PostgreSQL independentes. Os utilizadores e contas são particionados por região. A API pesquisa os nós disponíveis para resolver contas, e as consultas agregadas continuam a funcionar parcialmente quando um shard está offline. `max_prepared_transactions=100` activa transacções preparadas nos três shards regionais.

## 7. DFS / armazenamento partilhado

Por omissão, o Compose usa um volume Docker nomeado `audit_shared`, montado no serviço API em `/shared`. Este volume demonstra partilha de ficheiros entre réplicas/containers no mesmo host, mas **não é, por si só, um DFS distribuído real**.

Para demonstrar NFS numa máquina Linux, pode montar uma exportação NFS no host e substituir no `docker-compose.yml` o volume `audit_shared:/shared` por `./shared:/shared`:

```bash
sudo apt update && sudo apt install -y nfs-kernel-server nfs-common
sudo mkdir -p /srv/starbank-audit
sudo chown nobody:nogroup /srv/starbank-audit
# No servidor NFS, adicionar em /etc/exports:
# /srv/starbank-audit 192.168.1.0/24(rw,sync,no_subtree_check)
sudo exportfs -ra
sudo mount -t nfs <IP_DO_SERVIDOR_NFS>:/srv/starbank-audit ./shared/audit
```

O mount NFS fornece transparência de localização ao cliente: a aplicação escreve sempre em `/shared/audit/audit.log`. O `FileLock` coordena escritores através de um lock file; a semântica de locking deve ser validada no NFS usado. Para produção, preferir NFSv4, autenticação/ACLs, snapshots, backup e armazenamento redundante.

## 8. Interoperabilidade e OMG / OMA

O núcleo é Python/FastAPI e o adaptador de banco parceiro é Node.js/Express. A comunicação é HTTP com JSON, representando a integração com um sistema legado. Testar através de `GET /integration/legacy/quote?amount=100`.

A OMA da OMG definiu uma arquitectura de objectos distribuídos com interfaces, serviços comuns e ORB (Object Request Broker). CORBA permitia invocar objectos remotos de forma relativamente transparente e independente de linguagem através de IDL e IIOP. REST simplifica a interoperabilidade através de recursos, HTTP e JSON; gRPC usa contratos Protocol Buffers e RPC eficiente. Microsserviços preservam ideias de contratos, localização remota e separação de serviços, mas normalmente usam protocolos web mais simples e deployment independente, sem exigir um ORB CORBA central.

## 9. Segurança

- TLS 1.2/1.3 no gateway HTTPS e TLS nas ligações PostgreSQL (`sslmode=require`).
- JWT HS256 com expiração e validação independente por cada instância que partilhe o segredo.
- bcrypt para hashes de palavra-passe.
- HMAC-SHA-256 sobre mensagens canónicas e cadeia de auditoria SHA-256 com `prev_hash`.
- Controlo de acesso por papel e validação de titularidade da conta de origem.

Os certificados e segredos do repositório são apenas para desenvolvimento. Para produção: gestão de segredos, rotação de chaves, JWT assimétrico (RS256/EdDSA), TLS mútuo, rate limiting, MFA, logs centralizados, backups, monitorização e auditoria independente.

## 10. Demonstração laboratorial sugerida

1. Iniciar o ambiente e autenticar como Alice.
2. Mostrar contas e saldos de EU, US e AF. Demonstração AF: `amelia@starbank.af / amelia123` (MZN).
3. Fazer transferência de `ACC-EU-001` para `ACC-US-002`.
4. Mostrar a operação no histórico e no painel administrativo.
5. Mostrar `/audit/verify` e o estado íntegro da cadeia.
6. Registar um novo cliente na página inicial, escolhendo África, Europa ou América do Norte.
7. Testar depósito e levantamento e confirmar o histórico e a auditoria.
8. Derrubar temporariamente o shard US: `docker compose stop db-us`.
9. Tentar transferência cross-shard e mostrar que a operação não é apresentada como concluída.
10. Restaurar: `docker compose start db-us`; aguardar `healthy`.
11. Demonstrar novamente a transferência e a consulta administrativa.
12. Para demonstrar recuperação in-doubt, simular uma falha após `PREPARE` num ambiente de laboratório controlado e mostrar `pg_prepared_xacts`, a decisão persistida e `/admin/recover-2pc`.

Não usar `test_audit_original.py` para demonstrações com dados importantes: o teste antigo redefine saldos e elimina transacções. O novo teste de auditoria abaixo não destrói dados.

## 11. Testes rápidos

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python -m compileall app
python -m pip install pytest
python -m pytest -q tests
```

Os testes de integração requerem o ambiente Docker activo. Consultar `tests/`.

## 12. Estrutura

```text
StarBank/
├── app/                 # API, segurança, auditoria e frontend
├── db/                  # configuração SQL dos shards
├── legacy/              # adaptador parceiro em Node.js
├── nginx/               # gateway TLS
├── certs/               # certificado autoassinado de desenvolvimento
├── shared/audit/        # ponto de montagem DFS/NFS
├── tests/               # testes não destrutivos
├── docs/                # relatório técnico e arquitectura
├── Dockerfile
├── docker-compose.yml
└── README.md
```

## Correcção TLS para Docker Desktop no Windows

Os serviços PostgreSQL (`db-eu`, `db-us`, `db-af` e `db-coordinator`) usam `db/start-postgres.sh` para copiar os certificados montados de `certs/` para o filesystem Linux do container antes de iniciar o servidor. O script aplica `0644` ao certificado público e `0600` à chave privada, evitando o erro `private key file ... has group or world access` em bind mounts Windows.

Depois de actualizar o projecto, executar `docker compose up -d --build` e confirmar com `docker compose ps` e `docker compose logs --tail=80 db-eu db-us db-af db-coordinator`.
