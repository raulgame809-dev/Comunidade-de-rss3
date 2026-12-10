# RSS Companion — página de download + backend

O frontend e o backend agora ficam **no mesmo projeto e no mesmo Flask**:

- `GET /` — página simples com as opções Windows e Android. Os botões seguem desativados, sem instaladores.
- `/api/v1/*` — API auxiliar para o futuro aplicativo.
- `templates/download.html` — interface da página.
- `app.py` — API e rotas do site.
- `tests/test_api.py` — testes automatizados.
- `client_flutter/` — primeira interface Flutter para Windows (projeto-base compartilhável com Android).

Este projeto é isolado do site antigo. Não copia páginas, módulos, usuários, banco JSON ou chaves dele. O app e o servidor ainda não estão conectados ao site publicado.

## Funções atuais do backend

- cadastro/login separado do site anterior, token Bearer e logout;
- perfis em JSON individual, mídia/prova de estatísticas e pesquisa pública de jogadores e times;
- amizades, convites para jogar e avisos persistentes, com fila de e-mail Resend opcional;
- elenco e limite de vagas definidos pelo time, pedidos para entrar, aprovação direta ou sala para teste;
- campeonatos oficiais (X1 ou times), administração de permissões, análise de denúncias e suspensões temporárias;
- conversas privadas individuais entre amigos aceitos, com histórico e atualização periódica pelo servidor;
- registro/revogação de aparelhos, presença e APIs separadas de sinalização/caixa opaca P2P;
- exportação de metadados básicos da conta.

O chat individual desta edição armazena mensagens de texto no banco do servidor e não é criptografado ponta a ponta. Apenas amigos aceitos podem abrir e ler a conversa; salas de teste, grupos, voz/vídeo e P2P não fazem parte deste chat.

A API e a página estão servidas pela mesma origem, então o futuro app web pode chamar `/api/v1/...` sem CORS extra. Para apps nativos, HTTPS ainda é obrigatório quando publicado.

## Identidade do app

O aplicativo usa cadastro/login próprios, separados do site RSS antigo. Os perfis do novo app são criados no servidor, não importados do site anterior. Cada arquivo em `data/perfis/` contém apenas campos públicos do perfil (nome, nick do jogo, posição, plataforma e bio); senhas, tokens e chaves privadas não vão nessa pasta.

## Limites de segurança e conexão

O chat individual atual envia texto ao backend e o histórico fica no banco de dados do servidor sem expiração automática neste momento; não use para segredos. O servidor pode acessar o conteúdo. Isso é separado das rotas P2P legadas: a API trata a caixa P2P como string opaca, mas não consegue verificar que foi cifrada; envelopes P2P podem ficar temporariamente por até sete dias. O app Electron ainda não implementa um cliente WebRTC nem criptografia ponta a ponta.

Esta API oferece signaling e store-and-forward HTTP. Ela não implementa o cliente WebRTC, TURN, retransmissão de mídia/arquivos grandes, push notifications nem relay ao vivo por WebSocket. Portanto, o backend é uma ajuda/fallback, não uma promessa de que toda conexão P2P funcionará ou nunca terá atraso. Ainda não foi feito teste de carga nem estimativa confirmada para 40 usuários.

## Rodar localmente

Linux/macOS:

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Windows:

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Abra `http://127.0.0.1:8001/`. O endpoint de verificação fica em `http://127.0.0.1:8001/api/v1/health`.

Para os testes:

```bash
python -m unittest discover -s tests -v
```

O servidor embutido do Flask é somente para desenvolvimento. Antes de publicar, use HTTPS, WSGI de produção, armazenamento persistente e reveja a configuração de origem. Não fiz deploy.

## Dados e configuração

O backend usa um SQLite próprio (`data/companion.sqlite3` por padrão), separado do JSON do site antigo. O arquivo de banco é criado ao executar a API e ignorado pelo Git. Não compartilhe um banco real nem coloque credenciais no pacote.

- `RSS_BACKEND_DB` — caminho do banco SQLite de contas e relações.
- `RSS_PROFILE_DIR` — pasta de arquivos JSON dos perfis; por padrão `data/perfis/`.
- `RSS_ALLOWED_ORIGINS` — origens web autorizadas, separadas por vírgula, se o app for hospedado em outra origem.
- `RSS_ADMIN_USERNAME` — nick único do site com administração inicial; padrão `DitadormbappeOFC`. O perfil de exibição não é usado para conceder esse acesso.
- `RSS_OWNER_USERNAME` — proprietário que pode conceder/remover outros administradores; opcional.
- `RESEND_API_KEY` e `RSS_EMAIL_FROM` — chave e remetente verificado do Resend. Sem ambos, os e-mails ficam na fila do servidor; configure como segredos e reinicie o backend. Nunca coloque a chave no código.
- `PORT` — porta local; padrão `8001`.

## Rotas v1

As rotas de usuário usam `Authorization: Bearer <token>` após cadastro/login. As respostas da API usam `Cache-Control: no-store`.

- `GET /api/v1/health`
- `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/me`
- `GET/PUT /api/v1/me/profile` (JSON ou multipart para avatar/banner/prova), `GET /api/v1/profiles?q=...&type=player|team`, `GET /api/v1/profiles/<id>` e `/api/v1/profiles/<id>/media/<avatar|banner|proof>`
- `POST /api/v1/devices`, `GET /api/v1/devices`, heartbeat e revogação
- pedidos/listagem/aceitação/recusa/cancelamento de amizade; listagem de amigos e aparelhos públicos
- `GET /api/v1/transfers/players?q=...`, pedido de filiação OFC/Multi, resposta de jogador e lista de convites do time
- `GET /api/v1/notifications`, entrega persistente offline e marcação de leitura; avisos novos também entram na fila de e-mail Resend
- `/api/v1/friends/...` — amizade, criação de conversa individual e convites para jogar
- `GET/POST /api/v1/chats/<thread_id>/messages` — histórico e envio de mensagens para amigos aceitos (até 2.000 caracteres; limite de 60 envios por minuto por conta; lista até as 100 mais recentes)
- `/api/v1/teams/...` — pedidos para entrar no elenco, consulta dos pedidos pendentes do jogador, decisão direta/teste/recusa e limite configurável de elenco
- `GET /api/v1/profiles?type=team` sem `q` — lista até 20 equipes sugeridas aleatoriamente; com `q`, pesquisa por nome/atributos
- `/api/v1/reports` — denúncias; `/api/v1/admin/...` — administração, suspensão temporária e criação de campeonatos oficiais
- `/api/v1/tournaments` — campeonatos filtrados por categoria de jogador/time e elegibilidade geral ou lista manual
- `GET /api/v1/rankings/top-gk?season=AAAA-MM&platform=Mobile|Console|PC` — defesas mensais confirmadas
- `POST /api/v1/admin/top-gk` — administrador confirma/atualiza o total mensal e registra a referência de conferência; plataforma vem do perfil GK
- `POST/GET /api/v1/p2p/signals` e ACK
- `POST/GET /api/v1/p2p/inbox` e ACK
- `GET /api/v1/export` — metadados básicos, não histórico de conversas; mensagens ficam no banco do servidor sem expiração automática neste momento

## Cliente Flutter (Windows)

Veja `client_flutter/README.md`. O cliente já expõe edição de perfil, busca, amigos/convites de jogo, avisos, pedidos e gestão de elenco, campeonatos e telas administrativas conectadas às APIs. A descrição acima se refere ao cliente Flutter, não ao Electron; o cliente Flutter ainda não envia mensagens. O chat por servidor foi conectado apenas na edição Electron. P2P e criptografia ponta a ponta no cliente, TURN/relay e distribuição para múltiplos usuários não são apresentados como prontos. O ambiente atual não tem Flutter/Dart, então não foi possível analisar nem compilar o cliente. Veja limitações e passos de build em `client_flutter/BUILD-NA-NUVEM.md`.

## Cliente nativo Windows

A direção escolhida é um cliente Flutter nativo para Windows (`.exe`); Android fica para depois. O código-fonte e workflow de build estão no ZIP para GitHub Actions. Ainda não há executável validado para distribuição; o site de download mantém o botão desativado. O site antigo não foi alterado.

Este ambiente é Linux e não compila Windows. A compilação final precisa rodar em Windows ou em um runner Windows na nuvem. A página de downloads mantém o botão de EXE desativado até existir um build testado. O site antigo e o servidor continuam sem alteração em produção.

## Edição desktop RSS Companion (janela Windows)

A pasta `desktop-app/` empacota a interface local do RSS Companion em uma janela Electron. O código de empacotamento e o workflow Windows estão em `desktop-app/BUILD-WINDOWS.md` e `.github/workflows/build-rss-desktop.yml`. No GitHub Actions, o instalador `.exe` sai como artefato `RSS-Companion-Windows` após um build bem-sucedido.

Esta edição desktop é um invólucro da interface HTML e não é o cliente Flutter nativo. O Electron chama a API HTTPS de `dowloadrsscomunidade.pythonanywhere.com` por uma ponte IPC restrita; cadastro/login, perfil, banner, pesquisa, amizades, pedidos OFC/Multi, avisos, campeonatos e Top GK usam as rotas do backend. O token é salvo com `safeStorage` quando disponível. Erros de API aparecem dentro do app, não como janela de erro do Windows. O Top GK é mensal, separado por plataforma, e só lista totais de defesas confirmados por administrador com uma referência de conferência. A publicação no PythonAnywhere e o instalador Windows ainda precisam ser executados e testados fora deste ambiente.
