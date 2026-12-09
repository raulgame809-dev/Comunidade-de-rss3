# RSS Companion para Windows

Esta pasta contém uma edição desktop empacotável do aplicativo RSS Companion. Ela abre a interface local em uma janela própria e não depende de navegador externo.

## Gerar o instalador `.exe` no Windows

1. Instale Node.js LTS.
2. Abra o PowerShell nesta pasta (`desktop-app`).
3. Execute:

```powershell
npm ci
npm run dist:win
```

4. O instalador será criado em `release/`.

Para apenas abrir o aplicativo durante o desenvolvimento, use `npm start`.

## O que esta edição faz e o que ainda não faz

A janela, navegação, formulários e simulações incluídas no HTML funcionam localmente. Esta edição não possui servidor/API, contas reais, mensagens entre dispositivos, envio de e-mail nem revisão compartilhada de relatórios. A troca de perfil é local. Portanto, o instalador não deve ser divulgado como um serviço online pronto.

O arquivo `index.html` é uma cópia da interface independente em `../preview/index.html`, com a linguagem visual adaptada para o aplicativo desktop. O original da prévia continua preservado.
