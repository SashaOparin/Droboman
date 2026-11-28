from enum import IntEnum


OPISANIE, QUESTION, ADMIN_DIALOG_LIST, ADMIN_DIALOG = range(4)


# Нужен для чтения состояний, сохраненных в bot_cache до перехода на константы.
class State(IntEnum):
    OPISANIE = 0
    QUESTION = 1
    ADMIN_DIALOG_LIST = 2
    ADMIN_DIALOG = 3

