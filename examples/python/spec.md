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
