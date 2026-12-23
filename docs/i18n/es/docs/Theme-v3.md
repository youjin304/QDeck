# Guía de prueba de tipografía visual

[简体中文](../../../Theme-v3.md) · [繁體中文](../../zh-TW/docs/Theme-v3.md) · [English](../../en/docs/Theme-v3.md) · [日本語](../../ja/docs/Theme-v3.md) · [한국어](../../ko/docs/Theme-v3.md) · [Deutsch](../../de/docs/Theme-v3.md) · [Français](../../fr/docs/Theme-v3.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v3.md) · [Italiano](../../it/docs/Theme-v3.md) · [Русский](../../ru/docs/Theme-v3.md) · [Türkçe](../../tr/docs/Theme-v3.md) · [Bahasa Indonesia](../../id/docs/Theme-v3.md) · [Tiếng Việt](../../vi/docs/Theme-v3.md) · [Polski](../../pl/docs/Theme-v3.md)

> Traducción automática. Consulta el original chino.

Por favor úselo juntos [QDeck 5.37](https://github.com/youjin304/QDeck/releases/tag/v5.37) y [Editor de temas 1.1.0](https://github.com/youjin304/QDeckThemeEditor/releases/tag/v1.1.0) Versión oficial. Actualice manualmente las versiones de prueba anteriores con el mismo número de versión.

1. Importa un tema en el editor o comienza desde un ajuste preestablecido y dale un nuevo nombre a tu creación. Haga clic en "Composición tipográfica y controles".
2. Seleccione "Prioridad de rendimiento" o "Monitoreo de doble columna" para cambiar rápidamente el diseño general. Arrastre las dos tarjetas de seguimiento para intercambiar posiciones. Al arrastrar a una fila exclusiva de información del dispositivo, modo de rendimiento o tarjeta gráfica y pantalla interna, se intercambiará toda la fila. También puedes seleccionar una tarjeta y usar los botones de la derecha para moverla.
3. "Una sola fila" moverá la tarjeta de monitoreo seleccionada a la siguiente fila. Se pueden fusionar filas de supervisión adyacentes. Es posible que sea necesario enrollar para dividir las hileras. El control deslizante de ancho solo es válido para tarjetas de monitoreo en paralelo. La configuración es una proporción relativa y el programa principal conservará el ancho mínimo del texto.
4. Ajuste el espaciado, los interruptores y las formas de los puntos de control de curvas. Deshacer conserva hasta los últimos 30 pasos. Cancelar descartará todas las modificaciones en este cuadro de diálogo. "Predeterminado" solo restablece la disposición y el ancho, y "Restaurar todo" también restablece el espaciado y los controles. La combinación de colores y las ilustraciones no se ven afectadas.
5. Haga clic en Listo, luego haga clic en "Vista previa de página completa". El diagrama esquemático de la izquierda se utiliza para ajustar la secuencia. El tamaño real está sujeto a la ventana de simulación independiente. Verifique los ventiladores y la configuración, desactive la vista previa, exporte JSON. Importarlo en la configuración del QDeck compatible → Tema y combinación de colores.

## Formato

heredar [capa v2](Theme-v2.md) y límite de 2 MiB. Actualice a la versión 3 de enteros solo si hay cambios en la tipografía o la apariencia del control. layout.rows tiene de 4 a 6 filas que no están en blanco. El dispositivo, el rendimiento y los gráficos ocupan una fila. Se pueden combinar CPU, gpu y memoria. Cada tecla aparece una vez. layout.widths proporciona números enteros del 2 al 5 para cada una de las tres teclas del monitor. El espacio es de 4 a 22 píxeles lógicos, el interruptor es 0 círculo, 1 cuadrado redondeado y 2 líneas grabadas, y el marcador es 0 círculo, 1 cuadrado, 2 diamantes y 3 copos de nieve. Rechaza claves desconocidas y tarjetas faltantes. Después de restaurar todo y completar, la v2 se exporta con capas y la v1 se exporta sin capas.

Actualmente, sólo las tarjetas de descripción general admiten la composición tipográfica. Otras páginas mantienen su estructura original. Los nodos de interruptor y ventilador son dibujados por el programa principal sin cambiar su lógica. El paquete de temas no tiene capacidades de inyección de control, secuencias de comandos, coordenadas absolutas o carga de recursos externos.


## Expresiones y estado

Abra "Composición tipográfica y controles → Emoticones de estado" y primero seleccione Oficina, Juego, Furioso, Encender o Apagar. Haga clic en "Importar imagen" para seleccionar un archivo local, o seleccione una capa de carácter existente en el menú desplegable y haga clic en "Reutilizar capa". Después de configurar uno por uno, haga clic en "Guardar emoticón → Listo → Vista previa de página completa". No es necesario subirlo a la web. En tamaños pequeños, se recomienda utilizar avatares grandes con fondos transparentes, y mantener el mismo centro en cada pose.

- El modo de rendimiento admite PNG o GIF de 1 a 6 cuadros, muestra 24 píxeles lógicos, tiene un intervalo de bucle uniforme de 160 milisegundos y no conserva el retraso del GIF original. Solo se reproducirá cuando esté seleccionado y visible y la animación de la interfaz esté habilitada. Muestra el primer fotograma después de desactivar la animación.
- El conmutador solo admite imágenes estáticas y muestra 14 píxeles lógicos. Los diagramas de estado tienen prioridad sobre los grabados. Cuando no se establece ninguna imagen, se utiliza la forma propia del control.
- Máximo 4 MiB por archivo, 512 por lado para GIF y 2048 por lado para PNG. Los GIF extralargos deben acortarse con antelación. El editor no proporciona la función de dibujo cuadro por cuadro.
- layout.faces utiliza PowerSaving, Game, HighPerformance, switch_on, switch_off como teclas. El valor es una matriz de cuadros no vacía, que cambia solo un cuadro, Base64 estándar de 48 × 48 RGBA8888 píxeles por cuadro. El programa principal sólo lee píxeles de longitud fija y no decodifica GIF.



## Reemplazar íconos y texto oculto

Ingrese a "Composición tipográfica y controles → Iconos y texto". Seleccione "Icono original + decoración derecha", "Reemplazar icono original con carácter" o "Usar solo icono original" para CPU, GPU y memoria respectivamente. Puede marcar para ocultar el título y pasar el icono para ver el nombre. La imagen de reemplazo utiliza el área correspondiente a "Carácter y textura", el tamaño del icono está limitado a 24–42 píxeles lógicos y la opacidad es mínima del 50%. Recurra a los íconos integrados si falta la imagen.

Marque Mostrar solo iconos en la barra lateral para contraer la barra lateral de forma predeterminada y aún así expandirla a través del botón de menú. El patrón de la barra lateral se puede cambiar en "Iconos y ventanas emergentes". Cuando el modo de rendimiento solo muestra expresiones, se muestra el primer fotograma para los elementos no seleccionados y el texto se conserva para las imágenes faltantes. Se conservan alarmas, temperaturas, estados, valores e instrucciones de funcionamiento. Para configurar iconos y texto, debe hacer clic en Guardar modo de visualización y luego hacer clic en Finalizar.

layout.headers debe contener cpu, gpu y memoria. 0, 1 y 2 son íconos uno al lado del otro, de reemplazo y originales respectivamente, y agregar 3 significa ocultar el título. nav_icons y mode_icons son valores booleanos que controlan la barra lateral y el texto del botón de rendimiento. El viejo tema permanece sin cambios.

## Selección

Actualiza ambas aplicaciones. En Diseño, ajusta la selección de navegación, ajustes y botones segmentados. Los ventiladores usan los iconos de rendimiento. Para versiones anteriores usa el estilo predeterminado y elimina los iconos nuevos.

0 = Por defecto · 1 = Relleno · 2 = Borde · 3 = Píldora

 `layout.highlight` · `layout.faces.fan_custom` · `layout.faces.fan_read` · `layout.faces.fan_follow`
