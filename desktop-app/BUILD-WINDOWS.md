# RSS Companion Desktop — pacote de fonte

Esta pasta contém a edição Electron do RSS Companion. O cliente foi parcialmente conectado à API HTTPS `https://dowloadrsscomunidade.pythonanywhere.com/api/v1`; isso ainda exige teste funcional contra o serviço publicado. O app preserva o fluxo de mídia/banner do perfil e apresenta erros de API dentro da interface sempre que possível. Isso não intercepta toda mensagem gerada pelo Windows ou por falhas do sistema operacional.

## Gerar um instalador Windows pelo GitHub Actions

O workflow está em `.github/workflows/build-rss-desktop.yml` e usa um runner Windows hospedado pelo GitHub. Para executar:

1. Envie os arquivos do projeto para o repositório GitHub, preservando a estrutura de pastas (inclua `desktop-app/` e `.github/workflows/build-rss-desktop.yml`).
2. No GitHub, abra **Ações** e selecione **Build RSS Companion desktop**. Se ainda não aparecer, confirme que o arquivo `.github/workflows/build-rss-desktop.yml` está no branch padrão e que Actions estão permitidas.
3. Clique em **Executar workflow**, escolha o branch publicado e confirme.
4. Aguarde o trabalho terminar. Abra a execução concluída; em **Artefatos**, baixe `RSS-Companion-Windows`. O `.exe` gerado é artefato de teste até que instalação, atualização, assinatura e conexão com o servidor sejam verificadas.

O workflow também roda quando mudanças são enviadas a `desktop-app/**` ou ao próprio workflow. Não é necessário GitHub Desktop. Se for executar localmente em Windows, abra PowerShell nesta pasta e rode `npm ci` e `npm run dist:win`; o resultado fica em `release/`.

## Limites importantes

- O código fonte não é um instalador e nenhum `.exe` acompanha este pacote.
- A integração com a API é parcial; não foi validado o fluxo completo no Electron contra o servidor público.
- O chat individual por texto usa a API, guarda mensagens no banco do servidor sem criptografia ponta a ponta e atualiza a conversa a cada quatro segundos. O servidor não aplica expiração automática; não envie segredos. Grupos, salas de teste, chamadas e P2P não fazem parte do chat.
- Algumas outras áreas ainda são locais ou não integradas, incluindo amistosos, relatórios de comprovante e parte da moderação/estatísticas.
- Os totais do Top GK agora são mensais e separados por plataforma no backend, mas só entram no ranking depois da confirmação administrativa. A confirmação precisa registrar uma referência de conferência; o app não valida automaticamente o relatório original.
- A alteração de banner usa o endpoint de mídia e precisa de teste funcional autenticado no Electron.
- Erros da API são apresentados na interface da aplicação. Erros nativos de Windows, encerramentos forçados e falhas fora do controle do app não podem ser garantidamente substituídos por uma tela própria.
- Não publique credenciais, `.env`, banco de dados nem dados de usuários junto com os fontes.
