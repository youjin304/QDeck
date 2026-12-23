# QDeck

[简体中文](../../README.md) · [繁體中文](zh-TW.md) · [English](en.md) · [日本語](ja.md) · [한국어](ko.md) · [Deutsch](de.md) · [Français](fr.md) · [Español](es.md) · [Italiano](it.md) · [Русский](ru.md) · [Türkçe](tr.md) · [Bahasa Indonesia](id.md) · [Tiếng Việt](vi.md) · [Polski](pl.md)

> Tradução automática. Consulte o original em chinês.


Selecione o idioma da interface em "Configurações → Tela e texto → Idioma". Ao copiar um monitor, a lista exibirá a taxa de atualização do sinal, a resolução da área de trabalho e o compartilhamento da configuração da taxa de atualização de cada tela, respectivamente. Para ajustar individualmente, selecione a extensão com Win + P.

A versão atual do código-fonte é **QDeck 5.37**。[Tipografia, ícones e emoticons de status v3](pt-BR/docs/Theme-v3.md) · [Guia de criação e compatibilidade de tema de camada](pt-BR/docs/Theme-v2.md) · A versão na página de download está sujeita à marca Release.

**Console de terceiros do Quanta Notebook · Windows x64**

Visualize a temperatura e a velocidade do ventilador, edite as curvas do ventilador e alterne as marchas de desempenho. QDeck exibe placas gráficas e opções de iluminação por recursos de firmware e oferece suporte à exportação de CSV e relatórios de diagnóstico.

[Baixe a versão mais recente](https://github.com/youjin304/QDeck/releases/latest) · [Atualizar registro](https://github.com/youjin304/QDeck/releases) · [Pergunta de feedback](https://github.com/youjin304/QDeck/issues)

## uso pela primeira vez

1. **Versão de instalação**correr `QDeckSetup.exe`, siga as instruções para selecionar o local de instalação.**Versão portátil**Descompressão completa `portable.zip`, execute o `QDeck.exe`。
2. Abra "Visão geral → Detalhes do dispositivo" para visualizar o modelo, versão do firmware e funções identificadas. O padrão é somente leitura quando iniciado pela primeira vez e os ventiladores são programados pela máquina original.
3. Se você precisar assumir o controle do ventilador, primeiro saia das outras ferramentas de ajuste de velocidade, depois vá em "Ventilador → Programação do Ventilador" e selecione "Seguir Curva". Se não puder ser ativado, verifique os resultados da verificação nesta página.

Ambas as distribuições incluem Python, Qt, samplers e `ec-probe`. Não há necessidade de instalar um NBFC adicional, especificar um caminho de instalação ou pré-instalar o ControlCenter original. Algumas operações requerem privilégios de administrador.

Para a versão instalada, você pode verificar e instalar atualizações em “Configurações → Sobre o QDeck”. Para a versão portátil, saia do programa da bandeja e descompacte completamente a nova versão.[Solução de problemas na inicialização](pt-BR/docs/开机自启.md)

### Gerenciamento de periféricos e teclado

1. Abra "Periféricos → Gerenciamento de teclado". Pode haver múltiplas interfaces para o mesmo teclado, e um receptor de mouse também pode ser incluído nos candidatos externos.
2. Clique em “Desativar teclado integrado”, mantenha o QDeck em primeiro plano e pressione F8 com um teclado externo em 20 segundos. Somente teclados externos reconhecidos podem passar na verificação. Dispositivos que suportam desativação temporária exibirão "Restaurar teclado integrado".
3. Clique em Restaurar ou desconecte o teclado ou receptor recém-verificado. Ele ainda monitorará após retrair a bandeja e também tentará restaurar ao sair. Se o receptor ainda estiver online após o teclado sem fio ser desligado, restaure-o manualmente. Mantenha a entrada normal quando o reconhecimento do dispositivo não for claro e o sistema não suportar a desativação. Se a recuperação não for confirmada, habilite o teclado no Gerenciador de Dispositivos ou reinicie.
4. "Limpar por 60 segundos" suspende todas as entradas normais do teclado e o mouse ainda pode ser usado. Você pode clicar em "Finalizar limpeza" para retomar antecipadamente. Algumas combinações de chaves de segurança do sistema e teclas Fn de hardware ainda podem funcionar.

5.36.8 Adicionada entrada de filtro experimental para teclado integrado 911X. Ele é fornecido apenas com hardware compatível e um ambiente de interceptação instalado separadamente. Um teclado externo ainda é necessário para verificação. O pacote de instalação não contém drivers. veja [Análise do teclado 911X](pt-BR/docs/911X键盘评估.md)。

### Tópico

Importe o arquivo do tema em "Configurações → Correspondência de tema e cores". Para criar e compartilhar temas, use um site independente [Editor de temas QDeck](https://github.com/youjin304/QDeckThemeEditor). Veja [Guia de criação de temas, exemplos e lista de ícones](https://github.com/youjin304/QDeckThemeEditor/blob/v1.0.0/docs/README.md)。

### leitura de memória

Azul na visão geral representa a memória física e âmbar representa o arquivo de paginação do Windows. A largura das duas seções é alocada de acordo com suas respectivas capacidades, e as seções mais escuras e mais claras indicam usadas e restantes. Os dois itens são calculados separadamente e o uso do arquivo de paginação não é igual ao valor de envio do sistema. Teal representa memória de vídeo dedicada. Passe o mouse sobre o rótulo, a leitura ou a barra de cores para ver os detalhes.

### Leitura de curva

As linhas azuis e verdes da visão geral mostram as últimas 48 amostras de temperatura da CPU e GPU, respectivamente, com os dados mais recentes na extremidade direita. Ambos os gráficos são dimensionados por faixa de temperatura. Mova o mouse sobre o gráfico para visualizar o tempo de amostragem, a temperatura e a velocidade medida do ventilador. A página de fãs passa o mouse para exibir a porcentagem de velocidade alvo correspondente à temperatura, e o valor do ponto de controle é exibido simultaneamente ao arrastar.

Por padrão, o processo de amostragem em segundo plano solicita que o Windows limpe o conjunto de trabalho após a conclusão da terceira amostragem. A frequência de amostragem e as especificações da placa gráfica permanecem inalteradas e as páginas de memória podem ser recarregadas conforme necessário. Se você quiser desativar esse comportamento, marque "Preservar o conjunto de trabalho quando o processo de amostragem for iniciado" em "Configurações → Uso de memória" e reinicie.

### Operação rápida da interface

pressione `Ctrl+K` A função de pesquisa suporta a inserção de "placa gráfica" ou `xk`, pressione Enter para abrir a página. A pequena janela é fixada em 1120 × 670 pixels lógicos e encolherá automaticamente e manterá a rolagem quando a área de trabalho for insuficiente. pressione `F11` Para mudar para tela cheia, pressione `Esc` Volte para a pequena janela. Você pode desativar a ampliação da navegação separadamente em "Configurações → Tema e Cor" ou desativar as animações da interface.

## Que funções posso usar no meu computador?

O QDeck lê o SKU e a versão do protocolo retornados pelo firmware Quanta e depois os combina com a função de julgamento de configuração da marca. Marcas diferentes podem usar o mesmo firmware e modelos com o mesmo nome podem ter placas-mãe diferentes. Consulte os "Detalhes do dispositivo" e os resultados reais da leitura.

| Função | Escopo de suporte |
| --- | --- |
| Temperatura e velocidade | As leituras de firmware são usadas primeiro. O monitoramento do sistema permanece disponível quando os recursos do firmware não podem ser confirmados. |
| Ajuste original da velocidade do ventilador | Reconhecido `0x30–0x3F` A série é habilitada por verificações de protocolo e direitos de controle e oferece suporte a layouts de ventilador duplo e de três ventiladores. |
| Registrar controle de velocidade | Reserve canais independentes para alguns firmwares antigos que não possuem a interface de controle de velocidade original. Existem arquivos correspondentes para Thor 911X e Shenzhou S8, e o controle e retorno do S8 ainda precisam ser verificados pela máquina real. |
| Modo de desempenho | Soluções de energia Windows comutáveis para escritório, jogos e loucuras. A ligação de firmware precisa ser habilitada separadamente e passar na verificação. Os limites de consumo de energia podem variar entre plataformas. |
| Modo de placa gráfica | Os dispositivos suportados podem detectar caminhos disponíveis em "Visão geral → Modo gráfico". Antes de mudar, salve seu trabalho, saia do programa que utiliza o display independente e desconecte o monitor externo. Siga as instruções para reiniciar e testar novamente. |
| Periféricos e iluminação | Suporta touchpad, câmera integrada e teclas de atalho. O teclado, o logotipo e as lanternas traseiras são reconhecidos de forma independente, e o brilho e os efeitos de iluminação são usados ​​apenas para visualização. 911X e S8 desativam o controle de luz do software. |

A detecção do modo de placa gráfica atualizará o status do firmware em algumas máquinas e só será executada após confirmação manual. A identificação do modelo da máquina é feita por comparação offline e não há garantia de que os controles de hardware de todas as máquinas com o mesmo molde tenham sido verificados.

## Como relatar um problema

- **novo modelo**　Exporte o pacote de adaptação em “Visão Geral → Detalhes do Dispositivo” e indique a marca, modelo completo e funções esperadas.
- **Temperatura ou velocidade anormal**　Exporte CSV em “Histórico” e indique o horário da ocorrência e o nível de desempenho naquele momento. As leituras não realizadas serão deixadas em branco.
- **Tempo limite de EC**　Visualize os registros de amostragem próximos ao evento em "Visão geral → Diagnóstico de CE → Reprodução de controle de temperatura". Exporte o relatório em "Configurações → Dados e diagnóstico".

Você pode fornecer feedback em "Configurações → Sobre o QDeck → Entre em contato com o autor". Antes de enviar um problema público, verifique o nome de usuário e o caminho local no anexo.

## Documentação técnica

[Identificação de plataforma e protocolo de firmware](pt-BR/docs/固件协议.md) · [curva do leque](pt-BR/docs/风扇曲线设计.md) · [Nível de desempenho](pt-BR/docs/逆向记录.md) · [Desenvolver e construir](pt-BR/docs/开发与构建.md)

QDeck é licenciado sob a licença MIT. Para licenciamento de componentes de terceiros, consulte [LICENSE](../../LICENSE)。
