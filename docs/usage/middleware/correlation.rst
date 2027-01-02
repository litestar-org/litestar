======================
Correlation Middleware
======================

The correlation middleware extracts, generates, and propagates correlation and trace IDs for each connection.

Use it to attach a consistent ID across handlers, middleware, and downstream libraries.

Features
--------

- Priority header fallback (:code:`x-request-id`, :code:`x-correlation-id`, and :code:`traceparent` by default).
- W3C :code:`traceparent` defensive parsing.
- UUID4 generation fallback when no header matches.
- The active ID is stored on the connection scope, making it available to handlers and other middlewares.
- Optional response-header propagation.

Usage
-----

.. literalinclude:: /examples/middleware/correlation_standalone.py
    :language: python
    :caption: Standalone correlation middleware

Accessing the correlation ID
----------------------------

The active correlation ID is stored on the connection scope and can be retrieved anywhere the scope is available,
including handlers, dependencies, and other middleware, using
:func:`~litestar.middleware.correlation.get_correlation_id`:

.. code-block:: python

    from litestar import Request, get
    from litestar.middleware.correlation import get_correlation_id


    @get("/")
    async def handler(request: Request) -> str | None:
        return get_correlation_id(request)

The helper also accepts a raw ASGI scope or a :class:`~litestar.connection.WebSocket` directly:

.. code-block:: python

    from litestar import WebSocket, websocket


    @websocket("/ws")
    async def websocket_handler(socket: WebSocket) -> None:
        await socket.accept()
        await socket.send_text(get_correlation_id(socket) or "missing")

Header behavior
---------------

The middleware validates W3C ``traceparent`` values. Values from all other configured headers are treated as opaque
correlation values. Additional text headers can be selected without repeating the defaults:

.. code-block:: python

    CorrelationMiddleware(
        additional_header_names=("x-custom-trace-id", "x-forwarded-request-id"),
    )

Use ``header_names`` instead to replace the complete lookup list and control its priority. The two options are
mutually exclusive. The middleware does not parse additional or replacement header formats.

Incoming scope headers are not modified. By default, the selected correlation ID replaces ``x-request-id`` in the
response; set ``response_header_name=None`` to disable this. This response header contains the selected correlation
value, not a raw copy of the incoming header. The middleware does not propagate correlation headers to outbound
requests.

Binding downstream context
--------------------------

Litestar stores the correlation ID on the connection scope and does not maintain a module-level ``ContextVar``. To share
the ID with libraries that run without an ASGI scope (such as ``structlog`` or a database adapter), pass one or more
synchronous context manager factories to ``bind``:

.. code-block:: python

    import structlog

    from litestar.middleware.correlation import CorrelationMiddleware

    middleware = CorrelationMiddleware(
        bind=lambda correlation_id: structlog.contextvars.bound_contextvars(correlation_id=correlation_id),
    )

When multiple factories are supplied as a sequence, they are entered in order and exited in reverse order around the
downstream application call.

.. note::
    If a binder stores the correlation ID in a :class:`contextvars.ContextVar`,
    :func:`~litestar.concurrency.sync_to_thread`, synchronous generator dependencies, and
    :class:`~litestar.background_tasks.BackgroundTask` inherit that context.
    :class:`~litestar.events.SimpleEventEmitter` runs listeners in a separate lifespan worker task and does not inherit
    per-request context variables.
