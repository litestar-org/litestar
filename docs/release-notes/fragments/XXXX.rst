.. change:: Store client-side sessions in a single cookie
    :type: feature
    :breaking:
    :issue: 5021

    :class:`~litestar.middleware.session.client_side.ClientSideSessionBackend` no longer
    splits a session across several cookies. A session cookie larger than 4096 bytes,
    including its name and attributes, raises an
    :exc:`~litestar.exceptions.ImproperlyConfiguredException`. Use server-side sessions to
    store more data.

    ``ClientSideSessionBackend.get_cookie_keys`` and ``get_cookie_key_set`` have been
    removed, and ``dump_data`` and ``load_data`` use ``bytes`` instead of ``list[bytes]``.
