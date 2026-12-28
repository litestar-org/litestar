from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Any, Final

from msgspec import UNSET, UnsetType

from litestar.di._request import _request_parameter_for
from litestar.enums import ParamType
from litestar.exceptions import ImproperlyConfiguredException
from litestar.params import ParameterKwarg, SkipValidationMarker
from litestar.types import Empty, EmptyType
from litestar.typing import FieldDefinition

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Mapping

    from litestar._layers.utils import LayerParameters
    from litestar.di import RequestParameter
    from litestar.params import BodyKwarg
    from litestar.utils.signature import ParsedSignature

__all__ = ("RequestParameterDefinition", "apply_layer_parameters", "merge_request_parameters")


@dataclasses.dataclass(frozen=True)
class RequestParameterDefinition:
    """A request parameter, or the request body, merged from all the parameters declaring it"""

    key: str
    """Key of the dependency, as :attr:`~litestar.di.RequestParameter.key`"""

    param_type: ParamType | None
    """Type of the parameter. ``None`` for the request body"""

    name: str
    """Name of the parameter in the request. Empty for the body"""

    field_definition: FieldDefinition
    """The merged declarations"""

    marker: ParameterKwarg | BodyKwarg
    """The parameter marker or body marker of the merged declarations"""

    @property
    def is_body(self) -> bool:
        """Whether this is the request body"""
        return self.param_type is None


_FIELDS_NOT_COMPARED: Final = frozenset({"name", "annotation"})
"""Fields of a declaration that are compared as part of the key or the type"""


@dataclasses.dataclass(frozen=True)
class _Declaration:
    owner: str | None
    """The callable declaring the parameter, ``None`` for a layer parameter"""

    parameter: RequestParameter

    @property
    def field_definition(self) -> FieldDefinition:
        return self.parameter.field_definition

    @property
    def declares_type(self) -> bool:
        kwarg_definition = self.field_definition.kwarg_definition
        # a layer parameter without 'annotation=' has no declared type
        return not (
            self.owner is None and isinstance(kwarg_definition, ParameterKwarg) and kwarg_definition.annotation is Empty
        )

    @property
    def declares_default(self) -> bool:
        # a layer parameter cannot declare a default
        return self.owner is not None

    def __str__(self) -> str:
        if self.owner is None:
            return f"layer parameter {self.parameter.parameter_name!r}"
        return f"parameter {self.parameter.parameter_name!r} of {self.owner}"


def _format_type(annotation: Any) -> str:
    return annotation.__name__ if isinstance(annotation, type) else repr(annotation)


def _describe_source(param_type: ParamType | None, name: str) -> str:
    return "the request body" if param_type is None else f"the {param_type.value} parameter {name!r}"


def _describe_default(default: Any) -> str:
    return "no default" if default is Empty else f"default {default!r}"


def _mismatch(
    source: str, one: _Declaration, other: _Declaration, one_description: str, other_description: str
) -> ImproperlyConfiguredException:
    return ImproperlyConfiguredException(
        f"{one} and {other} declare {source} differently: {one_description} and {other_description}"
    )


def _merge_declarations(source: str, declarations: list[_Declaration]) -> FieldDefinition:
    """Return the declaration of a parameter declared by all of ``declarations``.

    Raises:
        ImproperlyConfiguredException: If two of ``declarations`` declare a different type,
            default, constraint or other field.
    """
    first = declarations[0]
    if len(declarations) == 1:
        # performance: most request parameters only have one declaration, so we can skip the work below in that case
        return first.field_definition
    typed = next((declaration for declaration in declarations if declaration.declares_type), first)
    defaulted = next((declaration for declaration in declarations if declaration.declares_default), None)
    kwarg_definition = first.parameter.marker
    compared = [field.name for field in dataclasses.fields(kwarg_definition) if field.name not in _FIELDS_NOT_COMPARED]
    for other in declarations[1:]:
        if other.declares_type and other.field_definition.annotation != typed.field_definition.annotation:
            raise _mismatch(
                source,
                typed,
                other,
                f"type {_format_type(typed.field_definition.annotation)!r}",
                f"type {_format_type(other.field_definition.annotation)!r}",
            )
        if (
            defaulted is not None
            and other.declares_default
            and other.field_definition.default != defaulted.field_definition.default
        ):
            raise _mismatch(
                source,
                defaulted,
                other,
                _describe_default(defaulted.field_definition.default),
                _describe_default(other.field_definition.default),
            )
        other_kwarg_definition = other.field_definition.kwarg_definition
        for name in compared:
            if (value := getattr(kwarg_definition, name)) != (other_value := getattr(other_kwarg_definition, name)):
                raise _mismatch(source, first, other, f"{name} {value!r}", f"{name} {other_value!r}")

    return dataclasses.replace(
        typed.field_definition,
        kwarg_definition=kwarg_definition,
        default=defaulted.field_definition.default if defaulted is not None else Empty,
    )


def _bound_layer_parameter(
    name: str, field: FieldDefinition, layer_parameters: LayerParameters
) -> RequestParameter | None:
    """Return the layer parameter the parameter ``name`` of a callable binds, ``None`` if it binds none"""
    parameter = _request_parameter_for(name, field)
    if parameter is None or not isinstance(parameter.marker, ParameterKwarg):
        return None
    marker, keyed = parameter.marker, layer_parameters.keyed.get(name)
    if keyed is not None and keyed.param_type is parameter.param_type and marker == type(marker)():
        return keyed
    named = layer_parameters.named.get(parameter.key)
    if named is not None and dataclasses.replace(marker, name=None) == type(marker)():
        return named
    return None


def apply_layer_parameters(signature: ParsedSignature, layer_parameters: LayerParameters) -> ParsedSignature:
    """Return ``signature`` with each parameter that binds a layer parameter carrying that layer
    parameter's declaration, ``signature`` itself if no parameter binds one.

    A parameter binds

    - the layer parameter given in a mapping under its name as the key, if its marker is of the
      layer parameter's kind (query, header, cookie or path) and sets no field, e.g.
      ``FromQuery[int]``
    - the layer parameter given in a sequence that declares the same request parameter, i.e. is of
      the same kind and has the same name in the request, if its marker sets no field but
      ``name``, e.g. ``FromQuery[int]`` or ``Annotated[int, QueryParameter(name="page-size")]``

    Args:
        signature: The signature of a callable
        layer_parameters: The layer parameters
    """
    if not (layer_parameters.keyed or layer_parameters.named):
        return signature
    bound = {
        name: FieldDefinition.from_kwarg(
            annotation=field.raw, name=name, default=field.default, kwarg_definition=layer_parameter.marker
        )
        for name, field in signature.parameters.items()
        if (layer_parameter := _bound_layer_parameter(name, field, layer_parameters)) is not None
    }
    return dataclasses.replace(signature, parameters={**signature.parameters, **bound}) if bound else signature


def _kept_layer_parameters(
    request_parameters: Iterable[RequestParameter], layer_parameters: LayerParameters
) -> list[RequestParameter]:
    """Return the layer parameters that none of ``request_parameters``, the parameters of the
    callables, replaces.

    A parameter of a callable with a parameter marker replaces the layer parameter given in a
    mapping under its name as the key, unless it binds that layer parameter, see
    :func:`apply_layer_parameters`. If it does not bind it, it also replaces the layer parameter
    given in a sequence that declares the same request parameter, unless it binds that one.
    """
    if not (layer_parameters.keyed or layer_parameters.named):
        return []
    keyed, named = dict(layer_parameters.keyed), dict(layer_parameters.named)
    for parameter in request_parameters:
        marker, name = parameter.marker, parameter.parameter_name
        if parameter.is_body or (name in layer_parameters.keyed and marker == layer_parameters.keyed[name].marker):
            continue
        keyed.pop(name, None)
        if parameter.key in named and marker != named[parameter.key].marker:
            del named[parameter.key]
    return [*keyed.values(), *named.values()]


def _unsupported_sentinel(field_definition: FieldDefinition) -> str | None:
    if not field_definition.has_metadata(SkipValidationMarker):
        if field_definition.match_predicate_recursively(lambda f: f.annotation == EmptyType):
            return "'EmptyType' in its type"
        kwarg_definition = field_definition.kwarg_definition
        documentation_only = isinstance(kwarg_definition, ParameterKwarg) and kwarg_definition.documentation_only
        if not documentation_only and (
            field_definition.annotation is UnsetType
            or (
                field_definition.is_union
                and any(inner.annotation is UnsetType for inner in field_definition.inner_types)
            )
        ):
            return "'UnsetType' in its type"
    return "the default 'UNSET'" if field_definition.default is UNSET else None


def merge_request_parameters(
    request_parameters: Collection[tuple[str, Collection[RequestParameter]]],
    *,
    layer_parameters: LayerParameters,
    paths: Mapping[str, Collection[str]],
) -> dict[str, RequestParameterDefinition]:
    """Return the request parameters of a handler, by key, each merged from the parameters and
    the layer parameters declaring it that no parameter replaces.

    Args:
        request_parameters: The request parameters of each callable, with a description of the
            callable used in error messages
        layer_parameters: The layer parameters
        paths: The names of the path parameters of each of the handler's paths, by path

    Raises:
        ImproperlyConfiguredException: If the declarations of a parameter differ, a parameter
            declares a request parameter that is neither required nor has a default, a
            validated type includes ``EmptyType`` or ``UnsetType``, a default is ``UNSET``, a
            required path parameter is missing from one of ``paths``, or only layer parameters
            without ``annotation`` declare a request parameter.
    """
    declarations: dict[str, list[_Declaration]] = {}
    callable_parameters = (parameter for _, parameters in request_parameters for parameter in parameters)
    for layer_parameter in _kept_layer_parameters(callable_parameters, layer_parameters):
        declarations.setdefault(layer_parameter.key, []).append(_Declaration(owner=None, parameter=layer_parameter))
    for owner, parameters in request_parameters:
        for parameter in parameters:
            declarations.setdefault(parameter.key, []).append(_Declaration(owner=owner, parameter=parameter))

    definitions: dict[str, RequestParameterDefinition] = {}
    for key, key_declarations in declarations.items():
        param_type, name = key_declarations[0].parameter.param_type, key_declarations[0].parameter.name
        source = _describe_source(param_type, name)
        field_definition = _merge_declarations(source, key_declarations)
        declarers = f"{' and '.join(map(str, key_declarations))} declare{'s' if len(key_declarations) == 1 else ''}"
        if not any(declaration.declares_type for declaration in key_declarations):
            raise ImproperlyConfiguredException(
                f"{declarers} {source} without 'annotation', and no parameter of the handler or its "
                "dependencies declares it"
            )
        if sentinel := _unsupported_sentinel(field_definition):
            raise ImproperlyConfiguredException(
                f"{declarers} {source} with {sentinel}, which is not supported; "
                "use 'None' for a value that is not required"
            )
        # a layer parameter cannot declare a default; a parameter receiving the value must
        if (
            not field_definition.is_required
            and not field_definition.has_default
            and any(declaration.owner is not None for declaration in key_declarations)
        ):
            raise ImproperlyConfiguredException(f"{declarers} {source} not required but without a default")
        if param_type is ParamType.PATH and field_definition.is_required:
            for path in sorted(paths):
                if name not in paths[path]:
                    raise ImproperlyConfiguredException(
                        f"{declarers} the required path parameter {name!r}, which the route {path!r} does not have"
                    )
        definitions[key] = RequestParameterDefinition(
            key=key,
            param_type=param_type,
            name=name,
            field_definition=field_definition,
            marker=key_declarations[0].parameter.marker,
        )
    return definitions
