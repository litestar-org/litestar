types
=====

.. module:: litestar.types



Callable types
--------------


.. py:data:: AfterExceptionHookHandler
    :value: Callable[[ExceptionT, Scope], SyncOrAsyncUnion[None]]

    A hook called with an exception and the ASGI scope after the exception occurred.

.. py:data:: AfterRequestHookHandler
    :value: Callable[[Response], SyncOrAsyncUnion[Response]] | Callable[[ASGIApp], SyncOrAsyncUnion[ASGIApp]]

    A hook called with the response of the route handler. Returns the response to send.

.. py:data:: AfterResponseHookHandler
    :value: Callable[[Request], SyncOrAsyncUnion[None]]

    A hook called with the request after the response has been sent.

.. autodata:: litestar.types.AnyCallable

.. autodata:: litestar.types.AsyncAnyCallable

.. py:data:: BeforeMessageSendHookHandler
    :value: Callable[[Message, Scope], SyncOrAsyncUnion[None]]

    A hook called with every ASGI message before it is sent.

.. py:data:: BeforeRequestHookHandler
    :value: Callable[[Request], Any | Awaitable[Any]]

    A hook called with the request before the route handler. A return value other than ``None`` is used as the
    response, bypassing the route handler.

.. py:data:: CacheKeyBuilder
    :value: Callable[[Request], str]

    A callable that returns the key under which the response to a request is cached.

.. py:data:: ExceptionHandler
    :value: Callable[[Request, ExceptionT], Response]

    A callable that turns an exception into a response.

.. py:data:: Guard
    :value: Callable[[ASGIConnection, BaseRouteHandler], SyncOrAsyncUnion[None]] | ComposableGuard[...]

    A callable that authorizes a connection to a route handler. Raises an exception to deny it.

.. py:data:: LifespanHook
    :value: Callable[[Litestar], SyncOrAsyncUnion[Any]] | Callable[[], SyncOrAsyncUnion[Any]]

    A hook called on startup or shutdown of the application.

.. py:data:: OnAppInitHandler
    :value: Callable[[AppConfig], AppConfig]

    A hook that receives the configuration of the application before the application is created, and returns the
    configuration to use.

.. py:data:: OperationIDCreator
    :value: Callable[[HTTPRouteHandler, Method, list[str | PathParameterDefinition]], str]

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

.. py:data:: StreamType
    :value: Iterable[T] | Iterator[T] | AsyncIterable[T] | AsyncIterator[T]

    The iterables that a streaming response accepts.

.. py:data:: SSEData
    :value: int | str | bytes | dict[str, Any] | ServerSentEventMessage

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

.. py:data:: Scopes
    :value: set[Literal[ScopeType.HTTP, ScopeType.WEBSOCKET]]

    The ASGI scope types a middleware processes.

.. autoclass:: litestar.types.TypeEncodersMap

.. autoclass:: litestar.types.TypeDecodersSequence

.. autoclass:: litestar.types.Parameters

.. autoclass:: litestar.types.ParametersMap

.. py:data:: RouteHandlerType
    :value: HTTPRouteHandler | WebsocketRouteHandler | ASGIRouteHandler

    A route handler of any kind.

.. py:data:: ControllerRouterHandler
    :value: type[Controller] | RouteHandlerType | Router | Callable[..., Any]

    The values that can be registered as ``route_handlers``.
