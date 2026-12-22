"""Обычный обработчик приложения. Зависимости передаются при вызове."""


def send(text, chat):
    if not text.strip():
        chat.reject()
        return "Пустое сообщение"

    parts = []
    try:
        for chunk in chat.request(text):
            parts.append(chunk)
            chat.show(chunk)
    except ConnectionError:
        chat.warn()
        return "Обрыв"
    chat.save(text, "".join(parts))
    return "Готово"
