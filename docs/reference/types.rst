types
=====

.. module:: litestar.types



Callable types
--------------


.. autodata:: litestar.types.AfterExceptionHookHandler

    A hook called with an exception and the ASGI scope after the exception occurred.

.. autodata:: litestar.types.AfterRequestHookHandler

    A hook called with the :class:`~litestar.response.Response` or ASGI application returned by the route handler.
    Returns the response or ASGI application to send.

.. autodata:: litestar.types.AfterResponseHookHandler

    A hook called with the request after the response has been sent.

.. autodata:: litestar.types.AnyCallable

.. autodata:: litestar.types.AsyncAnyCallable

.. autodata:: litestar.types.BeforeMessageSendHookHandler

    A hook called with every ASGI message before it is sent.

.. autodata:: litestar.types.BeforeRequestHookHandler

    A hook called with the request before the route handler. A return value other than ``None`` is used as the
    response, bypassing the route handler.

.. autodata:: litestar.types.CacheKeyBuilder

    A callable that returns the key under which the response to a request is cached.

.. autodata:: litestar.types.ExceptionHandler

    A callable that turns an exception into a response.

.. autodata:: litestar.types.Guard

    A callable that authorizes a connection to a route handler. Called with the connection and the route handler, and
    raises an exception to deny the connection.

.. autodata:: litestar.types.LifespanHook

    A hook called on startup or shutdown of the application.

.. autodata:: litestar.types.OnAppInitHandler

    A hook that receives the configuration of the application before the application is created, and returns the
    configuration to use.

.. autodata:: litestar.types.OperationIDCreator

    A callable that returns the OpenAPI operation ID of a route handler for an HTTP method and path.

.. autodata:: litestar.types.Serializer


ASGI Types
----------

.. autodata:: litestar.types.Method

ASGI Application
~~~~~~~~~~~~~~~~~

.. autodata:: litestar.types.ASGIApp

ASGI Application Parameters
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. autodata:: litestar.types.Scope

.. autodata:: litestar.types.Receive

.. autodata:: litestar.types.Send

ASGI Scopes
~~~~~~~~~~~~

.. autoclass:: litestar.types.ASGIVersion

.. autoclass:: litestar.types.BaseScope

.. autoclass:: litestar.types.HTTPScope

.. autoclass:: litestar.types.LifeSpanScope

.. autoclass:: litestar.types.WebSocketScope


ASGI Events
~~~~~~~~~~~~

.. autoclass:: litestar.types.HTTPRequestEvent

.. autoclass:: litestar.types.HTTPResponseStartEvent

.. autoclass:: litestar.types.HTTPResponseBodyEvent

.. autoclass:: litestar.types.HTTPServerPushEvent

.. autoclass:: litestar.types.HTTPDisconnectEvent

.. autoclass:: litestar.types.WebSocketConnectEvent

.. autoclass:: litestar.types.WebSocketAcceptEvent

.. autoclass:: litestar.types.WebSocketReceiveEvent

.. autoclass:: litestar.types.WebSocketSendEvent

.. autoclass:: litestar.types.WebSocketResponseStartEvent

.. autoclass:: litestar.types.WebSocketResponseBodyEvent

.. autoclass:: litestar.types.WebSocketDisconnectEvent

.. autoclass:: litestar.types.WebSocketCloseEvent

.. autoclass:: litestar.types.LifeSpanStartupEvent

.. autoclass:: litestar.types.LifeSpanShutdownEvent

.. autoclass:: litestar.types.LifeSpanStartupCompleteEvent

.. autoclass:: litestar.types.LifeSpanStartupFailedEvent

.. autoclass:: litestar.types.LifeSpanShutdownCompleteEvent

.. autoclass:: litestar.types.LifeSpanShutdownFailedEvent


Event Groupings
~~~~~~~~~~~~~~~

.. autodata:: litestar.types.HTTPReceiveMessage

.. autodata:: litestar.types.WebSocketReceiveMessage

.. autodata:: litestar.types.LifeSpanReceiveMessage

.. autodata:: litestar.types.HTTPSendMessage

.. autodata:: litestar.types.WebSocketSendMessage

.. autodata:: litestar.types.LifeSpanSendMessage

.. autodata:: litestar.types.LifeSpanReceive

.. autodata:: litestar.types.LifeSpanSend

Send / Receive Parameter Types
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. autodata:: litestar.types.Message

.. autodata:: litestar.types.ReceiveMessage


Helper Types
------------

Helper types are useful generic types that can be used.

.. autoclass:: litestar.types.SyncOrAsyncUnion

.. autoclass:: litestar.types.OptionalSequence

.. autodata:: litestar.types.StreamType

    The iterables that a streaming response accepts.

.. autodata:: litestar.types.SSEData

    The values that a :class:`~litestar.response.ServerSentEvent` can send.

.. py:data:: Empty

    A sentinel for a value that is not set, for parameters where ``None`` is a valid value.

.. py:data:: EmptyType

    The type of :data:`~litestar.types.Empty`.


Protocols
---------

.. autoclass:: litestar.types.Logger


Composite Types
---------------

.. autoclass:: litestar.types.Dependencies

.. autoclass:: litestar.types.ExceptionHandlersMap

.. autodata:: litestar.types.Middleware

.. autoclass:: litestar.types.ResponseCookies

.. autoclass:: litestar.types.ResponseHeaders

.. autoclass:: litestar.types.PathType

.. autodata:: litestar.types.Scopes

    The ASGI scope types a middleware processes.

.. autoclass:: litestar.types.TypeEncodersMap

.. autoclass:: litestar.types.TypeDecodersSequence

.. autoclass:: litestar.types.Parameters

.. autoclass:: litestar.types.ParametersMap

.. autodata:: litestar.types.RouteHandlerType

    A route handler of any kind.

.. autodata:: litestar.types.ControllerRouterHandler

    The values that can be registered as ``route_handlers``.
