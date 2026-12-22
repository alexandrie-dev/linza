# Окно из равных ячеек

Функция `window.fits` принимает целые смещение и ширину в пикселях и целое
неотрицательное число ячеек. Начало окна включено, правый край исключён.
При неположительной ширине окно выключено. Пустое окно не содержит позиций.

```linza-examples
{"fn":"window.fits","args":[0,0,1],"expect":false}
{"fn":"window.fits","args":[-1,2,1],"expect":false}
{"fn":"window.fits","args":[0,2,1],"expect":true}
{"fn":"window.fits","args":[3,2,2],"expect":true}
{"fn":"window.fits","args":[4,2,2],"expect":false}
{"fn":"window.fits","args":[0,2,0],"expect":false}
```

## Сколько коробок поместится

Функция `packing.fits` проверяет, можно ли разложить целое число предметов
`items` не более чем в `limit` одинаковых коробок вместимостью `size`.
Все три числа целые неотрицательные. Для пустого заказа подходит даже
нулевая вместимость. Для непустого нужна положительная вместимость,
иначе данные заказа недопустимы. Неполная последняя коробка учитывается.

```linza-examples
{"fn":"packing.fits","args":[0,0,0],"expect":true}
{"fn":"packing.fits","args":[1,3,0],"expect":false}
{"fn":"packing.fits","args":[5,3,2],"expect":true}
{"fn":"packing.fits","args":[6,3,2],"expect":true}
{"fn":"packing.fits","args":[7,3,2],"expect":false}
```
