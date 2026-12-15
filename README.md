# Esteira-Microcontroladores

Uma esteira para controle de qualidade de produtos, com uma câmera que identifica os produtos
com visão computacional e lê QR codes que identificam o estado dos produtos,
integrada com um braço mecânico que move os produtos de acordo com seus estados.

## Arquitetura

O sistema é dividido em três partes principais:

* **Interface web**: Exibe o vídeo e os indicadores, e envia os comandos de iniciar, pausar e parar para o backend.
* **Backend**: Coordena a câmera e a visão computacional, comunica a esteira e o braço por portas seriais e registra as classificações no banco de dados.
* **Hardware**: o Arduino controla a esteira e lê o sensor de distância e o backend usa o módulo PhantomX para controlar o braço mecânico.

As pastas [arduino](arduino/) e [computer_vision](computer_vision/) na root estão lá para facilitar os testes, mas a versão final dos arquivos que é executada estão nas pastas com os mesmos nomes dentro de [PaginaControle/backend](PaginaControle/backend/). Adicionalmente, o módulo [phantomx](PaginaControle/backend/phantomx/) foi desenvolvido pelo professor e importado para fazer o controle da garra.

Durante a operação, a esteira posiciona um produto na área da câmera, a visão computacional detecta o produto e lê seu QR code, o backend associa "confirmar", "repetir" ou "cancelar" a uso, conserto ou descarte, respectivamente. Em seguida, o braço recolhe o produto e o direciona conforme a classificação. O painel recebe os indicadores pela rota `/indicadores` e o vídeo pela rota `/video`.

## Instalação

Para instalar, baixe as seguintes bibliotecas:

* Flask
* Flask-Cors
* PyMongo
* PySerial
* OpenCV
* NumPy
* Matplotlib

E instale também:
* node.js

Conecte a camera e o braço mecanico no USB do computador, ligue o braço na tomada e a esteira a uma fonte de 5 volts.

Execute o arquivo [esteira.c](arduino/esteira.c) no arduino da esteira.

Depois, verifique os ports da esteira e do braço mecânico, e modifique
CONVEYOR_PORT (por padrão COM57) no arquivos [main.py](PaginaControle/backend/main.py)
e PHANTOMX_PORT (por padrão COM59) no arquivo [arm.py](PaginaControle/backend/arm.py).

Então, inicie o banco de dados com:

`cd .\PaginaControle\backend`

`py main.py`

Em outro terminal, abra a página com:

`cd .\PaginaControle\meu-app`

`npm.cmd install vite` (se o vite não estiver instalado)

`npm.cmd run dev`

E abra a página no navegador.
