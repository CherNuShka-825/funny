# Funny — компилятор для JVM

Компилятор на Python: лексер, парсер, семантический анализ, TAC/CFG, оптимизации и генерация `.class` через `javac`. Рантайм реализован на Java. HW5 и HW6 сохранены отдельно; VC/wp и Z3 интегрированы в CLI.

## Установка

Python 3.10+, JDK 8+ (`java`, `javac`, `jar`). Z3 нужен для `verify`. На CachyOS / Arch Linux:

```zsh
sudo pacman -S --needed python jdk-openjdk git z3
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
```

Команды ниже выполняются из корня репозитория в zsh.

## Компиляция и запуск

```zsh
python funny.py tokens examples/sqrt.funny
python funny.py ast examples/sqrt.funny
python funny.py semantic examples/sqrt.funny
python funny.py tac examples/sqrt.funny
python funny.py cfg examples/sqrt.funny
python funny.py opt examples/sqrt.funny
python funny.py compile examples/sqrt.funny
java -cp 'build:build/funny-runtime.jar' FunnyProgram 10
javap -c -cp build FunnyProgram
python funny.py run examples/reverse.funny --args '[1,2,3,4]' 4
```

Результаты: `3` и `[4, 3, 2, 1]`. `compile` создаёт `build/FunnyProgram.class` и `build/funny-runtime.jar` после успешной сборки; при ошибке предыдущая успешная сборка сохраняется. `run` компилирует и запускает JVM. По умолчанию вызывается Funny-функция `main` (или единственная функция файла); для выбора другой — `--function NAME`. Аргументы передаются через `--args`; массивы в zsh заключаются в кавычки. Несколько результатов печатаются как JSON-массив.

| Флаг | Назначение |
| --- | --- |
| `-o build/dir` | Каталог вывода для compile/run |
| `--class-name MyClass` | Имя генерируемого класса |
| `--opt const,dce` | Выбранные оптимизации; `--opt ''` отключает все |
| `--emit-java` | Сохранить промежуточный Java-код |
| `--no-assert` | Отключить runtime assert |
| `--assume` | Включить runtime assume |
| `cfg --dot` | Вывести CFG в формате Graphviz |

## Интерпретатор IR

`interp` выполняет TAC в Python, без `javac`, JVM и создания файлов сборки. Аргументы и выбор функции аналогичны `run`. По умолчанию оптимизации отключены; `--opt const,algebraic,dce,cse` включает все. Флаги `--no-assert` и `--assume` работают так же, как при `run`.

```zsh
python funny.py interp examples/sqrt.funny --args 17
python funny.py interp examples/reverse.funny --args '[1,2,3,4]' 4
python funny.py interp ir/tests/examples/calls.funny --function pair --args 4
python funny.py interp examples/sqrt.funny --opt const,algebraic,dce,cse --args 17
```

Интерпретатор имеет ограничение в 100000 исполненных IR-инструкций. Входные аргументы должны быть JSON-значениями соответствующих типов (`int` в диапазоне int32, `bool` или массивы). Неограниченные кванторы во время исполнения не вычисляются.

## Верификация

```zsh
python funny.py vc examples/sqrt_verified.funny
python funny.py verify examples/sqrt_verified.funny
python funny.py verify examples/reverse_verified.funny
python funny.py verify examples/bad.funny
```

`unsat` — условие верификации доказано в модели математических целых; `sat` — модель нарушения; `unknown` — не доказано. `bad.funny` намеренно неверен, поэтому `verify` возвращает ненулевой код. Верификатор не доказывает завершение или отсутствие переполнения JVM. Подробные ограничения — в финальном отчёте.

## Структура

| Каталог | Назначение |
| --- | --- |
| `lexer/`, `parser/`, `semantic/` | Токены, AST, имена и типы |
| `ir/` | TAC, CFG, оптимизации, интерпретатор IR |
| `codegen/`, `runtime/` | JVM-бэкенд и неизменяемые массивы |
| `verification/` | VC/wp, Z3 |
| `examples/` | Сквозные программы |
| `tests/` | JVM- и SMT-тесты; исходные тесты лежат в соответствующих модулях |
| `hw5/`, `hw6/` | Модели и ручные доказательства |
| `docs/` | Отчёты T0, T1 и финал |

DFA строится при загрузке из правил лексера. Сгенерированные файлы и логи не хранятся в Git. JSON, DOT и IR, используемые как эталоны тестов, сохранены.

## Отчёты и дополнительные работы

[T0](docs/report-t0.md) · [T1](docs/report-t1.md) · [Финал](docs/report-final.md)

```zsh
python hw5/check.py
python hw6/check_examples.py
```

Для внешнего запуска NuSMV и Spin см. [HW5](hw5/README.md); для ручных доказательств — [HW6](hw6/README.md).
