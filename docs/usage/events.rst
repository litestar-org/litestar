Events
======

Litestar supports a simple implementation of the event emitter / listener pattern:

.. literalinclude:: /examples/events/listener_simple.py
    :caption: ``app.py``
    :language: python


The above example illustrates the power of this pattern - it allows us to perform async operations without blocking,
and without slowing down the response cycle.

Listeners for the same event run concurrently, in no particular order, and synchronous listeners run in a thread. Events
can only be emitted while the application is running. On shutdown, the application waits for running listeners to finish.

Emitting an event that no listener is registered for does nothing, so the code emitting an event does not need to know
whether anything listens to it. As a consequence, a misspelled event ID is not reported; defining event IDs once, for
example as constants, catches such typos before runtime.

Listening to Multiple Events
++++++++++++++++++++++++++++

Event listeners can listen to multiple events:

.. literalinclude:: /examples/events/listener_multiple_events.py
    :caption: ``app.py``
    :language: python

Using Multiple Listeners
++++++++++++++++++++++++

You can also listen to the same events using multiple listeners:

.. literalinclude:: /examples/events/listener_multiple_listeners.py
    :caption: ``app.py``
    :language: python

In the above example we are performing two side effect for the same event, one sends the user an email, and the other
sending an HTTP request to a service management system to create an issue.

Passing Arguments to Listeners
++++++++++++++++++++++++++++++

The method :meth:`emit <litestar.events.BaseEventEmitterBackend.emit>` has the following signature:

.. code-block:: python

    def emit(self, event_id: str, *args: Any, **kwargs: Any) -> None: ...



This means that it expects a string for ``event_id`` followed by any number of positional and keyword arguments. While
this is highly flexible, it also means you need to ensure the listeners for a given event can handle all the expected args
and kwargs.

For example, calling the listeners would fail in the following case. Errors in a listener are logged, not raised, so the
request itself, and the other listeners, are not affected:

.. code-block:: python

    @listener("user_deleted")
    async def send_farewell_email_handler(email: str) -> None:
        await send_farewell_email(email)


    @listener("user_deleted")
    async def notify_customer_support(reason: str) -> None:
        # do something here to send an email
        await client.post("some-url", reason)


    @dataclass
    class DeleteUserDTO:
        email: str
        reason: str


    @post("/users")
    async def delete_user_handler(data: JSONBody[DeleteUserDTO], request: Request) -> None:
        await user_repository.delete({"email": data.email})
        request.app.emit("user_deleted", email=data.email, reason="deleted")



The reason for this is that both listeners will receive two kwargs - ``email`` and ``reason``. To avoid this, the previous example
had ``**kwargs`` in both:

.. code-block:: python

    @listener("user_deleted")
    async def send_farewell_email_handler(email: str, **kwargs) -> None:
        await send_farewell_email(email)


    @listener("user_deleted")
    async def notify_customer_support(reason: str, **kwargs) -> None:
        await client.post("some-url", reason)



Creating Event Emitters
-----------------------

An "event emitter" is a class that inherits from
:class:`BaseEventEmitterBackend <litestar.events.BaseEventEmitterBackend>`, which
itself inherits from :obj:`contextlib.AbstractAsyncContextManager`.

- :meth:`emit <litestar.events.BaseEventEmitterBackend.emit>`: This is the method that performs the actual emitting
  logic.

Additionally, the abstract ``__aenter__`` and ``__aexit__`` methods from
:obj:`contextlib.AbstractAsyncContextManager` must be implemented, allowing the
emitter to be used as an async context manager.

By default Litestar uses the
:class:`SimpleEventEmitter <litestar.events.SimpleEventEmitter>`, which offers an
in-memory async queue. An event only reaches the listeners in the process it has been emitted in.

This solution works well if the system does not need to rely on complex behaviour, such as a retry
mechanism, persistence, or scheduling/cron. For these more complex use cases, users should implement their own backend
using either a DB/Key store that supports events (Redis, Postgres, etc.), or a message broker, job queue, or task queue
technology. To use it, pass the class to the application: ``Litestar(event_emitter_backend=MyEventEmitter)``.
