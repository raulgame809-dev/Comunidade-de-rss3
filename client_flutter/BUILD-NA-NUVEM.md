# Compilar o Windows sem instalar Flutter no seu computador

O repositório contém o workflow `.github/workflows/build-windows.yml`. Ele usa um runner Windows da nuvem para gerar o app e entrega um ZIP com o `.exe` e as DLLs.

1. Crie/entre numa conta GitHub. Não compartilhe senha ou token.
2. Crie um repositório privado vazio.
3. Extraia o pacote `rss-companion-windows-build.zip` no computador.
4. Envie para o repositório, mantendo as pastas `.github/workflows/` e `client_flutter/`, e faça o commit.
5. No GitHub, abra **Actions → Build RSS Companion for Windows → Run workflow**.
6. Quando terminar com sucesso, baixe o artefato `rss-companion-windows-release` e extraia. Ele contém o executável e as dependências necessárias; não copie só o `.exe`.

O build em nuvem evita instalar Flutter/Visual Studio no seu PC, mas ainda depende de a conta/repositório GitHub permitir Actions. Este protótipo não deve ser distribuído ainda: o chat P2P e a cifra local não estão prontos.
