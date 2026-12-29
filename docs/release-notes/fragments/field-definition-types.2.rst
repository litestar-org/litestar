.. change:: Raise at startup for type alias that cannot be resolved
    :type: bugfix
    :breaking:

    An :exc:`~litestar.exceptions.ImproperlyConfiguredException` is now raised at
    startup, if a type alias cannot be resolved in these cases:

    - A name that is not defined when the app starts
    - A generic alias without its type arguments, such as ``-> Page`` with
      ``type Page[T] = list[T]``, unless its type parameters have defaults
