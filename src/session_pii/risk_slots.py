"""Активное значение PERSON для скоринга без удаления исходных фактов."""


def replace_person_slot(facts: tuple) -> tuple:
    """Сохранить только последний неслужебный PERSON; остальные типы не менять."""
    last = next((i for i in range(len(facts)-1, -1, -1)
                 if facts[i].type == 'person' and not facts[i].service_contact), None)
    return tuple(f for i, f in enumerate(facts)
                 if f.type != 'person' or f.service_contact or i == last)
