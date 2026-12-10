# Gerar o app Windows

Este projeto ainda é código-fonte; não contém um `.exe` pronto.

No computador Windows:

1. Instale Flutter SDK e configure-o no PATH.
2. Instale Visual Studio 2022 com a carga **Desktop development with C++** e um Windows SDK.
3. Extraia o ZIP do projeto e abra `client_flutter`.
4. Dê dois cliques em `BUILD-WINDOWS.bat`.
5. Quando terminar, o app fica em `build/windows/x64/runner/Release/`.

Distribua a pasta `Release` inteira. O `.exe` depende dos arquivos DLL e de dados ao lado; não copie somente o executável. Ainda não distribua para usuários: chat P2P e criptografia local não estão prontos.
