from __future__ import annotations

import dataclasses
import warnings
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, cast

from litestar.datastructures.cookie import Cookie
from litestar.datastructures.response_header import ResponseHeader
from litestar.di._helpers import _describe_provider, _format_key
from litestar.di._request import _request_parameter_for
from litestar.di.exceptions import DIRegistrationError
from litestar.exceptions import ImproperlyConfiguredException, LitestarDeprecationWarning
from litestar.typing import FieldDefinition

__all__ = (
    "LayerParameters",
    "narrow_dependencies",
    "narrow_parameters",
    "narrow_response_cookies",
    "narrow_response_headers",
    "warn_parameters_mapping",
)


if TYPE_CHECKING:
    from litestar.di import DependencyKey, Provide, Provider, RequestParameter
    from litestar.params import ParameterKwarg
    from litestar.types.callable_types import AnyCallable
    from litestar.types.composite_types import Dependencies, Parameters, ResponseCookies, ResponseHeaders


def narrow_dependencies(dependencies: Dependencies | None) -> dict[DependencyKey, Provider | Provide | AnyCallable]:
    """Given :class:`.types.Dependencies` as a sequence of providers, create a dictionary of them by their key,
    otherwise return a dictionary of ``dependencies``

    Raises:
        DIRegistrationError: If two items of the sequence have the same key.
    """
    if dependencies is None or isinstance(dependencies, Mapping):
        return dict(dependencies or {})
    providers: dict[DependencyKey, Provider] = {}
    for provider in dependencies:
        if (existing := providers.get(provider.key)) is not None:
            raise DIRegistrationError(
                f"Cannot register provider {_describe_provider(provider)} for key {_format_key(provider.key)}. "
                f"The sequence of dependencies already holds a provider for this key: {_describe_provider(existing)}"
            )
        providers[provider.key] = provider
    return dict(providers)


def narrow_response_headers(headers: ResponseHeaders | None) -> Sequence[ResponseHeader]:
    """Given :class:`.types.ResponseHeaders` as a :class:`typing.Mapping`, create a tuple of
    :class:`.datastructures.response_header.ResponseHeader` from it, otherwise return ``headers`` unchanged
    """
    return (
        tuple(ResponseHeader(name=name, value=value) for name, value in headers.items())
        if isinstance(headers, Mapping)
        else headers
    ) or ()


def narrow_response_cookies(cookies: ResponseCookies | None) -> Sequence[Cookie]:
    """Given :class:`.types.ResponseCookies` as a :class:`typing.Mapping`, create a list of
    :class:`.datastructures.cookie.Cookie` from it, otherwise return ``cookies`` unchanged
    """
    return (
        tuple(Cookie(key=key, value=value) for key, value in cookies.items())
        if isinstance(cookies, Mapping)
        else cookies
    ) or ()


@dataclasses.dataclass(frozen=True)
class LayerParameters:
    """The layer parameters of a handler and the layers above it"""

    keyed: Mapping[str, RequestParameter] = dataclasses.field(default_factory=dict)
    """Those given as a mapping, by their key in it"""

    named: Mapping[str, RequestParameter] = dataclasses.field(default_factory=dict)
    """Those given as a sequence, by :attr:`~litestar.di.RequestParameter.key`"""

    def over(self, outer: LayerParameters) -> LayerParameters:
        """Return these parameters followed by those of ``outer``, the next layer outwards, that they do not
        replace. A parameter replaces the one declaring the same request parameter. Between two given in
        mappings, it replaces the one under the same key instead
        """
        declared = {parameter.key for parameter in (*self.keyed.values(), *self.named.values())}
        return LayerParameters(
            keyed={
                **self.keyed,
                **{
                    key: value
                    for key, value in outer.keyed.items()
                    if key not in self.keyed and value.key not in self.named
                },
            },
            named={**self.named, **{key: value for key, value in outer.named.items() if key not in declared}},
        )


def _layer_request_parameter(name: str, parameter: ParameterKwarg) -> RequestParameter:
    field = FieldDefinition.from_kwarg(name=name, annotation=parameter.annotation, kwarg_definition=parameter)
    return cast("RequestParameter", _request_parameter_for(name, field))


def narrow_parameters(parameters: Parameters | LayerParameters | None) -> LayerParameters:
    """Given the :class:`.types.Parameters` of a layer, create :class:`LayerParameters` of them, otherwise return
    ``parameters`` unchanged

    Raises:
        ImproperlyConfiguredException: If a parameter of a sequence sets no ``name``, or two of a sequence
            declare the same request parameter.
    """
    if isinstance(parameters, LayerParameters):
        return parameters
    if parameters is None or isinstance(parameters, Mapping):
        return LayerParameters(
            keyed={key: _layer_request_parameter(key, parameter) for key, parameter in (parameters or {}).items()}
        )
    named: dict[str, RequestParameter] = {}
    for parameter in parameters:
        if not parameter.name:
            raise ImproperlyConfiguredException(
                f"{type(parameter).__name__} in a sequence of layer parameters sets no 'name'"
            )
        request_parameter = _layer_request_parameter(parameter.name, parameter)
        if request_parameter.key in named:
            raise ImproperlyConfiguredException(
                f"A sequence of layer parameters declares the {parameter.param_type.value} parameter "
                f"{parameter.name!r} twice"
            )
        named[request_parameter.key] = request_parameter
    return LayerParameters(named=named)


def warn_parameters_mapping(parameters: Parameters | LayerParameters | None) -> None:
    """Warn that giving layer parameters as a mapping is deprecated, if ``parameters`` is a mapping with items"""
    if isinstance(parameters, Mapping) and parameters:
        warnings.warn(
            f"Layer parameters given as a mapping, with the keys {', '.join(map(repr, parameters))}. Deprecated in "
            "litestar 3.0. A mapping will not be accepted in 4.0. Give a sequence of parameters that each set "
            "'name' instead, e.g. 'parameters=[QueryParameter(name=\"limit\", annotation=int)]'",
            LitestarDeprecationWarning,
            stacklevel=3,
        )
