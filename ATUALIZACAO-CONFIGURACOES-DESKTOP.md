# Atualização do RSS Companion — configurações (cliente Desktop)

## O que foi alterado

- Atalho **Configurações** no cabeçalho, página inicial e navegação.
- Ajuste da barra lateral recolhida para deixar visíveis os controles de expandir e sair; o rodapé mostra o nick da conta conectada.
- Preferência local de tema claro/escuro e quatro cores de destaque: Verde RSS, Âmbar, Azul e Roxo. As escolhas ficam salvas neste computador e não mudam o tema público do perfil.
- Ações de **Trocar de conta** e **Sair da conta** voltam à tela de login e encerram a sessão no servidor, sem apagar o cadastro.
- Exclusão permanente da própria conta, protegida por senha atual, confirmação digitando o nick e confirmação final. A rota do servidor remove os dados associados e mídias da conta. Contas administrativas ou com registros administrativos dependentes são bloqueadas para evitar perda de controle/registros.

## Arquivos alterados

- `desktop-app/index.html` — interface e preferências do app.
- `app.py` — rota autenticada `DELETE /api/v1/me/account`.
- `tests/test_api.py` — testes de confirmação, exclusão/cascata e proteção de conta administrativa.
- `PYTHONANYWHERE-ATUALIZACAO.md` — instrução de atualização manual do backend.

## Verificação feita

- `python -m pytest -q`: **26 testes passaram**.
- `python -m py_compile app.py tests/test_api.py`: passou.
- `node --check` nos scripts Electron e no JavaScript inline de `index.html`: passou.
- O app não foi renderizado visualmente nesta máquina: não há Electron/Chromium disponível. Nenhum instalador `.exe` foi compilado.
- A atualização do backend não foi enviada ao PythonAnywhere nesta tarefa.

## Antes de usar a exclusão de conta

A função requer que o `app.py` atualizado seja enviado manualmente ao PythonAnywhere e que o Web app seja recarregado. Faça backup dos arquivos do backend, mas preserve `data/companion.sqlite3` e `data/perfis` — não substitua esses dados. Teste a exclusão apenas com uma conta descartável; ela é permanente.
