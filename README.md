# Asystent – osobisty asystent AI dla Windows

Mówisz albo piszesz, co ma zrobić, a asystent:

- **steruje komputerem** – robi zrzuty ekranu, klika, pisze, używa skrótów klawiszowych, otwiera programy i strony,
- **szuka danych w internecie** – wyszukuje, czyta strony i zestawia wyniki (ze źródłami),
- **zapisuje wyniki** do plików w folderze `dane/notatki`,
- **wykonuje zadania o zaplanowanej porze**, także gdy nie siedzisz przy komputerze („codziennie o 8:00 sprawdź…”).

## Za darmo czy płatnie? Wybierasz w pliku `.env`

| `ASYSTENT_DOSTAWCA` | Koszt | Jakość klikania | Uwagi |
|---|---|---|---|
| `ollama` (domyślnie) | **0 zł** | słaba–średnia | model działa na Twoim komputerze, nic nie wychodzi do chmury |
| `gemini` | **0 zł** w darmowym limicie | średnia | limit zapytań dziennie; Google może używać tych danych do ulepszania usług |
| `claude` | płatne (API) | najlepsza | Claude Opus 5.5 z narzędziem computer use |

Wyszukiwanie w internecie w trybie darmowym idzie przez DuckDuckGo (bez klucza). Rozpoznawanie mowy zawsze działa
**lokalnie** (Whisper) i jest darmowe.

**Uczciwie o darmowym modelu:** lokalny Qwen3-VL dobrze radzi sobie z wyszukiwaniem, streszczaniem i prostymi
akcjami (otwórz program, wpisz tekst, kliknij wyraźny przycisk). Przy dłuższych, wielokrokowych zadaniach w
nieznanych programach będzie się mylił częściej niż Claude. Żeby mu pomóc, asystent rysuje na zrzucie ekranu
**ponumerowane ramki wokół przycisków i pól** (Windows UI Automation), a model klika „element nr 12” zamiast
zgadywać piksele.

## Wymagania

- Windows 10 lub 11, Python 3.11 lub nowszy ([python.org](https://www.python.org/downloads/), zaznacz „Add Python to PATH”)
- Dla trybu darmowego `ollama`: program [Ollama](https://ollama.com/download) i sprzęt:
  - `qwen3-vl:8b` (domyślny, 6 GB): karta graficzna z 8 GB pamięci (NVIDIA/AMD) – działa sprawnie;
    bez karty, na samym procesorze i 16 GB RAM – działa, ale jeden krok to kilkadziesiąt sekund,
  - `qwen3-vl:4b` (3 GB): słabszy komputer, gorsza jakość,
  - `qwen3-vl:30b` (20 GB): mocny PC z 24 GB VRAM – wyraźnie lepsze klikanie.
- Dla `gemini`: darmowy klucz z [Google AI Studio](https://aistudio.google.com/apikey) wpisany jako `GEMINI_API_KEY`.
- Dla `claude`: klucz API z [Claude Console](https://platform.claude.com) jako `ANTHROPIC_API_KEY`.
- Mikrofon (opcjonalnie).

## Instalacja i uruchomienie (wersja darmowa)

1. Zainstaluj [Pythona 3.12](https://www.python.org/downloads/) – w instalatorze zaznacz „Add python.exe to PATH”.
2. Zainstaluj [Ollamę](https://ollama.com/download).
3. Rozpakuj folder asystenta, np. do `C:\Asystent`.
4. Kliknij dwukrotnie **`start.bat`**. Za pierwszym razem sam zainstaluje pakiety i pobierze model AI (~6 GB) –
   to potrwa. Potem otworzy się okno asystenta. Czarnego okna nie zamykaj (możesz je zminimalizować).

Po pierwszym udanym uruchomieniu na pulpicie pojawi się skrót **Asystent** – od tej pory możesz uruchamiać
asystenta nim (czarne okno startuje wtedy zminimalizowane). Jeśli skrót usuniesz, nie będzie tworzony ponownie.

`start.bat` przy każdym uruchomieniu sprawdza, czy niczego nie brakuje, i sam doinstalowuje brakujące pakiety.
Jeśli Ollama jest w nietypowym miejscu, dopisz do `.env` np. `OLLAMA_EXE=E:\Ollama\ollama.exe`.

### Gdy coś nie działa

- Czarne okno pokaże, co poszło nie tak, i poczeka na naciśnięcie klawisza.
- Kliknij dwukrotnie **`diagnoza.bat`** – zbierze informacje do pliku `diagnoza.txt` i otworzy go.
  Wyślij ten plik (albo zrzut ekranu).
- Błędy aplikacji są zapisywane w `dane\logi\blad_startu.txt` i `dane\logi\bledy.txt`.

Zmiana na Gemini albo Claude: otwórz `.env` w Notatniku, ustaw `ASYSTENT_DOSTAWCA=gemini` (lub `claude`),
wpisz odpowiedni klucz i uruchom `start.bat` ponownie. Przy pierwszym użyciu mikrofonu pobierze się model
rozpoznawania mowy (~500 MB).

Ręcznie (dla zaawansowanych):

```bat
py -3 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
ollama pull qwen3-vl:8b
.venv\Scripts\python -m asystent              & rem okno
.venv\Scripts\python -m asystent --konsola    & rem rozmowa w konsoli
```

## Jak używać

**Czat:** wpisz polecenie i naciśnij Enter. Przycisk **🎤** (albo **F9**) nagrywa jedno polecenie głosowe.

**🗣 Rozmowa (F10):** kliknij raz i po prostu mów. Asystent cały czas słucha, po każdej Twojej wypowiedzi
odpowiada na głos. Kliknij ponownie, żeby wyłączyć. Gdy asystent mówi, nie słucha (żeby nie słyszeć sam siebie).
Polecenia głosowe:
- „**zanotuj** kupić mleko” – dopisuje do otwartej notatki,
- „**nowa notatka** zakupy” – tworzy nową notatkę,
- „**zacznij dyktowanie**” / „**koniec dyktowania**” – wszystko, co mówisz pomiędzy, trafia do notatki,
- „**stop**” – przerywa pracę asystenta.

**Zakładka Notatki:** lista notatek po lewej, tekst po prawej – możesz w nim normalnie pisać, zapisuje się sam.
**🎤 Dyktuj** zamienia Twoją mowę na tekst w otwartej notatce. Zaznaczona opcja „Zapisuj rozmowę do notatek”
zapisuje przebieg rozmowy z asystentem w notatce „rozmowa RRRR-MM-DD”. Asystent też widzi Twoje notatki
(„co mam w notatce zakupy?”). Pliki leżą w `dane\notatki`.

**Esc / ⏹ / „stop”** zatrzymuje pracę. **Awaryjnie:** przesuń mysz w **lewy górny róg ekranu**.

Przykłady:

- „Znajdź 5 najtańszych ofert laptopa ThinkPad T14 z 32 GB RAM i zapisz porównanie do notatki.”
- „Otwórz Notatnik i napisz w nim listę zakupów.”
- „Sprawdź pogodę w Krakowie na weekend.”
- „Codziennie o 7:30 w dni robocze sprawdź kurs EUR i zapisz do notatki kursy.”

## Gdy coś nie działa

- **Asystent nie słyszy:** Ustawienia → Mikrofon → wybierz właściwy (nie Voicemod/wirtualny) i kliknij „Sprawdź (5 s)”. Gdy jest cicho, test sam podniesie „Czułość mikrofonu” (suwak). Modele mowy zapisują się w `dane/modele` (w folderze asystenta, nie na dysku C); gdy Whisper nie działa, asystent sam przełącza się na zapasowy Vosk. Podczas rozmowy na dole okna widać pasek głośności i stan: słucham / słyszę cię / rozpoznaję mowę. Błędy głosu zapisują się w `dane/logi/glos.txt`.
- **Wolny start:** czasy poszczególnych kroków są w `dane/logi/czasy_startu.txt`. Pakiety i model są sprawdzane w pełni tylko po aktualizacji, zmianie ustawień modelu albo raz na tydzień.

## Aktualizacje

`start.bat` przy każdym uruchomieniu sprawdza, czy jest nowa wersja, i sam ją pobiera. Twoje ustawienia (`.env`),
notatki i zadania (`dane`) oraz pakiety (`.venv`) zostają nietknięte. Wyłączenie: `ASYSTENT_AKTUALIZACJE=0` w `.env`.

## Bezpieczeństwo

- Przed akcjami nieodwracalnymi (wysłanie wiadomości, zakup, usuwanie plików, zmiana ustawień, instalacja)
  asystent **pyta o zgodę** w okienku.
- **Tryb nadzoru** („Pytaj przed każdym kliknięciem”) – zgoda na każdą paczkę kliknięć/pisania. Na początek zostaw
  włączony (`ASYSTENT_POTWIERDZAJ_WSZYSTKO=1` w `.env`), wyłącz, gdy nabierzesz zaufania.
- Asystent ma zakaz wpisywania haseł i danych kart – logujesz się sam.
- Zadania zaplanowane działają **bez nadzoru**: każda prośba o zgodę jest wtedy automatycznie odrzucana
  (chyba że przy planowaniu wprost powiesz, że zadanie może np. wysłać maila).
- Treść stron i maili jest traktowana jako dane, nie polecenia – ale to nie jest stuprocentowa ochrona.
  Najbezpieczniej uruchamiać asystenta na koncie Windows bez uprawnień administratora albo w maszynie wirtualnej.
- `ASYSTENT_STEROWANIE_KOMPUTEREM=0` wyłącza mysz i klawiaturę – zostaje czat i wyszukiwanie.

## Zadania zaplanowane – ważne

- Działają, gdy **aplikacja jest uruchomiona** (może być zminimalizowana). Aby startowała z Windows:
  `Win+R` → `shell:startup` → wklej tam skrót do `start.bat`.
- Do klikania komputer musi być **włączony i odblokowany** (na zablokowanym ekranie Windows nie przyjmuje kliknięć).
  Zadania tylko-wyszukujące działają zawsze, gdy aplikacja jest uruchomiona.
- Wyniki trafiają do `dane/logi` i `dane/notatki` (przycisk **Notatki**).
- Alternatywnie Harmonogram zadań Windows może wywołać:
  `C:\Asystent\.venv\Scripts\python.exe -m asystent --zadanie "Sprawdź kurs EUR i zapisz do notatki"`
  (ustaw „Rozpocznij w”: `C:\Asystent`).

## Koszty

- `ollama`: 0 zł (płacisz tylko prądem).
- `gemini`: 0 zł w darmowym limicie Google; po jego wyczerpaniu asystent napisze, że trzeba poczekać.
- `claude`: płatne API Anthropic (Claude Opus 5.5: 4 USD / mln tokenów wejściowych, 20 USD / mln wyjściowych,
  wyszukiwanie w sieci płatne osobno). Proste pytanie to grosze, dłuższe klikanie – do kilku złotych.
  Limit wydatków ustawisz w Claude Console → Limits.

## Budowa

```
asystent/
  notes.py      notatki i polecenia głosowe („zanotuj”, „zacznij dyktowanie”, „stop”)
  local_agent.py  silnik dla darmowych modeli (Ollama, Gemini, inne zgodne z OpenAI)
  agent.py      silnik dla Claude (computer use, wyszukiwanie po stronie Anthropic)
  uia.py        ponumerowane przyciski/pola aktywnego okna (Windows UI Automation)
  websearch.py  darmowe wyszukiwanie (DuckDuckGo) i czytanie stron
  computer.py   wykonywanie akcji ekranu (pyautogui + mss), skalowanie zrzutów do 1080p
  tools.py      własne narzędzia: zgoda, otwieranie, notatki, planowanie zadań
  scheduler.py  zadania zaplanowane (dane/zadania.json)
  voice.py      mikrofon + Whisper (mowa→tekst), ciągłe słuchanie, SAPI (tekst→mowa)
aktualizuj.py   automatyczne aktualizacje z GitHuba
przygotuj.py    instalacja pakietów, Ollama, model i skrót na pulpicie przed startem
ikona.py        rysuje ikonę aplikacji (asystent.ico)
  gui.py        okno aplikacji (tkinter)
tests/        testy bez klucza API, sieci i ekranu
```

Technicznie (tryb `claude`): Messages API z narzędziem `computer_toolset_20260801`, `web_search` / `web_fetch`, myśleniem adaptacyjnym,
automatycznym czyszczeniem starych zrzutów ekranu po stronie serwera (context editing) i modelem zapasowym na
wypadek odmowy (`fallbacks`).
