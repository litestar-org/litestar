.. change:: DTO: Honour ``DTOField`` marks given as a string
    :type: bugfix
    :breaking:

    A mark given to :class:`~litestar.dto.field.DTOField` as a string, such as
    ``DTOField(mark="private")``, was ignored; it is now converted to
    :class:`~litestar.dto.field.Mark`, and an unknown mark raises :exc:`ValueError`. With
    ``forbid_unknown_fields=True``, clients sending such a field get a ``400``, and a
    ``"private"`` or ``"read-only"`` field now needs a default.
