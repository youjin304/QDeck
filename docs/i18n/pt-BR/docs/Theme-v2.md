# Guia de criação de tema de camada

[简体中文](../../../Theme-v2.md) · [繁體中文](../../zh-TW/docs/Theme-v2.md) · [English](../../en/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Deutsch](../../de/docs/Theme-v2.md) · [Français](../../fr/docs/Theme-v2.md) · [Español](../../es/docs/Theme-v2.md) · [Italiano](../../it/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Türkçe](../../tr/docs/Theme-v2.md) · [Bahasa Indonesia](../../id/docs/Theme-v2.md) · [Tiếng Việt](../../vi/docs/Theme-v2.md) · [Polski](../../pl/docs/Theme-v2.md)

> Tradução automática. Consulte o original em chinês.

[Código-fonte do QDeck 5.37](https://github.com/youjin304/QDeck) com [Código fonte do Editor de Tema 1.1.0](https://github.com/youjin304/QDeckThemeEditor) qdeck_theme_pack.py compartilhado. A versão mais antiga do programa na página de download suporta apenas v1.

1. Abra o template no editor, preencha o nome e marque as cores claras e escuras respectivamente. Ambos os modos compartilham um conjunto de materiais transparentes.
2. Entre em "Personagens e Texturas", selecione uma área e importe um PNG transparente. Suporta a imagem inteira ou um tríptico de imagens de largura igual. Recomenda-se preparar cada quadro com 320 × 320 pixels com cerca de 5% de espaço em branco em todos os lados. Entrada de até 32 MiB, 4.096 por lado, 8 milhões de pixels no total.
3. Ajuste o tamanho, o alinhamento e a opacidade da área e clique em Concluído. As áreas sem camadas são automaticamente recolhidas. O alinhamento à esquerda e à direita dentro de uma área de largura fixa pode ter o mesmo efeito. A camada lado a lado ajusta apenas o período e a transparência. Use "Ícones e Pop-ups" para substituir ícones pequenos e é recomendado manter contornos funcionais facilmente identificáveis.
4. Coloque a pasta da versão portátil confiável do QDeck 5.37 QDeck ao lado do programa editor. Deve haver QDeck.exe no diretório. Clique em “Visualização de página inteira” para alternar entre seis páginas, verificar as janelas suspensas, pressionadas e pop-up. A visualização é iniciada com --sim e uma configuração temporária separada, que limpa o diretório temporário QDeckPreview-* após o fechamento. Os pequenos cartões no editor exibem correspondência de cores e miniaturas, e o layout final está sujeito à visualização de página inteira.
5. Exporte JSON e importe em Configurações do QDeck → Tema e correspondência de cores. Mantenha os ativos originais do projeto PNG. Para usar uma versão mais antiga, exporte v1 após remover todas as camadas. Ilustrações de terceiros exigem confirmação de autorização separada.

## Convenção de dados

v2 herda o nome, claro, escuro, ícones e estilo de v1, define a versão como um número inteiro 2 e adiciona um objeto de camadas. As teclas são limitadas a rail, cpu, gpu, memória, ventiladores, teclado, histórico, configurações, ajuda, pop-up e bloco, que por sua vez correspondem à navegação, três cartões de visão geral, ventiladores, teclado, histórico, configurações, descrição, caixa de mensagem e bloco de fundo. Cada item deve conter exatamente os quatro campos a seguir.

|Campo|restrição|
|---|---|
|image|160 × 160 RGBA8888, linha por linha começando no canto superior esquerdo, sem cabeçalho de arquivo, Base64 padrão, não pode ser totalmente transparente|
|size|Inteiro 20–200, a unidade é um pixel lógico, limitado pelo espaço disponível do controle|
|opacity|Número inteiro de 1 a 100, agrupamento real em até 13%|
|align|Número inteiro 0 à esquerda, 1 ao centro, 2 à direita, lado a lado ignorado|

Os arquivos podem ter até 256 KiB para v1 e 2 MiB para v2. QPixmap é gerado na memória após verificação de comprimento fixo de pixel simples. O tema não aceita scripts, caminhos externos ou QSS customizado. As importações inválidas são rejeitadas e os itens danificados na configuração são ignorados. O tileless v2 usa padrões de pontos. O efeito de seleção de navegação é herdado dinamicamente e o temporizador de animação não é criado para materiais estáticos. Botões do sistema de janelas, layouts arbitrários, grade de nove quadrados e mapas estado por estado ainda não estão disponíveis.

O programa principal prepara dependências de acordo com o warehouse docs/development e Construction.md e executa python -m PyInstaller qdeck_520.spec. O editor instala o require.txt de acordo com o README e executa python -m PyInstaller QDeckThemeEditor.spec. Execute os testes python -m unittest discover -s nos dois armazéns, respectivamente.
