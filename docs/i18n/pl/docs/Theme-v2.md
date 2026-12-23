# Przewodnik tworzenia motywów warstw

[简体中文](../../../Theme-v2.md) · [繁體中文](../../zh-TW/docs/Theme-v2.md) · [English](../../en/docs/Theme-v2.md) · [日本語](../../ja/docs/Theme-v2.md) · [한국어](../../ko/docs/Theme-v2.md) · [Deutsch](../../de/docs/Theme-v2.md) · [Français](../../fr/docs/Theme-v2.md) · [Español](../../es/docs/Theme-v2.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v2.md) · [Italiano](../../it/docs/Theme-v2.md) · [Русский](../../ru/docs/Theme-v2.md) · [Türkçe](../../tr/docs/Theme-v2.md) · [Bahasa Indonesia](../../id/docs/Theme-v2.md) · [Tiếng Việt](../../vi/docs/Theme-v2.md)

> Tłumaczenie automatyczne. Zobacz chiński oryginał.

[Kod źródłowy QDeck 5.37](https://github.com/youjin304/QDeck) z [Kod źródłowy edytora motywów 1.1.0](https://github.com/youjin304/QDeckThemeEditor) Udostępniony plik qdeck_theme_pack.py. Starsza wersja programu na stronie pobierania obsługuje tylko wersję v1.

1. Otwórz szablon w edytorze, wpisz nazwę i sprawdź odpowiednio jasne i ciemne kolory. Obydwa tryby mają wspólny zestaw przezroczystych materiałów.
2. Wprowadź „Znaki i tekstury”, wybierz obszar i zaimportuj przezroczysty plik PNG. Obsługuje cały obraz lub jeden z tryptyku obrazów o równej szerokości. Zaleca się przygotowanie każdej klatki w rozdzielczości 320 × 320 pikseli z około 5% białej przestrzeni ze wszystkich stron. Wejście do 32 MiB, 4096 na stronę, łącznie 8 milionów pikseli.
3. Dostosuj rozmiar, wyrównanie i krycie w obszarze i kliknij Gotowe. Obszary bez warstw są automatycznie zwijane. Wyrównanie do lewej i prawej strony w obszarze o stałej szerokości może mieć ten sam efekt. Warstwa kafelków reguluje jedynie okres i przezroczystość. Zamiast małych ikon używaj „Ikon i wyskakujących okienek”. Zaleca się zachowanie łatwo rozpoznawalnych zarysów funkcjonalnych.
4. Umieść zaufany folder wersji przenośnej QDeck 5.37 QDeck obok programu edytora. W katalogu powinien znajdować się plik QDeck.exe. Kliknij „Podgląd pełnej strony”, aby przełączać się między sześcioma stronami, sprawdzać najechanie kursorem, naciśnięcie i wyskakujące okna. Podgląd uruchamiany jest poleceniem --sim i osobną konfiguracją tymczasową, która czyści katalog tymczasowy QDeckPreview-* po zamknięciu. Małe karty w edytorze wyświetlają dopasowanie kolorów i miniatury, a ostateczny układ podlega podglądowi na całej stronie.
5. Eksportuj JSON i importuj w Ustawieniach QDeck → Dopasowanie motywu i koloru. Zachowaj oryginalne zasoby projektu PNG. Aby użyć starszej wersji, wyeksportuj wersję 1 po usunięciu wszystkich warstw. Ilustracje innych firm wymagają osobnego potwierdzenia autoryzacji.

## Konwencja danych

v2 dziedziczy nazwę, jasność, ciemność, ikony i styl v1, ustawia wersję na liczbę całkowitą 2 i dodaje obiekt warstw. Klawisze są ograniczone do szyny, procesora, GPU, pamięci, wentylatorów, klawiatury, historii, ustawień, pomocy, wyskakującego okienka i kafelka, które z kolei odpowiadają nawigacji, trzem kartom przeglądu, wentylatorom, klawiaturze, historii, ustawieniom, opisowi, skrzynce komunikatu i kafelkowi tła. Każdy element musi zawierać dokładnie następujące cztery pola.

|Pole|ograniczenie|
|---|---|
|image|160 × 160 RGBA8888, linia po linii zaczynając od lewego górnego rogu, bez nagłówka pliku, standard Base64, nie może być w pełni przezroczysty|
|size|Liczba całkowita 20–200, jednostka to piksel logiczny, ograniczony dostępną przestrzenią kontrolki|
|opacity|Liczba całkowita 1–100, rzeczywista podziałka do 13%|
|align|Liczba całkowita 0 w lewo, 1 w środku, 2 w prawo, kafelkowanie ignorowane|

Pliki mogą mieć maksymalnie 256 KiB dla wersji 1 i 2 MiB dla wersji 2. QPixmap jest generowany w pamięci po weryfikacji stałej długości gołych pikseli. Motyw nie akceptuje skryptów, ścieżek zewnętrznych ani niestandardowego QSS. Nieprawidłowe importy są odrzucane, a uszkodzone elementy konfiguracji pomijane. Wersja bez kafelków v2 wykorzystuje wzory kropek. Efekt wyboru nawigacji jest dziedziczony dynamicznie, a licznik animacji nie jest tworzony dla materiałów statycznych. Przyciski systemu okien, dowolne układy, siatka dziewięciokwadratowa i mapy poszczególnych stanów nie są jeszcze dostępne.

Program główny przygotowuje zależności zgodnie z dokumentacją hurtowni/development i Construction.md i wykonuje python -m PyInstaller qdeck_520.spec. Edytor instaluje plik require.txt zgodnie z README i uruchamia python -m PyInstaller QDeckThemeEditor.spec. Uruchom testy Pythona -m unittest Discover -s odpowiednio w dwóch magazynach.
