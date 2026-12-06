# Relatório Técnico — StarBank

## Resumo
O StarBank é um protótipo de plataforma bancária distribuída concebido para demonstrar processamento financeiro entre regiões, interoperabilidade, segurança, consistência transaccional e tolerância a falhas. A arquitectura separa a interface web, gateway/API, shards PostgreSQL e adaptador de integração legado.

## Objectivos e requisitos
O protótipo cobre os quatro blocos do enunciado: arquitectura/redes/SO/DFS; processamento distribuído e BDD; serviços web/interoperabilidade/OMA; e segurança. Inclui também código fonte, instruções de execução, testes e roteiro de demonstração.

## Arquitectura e redes
O ambiente é executado em containers Linux numa rede bridge Docker `banknet` (`172.28.0.0/16`). DNS interno resolve os serviços por nome. O Nginx termina TLS no ponto de entrada HTTPS; a API comunica com PostgreSQL usando TLS (`sslmode=require`). Dois shards independentes representam as regiões EU e US. Esta divisão reduz a dependência de um único servidor e permite escalar regiões de forma independente.

Um sistema centralizado seria mais simples de operar, mas criaria um ponto único de falha, maior latência para clientes distantes e limites de escalabilidade vertical. A arquitectura distribuída aproxima o processamento dos dados regionais e permite isolamento de falhas, embora introduza complexidade de consistência, observabilidade, segurança e recuperação.

## Base de dados e transacções
Cada região possui a sua própria instância PostgreSQL. A aplicação localiza a conta pelo identificador, ocultando o shard do cliente. Uma transferência cross-shard executa as alterações de débito/crédito em transacções participantes e utiliza `PREPARE TRANSACTION`. Depois de ambos os participantes estarem preparados, o coordenador persiste a decisão COMMIT e emite `COMMIT PREPARED`. Se a decisão já foi persistida e um commit não for concluído devido a falha, a transacção permanece preparada e pode ser recuperada pelo endpoint administrativo.

O 2PC oferece atomicidade coordenada, mas é bloqueante: durante uma partição, participantes preparados podem ficar à espera da decisão. O protótipo demonstra o mecanismo e a recuperação básica; não implementa consenso replicado, HA do coordenador ou garantias de produção.

## DFS e transparência
A API escreve o log em `/shared/audit/audit.log`, sem conhecer a localização física do armazenamento. O Compose utiliza um volume Docker partilhado como simulação. O relatório descreve como montar uma exportação NFS no host para obter um DFS real e partilhar logs entre instâncias. O locking do ficheiro serializa escritores; a semântica de locking deve ser validada na implementação NFS concreta.

## Serviços web e interoperabilidade
FastAPI disponibiliza endpoints REST com JSON. Um adaptador independente em Node.js/Express simula o serviço legado de um banco parceiro. A API chama o adaptador através de HTTP interno e recebe uma cotação JSON. Isto demonstra interoperabilidade entre runtimes distintos sem acoplamento directo de código.

## OMG / OMA
A Object Management Architecture da OMG organiza objectos distribuídos em torno de interfaces e serviços comuns. CORBA/ORB abstraía localização e invocação remota, usando IDL para contratos independentes de linguagem. REST e gRPC mantêm o princípio de contratos e chamadas remotas interoperáveis, mas usam HTTP/JSON ou HTTP/2/Protocol Buffers e favorecem serviços menores, independentes e mais simples de integrar em ambientes web. A influência é conceptual: interfaces explícitas, separação de responsabilidades e transparência de localização.

## Segurança
As palavras-passe são protegidas com bcrypt. O serviço emissor assina JWT HS256; as instâncias validam os tokens localmente com segredo partilhado, verificando expiração e papel. O Nginx oferece HTTPS e as ligações PostgreSQL usam TLS. Mensagens de transacção recebem HMAC-SHA-256 e o audit log encadeia cada entrada ao hash anterior, permitindo detectar alterações retroactivas. O protótipo inclui autorização por papel e validação de titularidade da conta de origem.

Os certificados autoassinados e as credenciais de demonstração não são adequados a produção. Seriam necessários certificados de CA, rotação e gestão de segredos, chaves assimétricas, MFA, rate limiting, monitorização, backups e testes de penetração.

## Linguagens e concorrência
Python foi escolhido para o núcleo pela produtividade, ecossistema de serviços web e integração com PostgreSQL. FastAPI executa operações I/O assíncronas e usa workers/threads conforme a configuração. O driver psycopg2 é síncrono neste protótipo; uma versão de produção poderia usar `asyncpg` e filas de tarefas. Node.js foi escolhido para o adaptador legado por oferecer um runtime diferente e um modelo de I/O não bloqueante, demonstrando interoperabilidade.

## Tolerância a falhas e limitações
Os shards são serviços independentes, e a API reporta estados online/offline. Se um nó falhar, operações que dependam dele devem falhar sem serem reportadas como concluídas. O coordenador persiste a decisão 2PC para permitir replay de commits pendentes. O sistema não possui replicação automática dos dados, failover de PostgreSQL, balanceamento multi-região, consensus quorum nem recuperação de desastre. O volume Docker local não é DFS real até ser ligado a NFS/Gluster/HDFS.

## Evidências e validação
As evidências laboratoriais a recolher devem incluir: login; contas e saldos; transferência entre `ACC-EU-001` e `ACC-US-002`; histórico; painel dos nós; integridade SHA-256; indisponibilidade simulada de um shard; e recuperação após restabelecer o serviço. Não se devem inserir capturas fictícias: devem ser obtidas durante a execução real.

## Conclusão
O StarBank oferece um protótipo integrado que cobre os conceitos centrais do enunciado. A implementação é adequada para demonstração e discussão académica, desde que as limitações de 2PC, DFS simulado, certificados de desenvolvimento e ausência de replicação sejam explicitamente apresentadas na defesa.
