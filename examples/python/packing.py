# Linza 1 — Python 3
import builtins as _py
# linza/packing.linza:2 module packing 'Упаковка заказа'


# linza/packing.linza:3 fn fits: bool 'Достаточно ли коробок'
def fits(items: int, size: int, limit: int) -> bool:
    if _py.type(items) is not int:
        raise _py.TypeError("linza/packing.linza:3 items: ожидается int")
    if _py.type(size) is not int:
        raise _py.TypeError("linza/packing.linza:3 size: ожидается int")
    if _py.type(limit) is not int:
        raise _py.TypeError("linza/packing.linza:3 limit: ожидается int")
    if not (((items >= 0) and (size >= 0)) and (limit >= 0)):  # linza/packing.linza:4
        raise _py.ValueError("linza/packing.linza:4 requires")
    if not ((items == 0) or (size > 0)):  # linza/packing.linza:5
        raise _py.ValueError("linza/packing.linza:5 requires")
    # linza/packing.linza:7 step count 'Неполная коробка тоже занимает место'
    if (items == 0):  # linza/packing.linza:8
        boxes = 0  # linza/packing.linza:9
        result = (boxes <= limit)  # linza/packing.linza:10
        if not (result == (items <= (limit * size))):  # linza/packing.linza:6
            raise _py.AssertionError("linza/packing.linza:6 ensures")
        return result  # linza/packing.linza:10
    else:  # linza/packing.linza:8
        boxes = (-((-items) // size))  # linza/packing.linza:12
        result = (boxes <= limit)  # linza/packing.linza:13
        if not (result == (items <= (limit * size))):  # linza/packing.linza:6
            raise _py.AssertionError("linza/packing.linza:6 ensures")
        return result  # linza/packing.linza:13
