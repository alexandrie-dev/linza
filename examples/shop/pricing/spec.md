# Скидка

По [правилу покупки](../spec.md) при 100 копейках скидка уже действует. На 109 копейках дробная часть скидки ещё отбрасывается.

```linza-examples
{"fn":"discount.discount","args":[0],"expect":0}
{"fn":"discount.discount","args":[99],"expect":0}
{"fn":"discount.discount","args":[100],"expect":10}
{"fn":"discount.discount","args":[109],"expect":10}
{"fn":"discount.discount","args":[110],"expect":11}
```
