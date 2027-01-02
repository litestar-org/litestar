Excluding and including endpoints
=================================

Please make sure you read the :doc:`security backends documentation </usage/security/security-backends>` first for
learning how to set up a security backend. This section focuses on configuring the ``exclude`` rule for those backends.

There are multiple ways for including or excluding endpoints in the authentication flow. The default rules are
configured in the ``Auth`` object used (subclass of :class:`~.security.base.AbstractSecurityConfig`). The examples
below use :class:`~.security.session_auth.auth.SessionAuth` but it is the same for :class:`~.security.jwt.auth.JWTAuth`
and :class:`~.security.jwt.auth.JWTCookieAuth`.

Excluding routes
--------------------

The ``exclude`` argument takes a :class:`string <str>` or :class:`list` of :class:`strings <str>` that are interpreted
as regex patterns matched against the full path. Because the patterns are not implicitly anchored, a pattern like
``/schema`` would match *any* path containing ``/schema``, not just paths that start with it. To match only paths that
start with a given prefix, anchor the pattern with ``^``. For example, the configuration below would apply
authentication to all endpoints except those where the route starts with ``/login``, ``/signup``, or ``/schema``.
Thus, one does not have to exclude ``/schema/swagger`` as well — it is covered by the ``^/schema`` pattern.

.. danger::

    Passing ``/`` will disable authentication for all routes, since, as a regex, it
    matches *every* path.

To match against the handler's path (e.g. ``/user/{user_id:int}``) instead of the request path, use
``exclude_path_pattern``. Handlers excluded this way are skipped at startup and incur no cost per request.

.. code-block:: python

    session_auth = SessionAuth[User, ServerSideSessionBackend](
        retrieve_user_handler=retrieve_user_handler,
        # we must pass a config for a session backend.
        # all session backends are supported
        session_backend_config=ServerSideSessionConfig(),
        # exclude any URLs that should not have authentication.
        # We exclude the documentation URLs, signup and login.
        exclude=[r"^/login", r"^/signup", r"^/schema"],
    )
    ...

Including routes
----------------

Since the exclusion rules are evaluated as regex, it is possible to pass a rule that inverts exclusion - meaning, no
path but the one specified in the pattern will be protected by authentication. In the example below, only endpoints
under the ``/secured`` route will require authentication - all other routes do not.

.. code-block:: python

    ...
    session_auth = SessionAuth[User, ServerSideSessionBackend](
        retrieve_user_handler=retrieve_user_handler,
        # we must pass a config for a session backend.
        # all session backends are supported
        session_backend_config=ServerSideSessionConfig(),
        # exclude any URLs that should not have authentication.
        # We exclude the documentation URLs, signup and login.
        exclude=[r"^(?!.*\/secured$).*$"],
    )
    ...

Exclude from auth
--------------------
Sometimes, you might want to apply authentication to all endpoints under a route but a few selected. In this case, you
can pass ``exclude_from_auth=True`` to the route handler as shown below.

.. code-block:: python

    ...
    @get("/secured")
    def secured_route() -> Any:
        ...

    @get("/unsecured", exclude_from_auth=True)
    def unsecured_route() -> Any:
        ...
    ...

You can set an alternative option key in the security configuration, e.g., you can use ``no_auth`` instead of
``exclude_from_auth``.

.. code-block:: python

    ...
    @get("/secured")
    def secured_route() -> Any:
        ...

    @get("/unsecured", no_auth=True)
    def unsecured_route() -> Any:
        ...

    session_auth = SessionAuth[User, ServerSideSessionBackend](
        retrieve_user_handler=retrieve_user_handler,
        # we must pass a config for a session backend.
        # all session backends are supported
        session_backend_config=ServerSideSessionConfig(),
        # exclude any URLs that should not have authentication.
        # We exclude the documentation URLs, signup and login.
        exclude=[r"^/login", r"^/signup", r"^/schema"],
        exclude_opt_key="no_auth"  # default value is `exclude_from_auth`
    )
    ...

Effect on OpenAPI documentation
-------------------------------

Each security backend adds its security requirement to the operations it protects instead of the document root. An
operation is omitted when it is statically excluded for every request:

- ``exclude_opt_key`` is set to a truthy value in ``opt`` on the handler, controller, router, or app,
- the HTTP method is listed in ``exclude_http_methods``,
- ``exclude_path_pattern`` matches the handler path at startup,
- ``exclude`` matches a non-parametrized operation path, or
- ``scopes`` does not include ``http``.

For parametrized paths such as ``/items/{item_id}``, ``exclude`` may match only some parameter values at runtime, so the
operation stays documented as secured. Use ``exclude_opt_key`` or ``exclude_path_pattern`` to exclude it in OpenAPI.

Notes:

- Explicit ``security`` set on a handler, controller, or router is left unchanged.
- Document-level :attr:`OpenAPIConfig.security <litestar.openapi.OpenAPIConfig.security>` is preserved alongside the
  backend requirement on protected operations.
- Each backend must register a unique security scheme name; set ``openapi_security_scheme_name`` when combining backends
  that share the same default name (such as ``JWTAuth`` and ``JWTCookieAuth``).
