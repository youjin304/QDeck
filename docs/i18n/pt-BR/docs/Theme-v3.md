# Guia de teste de tipografia visual

[简体中文](../../../Theme-v3.md) · [繁體中文](../../zh-TW/docs/Theme-v3.md) · [English](../../en/docs/Theme-v3.md) · [日本語](../../ja/docs/Theme-v3.md) · [한국어](../../ko/docs/Theme-v3.md) · [Deutsch](../../de/docs/Theme-v3.md) · [Français](../../fr/docs/Theme-v3.md) · [Español](../../es/docs/Theme-v3.md) · [Italiano](../../it/docs/Theme-v3.md) · [Русский](../../ru/docs/Theme-v3.md) · [Türkçe](../../tr/docs/Theme-v3.md) · [Bahasa Indonesia](../../id/docs/Theme-v3.md) · [Tiếng Việt](../../vi/docs/Theme-v3.md) · [Polski](../../pl/docs/Theme-v3.md)

> Tradução automática. Consulte o original em chinês.

Por favor, use-o juntos [QDeck 5.37](https://github.com/youjin304/QDeck/releases/tag/v5.37) e [Editor de Tema 1.1.0](https://github.com/youjin304/QDeckThemeEditor/releases/tag/v1.1.0) Versão oficial. Atualize manualmente as versões de avaliação anteriores com o mesmo número de versão.

1. Importe um tema no editor ou comece a partir de uma predefinição e dê um novo nome à sua criação. Clique em "Composição e controles".
2. Selecione “Prioridade de desempenho” ou “Monitoramento de coluna dupla” para mudar rapidamente o layout de visão geral. Arraste os dois cartões de monitoramento para trocar de posição. Arrastar para uma linha exclusiva de informações do dispositivo, modo de desempenho ou placa gráfica e tela interna trocará a linha inteira. Você também pode selecionar um cartão e usar os botões à direita para movê-lo.
3. "Linha única" moverá o cartão de monitoramento selecionado para a próxima linha. As linhas de monitoramento adjacentes podem ser mescladas. A divisão de linhas pode exigir rolagem. O controle deslizante de largura só é válido para placas de monitoramento lado a lado. A configuração é uma proporção relativa e o programa principal manterá a largura mínima do texto.
4. Ajuste o espaçamento, os interruptores e as formas dos pontos de controle da curva. Desfazer retém até as últimas 30 etapas. Cancelar descartará todas as modificações nesta caixa de diálogo. "Padrão" apenas redefine a disposição e a largura, e "Restaurar tudo" também redefine o espaçamento e os controles. A correspondência de cores e as ilustrações não são afetadas.
5. Clique em Concluído e em "Visualização da página inteira". O diagrama esquemático à esquerda é usado para ajustar a sequência. O tamanho real está sujeito à janela de simulação independente. Verifique os fãs e as configurações, desative a visualização, exporte JSON. Importe-o nas configurações do QDeck de suporte → Tema e correspondência de cores.

## Formato

Herdar [camada v2](Theme-v2.md) e limite de 2 MiB. Atualize para a versão inteira 3 somente se houver alterações na tipografia ou na aparência do controle. layout.rows tem de 4 a 6 linhas não vazias. Dispositivo, desempenho e gráficos ocupam uma linha. CPU, GPU e memória podem ser combinados. Cada chave aparece uma vez. layout.widths fornece números inteiros de 2 a 5 para cada uma das três teclas do monitor. A lacuna é de 4 a 22 pixels lógicos, a chave é 0 círculo, 1 quadrado arredondado e 2 linhas gravadas, e o marcador é 0 círculo, 1 quadrado, 2 losangos e 3 flocos de neve. Rejeite chaves desconhecidas e cartões perdidos. Depois de restaurar tudo e concluir, v2 é exportado com camadas e v1 é exportado sem camadas.

Atualmente, apenas os cartões de visão geral suportam a composição tipográfica. Outras páginas mantêm sua estrutura original. Os nós switch e fan são desenhados pelo programa principal sem alterar sua lógica. O pacote temático não possui nenhuma injeção de controle, script, coordenadas absolutas ou recursos de carregamento de recursos externos.


## Expressões e status

Abra "Composição e controles → Emoticons de status" e primeiro selecione Escritório, Jogo, Furioso, Ligar ou Desligar. Clique em “Importar imagem” para selecionar um arquivo local ou selecione uma camada de personagem existente no menu suspenso e clique em “Reutilizar camada”. Após configurar um por um, clique em “Salvar emoticon → Concluído → Visualização de página inteira”. Não há necessidade de fazer upload para a web. Em tamanhos pequenos, recomenda-se usar avatares grandes e com fundos transparentes, e manter o mesmo centro em cada pose.

- O modo de desempenho oferece suporte a PNG ou GIF de 1 a 6 quadros, exibe 24 pixels lógicos, tem um intervalo de loop uniforme de 160 milissegundos e não retém o atraso do GIF original. Ele só será reproduzido quando estiver selecionado e visível e a animação da interface estiver habilitada. Exibe o primeiro quadro após desligar a animação.
- O switch suporta apenas imagens estáticas, exibindo 14 pixels lógicos. Os diagramas de estado têm precedência sobre as gravuras. Quando nenhuma imagem é definida, a própria forma do controle é usada.
- Máximo de 4 MiB por arquivo, 512 de lado para GIFs e 2.048 de lado para PNGs. GIFs extra longos precisam ser encurtados com antecedência. O editor não oferece funcionalidade de desenho quadro a quadro.
- layout.faces usa PowerSaving, Game, HighPerformance, switch_on, switch_off como chaves. O valor é uma matriz de quadros não vazia, trocando apenas um quadro, padrão Base64 de 48 × 48 RGBA8888 pixels por quadro. O programa principal lê apenas pixels de comprimento fixo e não decodifica GIFs.



## Substitua ícones e texto oculto

Entre em "Composição e controles → Ícones e texto". Selecione “Ícone original + decoração direita”, “Substituir ícone original por caractere” ou “Usar apenas ícone original” para CPU, GPU e memória respectivamente. Você pode marcar para ocultar o título e passar o mouse sobre o ícone para visualizar o nome. A imagem de substituição usa a área correspondente "Personagem e Textura", o tamanho do ícone é limitado a 24–42 pixels lógicos e a opacidade é de no mínimo 50%. Use ícones integrados se a imagem estiver faltando.

Marque Mostrar apenas ícones na barra lateral para recolher a barra lateral por padrão e ainda expandi-la por meio do botão de menu. O padrão da barra lateral pode ser alterado em “Ícones e Pop-ups”. Quando o modo de desempenho exibe apenas expressões, o primeiro quadro é exibido para itens não selecionados e o texto é retido para imagens ausentes. Alarmes, temperaturas, status, valores e instruções de operação são mantidos. Para definir ícones e texto, você precisa clicar em Salvar modo de exibição e clicar em Concluir.

layout.headers deve conter CPU, GPU, memória. 0, 1 e 2 são ícones lado a lado, de substituição e originais, respectivamente, e adicionar 3 significa ocultar o título. nav_icons e mode_icons são valores booleanos que controlam a barra lateral e o texto do botão de desempenho. O antigo tema permanece inalterado.

## Seleção

Atualize os dois aplicativos. No layout, ajuste a seleção da navegação, configurações e botões segmentados. Os perfis de ventilação usam os ícones de desempenho. Para versões antigas, use o estilo padrão e remova os novos ícones.

0 = Padrão · 1 = Cor sólida · 2 = Contorno · 3 = Pílula

 `layout.highlight` · `layout.faces.fan_custom` · `layout.faces.fan_read` · `layout.faces.fan_follow`
