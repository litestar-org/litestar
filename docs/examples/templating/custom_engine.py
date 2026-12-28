from collections.abc import Mapping
from html import escape
from pathlib import Path
from string import Template as StringTemplate
from typing import Any

from litestar import Litestar, get
from litestar.exceptions import TemplateNotFoundException
from litestar.params import FromQuery
from litestar.response import Template
from litestar.template import TemplateConfig, TemplateEngineProtocol, TemplateProtocol


class CustomTemplate(TemplateProtocol):
    def __init__(self, template_string: str) -> None:
        self.template = StringTemplate(template_string)

    def render(self, *args: Any, **kwargs: Any) -> str:
        return self.template.substitute({key: escape(str(value)) for key, value in kwargs.items()})


class CustomTemplateEngine(TemplateEngineProtocol[CustomTemplate, Mapping[str, Any]]):
    def __init__(self, directory: Path | list[Path], engine_instance: Any | None) -> None:
        self.directories = directory if isinstance(directory, list) else [directory]

    def get_template(self, template_name: str) -> CustomTemplate:
        for directory in self.directories:
            for path in directory.iterdir():
                if path.name == template_name:
                    return CustomTemplate(path.read_text())
        raise TemplateNotFoundException(template_name=template_name)

    def render_string(self, template_string: str, context: Mapping[str, Any]) -> str:
        return CustomTemplate(template_string).render(**context)

    def register_template_callable(self, key: str, template_callable: Any) -> None:
        raise NotImplementedError("string.Template does not support callables")


@get("/", sync_to_thread=False)
def index(name: FromQuery[str]) -> Template:
    return Template(template_name="custom_engine.html", context={"name": name})


app = Litestar(
    route_handlers=[index],
    template_config=TemplateConfig(
        directory=Path(__file__).parent / "templates",
        engine=CustomTemplateEngine,
    ),
)
