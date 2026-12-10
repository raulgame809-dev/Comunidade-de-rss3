# Atualização do backend no PythonAnywhere

O domínio informado pelo usuário é `https://dowloadrsscomunidade.pythonanywhere.com/`. A rota pública `/api/v1/health` respondeu `status: ok` durante a inspeção. Este arquivo e o pacote de backend são **para publicação manual**; não foram enviados ao PythonAnywhere por esta conversa.

## Segurança antes de substituir arquivos

1. Faça uma cópia dos arquivos atualmente publicados no PythonAnywhere.
2. **Não apague nem substitua o banco SQLite nem a pasta de perfis** (`data/companion.sqlite3` e `data/perfis`). O pacote de atualização não contém esses dados.
   O backend cria a tabela de mensagens do chat ao iniciar. Preserve o banco: ele contém contas, amizades e, após o uso do chat, mensagens privadas individuais.
3. Preserve as variáveis secretas já configuradas, especialmente `RESEND_API_KEY` e `RSS_EMAIL_FROM`.
4. Atualize os arquivos da aplicação a partir do pacote de backend e recarregue a aplicação Web no painel PythonAnywhere.

## Chat individual

A versão atual do app envia texto pelo backend. Mensagens ficam armazenadas no SQLite do servidor sem expiração automática neste momento; não há criptografia ponta a ponta. Isso é chat individual entre amigos aceitos, não P2P, grupos ou chamadas.

## Exclusão da própria conta

A atualização do app adiciona `DELETE /api/v1/me/account`. Para que o botão de exclusão funcione, publique o `app.py` atualizado e recarregue o Web app. A rota exige sessão autenticada, senha atual e confirmação do nick; remove os dados e mídias da própria conta e invalida as sessões. Contas administrativas e contas com registros administrativos dependentes são bloqueadas para evitar perder o acesso de administração ou apagar registros vinculados. Faça o teste somente com uma conta descartável: a exclusão é permanente. Não substitua o banco SQLite nem a pasta de perfis.

## Administrador inicial

O backend usa o campo `username` único da conta, não o apelido de exibição. Configure no ambiente PythonAnywhere, antes de importar `app.py`:

```python
import os
os.environ['RSS_ADMIN_USERNAME'] = 'DitadormbappeOFC'
```

O valor é comparado sem diferenciar maiúsculas/minúsculas. A conta precisa existir com esse nick único do site. O acesso administrativo não é concedido a uma conta apenas por ter esse texto como apelido de exibição.

`RSS_OWNER_USERNAME` é uma configuração separada para a conta proprietária que pode conceder/remover outros administradores. Não altere a configuração existente sem necessidade.

## Verificação depois do reload

1. Abra `https://dowloadrsscomunidade.pythonanywhere.com/api/v1/health`; a resposta esperada inclui `"status":"ok"`.
2. Entre no aplicativo com uma conta de teste e confirme login, perfil e carregamento do banner.
3. Confirme que a conta cujo nick único é `DitadormbappeOFC` recebe `is_admin: true` em `/api/v1/admin/status` após autenticar.
4. Só publique o link do `.exe` depois de gerar e testar um instalador Windows. O botão de download continua desativado até existir esse arquivo.

Não envie senha da conta PythonAnywhere, token de API ou chave Resend em arquivos ou mensagens. O `.env.example` não contém segredos reais.
