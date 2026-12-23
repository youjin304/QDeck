# QDeck

[简体中文](../../README.md) · [繁體中文](zh-TW.md) · [English](en.md) · [日本語](ja.md) · [한국어](ko.md) · [Deutsch](de.md) · [Français](fr.md) · [Español](es.md) · [Português (Brasil)](pt-BR.md) · [Italiano](it.md) · [Русский](ru.md) · [Türkçe](tr.md) · [Bahasa Indonesia](id.md) · [Tiếng Việt](vi.md)

> Tłumaczenie automatyczne. Zobacz chiński oryginał.


Wybierz język interfejsu w „Ustawienia → Wyświetlacz i tekst → Język”. Podczas kopiowania wyświetlacza na liście będą wyświetlane odpowiednio częstotliwość odświeżania sygnału, rozdzielczość pulpitu i ustawienia częstotliwości odświeżania dla każdego ekranu. Aby dostosować indywidualnie, wybierz rozszerzenie za pomocą Win + P.

Obecna wersja kodu źródłowego to **QDeck 5.37**。[Typografia, ikony i emotikony statusu v3](pl/docs/Theme-v3.md) · [Przewodnik dotyczący tworzenia motywów warstw i zgodności](pl/docs/Theme-v2.md) · Wersja na stronie pobierania podlega oznaczeniu wydania.

**Konsola innej firmy Quanta Notebook · Windows x64**

Przeglądaj temperaturę i prędkość wentylatora, edytuj krzywe wentylatora i przełączaj biegi wydajności. QDeck wyświetla opcje karty graficznej i oświetlenia według możliwości oprogramowania sprzętowego oraz obsługuje eksport plików CSV i raportów diagnostycznych.

[Pobierz najnowszą wersję](https://github.com/youjin304/QDeck/releases/latest) · [Aktualizuj rekord](https://github.com/youjin304/QDeck/releases) · [Pytanie zwrotne](https://github.com/youjin304/QDeck/issues)

## pierwsze użycie

1. **Wersja instalacyjna**biegnij `QDeckSetup.exe`, postępuj zgodnie z instrukcjami, aby wybrać miejsce instalacji.**Wersja przenośna**Całkowita dekompresja `portable.zip`, uruchom `QDeck.exe`。
2. Otwórz „Przegląd → Szczegóły urządzenia”, aby wyświetlić model, wersję oprogramowania sprzętowego i zidentyfikowane funkcje. Domyślnym ustawieniem jest tryb tylko do odczytu przy pierwszym uruchomieniu, a wentylatory są zaplanowane przez oryginalną maszynę.
3. Jeśli chcesz przejąć kontrolę nad wentylatorem, najpierw wyjdź z innych narzędzi regulacji prędkości, następnie przejdź do „Wentylator → Planowanie wentylatorów” i wybierz „Podążaj za krzywą”. Jeśli nie można tego włączyć, sprawdź wyniki kontroli na tej stronie.

Obie dystrybucje zawierają Python, Qt, samplery i `ec-probe`. Nie ma potrzeby instalowania dodatkowego NBFC, określania ścieżki instalacji ani wstępnej instalacji oryginalnego ControlCenter. Niektóre operacje wymagają uprawnień administratora.

Dla zainstalowanej wersji możesz sprawdzić i zainstalować aktualizacje w „Ustawienia → Informacje o QDeck”. W przypadku wersji przenośnej zamknij program w zasobniku i całkowicie rozpakuj nową wersję.[Rozwiązywanie problemów podczas uruchamiania](pl/docs/开机自启.md)

### Zarządzanie urządzeniami peryferyjnymi i klawiaturą

1. Otwórz „Urządzenia peryferyjne → Zarządzanie klawiaturą”. Dla tej samej klawiatury może istnieć wiele interfejsów, a wśród zewnętrznych kandydatów może znajdować się także odbiornik myszy.
2. Kliknij „Wyłącz wbudowaną klawiaturę”, pozostaw QDeck na pierwszym planie i w ciągu 20 sekund naciśnij F8 za pomocą klawiatury zewnętrznej. Tylko rozpoznane klawiatury zewnętrzne mogą przejść weryfikację. Na urządzeniach obsługujących tymczasowe wyłączenie zostanie wyświetlony komunikat „Przywróć wbudowaną klawiaturę”.
3. Kliknij Przywróć lub odłącz nowo zweryfikowaną klawiaturę lub odbiornik. Będzie nadal monitorować po wycofaniu tacy, a także spróbuje przywrócić przy wyjściu. Jeśli odbiornik nadal jest w trybie online po wyłączeniu klawiatury bezprzewodowej, przywróć go ręcznie. Jeśli rozpoznanie urządzenia jest niejasne, a system nie obsługuje wyłączania, należy zachować normalne wprowadzanie. Jeśli odzyskiwanie nie zostanie potwierdzone, włącz klawiaturę w Menedżerze urządzeń lub uruchom ponownie.
4. „Wyczyść przez 60 sekund” zawiesza wszystkie normalne działania klawiatury i nadal można używać myszy. Możesz kliknąć „Zakończ czyszczenie”, aby wznowić z wyprzedzeniem. Niektóre kombinacje klawiszy bezpieczeństwa systemu i sprzętowych klawiszy Fn mogą nadal działać.

5.36.8 Dodano eksperymentalny wpis filtra dla wbudowanej klawiatury 911X. Jest dostarczany wyłącznie z pasującym sprzętem i oddzielnie zainstalowanym środowiskiem Interception. Do weryfikacji nadal wymagana jest klawiatura zewnętrzna. Pakiet instalacyjny nie zawiera sterowników. zobacz [Recenzja klawiatury 911X](pl/docs/911X键盘评估.md)。

### Temat

Zaimportuj plik motywu w „Ustawienia → Dopasowanie motywu i koloru”. Aby tworzyć i udostępniać motywy, użyj niezależnego pliku [Edytor motywów QDeck](https://github.com/youjin304/QDeckThemeEditor). Zobacz [Przewodnik tworzenia motywów, przykłady i lista ikon](https://github.com/youjin304/QDeckThemeEditor/blob/v1.0.0/docs/README.md)。

### czytanie pamięci

Niebieski w przeglądzie reprezentuje pamięć fizyczną, a bursztynowy oznacza plik strony systemu Windows. Szerokość obu sekcji jest przydzielana zgodnie z ich odpowiednimi pojemnościami, a ciemniejsza i jaśniejsza sekcja wskazują, że są używane i pozostałe. Te dwie pozycje są obliczane oddzielnie, a wykorzystanie pliku strony nie jest równe kwocie przesłanej przez system. Turkusowy oznacza dedykowaną pamięć wideo. Najedź kursorem na etykietę, odczyt lub pasek koloru, aby zobaczyć szczegóły.

### Odczyt krzywej

Niebieskie i zielone linie przeglądu pokazują najnowsze 48 próbek temperatur odpowiednio procesora i karty graficznej, z najnowszymi danymi po prawej stronie. Obydwa wykresy są skalowane według zakresu temperatur. Najedź myszką na wykres, aby wyświetlić czas próbkowania, temperaturę i zmierzoną prędkość wentylatora. Strona wentylatora przesuwa się, aby wyświetlić docelowy procent prędkości odpowiadający temperaturze, a wartość punktu kontrolnego jest wyświetlana jednocześnie podczas przeciągania.

Domyślnie proces próbkowania w tle żąda od systemu Windows wyczyszczenia zestawu roboczego po zakończeniu trzeciego próbkowania. Częstotliwość próbkowania i specyfikacje karty graficznej pozostają niezmienione, a strony pamięci można przeładować w razie potrzeby. Jeśli chcesz wyłączyć to zachowanie, zaznacz opcję „Zachowaj zestaw roboczy po rozpoczęciu procesu próbkowania” w „Ustawienia → Użycie pamięci” i uruchom ponownie.

### Szybka obsługa interfejsu

naciśnij `Ctrl+K` Funkcja wyszukiwania obsługuje wprowadzanie „karta graficzna” lub `xk`, naciśnij klawisz Enter, aby otworzyć stronę. Małe okno ma stałą rozdzielczość logiczną 1120 × 670 pikseli i automatycznie się zmniejszy i utrzyma przewijanie, gdy obszar roboczy będzie niewystarczający. naciśnij `F11` Aby przełączyć na pełny ekran, naciśnij `Esc` Wróć do małego okna. Możesz osobno wyłączyć powiększenie nawigacji w „Ustawienia → Motyw i kolor koloru” lub wyłączyć animacje interfejsu.

## Z jakich funkcji mogę korzystać na moim komputerze?

QDeck odczytuje wersję SKU i protokołu zwrócone przez oprogramowanie Quanta, a następnie łączy je z funkcją oceny konfiguracji marki. Różne marki mogą używać tego samego oprogramowania sprzętowego, a modele o tej samej nazwie mogą mieć różne płyty główne. Zapoznaj się z „Szczegółami urządzenia” i aktualnymi wynikami odczytu.

| Funkcja | Zakres wsparcia |
| --- | --- |
| Temperatura i prędkość | W pierwszej kolejności używane są odczyty oprogramowania sprzętowego. Monitorowanie systemu pozostaje dostępne, jeśli nie można potwierdzić możliwości oprogramowania sprzętowego. |
| Oryginalna regulacja prędkości wentylatora | Uznany `0x30–0x3F` Seria ta obsługuje protokoły i kontrole praw kontrolnych oraz obsługuje układy z dwoma i trzema wentylatorami. |
| Zarejestruj kontrolę prędkości | Zarezerwuj niezależne kanały dla starego oprogramowania sprzętowego, w którym brakuje oryginalnego interfejsu kontroli prędkości. Istnieją odpowiednie pliki dla Thor 911X i Shenzhou S8, a kontrola i zwrot S8 nadal muszą zostać zweryfikowane przez rzeczywistą maszynę. |
| Tryb wydajności | Przełączane rozwiązania zasilania systemu Windows do biura, gier i szaleństwa. Powiązanie oprogramowania sprzętowego należy włączyć osobno i przejść weryfikację. Ograniczenia zużycia energii mogą się różnić w zależności od platformy. |
| Tryb karty graficznej | Obsługiwane urządzenia mogą wykrywać dostępne ścieżki w „Przegląd → Tryb graficzny”. Przed przełączeniem zapisz swoją pracę, wyjdź z programu korzystającego z niezależnego wyświetlacza i odłącz monitor zewnętrzny. Postępuj zgodnie z instrukcjami, aby ponownie uruchomić komputer i przetestować ponownie. |
| Urządzenia peryferyjne i oświetlenie | Obsługuje touchpad, wbudowaną kamerę i klawisze skrótów. Klawiatura, logo i tylne światła są rozpoznawane niezależnie, a jasność i efekty świetlne służą jedynie do podglądu. 911X i S8 wyłączają programowe sterowanie oświetleniem. |

Wykrycie trybu karty graficznej zaktualizuje stan oprogramowania sprzętowego na niektórych komputerach i zostanie wykonane dopiero po ręcznym potwierdzeniu. Identyfikacja modelu maszyny odbywa się poprzez porównanie offline i nie ma gwarancji, że sprawdzono sterowanie sprzętowe wszystkich maszyn z tą samą formą.

## Jak zgłosić problem

- **nowy model**　Wyeksportuj pakiet adaptacyjny w „Przegląd → Szczegóły urządzenia” i podaj markę, kompletny model i oczekiwane funkcje.
- **Nieprawidłowa temperatura lub prędkość**　Eksportuj plik CSV w „Historii” i wskaż czas wystąpienia oraz poziom wydajności w tym czasie. Niewykonane odczyty pozostaną puste.
- **Przekroczenie limitu czasu EC**　Zobacz zapisy próbek w pobliżu zdarzenia w „Przegląd → Diagnoza EC → Odtwarzanie kontroli temperatury”. Wyeksportuj raport w „Ustawienia → Dane i diagnostyka”.

Możesz przekazać opinię poprzez „Ustawienia → O QDeck → Skontaktuj się z autorem”. Przed przesłaniem problemu publicznego sprawdź nazwę użytkownika i ścieżkę lokalną w załączniku.

## Dokumentacja techniczna

[Identyfikacja platformy i protokół oprogramowania układowego](pl/docs/固件协议.md) · [krzywa wentylatora](pl/docs/风扇曲线设计.md) · [Poziom wydajności](pl/docs/逆向记录.md) · [Rozwijaj się i buduj](pl/docs/开发与构建.md)

QDeck jest licencjonowany na licencji MIT. Informacje na temat licencjonowania komponentów innych firm można znaleźć w artykule [LICENSE](../../LICENSE)。
