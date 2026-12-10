# RSS Companion — cliente Flutter (primeira etapa Windows)

O código é Flutter/Dart e compartilhado entre Windows e Android. A primeira etapa implementada conecta ao backend para:

- cadastro/login próprios do app;
- editar perfis no servidor com foto, banner, tema, apelido, nick Roblox, posição, estatísticas e comprovação (`/api/v1/me/profile`);
- pesquisar jogadores e times, abrir perfis públicos, consultar elencos, idade dos times e vagas (`/api/v1/profiles?q=...`);
- selecionar quais até três vínculos são OFC; vínculos além do limite ficam Multi;
- listar amigos, receber pedidos, enviar pedido e convite de jogo;
- responder aos avisos, pedir entrada em time e administrar elenco/solicitações como conta de time;
- navegar por campeonatos e telas administrativas conectadas às rotas autorizadas do servidor.

O cadastro e o login distinguem perfis de **jogador** e **time**. Todo cadastro exige nick do site, e-mail válido, nick Roblox, senha e aceite da versão atual dos Termos de Uso (copiados do site). O e-mail fica privado no backend. O perfil do jogador aceita foto (ou avatar genérico), banner, tema, apelido de exibição separado do nick Roblox, plataforma e uma das posições GK, Finalizador, Assistente ou Skiller. Gols, assistências e defesas podem ser informados com uma foto de comprovação; a imagem é uma referência visual e não é verificada automaticamente. O time também pode personalizar escudo/foto, banner, tema, região e vagas; a idade aparece a partir da criação da conta. Vitórias oficializadas ficam pendentes das regras que o administrador vai explicar. O backend continua rejeitando cadastro sem aceite ou login com a categoria errada.

A aba **Pesquisa por** pesquisa jogadores e times; a seção **Times** também mostra equipes cadastradas sugeridas aleatoriamente e permite buscar um clube específico. Cada resultado pode ser aberto para consultar o perfil. Jogadores podem enviar pedido de amizade e pedir entrada em um time se o elenco ainda tiver vaga; os pedidos pendentes do próprio jogador ficam sinalizados ao voltar à página. O time decide aceitar direto ou chamar para teste; a sala de teste aparece para ambos em Amigos → Conversas, mas não envia mensagens ainda. Times mostram elenco, vagas e idade calculada desde a criação da conta. O perfil do jogador permite escolher até três vínculos OFC; os demais aparecem como Multi. Se um jogador aceitar um quarto convite marcado OFC, esse novo vínculo passa automaticamente a Multi. As abas **Amistosos** e **Transferências** ficam ocultas para jogador e visíveis para time. O time ainda pode enviar convites OFC ou Multi pela aba Transferências. O jogador responde em **Avisos**; notificações ficam no servidor e são entregues no próximo acesso se estiver offline. A seção Amigos tem a lista de amigos, conversas e convites para jogar; pedidos de amizade e convites chegam em Avisos. Pedidos para entrar em time podem ser aceitos direto ou virar uma sala de teste em Amigos → Conversas. As salas são apenas metadados: o envio de mensagens continua desativado até o cliente P2P/E2E ser implementado e testado.

## Gerar pastas de Windows e Android

Este ambiente não tem Flutter instalado e não consegue compilar um `.exe` de Windows. Em um computador Windows com Flutter SDK e Visual Studio instalado (carga **Desktop development with C++**), abra o terminal nesta pasta e rode:

```powershell
flutter create --platforms=windows,android .
flutter pub get
flutter run -d windows
```

A primeira linha gera os arquivos nativos que faltam no repositório. Depois do teste, um build Windows precisa ser empacotado com as DLLs num instalador; o APK é uma etapa posterior. Não distribua APK/EXE ainda: não houve análise/build do Flutter neste ambiente e o envio de mensagens segue desativado.

## Endereço do backend

Na tela de entrada, informe o endereço que aparece no PythonAnywhere e acrescente `/api/v1`, por exemplo `https://SEU_USUARIO.pythonanywhere.com/api/v1`. A conta/URL ainda deve ser a nova conta, separada do site antigo. Para teste local no mesmo computador, pode usar `http://127.0.0.1:8001/api/v1`.

O token de login é guardado pelo plugin de armazenamento seguro do sistema. O endereço e o nome público da conta ficam em preferências locais.

## Portado do site do Drive

A barra lateral e a página inicial usam a identidade RSS e uma ilustração original de futebol criada para o app. Perfil, pesquisa por jogadores/times, amigos, pedidos de elenco, chats de sala sem mensagens, campeonatos e administração estão ligados à API. A antiga área separada de estatísticas e a aba Chat foram removidas da navegação; estatísticas ficam no perfil e conversas em Amigos. Top BR, amizades com chat real e integração de convites de jogo com os servidores do RSS ainda exigem etapas próprias. Para revelar a Administração, configure `RSS_OWNER_USERNAME` no servidor com o usuário do app da conta proprietária. Configure também `RESEND_API_KEY` e `RSS_EMAIL_FROM` como segredos do servidor para enviar avisos por e-mail; sem isso, os e-mails permanecem na fila.
