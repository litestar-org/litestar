.. change:: Always handle a type alias / ``NewType``\ s as its base type
    :type: bugfix
    :breaking:

    Fix type aliases (``type Ids = list[int]``, ``TypeAliasType``) and ``NewType``\ s
    being handled differently from their wrapped type.

    This fixes, in particular, the following bugs when types were wrapped in either of
    them:

    - A ``dto`` or ``return_dto`` was not applied. ``-> UserAlias`` with
      ``type UserAlias = User`` returned the fields the ``return_dto`` excludes, and
      ``data: JSONBody[UserAlias]`` raised an ``InvalidAnnotationException`` at startup
    - ``FromQuery[Ids]`` with ``type Ids = list[int]`` responded to ``?ids=1&ids=2``
      with a 400
    - ``MultipartBody[File]`` with ``File = NewType("File", UploadFile)`` responded
      with a 500
    - A generic alias with an argument, such as ``Page[int]`` with
      ``type Page[T] = list[T]``, made the OpenAPI document a 500
    - ``FromQuery[Literal[OneTwo, 3]]`` with ``type OneTwo = Literal[1, 2]`` responded
      with a 500, and made the OpenAPI document a 500
    - A handler returning ``NewType("SomeData", str)`` responded with
      ``application/json``. It now correctly uses ``text/plain``
