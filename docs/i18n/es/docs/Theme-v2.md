# Guía de creación de temas de capas

[简体中文](../../../Theme-v2.md) · [繁體中文](../../zh-TW/docs/Theme-v2.md) · [English](../../en/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Deutsch](../../de/docs/Theme-v2.md) · [Français](../../fr/docs/Theme-v2.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v2.md) · [Italiano](../../it/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Türkçe](../../tr/docs/Theme-v2.md) · [Bahasa Indonesia](../../id/docs/Theme-v2.md) · [Tiếng Việt](../../vi/docs/Theme-v2.md) · [Polski](../../pl/docs/Theme-v2.md)

> Traducción automática. Consulta el original chino.

[Código fuente de QDeck 5.37](https://github.com/youjin304/QDeck) con [Código fuente del Editor de temas 1.1.0](https://github.com/youjin304/QDeckThemeEditor) Compartido qdeck_theme_pack.py. La versión anterior del programa en la página de descarga solo es compatible con v1.

1. Abra la plantilla en el editor, complete el nombre y verifique los colores claros y oscuros respectivamente. Ambos modos comparten un conjunto de materiales transparentes.
2. Ingrese "Caracteres y texturas", seleccione un área e importe un PNG transparente. Admite la imagen completa o una de un tríptico de imágenes de igual ancho. Se recomienda preparar cada fotograma a 320 × 320 píxeles con aproximadamente un 5 % de espacio en blanco en todos los lados. Ingrese hasta 32 MiB, 4096 por lado, 8 millones de píxeles en total.
3. Ajuste el tamaño, la alineación y la opacidad dentro del área y haga clic en Listo. Las áreas sin capas se contraen automáticamente. La alineación izquierda y derecha dentro de un área de ancho fijo puede tener el mismo efecto. La capa de mosaico solo ajusta el período y la transparencia. Utilice "Íconos y ventanas emergentes" para reemplazar íconos pequeños y se recomienda conservar esquemas funcionales fácilmente identificables.
4. Coloque la carpeta QDeck de la versión portátil QDeck 5.37 de confianza junto al programa editor. Debería haber QDeck.exe en el directorio. Haga clic en "Vista previa de página completa" para cambiar entre seis páginas, verifique las ventanas emergentes, al pasar el cursor y al presionar. La vista previa se inicia con --sim y una configuración temporal separada, que limpia el directorio temporal QDeckPreview-* después del cierre. Las tarjetas pequeñas en el editor muestran coincidencia de colores y miniaturas, y el diseño final está sujeto a la vista previa de página completa.
5. Exporte JSON e importe en Configuración de QDeck → Tema y combinación de colores. Mantenga los activos originales del proyecto PNG. Para utilizar una versión anterior, exporte la v1 después de eliminar todas las capas. Las ilustraciones de terceros requieren una confirmación de autorización por separado.

## Convención de datos

v2 hereda el nombre, los iconos claros y oscuros y el estilo de v1, establece la versión en un número entero 2 y agrega un objeto de capas. Las teclas se limitan a carril, CPU, GPU, memoria, ventiladores, teclado, historial, configuración, ayuda, ventana emergente y mosaico, que a su vez corresponden a navegación, tres tarjetas de descripción general, ventiladores, teclado, historial, configuración, descripción, cuadro de mensaje y mosaico de fondo. Cada elemento debe contener exactamente los siguientes cuatro campos.

|campo|restricción|
|---|---|
|image|160 × 160 RGBA8888, línea por línea comenzando desde la parte superior izquierda, sin encabezado de archivo, Base64 estándar, no puede ser completamente transparente|
|size|Entero 20–200, la unidad es un píxel lógico, limitado por el espacio disponible del control|
|opacity|Entero del 1 al 100, mosaico real hasta el 13 %|
|align|Entero 0 izquierda, 1 centro, 2 derecha, mosaico ignorado|

Los archivos pueden tener hasta 256 KiB para v1 y 2 MiB para v2. QPixmap se genera en la memoria después de la verificación de longitud fija de píxeles desnudos. El tema no acepta scripts, rutas externas ni QSS personalizados. Se rechazan las importaciones no válidas y se omiten los elementos dañados en la configuración. El Tileless v2 utiliza patrones de puntos. El efecto de selección de navegación se hereda dinámicamente y el temporizador de animación no se crea para materiales estáticos. Los botones del sistema de ventanas, los diseños arbitrarios, la cuadrícula de nueve cuadrados y los mapas estado por estado aún no están disponibles.

El programa principal prepara las dependencias de acuerdo con los documentos del almacén/desarrollo y construcción.md y ejecuta python -m PyInstaller qdeck_520.spec. El editor instala requisitos.txt según README y ejecuta python -m PyInstaller QDeckThemeEditor.spec. Ejecute python -m unittest discover -s pruebas en los dos almacenes respectivamente.
