# Przewodnik po próbach typografii wizualnej

[简体中文](../../../Theme-v3.md) · [繁體中文](../../zh-TW/docs/Theme-v3.md) · [English](../../en/docs/Theme-v3.md) · [日本語](../../ja/docs/Theme-v3.md) · [한국어](../../ko/docs/Theme-v3.md) · [Deutsch](../../de/docs/Theme-v3.md) · [Français](../../fr/docs/Theme-v3.md) · [Español](../../es/docs/Theme-v3.md) · [Português (Brasil)](../../pt-BR/docs/Theme-v3.md) · [Italiano](../../it/docs/Theme-v3.md) · [Русский](../../ru/docs/Theme-v3.md) · [Türkçe](../../tr/docs/Theme-v3.md) · [Bahasa Indonesia](../../id/docs/Theme-v3.md) · [Tiếng Việt](../../vi/docs/Theme-v3.md)

> Tłumaczenie automatyczne. Zobacz chiński oryginał.

Proszę, użyjcie tego razem [QDeck 5.37](https://github.com/youjin304/QDeck/releases/tag/v5.37) i [Edytor motywów 1.1.0](https://github.com/youjin304/QDeckThemeEditor/releases/tag/v1.1.0) Oficjalna wersja. Zaktualizuj ręcznie wcześniejsze wersje próbne o ten sam numer wersji.

1. Zaimportuj motyw do edytora lub zacznij od ustawienia wstępnego i nadaj swojemu dziełu nową nazwę. Kliknij „Skład tekstu i sterowanie”.
2. Wybierz opcję „Priorytet wydajności” lub „Monitorowanie w dwóch kolumnach”, aby szybko zmienić układ przeglądu. Przeciągnij dwie karty monitorujące, aby zamienić miejscami. Przeciągnięcie do osobnego wiersza zawierającego informacje o urządzeniu, trybie wydajności lub karcie graficznej i ekranie wewnętrznym spowoduje zamianę całego wiersza. Możesz także wybrać kartę i użyć przycisków po prawej stronie, aby ją przenieść.
3. „Pojedynczy rząd” przesunie wybraną kartę monitorującą do następnego rzędu. Można łączyć sąsiednie wiersze monitorowania. Podział wierszy może wymagać walcowania. Suwak szerokości dotyczy tylko kart monitorujących umieszczonych obok siebie. Ustawienie jest stosunkiem względnym, a program główny zachowa minimalną szerokość tekstu.
4. Dostosuj odstępy, przełączniki i kształty punktów kontrolnych krzywej. Opcja Cofnij powoduje zachowanie maksymalnie 30 ostatnich kroków. Anuluj spowoduje odrzucenie wszystkich modyfikacji w tym oknie dialogowym. „Domyślne” resetuje tylko układ i szerokość, a „Przywróć wszystko” resetuje również odstępy i elementy sterujące. Dopasowanie kolorów i ilustracje pozostają niezmienione.
5. Kliknij Gotowe, a następnie kliknij „Podgląd całej strony”. Schemat po lewej stronie służy do dostosowania sekwencji. Rzeczywisty rozmiar podlega niezależnemu oknie symulacji. Sprawdź wentylatory i ustawienia, wyłącz podgląd, eksportuj JSON. Zaimportuj go w ustawieniach obsługującego QDeck → Dopasowanie motywu i kolorów.

## Sformatuj

Dziedzicz [warstwa v2](Theme-v2.md) i limit 2 MiB. Aktualizuj do wersji całkowitej 3 tylko w przypadku zmian w typografii lub wyglądzie kontrolnym. układ.rows zawiera 4–6 niepustych wierszy. Urządzenie, wydajność i grafika zajmują jeden wiersz. Można łączyć procesor, kartę graficzną i pamięć. Każdy klawisz pojawia się raz. układ.widths podaje liczby całkowite od 2–5 dla każdego z trzech klawiszy monitora. Odstęp wynosi 4–22 pikseli logicznych, przełącznik to 0 kółek, 1 zaokrąglony kwadrat i 2 wygrawerowane linie, a znacznik to 0 kółek, 1 kwadrat, 2 romby i 3 płatki śniegu. Odrzuć nieznane klucze i brakujące karty. Po przywróceniu wszystkiego i zakończeniu wersja v2 jest eksportowana z warstwami, a wersja v1 jest eksportowana bez warstw.

Obecnie skład tekstu obsługują tylko karty przeglądowe. Pozostałe strony zachowują swoją pierwotną strukturę. Węzły przełącznika i wentylatora są rysowane przez program główny bez zmiany ich logiki. Pakiet motywów nie ma żadnych możliwości wstrzykiwania kontroli, skryptów, współrzędnych bezwzględnych ani możliwości ładowania zasobów zewnętrznych.


## Wyrażenia i status

Otwórz „Skład tekstu i sterowanie → Emotikony stanu” i najpierw wybierz Biuro, Gra, Wściekłość, Włącz lub Wyłącz. Kliknij „Importuj obraz”, aby wybrać plik lokalny, lub wybierz istniejącą warstwę znaków z menu rozwijanego i kliknij „Użyj ponownie warstwy”. Po skonfigurowaniu kliknij „Zapisz emotikon → Gotowe → Podgląd pełnej strony”. Nie ma potrzeby przesyłania do Internetu. W małych rozmiarach zaleca się stosowanie dużych awatarów z przezroczystym tłem i utrzymywanie tego samego środka w każdej pozie.

- Tryb wydajności obsługuje format PNG lub GIF o długości 1–6 klatek, wyświetla 24 logiczne piksele, ma jednolity interwał pętli wynoszący 160 milisekund i nie zachowuje oryginalnego opóźnienia GIF. Będzie odtwarzany tylko wtedy, gdy zostanie wybrany i widoczny, a animacja interfejsu będzie włączona. Wyświetla pierwszą klatkę po wyłączeniu animacji.
- Przełącznik obsługuje tylko obrazy statyczne, wyświetlając 14 logicznych pikseli. Diagramy stanu mają pierwszeństwo przed rycinami. Jeśli nie ustawiono żadnego obrazu, używany jest własny kształt kontrolki.
- Maksymalnie 4 MiB na plik, 512 MiB na stronie w przypadku plików GIF i 2048 na stronie w przypadku plików PNG. Bardzo długie pliki GIF należy wcześniej skrócić. Edytor nie zapewnia funkcji rysowania klatka po klatce.
- układ.faces używa PowerSaving, Game, HighPerformance, switch_on, switch_off jako kluczy. Wartość to niepusta tablica ramek, przełączająca tylko jedną klatkę, standard Base64 o rozdzielczości 48 × 48 RGBA8888 pikseli na klatkę. Główny program odczytuje tylko piksele o stałej długości i nie dekoduje plików GIF.



## Zamień ikony i ukryty tekst

Wejdź w „Skład tekstu i sterowanie → Ikony i tekst”. Wybierz „Oryginalna ikona + odpowiednia dekoracja”, „Zastąp oryginalną ikonę znakiem” lub „Użyj tylko oryginalnej ikony” odpowiednio dla procesora, karty graficznej i pamięci. Możesz zaznaczyć opcję ukrycia tytułu i najechać ikoną, aby wyświetlić nazwę. Obraz zastępczy wykorzystuje odpowiedni obszar „Znak i tekstura”, rozmiar ikony jest ograniczony do 24–42 pikseli logicznych, a krycie wynosi co najmniej 50%. Jeśli brakuje obrazu, powróć do wbudowanych ikon.

Zaznacz opcję Pokaż tylko ikony na pasku bocznym, aby domyślnie zwinąć pasek boczny i nadal go rozwijać za pomocą przycisku menu. Wzór paska bocznego można zmienić w "Ikonach i wyskakujących okienkach". Gdy w trybie wydajności wyświetlane są tylko wyrażenia, w przypadku niezaznaczonych elementów wyświetlana jest pierwsza klatka, a w przypadku brakujących obrazów tekst zostaje zachowany. Alarmy, temperatury, stany, wartości i instrukcje obsługi zostają zachowane. Aby ustawić ikony i tekst, kliknij Zapisz tryb wyświetlania, a następnie kliknij Zakończ.

układ.headers musi zawierać procesor, kartę graficzną i pamięć. 0, 1 i 2 to odpowiednio ikony obok siebie, zastępcze i oryginalne, a dodanie 3 oznacza ukrycie tytułu. nav_icons i mode_icons to wartości logiczne sterujące tekstem paska bocznego i przycisku wydajności. Stary motyw pozostaje niezmieniony.

## Zaznaczenie

Zaktualizuj obie aplikacje. W układzie wybierz styl zaznaczenia dla nawigacji, ustawień i przycisków segmentowych. Profile wentylatorów używają ikon wydajności. W starszych wersjach wybierz styl domyślny i usuń nowe ikony.

0 = Domyślny · 1 = Wypełnienie · 2 = Obrys · 3 = Kapsułka

 `layout.highlight` · `layout.faces.fan_custom` · `layout.faces.fan_read` · `layout.faces.fan_follow`
