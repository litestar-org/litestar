Exceptions and exception handling
=================================

Litestar defines a base exception called :class:`LitestarException <litestar.exceptions.LitestarException>` which serves
as a base class for all other exceptions, see :mod:`API Reference <litestar.exceptions>`.

In general, Litestar has two scenarios for exception handling:

- Exceptions that are raised during application configuration, startup, and initialization, which are handled like regular Python exceptions
- Exceptions that are raised as part of the request handling, i.e.
  exceptions in route handlers, dependencies, and middleware, that should be returned as a response to the end user

Configuration Exceptions
------------------------

For missing extra dependencies, Litestar will raise
:class:`MissingDependencyException <litestar.exceptions.MissingDependencyException>`. For example, if you try to use the
:ref:`SQLAlchemyPlugin <plugins>` without having SQLAlchemy installed, this will be raised when you
start the application.

For other configuration issues, Litestar will raise
:class:`ImproperlyConfiguredException <litestar.exceptions.ImproperlyConfiguredException>` with a message explaining the
issue.

Application Exceptions
----------------------

For application exceptions, Litestar uses the class :class:`~litestar.exceptions.http_exceptions.HTTPException`,
which inherits from :class:`~litestar.exceptions.LitestarException`. This exception will be serialized
into a JSON response of the following schema:

.. code-block:: json

   {
     "status_code": 500,
     "detail": "Internal Server Error"
   }

``detail`` is the message passed to the exception. For exceptions with the status code ``500`` it is replaced with
``"Internal Server Error"`` unless `debug mode`_ is enabled, so that internal details are not exposed.
If ``extra`` is passed to the exception it is added to the response body, and ``headers`` are set on the response.

Litestar also offers several pre-configured ``HTTPException`` subclasses with pre-set error codes that you can use, such as:


.. :currentmodule:: litestar.exceptions.http_exceptions

+----------------------------------------+-------------+------------------------------------------+
| Exception                              | Status code | Description                              |
+========================================+=============+==========================================+
| :class:`ImproperlyConfiguredException` | 500         | Used internally for configuration errors |
+----------------------------------------+-------------+------------------------------------------+
| :class:`ValidationException`           | 400         | Raised when validation or parsing failed |
+----------------------------------------+-------------+------------------------------------------+
| :class:`NotAuthorizedException`        | 401         | HTTP status code 401                     |
+----------------------------------------+-------------+------------------------------------------+
| :class:`PermissionDeniedException`     | 403         | HTTP status code 403                     |
+----------------------------------------+-------------+------------------------------------------+
| :class:`NotFoundException`             | 404         | HTTP status code 404                     |
+----------------------------------------+-------------+------------------------------------------+
| :class:`InternalServerException`       | 500         | HTTP status code 500                     |
+----------------------------------------+-------------+------------------------------------------+
| :class:`ServiceUnavailableException`   | 503         | HTTP status code 503                     |
+----------------------------------------+-------------+------------------------------------------+

.. :currentmodule:: None

When a value fails validation, the result will be a :class:`~litestar.exceptions.http_exceptions.ValidationException` with the ``extra`` key set to a list of
validation errors. The response has the status code ``400``:

.. code-block:: json

   {
     "status_code": 400,
     "detail": "Validation failed for POST /users",
     "extra": [
       {
         "message": "Expected `int`, got `str`",
         "key": "id",
         "source": "body"
       }
     ]
   }

``key`` is the name of the invalid field or parameter, and ``source`` the part of the request it was taken from, for example
``body`` or ``query``.

.. warning:: All validation error messages will be made available for the API consumers by default.
    If this is not your intent, adjust the exception contents.


Exception handling
------------------

There are 2 layers of exception handling:

- Built-in exception handlers, for all exceptions deriving from :exc:`HTTPException`
- User-defined exception handlers

If an exception is raised, Litestar will first attempt to find a user-defined exception
handler, defaulting to the built-in ones. The first match is used:

1. For an :exc:`HTTPException`, the handler registered for its status code
2. The handler registered for the class of the exception, or its closest base class
3. For any other exception, the handler registered for the status code ``500``
4. For an :exc:`HTTPException`, the built-in handler

If no exception handler is found, the exception will be re-raised, to be handled by the
ASGI server.

.. note::
    Exception handlers are only used for HTTP requests. If an exception is raised while
    handling a WebSocket, the connection is closed instead.


Built-in exception handlers
^^^^^^^^^^^^^^^^^^^^^^^^^^^

Exceptions derived from :exc:`HTTPException` will be handled by Litestar's built-in
exception handlers. The response will have the status code set on that exception, which
defaults to ``500``, and the content described in `Application Exceptions`_.

The exception handlers will respect the handler's media type, but fall back to JSON.

The following handler for instance will default to ``MediaType.TEXT`` so the exception will be raised as text.

.. literalinclude:: /examples/exceptions/implicit_media_type.py
    :language: python


Custom exception handlers
^^^^^^^^^^^^^^^^^^^^^^^^^

You can customize exception handling by passing a dictionary, mapping either status codes
or exception classes to callables. For example, if you would like to replace the default
exception handler with a handler that returns plain-text responses you could do this:

.. literalinclude:: /examples/exceptions/override_default_handler.py
    :language: python


The above will define a top level exception handler that will apply the
``plain_text_exception_handler`` function to all exceptions that inherit from
``HTTPException``.

.. warning::
    Make sure to use :exc:`litestar.exceptions.HTTPException`. The standard library
    has a class of the same name, :exc:`http.client.HTTPException`, which editors may
    suggest first. A handler registered for that class is never called for Litestar's
    exceptions, and no error is raised.

You could of course be more granular:

.. literalinclude:: /examples/exceptions/per_exception_handlers.py
    :language: python


The choice whether to use a single function that has switching logic inside it, or
multiple functions depends on your specific needs.

.. seealso::

    To return errors in the standardized format defined by RFC 9457, use the
    :doc:`problem details plugin </usage/plugins/problem_details>`.


Exception handling layers
^^^^^^^^^^^^^^^^^^^^^^^^^

Since Litestar allows users to define both exception handlers and middlewares in a layered fashion, i.e. on individual
route handlers, controllers, routers, or the app layer, multiple layers of exception handlers are required to ensure that
exceptions are handled correctly:


.. figure:: /images/exception-handlers.jpg
    :width: 400px

    Exception Handlers


As a result of the above structure, the exceptions raised by the ASGI Router itself, namely ``404 Not Found``
and ``405 Method Not Allowed`` are handled only by exception handlers defined on the app layer. Thus, if you want to affect
these exceptions, you will need to pass the exception handlers for them to the Litestar constructor and cannot use other
layers for this purpose.

Litestar supports defining exception handlers on all layers of the app. The handlers of all layers are merged before one is
selected, and a lower layer only overrides a handler that a layer above it registered for the same status code or exception
class. A handler for the status code ``404`` on the app layer is therefore used before a handler for ``HTTPException`` on the
route handler. In the following example, the exception handler for the route handler function will only handle
the ``ValidationException`` occurring within that route handler:

.. literalinclude:: /examples/exceptions/layered_handlers.py
    :language: python


Debug mode
----------

If the application is created with ``debug=True`` or run with ``litestar run --debug``, exceptions that would result in a
``500`` response, and that have no user-defined exception handler, return the full traceback to the client.

.. danger::

    Never enable debug mode in production, as it exposes details of your application.


Logging and reporting exceptions
--------------------------------

To log exceptions or to report them to a monitoring service, use the :ref:`after_exception <usage/applications:after exception>`
hook. It is called whether or not there is an exception handler for the exception, but not for exceptions raised after the
response has started, for example while streaming.
