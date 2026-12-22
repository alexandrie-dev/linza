# Linza 1 — Python 3
import builtins as _py
# linza/window.linza:2 module window 'Проверка позиции в окне'


# linza/window.linza:3 fn fits: bool 'Попадает ли позиция в одну из ячеек'
def fits(offset: int, width: int, count: int) -> bool:
    if _py.type(offset) is not int:
        raise _py.TypeError("linza/window.linza:3 offset: ожидается int")
    if _py.type(width) is not int:
        raise _py.TypeError("linza/window.linza:3 width: ожидается int")
    if _py.type(count) is not int:
        raise _py.TypeError("linza/window.linza:3 count: ожидается int")
    if not (count >= 0):  # linza/window.linza:4
        raise _py.ValueError("linza/window.linza:4 requires")
    # linza/window.linza:6 step locate 'При выключенном окне не вычислять индекс'
    if (width <= 0):  # linza/window.linza:7
        result = False  # linza/window.linza:8
        if not ((width > 0) or (not result)):  # linza/window.linza:5
            raise _py.AssertionError("linza/window.linza:5 ensures")
        return result  # linza/window.linza:8
    else:  # linza/window.linza:7
        index = (offset // width)  # linza/window.linza:10
        result = ((0 <= index) and (index < count))  # linza/window.linza:11
        if not ((width > 0) or (not result)):  # linza/window.linza:5
            raise _py.AssertionError("linza/window.linza:5 ensures")
        return result  # linza/window.linza:11
