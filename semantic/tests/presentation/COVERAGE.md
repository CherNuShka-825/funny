# HW3 — тесты из презентации

Презентация «Семантический анализ», слайды **25–26**. При расхождении с официальным Funny для HW3 взяты правила слайдов: `function`, `var`, `bool`, `array<T>`, блоки с затенением.

| Позитивный тест | Что проверяет |
|---|---|
| `pos_types_ok` | `int`, арифметика |
| `pos_bool` | `bool`, `and`, `not`, `or` |
| `pos_call` | Сигнатуры и вызовы |
| `pos_array` | `array<int>`, индекс и присваивание |
| `pos_nested` | Вложенные области видимости |
| `pos_shadowing` | Затенение `var` во вложенном блоке |
| `pos_while` | Цикл с условием `bool` |
| `pos_requires_ensures` | Контракты и предикаты |
| `pos_mutual_recursion` | Взаимная рекурсия (2 прохода) |
| `pos_var_infer` | `var x = 1`, вывод типа |

| Негативный тест | Что проверяет |
|---|---|
| `neg_undeclared` | Необъявленное имя |
| `neg_redecl` | Повторное объявление |
| `neg_type_mismatch` | `bool` вместо `int` |
| `neg_cond_type` | `if (int)` |
| `neg_while_cond` | `while (int)` |
| `neg_wrong_argc` | Неверное количество аргументов |
| `neg_wrong_arg_type` | Неверный тип аргумента |
| `neg_unknown_func` | Неизвестная функция |
| `neg_array_index` | Индекс не `int` |
| `neg_not_array` | Индексация обычного числа |
| `neg_multiple_errors` | Три независимые ошибки |
| `neg_no_cascade` | Две ошибки без каскадных |

Для каждого `.funny` есть эталон в `expected/`: позитивный `.json` с аннотированным AST либо негативный `.err` с позициями. Запуск: `python -m pytest semantic/tests/test_presentation.py -v`.

**Отличия от GitHub:** в исходном Funny функции без `function`, локальные — через `uses`, объявляемые типы только `int` и `int[]`. В HW3 поддержаны оба написания. `string` из слайдов опционален и не реализован. В HW4 новые конструкции пока не переносились.
