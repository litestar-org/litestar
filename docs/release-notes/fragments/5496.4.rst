.. change:: Fix order of ``Annotated`` metadata around ``Required``, ``NotRequired`` and ``ReadOnly``
    :type: bugfix

    Fix the metadata of ``Annotated[Required[Annotated[int, a]], b]`` being interpreted
    as ``(b, a)`` when it should have been ``(a, b)``
