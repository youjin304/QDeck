# QDeck

[简体中文](../../README.md) · [繁體中文](zh-TW.md) · [English](en.md) · [日本語](ja.md) · [한국어](ko.md) · [Deutsch](de.md) · [Français](fr.md) · [Português (Brasil)](pt-BR.md) · [Italiano](it.md) · [Русский](ru.md) · [Türkçe](tr.md) · [Bahasa Indonesia](id.md) · [Tiếng Việt](vi.md) · [Polski](pl.md)

> Traducción automática. Consulta el original chino.


Seleccione el idioma de la interfaz en "Configuración → Pantalla y texto → Idioma". Al copiar una pantalla, la lista mostrará la frecuencia de actualización de la señal, la resolución del escritorio y la configuración compartida de la frecuencia de actualización de cada pantalla, respectivamente. Para ajustar individualmente, seleccione la extensión con Win + P.

La versión actual del código fuente es **QDeck 5.37**。[Tipografía, iconos y emoticonos de estado v3](es/docs/Theme-v3.md) · [Guía de compatibilidad y creación de temas de capas](es/docs/Theme-v2.md) · La versión en la página de descarga está sujeta a la marca de lanzamiento.

**Consola de terceros Quanta Notebook · Windows x64**

Vea la temperatura y la velocidad del ventilador, edite las curvas del ventilador y cambie las marchas de rendimiento. QDeck muestra las opciones de iluminación y tarjeta gráfica según las capacidades del firmware y admite la exportación de informes CSV y de diagnóstico.

[Descarga la última versión](https://github.com/youjin304/QDeck/releases/latest) · [Actualizar registro](https://github.com/youjin304/QDeck/releases) · [Pregunta de retroalimentación](https://github.com/youjin304/QDeck/issues)

## uso por primera vez

1. **Versión de instalación**correr `QDeckSetup.exe`, siga las indicaciones para seleccionar la ubicación de instalación.**Versión portátil**Descompresión completa `portable.zip`, ejecuta el `QDeck.exe`。
2. Abra "Descripción general → Detalles del dispositivo" para ver el modelo, la versión del firmware y las funciones identificadas. El valor predeterminado es de solo lectura cuando se inicia por primera vez y los ventiladores los programa la máquina original.
3. Si necesita hacerse cargo del ventilador, primero salga de otras herramientas de ajuste de velocidad, luego vaya a "Ventilador → Programación de ventilador" y seleccione "Seguir curva". Si no se puede habilitar, verifique los resultados de la verificación en esta página.

Ambas distribuciones incluyen Python, Qt, samplers y `ec-probe`. No es necesario instalar un NBFC adicional, especificar una ruta de instalación o preinstalar el ControlCenter original. Algunas operaciones requieren privilegios de administrador.

Para la versión instalada, puede verificar e instalar actualizaciones en "Configuración → Acerca de QDeck". Para la versión portátil, salga del programa de bandeja y descomprima completamente la nueva versión.[Solución de problemas al iniciar](es/docs/开机自启.md)

### Gestión de periféricos y teclado.

1. Abra "Periféricos → Administración de teclado". Puede haber múltiples interfaces para el mismo teclado y también se puede incluir un receptor de mouse en los candidatos externos.
2. Haga clic en "Desactivar teclado integrado", mantenga QDeck en primer plano y presione F8 con un teclado externo dentro de 20 segundos. Sólo los teclados externos reconocidos pueden pasar la verificación. Los dispositivos que admiten la desactivación temporal mostrarán "Restaurar teclado integrado".
3. Haga clic en Restaurar o desconecte el teclado o receptor recién verificado. Seguirá monitoreando después de retraer la bandeja y también intentará restaurarla al salir. Si el receptor todavía está en línea después de apagar el teclado inalámbrico, restáurelo manualmente. Mantenga la entrada normal cuando el reconocimiento del dispositivo no sea claro y el sistema no admita la desactivación. Si no se confirma la recuperación, habilite el teclado en el Administrador de dispositivos o reinicie.
4. "Limpiar durante 60 segundos" suspende todas las entradas normales del teclado y aún se puede utilizar el mouse. Puede hacer clic en "Finalizar limpieza" para continuar con anticipación. Es posible que algunas combinaciones de claves de seguridad del sistema y teclas Fn de hardware aún funcionen.

5.36.8 Se agregó una entrada de filtro experimental para el teclado integrado 911X. Solo se proporciona con hardware compatible y un entorno de Intercepción instalado por separado. Aún se requiere un teclado externo para la verificación. El paquete de instalación no contiene controladores. ver [Revisión del teclado 911X](es/docs/911X键盘评估.md)。

### Tema

Importe el archivo de tema en "Configuración → Tema y combinación de colores". Para crear y compartir temas, utilice una versión independiente. [Editor de temas QDeck](https://github.com/youjin304/QDeckThemeEditor). Ver [Guía de creación de temas, ejemplos y lista de iconos.](https://github.com/youjin304/QDeckThemeEditor/blob/v1.0.0/docs/README.md)。

### lectura de memoria

El azul en la descripción general representa la memoria física y el ámbar representa el archivo de página de Windows. El ancho de las dos secciones se asigna según sus respectivas capacidades, y las secciones más oscuras y más claras indican usadas y restantes. Los dos elementos se calculan por separado y el uso del archivo de página no es igual a la cantidad enviada al sistema. El verde azulado representa la memoria de vídeo dedicada. Pase el cursor sobre la etiqueta, la lectura o la barra de colores para ver los detalles.

### Lectura de curva

Las líneas azul y verde de la descripción general muestran las últimas 48 muestras de temperatura de la CPU y GPU respectivamente, con los datos más recientes en el extremo derecho. Ambos gráficos están escalados por rango de temperatura. Mueva el mouse sobre el gráfico para ver el tiempo de muestreo, la temperatura y la velocidad medida del ventilador. La página del ventilador se desplaza para mostrar el porcentaje de velocidad objetivo correspondiente a la temperatura, y el valor del punto de control se muestra simultáneamente al arrastrar.

De forma predeterminada, el proceso de muestreo en segundo plano solicita a Windows que limpie el conjunto de trabajo después de que se completa el tercer muestreo. La frecuencia de muestreo y las especificaciones de la tarjeta gráfica permanecen sin cambios y las páginas de memoria se pueden recargar según sea necesario. Si desea desactivar este comportamiento, marque "Conservar el conjunto de trabajo cuando se inicie el proceso de muestreo" en "Configuración → Uso de memoria" y reinicie.

### Operación rápida de la interfaz

prensa `Ctrl+K` La función de búsqueda admite la introducción de "tarjeta gráfica" o `xk`, presione Entrar para abrir la página. La ventana pequeña está fijada en 1120 × 670 píxeles lógicos y se reducirá automáticamente y mantendrá el desplazamiento cuando el área de trabajo sea insuficiente. prensa `F11` Para cambiar a pantalla completa, presione `Esc` Regrese a la ventana pequeña. Puede desactivar la ampliación de navegación por separado en "Configuración → Tema y color", o desactivar las animaciones de la interfaz.

## ¿Qué funciones puedo utilizar en mi computadora?

QDeck lee el SKU y la versión del protocolo devueltos por el firmware Quanta y luego los combina con la función de evaluación de configuración de marca. Diferentes marcas pueden usar el mismo firmware y los modelos con el mismo nombre pueden tener diferentes placas base. Consulte los "Detalles del dispositivo" y los resultados de lectura reales.

| Función | Alcance del soporte |
| --- | --- |
| Temperatura y velocidad | Las lecturas del firmware se utilizan primero. La supervisión del sistema permanece disponible cuando no se pueden confirmar las capacidades del firmware. |
| Ajuste de velocidad del ventilador original | Reconocido `0x30–0x3F` La serie está habilitada mediante comprobaciones de derechos de control y protocolo, y admite diseños de dos y tres ventiladores. |
| Registrar control de velocidad | Reserve canales independientes para algún firmware antiguo que carezca de la interfaz de control de velocidad original. Hay archivos correspondientes para Thor 911X y Shenzhou S8, y la máquina real aún debe verificar el control y retorno del S8. |
| Modo de rendimiento | Soluciones de energía de Windows conmutables para oficina, juegos y locura. La vinculación del firmware debe habilitarse por separado y pasar la verificación. Los límites de consumo de energía pueden variar entre plataformas. |
| Modo tarjeta gráfica | Los dispositivos compatibles pueden detectar rutas disponibles en "Descripción general → Modo de gráficos". Antes de cambiar, guarde su trabajo, salga del programa que usa la pantalla independiente y desconecte el monitor externo. Siga las indicaciones para reiniciar y volver a realizar la prueba. |
| Periféricos e iluminación. | Admite panel táctil, cámara integrada y teclas de acceso directo. El teclado, el logotipo y las luces traseras se reconocen de forma independiente, y los efectos de brillo y iluminación solo se utilizan como vista previa. 911X y S8 desactivan el control de luces por software. |

La detección del modo de la tarjeta gráfica actualizará el estado del firmware en algunas máquinas y solo se ejecutará después de la confirmación manual. La identificación del modelo de máquina se realiza mediante comparación fuera de línea y no hay garantía de que se hayan verificado los controles de hardware de todas las máquinas con el mismo molde.

## Cómo reportar un problema

- **nuevo modelo**　Exporte el paquete de adaptación en "Descripción general → Detalles del dispositivo" e indique la marca, el modelo completo y las funciones esperadas.
- **Temperatura o velocidad anormales**　Exporte CSV en "Historial" e indique el momento en que ocurrió y el nivel de rendimiento en ese momento. Las lecturas no tomadas se dejarán en blanco.
- **Tiempo de espera EC**　Vea los registros de muestreo cerca del evento en "Descripción general → Diagnóstico EC → Reproducción de control de temperatura". Exporte el informe en "Configuración → Datos y diagnóstico".

Puede proporcionar comentarios a través de "Configuración → Acerca de QDeck → Contactar al autor". Antes de enviar un problema público, verifique el nombre de usuario y la ruta local en el archivo adjunto.

## Documentación técnica

[Identificación de plataforma y protocolo de firmware](es/docs/固件协议.md) · [curva del ventilador](es/docs/风扇曲线设计.md) · [Nivel de rendimiento](es/docs/逆向记录.md) · [Desarrollar y construir](es/docs/开发与构建.md)

QDeck tiene la licencia MIT. Para obtener licencias de componentes de terceros, consulte [LICENSE](../../LICENSE)。
