# Linza 1 — Python 3
import builtins as _py
# linza/checkout.linza:2 module checkout 'Расчёт на кассе'


# linza/checkout.linza:3 entity Order 'Заказ'
# linza/checkout.linza:4 field total: int 'Сумма в копейках'


# linza/checkout.linza:5 framework Register 'Касса'
# linza/checkout.linza:6 port quote 'Расчёт до оплаты'


# linza/checkout.linza:7 fn payable: int 'Сколько заплатит покупатель'
def payable(total: int, saving: int) -> int:
    if _py.type(total) is not int:
        raise _py.TypeError("linza/checkout.linza:7 total: ожидается int")
    if _py.type(saving) is not int:
        raise _py.TypeError("linza/checkout.linza:7 saving: ожидается int")
    # linza/checkout.linza:8 uses Register.quote
    if not (total >= 0):  # linza/checkout.linza:9
        raise _py.ValueError("linza/checkout.linza:9 requires")
    if not (saving >= 0):  # linza/checkout.linza:10
        raise _py.ValueError("linza/checkout.linza:10 requires")
    if not (saving <= total):  # linza/checkout.linza:11
        raise _py.ValueError("linza/checkout.linza:11 requires")
    result = (total - saving)  # linza/checkout.linza:13
    if not (result == (total - saving)):  # linza/checkout.linza:12
        raise _py.AssertionError("linza/checkout.linza:12 ensures")
    return result  # linza/checkout.linza:13
