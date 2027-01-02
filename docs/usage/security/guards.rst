Guards
======

Guards are a part of Litestar's security primitives, and are functions that are always
executed before a request is processed. As part of Litestar's layered architecture, they
can be declared on any component.

Guards do not have a return value, but signal failure by raising an
:exc:`HTTPException`.

There are two flavours of guards:

1. Composable guards, created using the :func:`~litestar.security.guard` decorator
2. Simple guards: Callables with the signature ``[ASGIConnection, BaseRouteHandler]``

The main difference between the two is that composable guards can take part in
dependency injection, as well as contribute parameters to the OpenAPI schema.


.. important::

    Guards are cumulative, and will always run. Unlike other parameters, guards defined
    on multiple layers cannot override one another, and a guard declared multiple times
    will also run multiple times.


Request parameters
---------------------

Composable guards can declare request parameters in the same way handlers or dependency
providers do. They may not however declare a request body, and reading the request's
body through e.g. :meth:`~litestar.connection.Request.body` is discouraged.

Request parameters on guards are validated in isolation, and behave differently on a
validation failure. If a parameter fails validation, a ``401`` response will be sent
instead of a ``400``, and that response will not include any validation error details,
as to not disclose information to unauthenticated users.


Dependency injection
----------------------

Composable guards can take part in dependency injection, in the same way handlers do.
Their dependencies will run in the same ``handler`` context as the handler's, so
dependencies resolved in a guard will be re-used for dependencies resolved in the
handler.


Basic example
-------------


.. literalinclude:: /examples/security/guards.py
    :language: python
    :caption: A guard and a route handler taking the same dependency


Simple guards
-------------

A simple guard is called with the connection and the route handler. They cannot take
part in dependency injection, request parameter validation, or OpenAPI schema
generation:

.. literalinclude:: /examples/security/simple_guards.py
    :language: python
    :caption: A guard reading the required role from an option of its route handler
