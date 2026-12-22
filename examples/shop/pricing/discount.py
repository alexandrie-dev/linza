# Linza 1 — Python 3
import builtins as _py
# linza/discount.linza:2 module discount 'Правила скидки'


# linza/discount.linza:3 fn discount: int 'Скидка в копейках'
def discount(total: int) -> int:
    if _py.type(total) is not int:
        raise _py.TypeError("linza/discount.linza:3 total: ожидается int")
    if not (total >= 0):  # linza/discount.linza:4
        raise _py.ValueError("linza/discount.linza:4 requires")
    # linza/discount.linza:7 step choose 'Выбрать тариф'
    if (total >= 100):  # linza/discount.linza:8
        result = (total // 10)  # linza/discount.linza:9
        if not ((total < 100) or (result == (total // 10))):  # linza/discount.linza:5
            raise _py.AssertionError("linza/discount.linza:5 ensures")
        if not ((total >= 100) or (result == 0)):  # linza/discount.linza:6
            raise _py.AssertionError("linza/discount.linza:6 ensures")
        return result  # linza/discount.linza:9
    else:  # linza/discount.linza:8
        result = 0  # linza/discount.linza:11
        if not ((total < 100) or (result == (total // 10))):  # linza/discount.linza:5
            raise _py.AssertionError("linza/discount.linza:5 ensures")
        if not ((total >= 100) or (result == 0)):  # linza/discount.linza:6
            raise _py.AssertionError("linza/discount.linza:6 ensures")
        return result  # linza/discount.linza:11
