# Сколько заплатит покупатель

Читайте [правило покупки](spec.md), затем [решение кассы](linza/checkout.linza) и [расчёт скидки](pricing/linza/discount.linza). У каждого каталога свой spec.md с независимыми примерами. Команды запускаются из корня репозитория.

## До изменения кода

```sh
cash=examples/shop/linza/checkout.linza
rate=examples/shop/pricing/linza/discount.linza
python3 -m linza layout examples/shop
python3 -m linza check "$cash"
python3 -m linza check "$rate"
python3 -m linza zoom "$cash" --depth 1
python3 -m linza zoom "$rate" --depth 1
```

В обзоре видны заказ Order, касса Register и две операции. Сначала discount вычисляет скидку, затем payable принимает сумму и скидку. Связь между операциями выполняет вызывающий код на Python. Порт Register.quote описывает место интеграции с кассой.

Раскроем только скидку и вернёмся к обзору.

```sh
python3 -m linza zoom "$rate" --focus discount --depth 4
python3 -m linza zoom "$rate" --depth 1
```

В шаге choose при total >= 100 возвращается total // 10, иначе 0. На 100 копейках решение о равенстве меняет цену с 100 до 90. На 109 копейках округление вниз оставляет скидку 10. Уменьшение глубины скрывает эти ветви без изменения файлов.

## Перевод и сверка

```sh
python3 -m linza generate "$rate"
python3 -m linza generate "$cash"
python3 -m linza generate "$rate" --check
python3 -m linza generate "$cash" --check
```

Сравните вывод с [discount.py](pricing/discount.py) и [checkout.py](checkout.py). Оба файла уже включены. Флаг `--check` проверяет побайтное совпадение с переводом. Следующие команды исполняют Python, запускайте их только после просмотра доверенного кода.

```sh
python3 -m linza verify "$rate" --allow-exec
python3 -m linza verify "$cash" --allow-exec
python3 - <<'PY'
from examples.shop.checkout import payable
from examples.shop.pricing.discount import discount
for total in (0, 99, 100, 109, 110):
    saving = discount(total)
    print(total, saving, payable(total, saving))
PY
```

Сверьте три колонки с таблицей в spec.md. Проверка охватывает примеры и дополнительные входы, совпадение на всех допустимых суммах не доказано.

## От существующего кода обратно к модели

Допустим, в проекте уже написано `return 0 if total < 100 else total // 10`. Прочитайте обе ветви, восстановите в Linza эквивалентное условие `if total >= 100` и сопоставьте с [примерами](pricing/spec.md). Если заказчик хочет убрать скидку на границе, сначала покажите ему изменение `>=` на `>` и цену 100 вместо 90. При принятии такого требования придётся обновить обе части ensures, условие, спецификации с примерами и тест покупки. До этого прежний контракт остаётся в силе.

```sh
python3 -m unittest tests.test_workflow_shop -v
```

Тесты в отдельной копии повторяют генерацию с `--write` с нуля и сравнивают файлы побайтно. Тест test_existing_code проверяет ручную реализацию, затем меняет только Python на `total <= 100`. Сверка должна указать ошибку на входе 100. Во второй части теста для отдельного модуля pricing меняется само требование. Тест обновляет локальные примеры и Linza, обнаруживает расхождение со старым кодом, вносит правку в Python и повторяет проверку. Рабочие файлы остаются нетронутыми.
